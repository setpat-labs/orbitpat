"""Child processes. Every one is tracked so closing the window leaves nothing running."""

import atexit
import errno
import json
import os
import select
import signal
import subprocess as sp
import tempfile
import threading
import time
from collections.abc import Set
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path

PIDFD_SIGNAL_PROCESS_GROUP = getattr(signal, "PIDFD_SIGNAL_PROCESS_GROUP", 4)


class Children(Set):
    """Own a stable handle to each private session until its pipes are released."""

    def __init__(self):
        self.groups = {}
        self.lock = threading.RLock()

    def __contains__(self, process):
        return process in self.groups

    def __iter__(self):
        return iter(tuple(self.groups))

    def __len__(self):
        return len(self.groups)

    def add(self, process):
        # The Popen has not yet been published or waited on, even if it already exited.
        try:
            fd = os.pidfd_open(process.pid)
        except (AttributeError, OSError):
            fd = None
        with self.lock:
            self.groups[process] = fd

    def discard(self, process):
        with self.lock:
            if process not in self.groups:
                return
            fd = self.groups.pop(process)
            if fd is not None:
                os.close(fd)
            if process.sandbox_fd is not None:
                os.close(process.sandbox_fd)
                process.sandbox_fd = None
            if process.startup is not None:
                process.startup.close()
                process.startup = None


children = Children()
closing = threading.Event()
log_file = None
# bubblewrap ends a sandbox when the thread that started it ends, and the window's work runs in
# short-lived threads. This one lives as long as the app, so a loaded model survives between turns.
_starter = ThreadPoolExecutor(max_workers=1, thread_name_prefix="starter")
_starter_ready = False
_launching = threading.Lock()
_request = ContextVar("request", default=None)
_pending_aborts = 0
_abort_changed = threading.Condition()
_STARTUP_SHUTDOWN = 3
# Each pending abort can wait on a different child without delaying the others.
_abort_slots = threading.BoundedSemaphore(4)


def _own_abort(cleanup):
    """Track cleanup until it releases the launch resources, even without a window."""
    global _pending_aborts
    with _abort_changed:
        _pending_aborts += 1

    def finish(*args):
        global _pending_aborts
        try:
            cleanup(*args)
        finally:
            with _abort_changed:
                _pending_aborts -= 1
                _abort_changed.notify_all()

    return finish


def _drain_aborts(deadline):
    with _abort_changed:
        if not _abort_changed.wait_for(lambda: not _pending_aborts, remaining(deadline, _STARTUP_SHUTDOWN)):
            note("pending startup cleanup did not finish in time")


@atexit.register
def _shutdown_startup():
    closing.set()
    deadline = time.monotonic() + _STARTUP_SHUTDOWN
    try:
        kill_all(deadline=deadline)
    except KeyboardInterrupt:
        # There is no later window close or exit hook to drain these owners.
        kill_all(deadline=deadline)
        raise


class Request:
    """The jobs for one question, including jobs still waiting to use a shared worker."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = set()
        self.cancelled = False

    def run(self, job):
        token = _request.set(self)
        try:
            return job()
        finally:
            _request.reset(token)

    def cancel(self):
        with self.lock:
            self.cancelled = True
            for process in self.active:
                kill(process)


class Cancelled(RuntimeError):
    """Stopped before this job could send anything to a worker."""


def check_request():
    if (request := _request.get()) and request.cancelled:
        raise Cancelled("the request was stopped")


@contextmanager
def using(process, deadline=None):
    """Borrow a process only for this operation. For shared workers, hold their lock throughout."""
    request = _request.get()
    if not request:
        yield
        return
    with request.lock:
        check_request()  # Stop may have come during startup.
        request.active.add(process)
    try:
        yield
    finally:
        with request.lock:
            request.active.remove(process)
            killed = request.cancelled
        if killed:
            # A late reply can beat SIGKILL. Never lend a dying worker to the next job.
            try:
                process.wait(timeout=remaining(deadline, 2))
            except sp.TimeoutExpired:
                if deadline is None:
                    raise
                raise Cancelled("the request was stopped") from None


class Ended(RuntimeError):
    """The program failed or was killed. `output` is what it had said until then."""

    def __init__(self, code, output):
        super().__init__(f"exit {code}")
        self.output = output


def open_log(path):
    """Collects program messages and timings in a file. Off unless the user asks for it."""
    global log_file
    log_file = open(path, "ab", buffering=0)  # Stays open until the app ends.
    note("log opened")


def note(message):
    if log_file:
        log_file.write(f"{time.strftime('%H:%M:%S')} {time.monotonic():.1f}  {message}\n".encode())


class PrivateChild(sp.Popen):
    """Keep the original group pinned until a failed one-shot launch is cleaned up.

    On POSIX CPython, wait() reaps through _try_wait and poll() uses a separate
    nonblocking waitpid. Serialize both with numeric fallback signals. A blocking
    waiter must not hold the registry lock while waiting for the child to exit.
    """

    one_shot = False
    sandbox_fd = None
    startup = None

    def kill(self):
        with children.lock:
            if self.sandbox_fd is not None:
                kill(self)
            else:
                super().kill()

    def _try_wait(self, wait_flags):
        # Popen holds its own waitpid lock throughout. Observe exit without
        # reaping first, so even a blocking waiter leaves kill() free to run.
        try:
            status = os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOWAIT | wait_flags)
        except ChildProcessError:
            return super()._try_wait(os.WNOHANG)
        if status is None:
            return 0, 0
        with children.lock:
            if self.one_shot and status.si_status and self in children:
                kill(self)
            return super()._try_wait(os.WNOHANG)

    def poll(self):
        # Popen.poll normally bypasses _try_wait.
        try:
            return self.wait(timeout=0)
        except sp.TimeoutExpired:
            return None


def remaining(deadline, limit):
    return limit if deadline is None else min(limit, max(0, deadline - time.monotonic()))


def pipe_ready(fd, event, timeout):
    poll = select.poll()
    poll.register(fd, event)
    return bool(poll.poll(timeout * 1000))


@contextmanager
def _defer_sigint():
    """Deliver SIGINT after publishing ownership, including signals sent to another thread."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    handler = signal.getsignal(signal.SIGINT)
    if not callable(handler):
        yield
        return

    pending = []

    def remember(signum, frame):
        pending.append((signum, frame))

    try:
        signal.signal(signal.SIGINT, remember)
        yield
    finally:
        signal.signal(signal.SIGINT, handler)
        for args in pending:
            handler(*args)


class StartupError(RuntimeError):
    """A launch could not be admitted or complete its startup handshake."""


def _reserve_abort(decision):
    """Start a cleanup owner before handing a command to Popen."""
    cleanup = None

    def finish():
        try:
            # The launch scope releases this lock after publishing the result
            # or assigning cleanup, including when it unwinds on interruption.
            with decision:
                job = cleanup
            if job is not None:
                job()
        finally:
            _abort_slots.release()

    def handoff(job):
        nonlocal cleanup
        cleanup = _own_abort(job)

    with _defer_sigint():
        if not _abort_slots.acquire(blocking=False):
            raise StartupError("startup cleanup is at capacity")
        try:
            threading.Thread(target=finish, daemon=True, name="startup-cleanup").start()
        except BaseException as error:
            _abort_slots.release()
            if isinstance(error, RuntimeError):
                raise StartupError("could not start startup cleanup") from error
            raise
    return handoff


def _submit_start(cmd, options, deadline, before_spawn):
    global _starter_ready
    if not _starter_ready:
        # The executor queues work before trying to start its thread. Queue only
        # a no-op until it has a worker, so a failed submission cannot run later.
        _starter.submit(lambda: None)
        _starter_ready = True
    if deadline is not None and time.monotonic() >= deadline:
        raise StartupError("the process did not start in time")
    if before_spawn is None:
        return _starter.submit(PrivateChild, cmd, start_new_session=True, **options)

    def spawn():
        before_spawn()
        return PrivateChild(cmd, start_new_session=True, **options)

    return _starter.submit(spawn)


def _prepare_launch(cmd, options, deadline, resources, before_exec):
    # These are the two forms produced by sandbox.command and low_priority.
    prefix = 3 if cmd[:3] == ["nice", "-n", "10"] else 0
    if cmd[prefix : prefix + 2] != ["bwrap", "--unshare-all"]:
        def abort(process, owned, handoff):
            _abort_start(process, deadline, owned, handoff)

        def prepare(process):
            with _defer_sigint():
                children.add(process)

        return cmd, prepare, abort, before_exec

    with _defer_sigint():
        startup = resources.enter_context(ExitStack())
        directory = startup.enter_context(tempfile.TemporaryDirectory())
        permit = Path(directory) / "permit"
        permit.touch()
        inherited = resources.enter_context(ExitStack())
        receipt, output = os.pipe()
        resources.callback(os.close, receipt)
        inherited.callback(os.close, output)
        gate, release = os.pipe()
        inherited.callback(os.close, gate)
        barrier = resources.enter_context(os.fdopen(release, "wb", buffering=0))

    def abort(process, owned, handoff):
        _abort_start(process, deadline, owned, handoff, barrier, inherited)

    flags = ["--info-fd", str(output), "--block-fd", str(gate)]
    cut = cmd.index("--", prefix + 1)
    # EOF also releases bwrap's block fd. The shell checks a separate
    # permit before exec, so closing the gate after an error is safe.
    command = [
        *cmd[: prefix + 1], *flags, *cmd[prefix + 1 : cut],
        "--ro-bind", str(permit), "/.orbit-start", "--",
        "/bin/sh", "-c",
        'read -r permit < /.orbit-start && [ "$permit" = yes ] && exec "$@"',
        "orbit-start", *cmd[cut + 1 :],
    ]
    options["pass_fds"] = (*options.get("pass_fds", ()), output, gate)

    def prepare(process):
        with _defer_sigint():
            inherited.close()
        end = time.monotonic() + remaining(deadline, 1)
        _sandbox_handle(process, receipt, end)
        if closing.is_set():
            raise StartupError("closing")
        with _defer_sigint():
            children.add(process)
            process.startup = startup.pop_all()
        if deadline is not None and time.monotonic() >= deadline:
            raise StartupError("the process did not start in time")
        if before_exec is not None:
            before_exec()
        permit.write_text("yes\n")
        barrier.close()

    return command, prepare, abort, None


def _sandbox_handle(process, receipt, deadline):
    report = bytearray()
    while len(report) < 4096 and pipe_ready(receipt, select.POLLIN, remaining(deadline, 1)):
        block = os.read(receipt, 4096 - len(report))
        if not block:
            break
        report.extend(block)
        if report.rstrip().endswith(b"}"):
            break
    if not report:
        raise StartupError("the sandbox did not report its process")
    pid = json.loads(report)["child-pid"]
    with _defer_sigint():
        fd = os.pidfd_open(pid)
        # Validate after opening the pidfd. The reported PID may have exited
        # or been reused, but only bwrap can create this direct namespace init.
        try:
            fields = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
            if int(fields["PPid"]) != process.pid or fields["NSpid"].split() != [str(pid), "1"]:
                raise StartupError("the sandbox reported an unowned process")
        except BaseException:
            os.close(fd)
            raise
        process.sandbox_fd = fd
        return fd


def _abort_start(process, deadline, resources, handoff, barrier=None, inherited=None):
    reaped = False
    try:
        with _defer_sigint():
            if inherited is not None:
                inherited.close()
            if process.sandbox_fd is not None:
                try:
                    signal.pidfd_send_signal(process.sandbox_fd, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if barrier is None:
                _kill_unreaped(process)
            else:
                # If publishing the permit was interrupted, kill the verified init
                # before releasing the gate. Without a verified init, the permit is empty.
                barrier.close()
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        process.wait(timeout=remaining(deadline, 0.1))
        reaped = True
    except sp.TimeoutExpired:
        pass
    finally:
        with _defer_sigint():
            if reaped:
                _discard_start(process)
            else:
                if handoff is None:
                    # A reservation already owns this late Popen result.
                    _finish_abort(process, resources)
                else:
                    owned = resources.pop_all()
                    handoff(lambda: _finish_abort(process, owned))


def _discard_start(process):
    with children.lock:
        if process in children:
            children.discard(process)
        elif process.sandbox_fd is not None:
            os.close(process.sandbox_fd)
            process.sandbox_fd = None


def _kill_unreaped(process):
    with children.lock:
        if process.returncode is None:
            try:
                os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                os.killpg(process.pid, signal.SIGKILL)
            except (ChildProcessError, ProcessLookupError):
                pass


def _finish_abort(process, owned):
    with owned:
        try:
            # Keep the receipt reader open while bwrap writes its report and
            # reaps the namespace after EOF on the gate. The permit is empty.
            process.wait(timeout=1)
        except sp.TimeoutExpired:
            # The private session is still pinned by its unreaped leader.
            _kill_unreaped(process)
            try:
                process.wait(timeout=1)
            except sp.TimeoutExpired:
                note("aborted startup did not exit in time")
        finally:
            _discard_start(process)


def _acquire_launch(release, deadline):
    while True:
        # Keep acquisition and release registration together. Short waits let
        # SIGINT interrupt even a launch with no deadline waiting for the lock.
        with _defer_sigint():
            if _launching.acquire(timeout=remaining(deadline, 0.05)):
                release.callback(_launching.release)
                return True
        if deadline is not None and time.monotonic() >= deadline:
            return False


def start(cmd, *, deadline=None, _adopt=None, _before_exec=None, **options):
    """Start a child and optionally publish it to its owner before returning.

    A prerequisite can raise to refuse execution just before spawn or sandbox permission.
    For a direct spawn it runs on the starter thread.
    """
    options.setdefault("stderr", log_file or sp.DEVNULL)
    decision = threading.Lock()
    with decision:
        launch = ExitStack()
        resources = ExitStack()
        future = process = None
        adopted = False
        try:
            if not _acquire_launch(launch, deadline):
                raise StartupError("the process did not start in time")
            if closing.is_set():
                raise StartupError("closing")
            if deadline is not None and deadline <= time.monotonic():
                raise StartupError("the process did not start in time")
            command, prepare, abort, before_spawn = _prepare_launch(cmd, options, deadline, resources, _before_exec)
            handoff = _reserve_abort(decision)
            with _defer_sigint():
                future = _submit_start(command, options, deadline, before_spawn)
            timeout = None if deadline is None else remaining(deadline, float("inf"))
            process = future.result(timeout=timeout)
            prepare(process)
            with _defer_sigint():
                resources.close()
                if _adopt is not None:
                    _adopt(process)
                    adopted = True
                launch.close()
            return process
        except BaseException as error:
            try:
                if process is not None:
                    if not adopted:
                        abort(process, resources, handoff)
                elif future is not None:
                    with _defer_sigint():
                        if not future.cancel():
                            owned = resources.pop_all()

                            def finish_launch():
                                with owned:
                                    if future.exception() is None:
                                        abort(future.result(), owned, None)

                            handoff(finish_launch)
                if process is None and isinstance(error, TimeoutError) and deadline is not None:
                    raise StartupError("the process did not start in time") from None
                raise
            finally:
                with _defer_sigint(), launch:
                    resources.close()


def run(cmd, data=b"", timeout=45, started=None):
    """The output of a program. `started` gets the process, for whoever may want to end it early."""
    if closing.is_set():
        raise RuntimeError("closing")
    check_request()
    owned = []
    try:
        process = start(cmd, stdin=sp.PIPE, stdout=sp.PIPE, _adopt=owned.append)
        process.one_shot = True
        if started:
            started(process)
        if closing.is_set():
            raise RuntimeError("closing")
        with using(process):
            try:
                output = process.communicate(input=data, timeout=timeout)[0]
            except sp.TimeoutExpired as original:
                # The leader may already be dead while a helper still owns stdout.
                kill(process)
                try:
                    process.communicate(timeout=2)
                except sp.TimeoutExpired as cleanup:
                    raise original from cleanup
                raise
        if process.returncode:
            # A helper with redirected stdout can outlive communicate().
            kill(process)
            raise Ended(process.returncode, output)
        return output
    finally:
        if owned:
            _end_owned(owned[0])


@contextmanager
def starting():
    """Clean up a new child if setup is interrupted before its listener takes over."""
    owned = []
    try:
        yield owned.append
    except BaseException:
        if owned:
            _end_owned(owned[0])
        raise


def _end_owned(process):
    try:
        if process.returncode is None:
            kill(process)
            process.wait(timeout=2)
    finally:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        if process.returncode is not None:
            children.discard(process)
        else:
            reap_later(process)


def reap_later(process):
    threading.Thread(target=_reap, args=(process,), daemon=True).start()


def _reap(process):
    process.wait()
    children.discard(process)


def kill(process):
    """End only the session created by start(), even after its leader exits."""
    with children.lock:
        if process not in children:
            process.kill()  # A borrowed process may share a group with unrelated jobs.
            return
        if process.sandbox_fd is not None:
            # bwrap waits for its PID namespace init. Killing that init tears
            # down every process in the namespace, including other sessions.
            try:
                signal.pidfd_send_signal(process.sandbox_fd, signal.SIGKILL)
            except ProcessLookupError:
                pass
            return
        fd = children.groups[process]
        if fd is not None:
            # Linux 6.9+ can signal the original group even after Popen reaps its
            # leader. Hold the registry lock so discard cannot recycle the fd.
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL, None, PIDFD_SIGNAL_PROCESS_GROUP)
                return
            except ProcessLookupError:
                return
            except OSError as error:
                if error.errno not in (errno.EINVAL, errno.ENOSYS):
                    raise

        # On older Linux an unreaped direct child pins the numeric PGID.
        _kill_unreaped(process)


def kill_all(keep=(), *, deadline=None):
    with ExitStack() as receipts:
        pending = select.poll()
        awaiting = 0
        # Finish the registration handoff before checking running and aborted starts.
        with ExitStack() as launch:
            lock_deadline = None if deadline is None else time.monotonic() + remaining(deadline, _STARTUP_SHUTDOWN)
            if not _acquire_launch(launch, lock_deadline):
                note("startup still in progress at shutdown")
                return
            try:
                with children.lock:
                    owned = [process for process in children if process not in keep]
                    for process in owned:
                        kill(process)
                    for process in owned:
                        if process.sandbox_fd is not None:
                            with _defer_sigint():
                                fd = os.dup(process.sandbox_fd)
                                receipts.callback(os.close, fd)
                            pending.register(fd, select.POLLIN)
                            awaiting += 1
            finally:
                with _defer_sigint():
                    launch.close()
        end = time.monotonic() + remaining(deadline, 1)
        while awaiting:
            ready = pending.poll(int(remaining(end, 1) * 1000))
            if not ready:
                note("sandbox shutdown did not finish in time")
                break
            for fd, _ in ready:
                pending.unregister(fd)
            awaiting -= len(ready)
    if closing.is_set():
        _drain_aborts(deadline if deadline is not None else time.monotonic() + _STARTUP_SHUTDOWN)


def low_priority(cmd):
    return ["nice", "-n", "10", *cmd]

"""Child processes. Every one is tracked so closing the window leaves nothing running."""

import subprocess as sp
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar

children = set()
closing = threading.Event()
log_file = None
# bubblewrap ends a sandbox when the thread that started it ends, and the window's work runs in
# short-lived threads. This one lives as long as the app, so a loaded model survives between turns.
_starter = ThreadPoolExecutor(max_workers=1, thread_name_prefix="starter")
_request = ContextVar("request", default=None)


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
                process.kill()


class Cancelled(RuntimeError):
    """Stopped before this job could send anything to a worker."""


def check_request():
    if (request := _request.get()) and request.cancelled:
        raise Cancelled("the request was stopped")


@contextmanager
def using(process):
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
            process.wait()  # A late reply can beat SIGKILL. Never lend a dying worker to the next job.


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


def start(cmd, **options):
    options.setdefault("stderr", log_file or sp.DEVNULL)
    process = _starter.submit(sp.Popen, cmd, start_new_session=True, **options).result()
    children.add(process)
    return process


def run(cmd, data=b"", timeout=45, started=None):
    """The output of a program. `started` gets the process, for whoever may want to end it early."""
    if closing.is_set():
        raise RuntimeError("closing")
    check_request()
    process = start(cmd, stdin=sp.PIPE, stdout=sp.PIPE)
    try:
        if started:
            started(process)
        if closing.is_set():
            raise RuntimeError("closing")
        with using(process):
            output = process.communicate(input=data, timeout=timeout)[0]
        if process.returncode:
            raise Ended(process.returncode, output)
        return output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdin.close()
        process.stdout.close()
        children.discard(process)


def kill_all(keep=()):
    for process in list(children):
        if process not in keep and process.poll() is None:
            process.kill()


def low_priority(cmd):
    return ["nice", "-n", "10", *cmd]

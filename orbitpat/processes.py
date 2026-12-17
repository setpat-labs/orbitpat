"""Child processes. Every one is tracked so closing the window leaves nothing running."""

import contextlib
import subprocess as sp
import threading
import time
from concurrent.futures import ThreadPoolExecutor

children = set()
closing = threading.Event()
log_file = None
# bubblewrap ends a sandbox when the thread that started it ends, and the window's work runs in
# short-lived threads. This one lives as long as the app, so a loaded model survives between turns.
_starter = ThreadPoolExecutor(max_workers=1, thread_name_prefix="starter")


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


def run(cmd, data=b"", timeout=45, stop=None):
    """The output of a program. Setting the event `stop` ends it early."""
    if closing.is_set():
        raise RuntimeError("closing")
    process = start(cmd, stdin=sp.PIPE, stdout=sp.PIPE)
    try:
        if closing.is_set():
            raise RuntimeError("closing")
        output = _output(process, data, time.monotonic() + timeout, stop)
        if process.returncode:
            raise RuntimeError(f"exit {process.returncode}")
        return output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for pipe in (process.stdin, process.stdout):
            with contextlib.suppress(OSError):  # What was not written yet is lost with the program.
                pipe.close()
        children.discard(process)


def _output(process, data, deadline, stop):
    while True:
        left = max(0, deadline - time.monotonic())
        try:
            return process.communicate(input=data, timeout=min(left, 0.1) if stop else left)[0]
        except sp.TimeoutExpired:
            if not stop or stop.is_set() or left == 0:
                raise
            data = None  # It goes on with what it has.


def kill_all(keep=None):
    for process in list(children):
        if process is not keep and process.poll() is None:
            process.kill()


def low_priority(cmd):
    return ["nice", "-n", "10", *cmd]

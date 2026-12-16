"""Child processes. Every one is tracked so closing the window leaves nothing running."""

import subprocess as sp
import threading
import time

children = set()
closing = threading.Event()
log_file = None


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
    process = sp.Popen(cmd, start_new_session=True, **options)
    children.add(process)
    return process


def run(cmd, data=b"", timeout=45):
    if closing.is_set():
        raise RuntimeError("closing")
    process = start(cmd, stdin=sp.PIPE, stdout=sp.PIPE)
    try:
        if closing.is_set():
            raise RuntimeError("closing")
        output = process.communicate(input=data, timeout=timeout)[0]
        if process.returncode:
            raise RuntimeError(f"exit {process.returncode}")
        return output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        children.discard(process)


def kill_all(keep=None):
    for process in list(children):
        if process is not keep and process.poll() is None:
            process.kill()


def low_priority(cmd):
    return ["nice", "-n", "10", *cmd]

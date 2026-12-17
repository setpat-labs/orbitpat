"""Child processes. Every one is tracked so closing the window leaves nothing running."""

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
    process = start(cmd, stdin=sp.PIPE, stdout=sp.PIPE)
    try:
        if started:
            started(process)
        if closing.is_set():
            raise RuntimeError("closing")
        output = process.communicate(input=data, timeout=timeout)[0]
        if process.returncode:
            raise Ended(process.returncode, output)
        return output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        children.discard(process)


def kill_all(keep=()):
    for process in list(children):
        if process not in keep and process.poll() is None:
            process.kill()


def low_priority(cmd):
    return ["nice", "-n", "10", *cmd]

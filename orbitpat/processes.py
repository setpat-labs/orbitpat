"""Child processes. Every one is tracked so closing the window leaves nothing running."""

import subprocess as sp
import threading

children = set()
closing = threading.Event()


def start(cmd, **options):
    options.setdefault("stderr", sp.DEVNULL)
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

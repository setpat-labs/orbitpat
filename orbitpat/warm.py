"""A sandboxed process that keeps one model loaded between questions.

It reads one JSON object per line and answers each with one line that holds an "answer". Lines with
a "part" may come first: the text as it is written. Only one language model is in memory at a time:
on a handheld the graphics chip and the system share it.
"""

import json
import os
import select
import subprocess as sp
import threading
import time

from . import processes


class WarmModel:
    loaded = None  # The one whose model is in memory, across Hermes and the ask-once models.
    shares_memory = False  # True for a small model that may stay loaded next to another one.

    def __init__(self, unload_after=None):
        self.lock = threading.Lock()
        self.process = None
        self.key = None
        self.loading = False  # A new process has not answered anything yet.
        self.unload_after = unload_after
        self.timer = None

    def stop(self):
        process, self.process, self.key = self.process, None, None
        if process is None:
            return
        processes.children.discard(process)
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
        if process.poll() is None:
            try:
                process.wait(2)
            except sp.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()

    def request(self, key, command, message, timeout, on_part=None, data=b""):
        """The reply to `message` from the process for `key`. command() gives its arguments.

        on_part(text) gets every part of the answer as soon as it is written. `data` follows the
        message as it is. `timeout` covers sending as well as the answer.
        """
        with self.lock:
            if processes.closing.is_set():
                raise RuntimeError("closing")
            if self.timer:
                self.timer.cancel()
            if not self.shares_memory:
                other, WarmModel.loaded = WarmModel.loaded, self
                if other not in (None, self):
                    other.stop()
            if self.process is None or self.process.poll() is not None or self.key != key:
                self.stop()
                self.loading = True
                self.process = processes.start(command(), stdin=sp.PIPE, stdout=sp.PIPE)
                self.key = key
            process = self.process

            def part(text):
                self.loading = False
                if on_part:
                    on_part(text)

            try:
                deadline = time.monotonic() + timeout
                self._send(process, (json.dumps(message) + "\n").encode(), deadline)
                self._send(process, data, deadline)
                reply = self._answer(process, deadline, part)
            except Exception:
                self.stop()
                raise
            finally:
                self.loading = False
            if self.unload_after:
                self.timer = threading.Timer(self.unload_after, self._unload, [process])
                self.timer.daemon = True
                self.timer.start()
            return reply

    def _unload(self, process):
        with self.lock:
            # A question may have arrived while this waited for the lock and renewed the timer.
            if self.process is process and threading.current_thread() is self.timer:
                self.stop()

    @staticmethod
    def _send(process, data, deadline):
        # Never waits inside a write: a process that does not read must not hold this up past the deadline.
        pipe, view = process.stdin.fileno(), memoryview(data)
        os.set_blocking(pipe, False)
        while view:
            if time.monotonic() >= deadline:
                raise RuntimeError("the model did not take the question")
            if select.select([], [pipe], [], 1)[1]:
                try:
                    view = view[os.write(pipe, view[:65536]) :]
                except BlockingIOError:
                    pass

    @staticmethod
    def _answer(process, deadline, on_part):
        # Reads the pipe directly: select() cannot see lines that a buffered reader already holds.
        waiting = b""
        while time.monotonic() < deadline:
            if not select.select([process.stdout], [], [], 1)[0]:
                continue
            block = os.read(process.stdout.fileno(), 65536)
            if not block:
                break
            *lines, waiting = (waiting + block).split(b"\n")
            for line in lines:
                try:
                    reply = json.loads(line)
                    if "answer" in reply:
                        return reply
                    part = reply["part"]
                except (ValueError, TypeError, KeyError):
                    continue
                on_part(part)
        raise RuntimeError("the model did not answer")

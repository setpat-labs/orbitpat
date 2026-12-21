"""A sandboxed process that keeps one model loaded between questions.

It reads one JSON object per line and answers each with one line that holds an "answer". Lines with
a "part" may come first: the text as it is written. Only one language model is in memory at a time:
on a handheld the graphics chip and the system share it.
"""

import contextlib
import json
import os
import select
import subprocess as sp
import threading
import time

from . import processes

GONE = 75  # How workers/session.py ends when its model server has ended by itself.


class WarmModel:
    loaded = None  # The one whose model is in memory, across Hermes and the ask-once models.
    shares_memory = False  # True for a small model that may stay loaded next to another one.

    def __init__(self, unload_after=None):
        self.lock = threading.Lock()
        self.process = None
        self.key = None
        self.loading = False  # Its model is not in memory yet, or a new process has not answered anything yet.
        self.model = None  # Which one is inside, for a process that can exchange it.
        self.waiting, self.counting = 0, threading.Lock()  # How many questions wait for the lock.
        self.answering = False
        self.used = False  # The model inside has answered something.
        self.unload_after = unload_after
        self.timer = None

    def stop(self):
        process, self.process, self.key, self.model = self.process, None, None, None
        self.used = False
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

    def request(self, key, command, message, timeout, on_part=None, data=b"", wanted=lambda: True):
        """The reply to `message` from the process for `key`. command() gives its arguments.

        on_part(text) gets every part of the answer as soon as it is written. `data` follows the
        message as it is. `timeout` covers sending as well as the answer. Fails when wanted() says no by the time it
        is the turn of this question: nothing of it reaches a process then.
        """
        deadline, last = time.monotonic() + timeout, False
        with self._go_first():
            while True:
                processes.check_request()
                if not wanted():
                    raise RuntimeError("nobody waits for it any more")
                previous = self.process
                process = self._start(key, command, message)
                self.answering, begun = True, False

                def part(text):
                    nonlocal begun
                    self.loading, begun = False, begun or bool(text)
                    if on_part and text:
                        on_part(text)

                try:
                    if not wanted():  # Stop may have come before _start registered the process.
                        raise processes.Cancelled("nobody waits for it any more")
                    with processes.using(process):
                        self._dispatch(message)
                        self._send(process, (json.dumps(message) + "\n").encode(), deadline)
                        self._send(process, data, deadline)
                        reply = self._answer(process, deadline, part)
                    self.loading = False
                    break
                except processes.Cancelled:
                    self._cancel_start(previous)
                    raise
                except Exception:
                    self.stop()
                    self.loading = False
                    # The model was in memory and has ended by itself, perhaps just before the question came.
                    if process.returncode != GONE or begun or last or self.waiting:
                        raise
                    last = True
                finally:
                    self.answering = False
            self.used = True
            if self.unload_after:
                self._unload_later(self.unload_after)
            return reply

    @contextlib.contextmanager
    def _go_first(self, end=False):
        """Holds the lock. Whatever only loads ahead gives it up for this, and what still waits for it is dropped.

        With `end`, an answer that holds it is broken off, also one that begins only now.
        """
        with self.counting:
            self.waiting += 1
        try:
            while not self.lock.acquire(timeout=0.02 if end else -1):
                if self.answering and (process := self.process):
                    process.kill()
        finally:
            with self.counting:
                self.waiting -= 1
        try:
            yield
        finally:
            self.lock.release()

    def forget(self):
        """Ends the process and all that it knows. Nothing that was asked or loaded until now goes on afterwards."""
        with self._go_first(end=True):
            self.stop()

    def get_ready(self, choose, unload_after, sure=False):
        """Has the process load a model, until it says that this is "ready" or a question comes.

        choose() gives the key, the command and the message for request(), or None to load nothing. It is called at
        the last moment: this may have waited, and what was right before may be wrong by now.
        A model that then answers nothing leaves memory after `unload_after` seconds. When it is `sure` that a
        question needs it, whatever else is loading ends, as for the question itself.
        """
        with self._go_first() if sure else self.lock:
            chosen = None if self.waiting else choose()
            if not chosen:
                return
            _, _, message = chosen
            processes.check_request()
            previous = self.process
            process = self._start(*chosen)
            try:
                with processes.using(process):
                    self._dispatch(message)
                    self._send(process, (json.dumps(message) + "\n").encode(), time.monotonic() + 10)
                    while self.loading and not self.waiting:
                        if select.select([process.stdout], [], [], 0.05)[0]:
                            # Each is a short line, and written at once.
                            if not (block := os.read(process.stdout.fileno(), 65536)):
                                raise RuntimeError("the model did not load")
                            self.loading = not any(self._says_ready(line) for line in block.splitlines())
            except processes.Cancelled:
                self._cancel_start(previous)
                raise
            except Exception:
                self.stop()
                self.loading = False
                raise
            if not self.used:
                self._unload_later(unload_after)

    def _cancel_start(self, previous):
        """Stop won the race to dispatch. Only a newly started worker belongs to this job."""
        if self.process is not previous:
            self.process.kill()
            self.stop()
            self.loading = False

    def _start(self, key, command, message):
        """The process for `key`, running, while this holds the lock."""
        if processes.closing.is_set():
            raise RuntimeError("closing")
        if not self.shares_memory:
            other, WarmModel.loaded = WarmModel.loaded, self
            if other not in (None, self):
                other.stop()
        if self.process is None or self.process.poll() is not None or self.key != key:
            self.stop()
            self.loading = True
            self.process = processes.start(command(), stdin=sp.PIPE, stdout=sp.PIPE)
            self.key = key
        return self.process

    def _dispatch(self, message):
        """Only change the tier and its idle timer once the job owns the worker."""
        if self.timer:
            self.timer.cancel()
        if self.model != message.get("tier"):
            self.model, self.loading, self.used = message["tier"], True, False

    def _unload_later(self, seconds):
        self.timer = threading.Timer(seconds, self._unload, [self.process])
        self.timer.daemon = True
        self.timer.start()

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

    def _says_ready(self, line):
        """Whether the model that is wanted now is loaded. The one before may have said so just before it ended."""
        try:
            return self.model is not None and json.loads(line).get("ready") == self.model
        except (ValueError, AttributeError):
            return False

    def _answer(self, process, deadline, on_part):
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
                    part = "" if self._says_ready(line) else reply["part"]
                except (ValueError, TypeError, KeyError):
                    continue
                on_part(part)
        raise RuntimeError("the model did not answer")

"""Closing the actual window must also close the Ask Once worker and its pipes."""

import gc
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from orbitpat import config, processes

from .fakes import open_window

ANSWER = """
import sys
for line in sys.stdin:
    print('{"answer":"Mars"}', flush=True)
"""


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display, use tests/run.sh")
class AskCloseTest(unittest.TestCase):
    def window(self, backend):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name)
        (data / ".architecture").write_text(config.architecture())
        app = open_window(config.Config(data_dir=data, backend=backend, notes=False))
        llama = app.asker.llama if backend == "auto" else app.asker
        self.addCleanup(processes.closing.clear)
        self.addCleanup(gc.collect)
        self.addCleanup(llama.stop)
        llama.ready = lambda: True
        llama.command = lambda slot: [sys.executable, "-c", ANSWER]
        return app, llama

    def closed(self, app, child):
        start = time.monotonic()
        app.close()
        self.assertIsNotNone(child.returncode)
        self.assertTrue(child.stdin.closed and child.stdout.closed)
        self.assertFalse(processes.children)
        with self.assertRaises(ChildProcessError):
            os.waitpid(child.pid, os.WNOHANG)
        app.close()
        self.assertLess(time.monotonic() - start, 5)

    def test_auto_and_explicit_keep_the_model_until_close(self):
        for backend in ("auto", "llama"):
            with self.subTest(backend=backend):
                app, llama = self.window(backend)
                self.assertEqual(app.asker.ask("quick", "Which planet?"), "Mars")
                child = llama.process
                self.assertEqual(app.asker.ask("quick", "Again?"), "Mars")
                self.assertIs(llama.process, child)
                self.closed(app, child)
                self.assertIsNone(llama.process)

    def test_close_cancels_a_worker_waiting_for_more_input(self):
        app, llama = self.window("llama")
        llama.command = lambda slot: [sys.executable, "-c", "input(); input()"]
        errors = []

        def ask():
            try:
                llama.ask("quick", "Which planet?")
            except RuntimeError as error:
                errors.append(error)

        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5
        while not llama.answering:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.005)
        self.closed(app, llama.process)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)

    def test_close_after_an_error(self):
        app, llama = self.window("llama")
        llama.command = lambda slot: [sys.executable, "-c", "input(); raise SystemExit(2)"]
        with self.assertRaises(RuntimeError):
            llama.ask("quick", "Which planet?")
        self.assertIsNone(llama.process)
        app.close()
        app.close()
        self.assertFalse(processes.children)

    def test_close_while_a_streaming_callback_is_blocked(self):
        app, llama = self.window("llama")
        llama.command = lambda slot: [
            sys.executable,
            "-c",
            """input()
print('{"part":"Mars"}', flush=True)
input()
""",
        ]
        entered, resume = threading.Event(), threading.Event()

        def pause(text):
            entered.set()
            resume.wait(10)

        errors = []

        def ask():
            try:
                llama.ask("quick", "Which planet?", on_part=pause)
            except (RuntimeError, ValueError, OSError) as error:
                errors.append(error)

        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.closed(app, llama.process)
        finally:
            resume.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)
        self.assertIsNone(llama.process)

    def test_a_reply_can_arrive_while_the_cancelled_worker_is_exiting(self):
        app, llama = self.window("llama")
        request = processes.Request()
        original = llama._answer
        children = []

        def late(process, deadline, part):
            result = original(process, deadline, part)
            children.append(process)
            request.cancel()
            return result

        try:
            llama._answer = late
            request.run(lambda: llama.ask("quick", "Which planet?"))
            (child,) = children
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdin.closed and child.stdout.closed)
            self.assertNotIn(child, processes.children)
            self.assertIsNone(llama.process)
        finally:
            app.close()

    def test_close_while_a_launcher_child_still_holds_stdout(self):
        # Before bubblewrap establishes its own parent-death handling, a forked
        # helper shares its original process group and has inherited the pipe.
        app, llama = self.window("auto")
        llama.ready = lambda: False
        data = app.config.data_dir
        model = app.config.model_path("quick")
        model.parent.mkdir()
        model.touch()
        model.with_suffix(".colibri").mkdir()
        app.config.colibri_dir.mkdir()
        (app.config.colibri_dir / "coli").touch()
        started = data / "started"
        launcher = """
import pathlib, subprocess, sys
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"])
pathlib.Path(sys.argv[1]).touch()
helper.wait()
"""
        errors = []

        def ask():
            try:
                app.asker.ask("quick", "Which planet?")
            except RuntimeError as error:
                errors.append(error)

        with patch.object(processes, "low_priority", return_value=[sys.executable, "-c", launcher, str(started)]):
            thread = threading.Thread(target=ask, daemon=True)
            thread.start()
            deadline = time.monotonic() + 5
            while not started.exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.005)
            (child,) = processes.children
            try:
                self.closed(app, child)
            finally:
                thread.join(10)
            self.assertFalse(thread.is_alive())
            self.assertTrue(errors)

    def test_reader_resuming_after_window_close_never_uses_a_closed_pipe(self):
        for use_request in (False, True):
            with self.subTest(use_request=use_request):
                self.resume_reader(use_request)

    def resume_reader(self, use_request):
        processes.closing.clear()
        app, llama = self.window("auto")
        entered, resume = threading.Event(), threading.Event()
        answer = llama._answer
        errors = []

        def hold(*args):
            entered.set()
            if not resume.wait(8):
                raise AssertionError("close did not finish")
            return answer(*args)

        def run():
            try:

                def question():
                    return llama.ask("quick", "Which planet?")

                if use_request:
                    app.request.run(question)
                else:
                    question()
            except Exception as error:
                errors.append(type(error))

        llama._answer = hold
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.closed(app, llama.process)
        finally:
            resume.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertTrue(issubclass(errors[0], RuntimeError), errors)
        self.assertIsNone(llama.process)

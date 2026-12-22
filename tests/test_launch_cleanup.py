"""Private launcher groups can outlive a failed leader and keep its pipes open."""

import contextlib
import errno
import gc
import os
import select
import subprocess as sp
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from orbitpat import config, models, processes

from .fakes import open_window

LAUNCH = """
import os, pathlib, subprocess, sys
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(4)"])
pathlib.Path(sys.argv[1]).write_text(str(helper.pid))
os._exit(2)
"""


class LaunchCleanupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.marker = self.data / "helper"
        self.launch = [sys.executable, "-c", LAUNCH, str(self.marker)]
        processes.closing.clear()
        self.addCleanup(processes.closing.clear)
        self.addCleanup(gc.collect)

    def cleaned(self, p):
        self.assertEqual(p.returncode, 2)
        self.assertTrue(p.stdin.closed and p.stdout.closed)
        self.assertFalse(processes.children)
        self.assertFalse(Path(f"/proc/{p.pid}").exists())
        helper = Path("/proc") / self.marker.read_text() / "status"
        # We have already observed reaping, closed pipes and an empty registry.
        # The orphan belongs to init. Its last close can precede its exit-state
        # transition by a scheduler tick, especially under translation.
        deadline = time.monotonic() + 0.5
        while True:
            try:
                status = helper.read_text()
            except (FileNotFoundError, ProcessLookupError):
                return
            if "Z (zombie)" in status:
                return
            self.assertLess(time.monotonic(), deadline, status.splitlines()[:3])
            time.sleep(0.005)

    @unittest.skipUnless(os.environ.get("DISPLAY"), "requires Xvfb")
    def test_exited_launcher(self):
        for backend, cancel in (("auto", False), ("colibri", True)):
            with self.subTest(backend=backend):
                processes.closing.clear()
                self.marker.unlink(missing_ok=True)
                settings = config.Config(data_dir=self.data, backend=backend, notes=False)
                (self.data / ".architecture").write_text(config.architecture())
                model = settings.model_path("quick")
                model.parent.mkdir(exist_ok=True)
                model.touch()
                model.with_suffix(".colibri").mkdir(exist_ok=True)
                settings.colibri_dir.mkdir(exist_ok=True)
                (settings.colibri_dir / "coli").touch()
                app = open_window(settings)
                if backend == "auto":
                    app.asker.llama.ready = lambda: False
                errors = []

                def ask(app=app, errors=errors):
                    try:
                        app.request.run(lambda: app.asker.ask("quick", "Which planet?"))
                    except processes.Ended as e:
                        errors.append(str(e))

                with patch.object(processes, "low_priority", return_value=self.launch):
                    thread = threading.Thread(target=ask, daemon=True)
                    thread.start()
                    try:
                        deadline = time.monotonic() + 3
                        while not self.marker.exists() or not self.marker.read_text():
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(0.005)
                        (p,) = processes.children
                        self.assertEqual(os.getpgid(int(self.marker.read_text())), p.pid)
                        while "Z (zombie)" not in Path(f"/proc/{p.pid}/status").read_text():
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(0.005)
                        start = time.monotonic()
                        if cancel:
                            app.request.cancel()
                            thread.join(1)
                            self.cleaned(p)
                        app.close()
                        app.close()
                        self.cleaned(p)
                        thread.join(1)
                        self.assertFalse(thread.is_alive())
                        self.assertLess(time.monotonic() - start, 1.8)
                        self.assertEqual(errors, ["exit 2"])
                    finally:
                        app.close()
                        thread.join(6)
                del app
                gc.collect()

    def timeout_after_exit(self):
        started = []

        def exited(process):
            started.append(process)
            deadline = time.monotonic() + 3
            while "Z (zombie)" not in Path(f"/proc/{process.pid}/status").read_text():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.005)

        with self.assertRaises(sp.TimeoutExpired) as failure:
            processes.run(self.launch, timeout=0.1, started=exited)
        self.assertEqual(failure.exception.timeout, 0.1)
        self.cleaned(started[0])

    def test_communication_timeout_is_reported_after_cleanup(self):
        self.timeout_after_exit()

    def test_older_kernel_keeps_the_zombie_until_group_cleanup(self):
        with patch("signal.pidfd_send_signal", side_effect=OSError(errno.EINVAL, "no group support")):
            self.timeout_after_exit()

    def test_condition_timeout_is_reported(self):
        backend = models.ColibriBackend(None)
        with patch.object(backend.condition, "wait_for", return_value=False), self.assertRaises(TimeoutError):
            backend.close()

    def test_no_numeric_group_signal_after_reap_or_for_borrowed_children(self):
        process = processes.start([sys.executable, "-c", "pass"])
        self.addCleanup(processes.children.discard, process)
        self.assertEqual(process.wait(3), 0)
        sleep = [sys.executable, "-c", "import time; time.sleep(10)"]
        with sp.Popen(sleep, process_group=0) as borrowed, sp.Popen(sleep, process_group=borrowed.pid) as sibling:
            try:
                with patch.object(os, "killpg", side_effect=AssertionError("unowned group")):
                    processes.kill(process)
                    processes.kill(borrowed)
                    self.assertEqual(borrowed.wait(2), -9)
                    self.assertIsNone(sibling.poll())
            finally:
                sibling.kill()
                borrowed.kill()

    def test_redirected_stdout_still_ends_the_failed_launchers_group(self):
        # Pin the helper before its leader exits, so even immediate cleanup
        # can be verified without a race to look up an already dead helper.
        launch = LAUNCH.replace('sleep(4)"])', 'sleep(4)"], stdout=subprocess.DEVNULL)').replace(
            "os._exit(2)", "import time\nwhile not os.path.exists(sys.argv[2]): time.sleep(.001)\nos._exit(2)"
        )
        for older in (False, True):
            with self.subTest(older=older):
                self.redirected(launch, older)

    def redirected(self, launch, older):
        self.marker.unlink(missing_ok=True)
        release = self.data / "release"
        release.unlink(missing_ok=True)
        handles = []
        children = []

        def observe(child):
            children.append(child)
            deadline = time.monotonic() + 3
            while not self.marker.exists() or not self.marker.read_text():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.001)
            pid = int(self.marker.read_text())
            self.assertEqual(os.getpgid(pid), child.pid)
            handles.append(os.pidfd_open(pid))
            release.touch()

        def signal_group(pid, sig):
            self.assertIsNone(children[0].returncode)
            os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            original(pid, sig)

        original = os.killpg
        unsupported = patch("signal.pidfd_send_signal", side_effect=OSError(errno.EINVAL, "old"))
        before = len(os.listdir("/proc/self/fd"))
        try:
            with (
                unsupported if older else contextlib.nullcontext(),
                patch.object(os, "killpg", side_effect=signal_group),
                self.assertRaisesRegex(processes.Ended, "exit 2"),
            ):
                processes.run([sys.executable, "-c", launch, str(self.marker), str(release)], started=observe)
            self.assertTrue(select.select(handles, [], [], 0.55)[0])
            self.cleaned(children[0])
        finally:
            release.touch()
            for fd in handles:
                os.close(fd)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    def test_older_kernel_when_another_thread_is_waiting(self):
        launch = LAUNCH.replace("os._exit(2)", "helper.wait()")
        child = processes.start([sys.executable, "-c", launch, str(self.marker)], stdin=sp.PIPE, stdout=sp.PIPE)
        waiter = threading.Thread(target=child.wait)
        waiter.start()
        try:
            deadline = time.monotonic() + 3
            while not child._waitpid_lock.locked() or not self.marker.exists() or not self.marker.read_text():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.001)
            fd = os.pidfd_open(int(self.marker.read_text()))
            try:
                with patch("signal.pidfd_send_signal", side_effect=OSError(errno.EINVAL, "old")):
                    processes.kill(child)
                    waiter.join(1)
                    self.assertFalse(waiter.is_alive())
                    self.assertEqual(child.returncode, -9)
                    with patch.object(os, "killpg", side_effect=AssertionError("stale group")):
                        processes.kill(child)
                    self.assertTrue(select.select([fd], [], [], 0.55)[0])
            finally:
                os.close(fd)
        finally:
            processes.kill(child)
            waiter.join(2)
            child.stdin.close()
            child.stdout.close()
            processes.children.discard(child)

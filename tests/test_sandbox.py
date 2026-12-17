import os
import shutil
import subprocess as sp
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import processes, sandbox

PROBE = """
import os, pathlib, sys
shown, hidden = map(pathlib.Path, sys.argv[1:])
routes = open("/proc/net/route").read().splitlines()[1:]
addresses = [line.split()[-1] for line in open("/proc/net/if_inet6")]
assert not routes and set(addresses) <= {"lo"}, (routes, addresses)
assert shown.read_text() == "shown"
assert not hidden.exists()
try:
    shown.write_text("changed")
except OSError:
    pass
else:
    raise AssertionError("writable")
assert "SECRET" not in os.environ and os.environ["HOME"] == "/tmp" and not os.listdir("/tmp")
print("contained")
"""


def bubblewrap_works():
    if not shutil.which("bwrap"):
        return False
    return sp.run([*sandbox.command([]), "/usr/bin/true"], capture_output=True).returncode == 0


class SandboxTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def test_arguments(self):
        (self.folder / "program").mkdir()
        cmd = sandbox.command([self.folder / "program"], tmpfs=[self.folder], threads=3)
        for flag in ("--unshare-all", "--clearenv", "--die-with-parent", "--new-session"):
            self.assertIn(flag, cmd)
        self.assertNotIn("--share-net", cmd)
        self.assertNotIn("--bind", cmd)
        cover, reveal = cmd.index(str(self.folder)), cmd.index(str(self.folder / "program"))
        self.assertLess(cover, reveal, "a folder must be covered before its parts are shown")
        self.assertEqual(cmd[cmd.index("OMP_NUM_THREADS") + 1], "3")

    def test_the_graphics_chip_comes_without_the_screen(self):
        device = self.folder / "sys/devices/pci0/gpu"
        for folder in ("dev/dri", "sys/class/drm/renderD128", "sys/dev/char"):
            (self.folder / folder).mkdir(parents=True)
        device.mkdir(parents=True)
        (self.folder / "sys/class/drm/renderD128/device").symlink_to(device)
        self.assertEqual(sandbox.gpu_mounts(self.folder), [], "no chip, nothing to show")
        for node in ("renderD128", "card0"):
            (self.folder / "dev/dri" / node).touch()
        cmd = sandbox.gpu_mounts(self.folder)
        self.assertEqual(
            [cmd[i + 1] for i, w in enumerate(cmd) if w == "--dev-bind"], [f"{self.folder}/dev/dri/renderD128"]
        )
        shown = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--ro-bind"]
        self.assertEqual(shown, [str(device), f"{self.folder}/sys/dev/char"])

    def test_missing_files_stop_the_launch(self):
        with self.assertRaises(FileNotFoundError):
            sandbox.command([self.folder / "missing"])

    def need_bubblewrap(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap does not work here, but REQUIRE_SANDBOX is set")
            self.skipTest("bubblewrap cannot create namespaces here")

    def test_process_outlives_the_thread_that_asked_for_it(self):
        """The window asks from a new thread every turn. A loaded model must still be there next turn."""
        self.need_bubblewrap()
        started = []

        def turn():
            cmd = [*sandbox.command([]), "/usr/bin/cat"]
            started.append(processes.start(cmd, stdin=sp.PIPE, stdout=sp.PIPE))
            started[0].stdin.write(b"first\n")
            started[0].stdin.flush()
            started[0].stdout.readline()

        thread = threading.Thread(target=turn)
        thread.start()
        thread.join()
        (process,) = started
        self.addCleanup(processes.children.discard, process)
        try:
            with self.assertRaises(sp.TimeoutExpired, msg="the sandbox ended with the thread"):
                process.wait(1)
            self.assertEqual(process.communicate(b"second\n", timeout=10)[0], b"second\n")
        finally:
            process.kill()
            process.wait()

    def test_process_is_contained(self):
        self.need_bubblewrap()
        shown, hidden = self.folder / "shown", self.folder / "hidden"
        shown.write_text("shown")
        hidden.write_text("hidden")
        with mock.patch.dict(os.environ, {"SECRET": "value"}):
            cmd = [*sandbox.command([shown]), "/usr/bin/python3", "-c", PROBE, str(shown), str(hidden)]
            result = sp.run(cmd, capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "contained"), result.stderr)

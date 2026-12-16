import os
import shutil
import subprocess as sp
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import sandbox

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

    def test_missing_files_stop_the_launch(self):
        with self.assertRaises(FileNotFoundError):
            sandbox.command([self.folder / "missing"])

    def test_process_is_contained(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap does not work here, but REQUIRE_SANDBOX is set")
            self.skipTest("bubblewrap cannot create namespaces here")
        shown, hidden = self.folder / "shown", self.folder / "hidden"
        shown.write_text("shown")
        hidden.write_text("hidden")
        with mock.patch.dict(os.environ, {"SECRET": "value"}):
            cmd = [*sandbox.command([shown]), "/usr/bin/python3", "-c", PROBE, str(shown), str(hidden)]
            result = sp.run(cmd, capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "contained"), result.stderr)

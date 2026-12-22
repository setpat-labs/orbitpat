"""Run with tests/run-handheld.sh. This is a Debian proxy, never a hardware result."""

import os
import shlex
import subprocess as sp
import tempfile
import time
import unittest
from pathlib import Path

from orbitpat import APP_NAME, __version__

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"
CURL = """#!/bin/sh
set -eu
while [ "$1" != --output ]; do shift; done
test "$3" = https://example.invalid/map
echo "$3" >> "$HOME/requests"
echo "${PAYLOAD:-stand-in map}" > "$2"
"""


class HandheldTest(unittest.TestCase):
    def setUp(self):
        # Fail closed if run outside the isolated job, before starting the installer or sending keys.
        self.assertNotEqual(os.geteuid(), 0)
        for path in ("/usr", "/etc", "/opt", ROOT):
            self.assertTrue(os.statvfs(path).f_flag & os.ST_RDONLY, f"{path} must be mounted read-only")
        self.assertEqual(Path("/proc/net/route").read_text().splitlines()[1:], [])
        self.assertEqual(Path.home(), Path("/home/deck"))
        folder = tempfile.TemporaryDirectory(prefix="test home ", dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.command = self.home / ".local/bin/orbitpat"
        self.entry = self.home / ".local/share/applications/orbitpat.desktop"
        self.data = self.home / ".local/share/orbitpat"
        self.map = self.data / "map/world.txt"
        self.requests = self.home / "requests"

        # No fallback to a host program when testing a missing dependency. Only curl and
        # audio are simulated. The system Python, Tk, shell and the app are unchanged.
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for name in ("dirname", "bwrap", "ffmpeg", "git"):
            (self.bin / name).symlink_to(Path("/usr/bin") / name)
        for name, script in {
            "curl": CURL,
            "pactl": '#!/bin/sh\necho "Mute: yes"\n',
            "parec": "#!/bin/sh\nexit 1\n",
            "paplay": "#!/bin/sh\nexit 1\n",
        }.items():
            path = self.bin / name
            path.write_text(script)
            path.chmod(0o755)
        self.env = {name: os.environ[name] for name in ("DISPLAY", "XAUTHORITY")}
        self.env.update(HOME=str(self.home), PATH=str(self.bin), PYTHONDONTWRITEBYTECODE="1")

    def invoke(self, *args, status=0):
        result = sp.run(args, cwd=self.home, env=self.env, input="", text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_missing_programs_stop_before_install(self):
        for name in ("bwrap", "parec", "ffmpeg"):
            (self.bin / name).unlink()
        error = self.invoke(INSTALL, "--accept-licenses", status=1).stderr
        for message in ("Installation stopped", "bubblewrap", "PulseAudio tools", "ffmpeg", "Install these"):
            self.assertIn(message, error)
        self.assertFalse(self.requests.exists())
        self.assertFalse((self.home / ".local").exists())

    def test_no_consent_no_download(self):
        result = self.invoke(INSTALL, status=1)
        self.assertIn("https://example.invalid/licence", result.stdout)
        self.assertIn("--accept-licenses", result.stderr)
        self.assertFalse(self.requests.exists())
        self.assertFalse(self.command.exists())

    def test_bad_checksum_then_retry_without_launcher(self):
        self.env["PAYLOAD"] = "corrupt"
        error = self.invoke(INSTALL, "--accept-licenses", status=1).stderr
        self.assertIn("Wrong checksum", error)
        self.assertFalse(self.map.exists())
        self.assertFalse(self.map.with_suffix(".txt.part").exists())
        self.assertFalse(self.command.exists())
        del self.env["PAYLOAD"]
        self.invoke(INSTALL, "--accept-licenses", "--no-launcher")
        self.assertEqual(self.map.read_bytes(), b"stand-in map\n")
        self.assertFalse(self.command.exists())
        self.assertFalse(self.entry.exists())

    def test_install_launch_and_remove(self):
        self.invoke(INSTALL, "--accept-licenses")
        self.assertEqual(self.map.read_bytes(), b"stand-in map\n")
        self.assertIn("already installed", self.invoke(INSTALL).stdout)
        self.assertEqual(self.requests.read_text().splitlines(), ["https://example.invalid/map"])
        entry = self.entry.read_text().splitlines()
        (command,) = [line.removeprefix("Exec=") for line in entry if line.startswith("Exec=")]
        self.assertEqual(shlex.split(command), [str(self.command)])
        self.assertEqual(self.invoke(self.command, "--version").stdout.strip(), f"{APP_NAME} {__version__}")
        self.open_window()
        self.invoke(INSTALL, "--uninstall")
        self.assertFalse(self.command.exists())
        self.assertFalse(self.entry.exists())
        self.assertTrue(self.map.is_file())

    def open_window(self):
        """A mapped Tk window must handle Escape and save the first-run setting."""
        log = self.home / "startup.log"
        config = self.home / ".config/orbitpat/config.toml"
        with sp.Popen([self.command, "--log", log], cwd=self.home, env=self.env) as app:
            try:
                search = ["xdotool", "search", "--sync", "--onlyvisible", "--class", "^Orbitpat$"]
                window = sp.check_output(search, text=True, timeout=20).strip()
                self.assertFalse(config.exists())
                sp.run(["xdotool", "windowfocus", window, "key", "Escape"], check=True, timeout=10)
                deadline = time.monotonic() + 10
                while not config.exists() and app.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertIn("error: The speakers are muted", log.read_text())
                self.assertTrue(config.is_file(), log.read_text())
                self.assertIsNone(app.poll())
            finally:
                app.terminate()

    def test_incomplete_install_reports_recovery(self):
        self.invoke(INSTALL, "--accept-licenses")
        error = self.invoke(self.command, "--check", status=1).stderr
        self.assertIn("Check failed", error)
        self.assertIn(str(self.data / "speech"), error)
        self.assertIn("./install.sh", error)

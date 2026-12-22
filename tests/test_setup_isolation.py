"""A setup command's children can close its lock descriptor and outlive it."""

import os
import subprocess as sp
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from orbitpat import config, install, speech

# The helper has already opened its destination when the intermediate builder dies.
# A second open by absolute path after the retry must still reach the same private build.
WRITER = """
import os, signal, sys, time
from pathlib import Path
build = Path(sys.argv[1])
root = build.parent
target = build / 'payload'
target.write_text('started')
(root / 'started').write_text(str(build))
os.kill(os.getppid(), signal.SIGKILL)
for _ in range(1500):
    if (root / 'resume').exists():
        target.write_text('late')
        (root / 'done').touch()
        break
    time.sleep(0.01)
else:
    raise TimeoutError
"""
BUILDER = """
import subprocess, sys, venv
from pathlib import Path
build = Path(sys.argv[1])
class Builder(venv.EnvBuilder):
    def _setup_pip(self, context):
        self._call_new_python(context, str(build.parent / 'writer.py'), str(build), stderr=subprocess.STDOUT)
Builder(clear=True, with_pip=True, symlinks=True).create(str(build))
"""


class SetupIsolationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.settings = config.Config(data_dir=self.data)
        self.speech = {"id": "speech-packages"}
        self.hermes = {"id": "hermes-agent", "revision": "local"}
        self.popen = sp.Popen

    def local(self, cmd, **options):
        if cmd[1:3] == ["-m", "venv"]:
            build = Path(cmd[-1])
            (build / "bin").mkdir(exist_ok=True)
            (build / "bin/python").unlink(missing_ok=True)
            (build / "bin/python").symlink_to(sys.executable)
            (build / "pyvenv.cfg").write_text("home = /usr/bin\n")
            (build / "payload").write_text("complete")
        elif cmd[1:3] == ["-m", "pip"]:
            self.assertEqual(Path(cmd[0]).resolve(), Path(sys.executable).resolve())
        else:
            self.assertEqual(Path(options["env"]["HOME"]), options["cwd"])
            self.assertEqual(Path(options["env"]["HERMES_HOME"]), options["cwd"] / ".hermes")
            self.assertEqual(Path(cmd[1]).parent, options["cwd"])
        return self.popen(["/usr/bin/true"] if cmd[1:3] in (["-m", "venv"], ["-m", "pip"]) else cmd, **options)

    def test_venv_helper_survives_builder(self):
        self.check_late_write("venv")

    def test_package_helper_survives_pip(self):
        self.check_late_write("pip")

    def test_hermes_helper_survives_installer(self):
        self.check_late_write("hermes")

    def check_late_write(self, phase):
        data = self.data
        writer = data / "writer.py"
        writer.write_text(WRITER)
        if phase == "hermes":
            dest, component = "hermes", self.hermes
            (data / ".architecture").write_text(config.architecture() + "\n")
            (data / dest).mkdir()
            (data / dest / "install.sh").write_text(
                'echo complete > "$HOME/payload"\n'
                'bin="$HERMES_HOME/installs/v1/environments/test/venv/bin"\n'
                'mkdir -p "$bin"\nln -s /usr/bin/python3 "$bin/python"\necho "home = /usr/bin" > "$bin/../pyvenv.cfg"\n'
            )
        else:
            dest, component = "speech", self.speech

        def interrupted(cmd, **options):
            if phase == "venv":
                return self.popen([sys.executable, "-c", BUILDER, cmd[-1]], **options)
            if phase == "pip" and cmd[1:3] == ["-m", "venv"]:
                return self.local(cmd, **options)
            build = options["cwd"] if phase == "hermes" else Path(cmd[0]).parent.parent
            launch = "import subprocess, sys; subprocess.run(sys.argv[1:], close_fds=True, check=True)"
            return self.popen([sys.executable, "-c", launch, sys.executable, writer, build], **options)

        try:
            with (
                patch.object(sp, "Popen", interrupted),
                self.assertRaises((install.InstallError, sp.CalledProcessError)),
            ):
                install.install(self.settings, component)
            old = Path((data / "started").read_text())
            self.assertEqual((old / "payload").read_text(), "started")
            with self.assertRaisesRegex(config.ConfigError, "unfinished"), config.native_access(data, setup=dest):
                self.fail("reader dispatched")
            with patch.object(sp, "Popen", self.local):
                install.install(self.settings, component)
            with config.native_access(data, setup=dest):
                selected = (
                    self.settings.hermes_home.parent if phase == "hermes" else self.settings.speech_python.parent.parent
                )
                (data / "resume").touch()
                end = time.monotonic() + 8
                while not (data / "done").exists():
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.01)
                self.assertEqual((old / "payload").read_text(), "late")
                self.assertEqual((selected / "payload").read_text().strip(), "complete")
                self.assertNotEqual(selected, old)
                self.assertTrue(install.is_ready(self.settings, component))
                if dest == "speech":
                    command = speech.Speech(self.settings)._command()
                    self.assertIn(str(selected), command)
                    self.assertNotIn(str(old), command)
                    self.assertNotIn(str(data), command)
        finally:
            (data / "resume").touch()

    def test_interruption_on_either_side_of_publication_blocks_access_until_retry(self):
        data = self.data
        (data / ".architecture").write_text(config.architecture() + "\n")
        legacy = data / "speech"
        legacy.mkdir()
        (legacy / "payload").write_text("legacy")
        self.assertEqual(self.settings.speech_dir, legacy)
        replace = os.replace
        for after in (False, True):
            previous = self.settings.speech_dir

            def interrupt(source, path, after=after):
                self.assertEqual(path, data / ".speech-current")
                if after:
                    replace(source, path)
                raise KeyboardInterrupt

            with (
                patch.object(sp, "Popen", self.local),
                patch.object(os, "replace", interrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                install.install(self.settings, self.speech)
            selected = self.settings.speech_dir
            self.assertEqual(selected != previous, after)
            self.assertFalse(install.ready_for_install(self.settings, self.speech))
            with self.assertRaisesRegex(config.ConfigError, "unfinished"), config.native_access(data, setup="speech"):
                self.fail("interrupted publication allowed access")
            with patch.object(sp, "Popen", self.local):
                install.install(self.settings, self.speech)
            self.assertNotEqual(self.settings.speech_dir, selected)
            self.assertTrue(install.speech_ready(self.settings))
            self.assertEqual((legacy / "payload").read_text(), "legacy")

    def test_selector_cannot_redirect_a_sandbox_mount(self):
        pointer = self.data / ".speech-current"
        (self.data / ".speech-build-link").symlink_to(self.data)
        for value in ("", "..", "/usr", ".hermes-build-a", ".speech-build-a/..", ".speech-build-link"):
            pointer.write_text(value)
            with self.assertRaises(config.ConfigError):
                speech.Speech(self.settings)._command()

    def test_check_names_the_missing_speech_path_and_installer(self):
        self.settings.map_file.parent.mkdir()
        self.settings.map_file.touch()
        for other_native in (False, True):
            if other_native:
                (self.data / ".architecture").write_text(config.architecture() + "\n")
            result = sp.run(
                [sys.executable, "-B", "-m", "orbitpat", "--check"],
                cwd=install.ROOT,
                env={"ORBITPAT_DATA_DIR": str(self.data), "HOME": str(self.data)},
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(str(self.data / "speech"), result.stderr)
            self.assertIn("./install.sh", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

"""Unrelated native installs must leave incomplete setup unavailable."""

import fcntl
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import agent, config, install, processes, speech


class SetupRecoveryTest(unittest.TestCase):
    def test_only_the_affected_successful_setup_restores_access(self):
        for machine, other in (("x86_64", "aarch64"), ("aarch64", "x86_64")):
            for dest in ("speech", "hermes"):
                for owned in (False, True):
                    with self.subTest(machine=machine, dest=dest, owned=owned), tempfile.TemporaryDirectory() as root:
                        data = Path(root)
                        settings = config.Config(data_dir=data)
                        failed = (install.InstallError, subprocess.CalledProcessError)
                        model = settings.model_path("quick")
                        model.parent.mkdir()
                        model.touch()
                        marker = data / ".architecture"
                        if owned:
                            marker.write_text(machine + "\n")
                        if dest == "hermes":
                            launch = data / "hermes/install.sh"
                            launch.parent.mkdir()
                            (launch.parent / "install.sh.part").write_text("local fixture")
                            part = launch.parent / "install.sh.part"
                            item = {
                                "path": "hermes/install.sh",
                                "url": "https://example.invalid/local",
                                "size": part.stat().st_size,
                                "sha256": install.sha256(part),
                            }
                            setup = {"id": "hermes-agent", "revision": "fixture", "file": [item]}
                        else:
                            setup = {"id": "speech-packages"}

                        fake_child = mock.MagicMock()
                        fake_child.__enter__.return_value = fake_child
                        fake_child.wait.return_value = 22

                        def local_setup(cmd, child=fake_child, dest=dest, **options):
                            interpreter = None
                            if cmd[1:3] == ["-m", "venv"]:
                                interpreter = Path(cmd[-1]) / "bin/python"
                            elif dest == "hermes":
                                interpreter = options["cwd"] / ".hermes/installs/v1/environments/test/venv/bin/python"
                            if interpreter is not None:
                                interpreter.parent.mkdir(parents=True, exist_ok=True)
                                interpreter.symlink_to(sys.executable)
                                (interpreter.parent.parent / "pyvenv.cfg").write_text("home = /usr/bin\n")
                            return child

                        unrelated = {"id": "llama-cpp", "file": [{"path": "llama", "elf": "llama-server"}]}
                        with (
                            mock.patch.object(config, "architecture", return_value=machine),
                            mock.patch.object(install.sp, "Popen", side_effect=local_setup),
                        ):
                            with self.assertRaises(failed):
                                install.install(settings, setup)
                            with mock.patch.object(install, "fetch", side_effect=install.InstallError("first fetch")):
                                with self.assertRaisesRegex(install.InstallError, "first fetch"):
                                    install.install(settings, unrelated)
                            self.assert_unfinished(settings, dest)
                            with mock.patch.object(install, "fetch"):
                                install.install(settings, unrelated)
                            self.assert_unfinished(settings, dest)
                            with mock.patch.object(install, "present", return_value=True):
                                self.assertTrue(install.ready_for_install(settings, unrelated))
                            self.assert_unfinished(settings, dest)
                            with self.assertRaisesRegex(config.ConfigError, machine):
                                config.check_architecture(data, other)

                            fake_child.wait.return_value = 0
                            install.install(settings, setup)
                            self.assertTrue(install.ready_for_install(settings, setup))
                            with config.native_access(data, setup=dest):
                                pass
                            self.assertEqual(marker.read_text(), machine + "\n")
                            with self.assertRaisesRegex(config.ConfigError, machine):
                                config.check_architecture(data, other)

    def assert_unfinished(self, settings, dest):
        if dest == "speech":
            engine = speech.Speech(settings)
            engine.get_ready = lambda: None
            engine._command = lambda *_: ["local-detector"]
            launch = engine.start_detector
        else:
            hermes = agent.Hermes(settings)
            hermes.command = lambda *_: ["local-Hermes"]
            launch = lambda: hermes.reply("Tell me about Mars", [], "fast")  # noqa: E731
        with (
            mock.patch.object(processes, "start", side_effect=AssertionError("incomplete setup was dispatched")),
            self.assertRaisesRegex(config.ConfigError, "unfinished"),
        ):
            launch()

    def test_setup_without_native_files_is_portable_only_after_its_lease_ends(self):
        for cpu, other in (("x86_64", "aarch64"), ("aarch64", "x86_64")):
            for dest in ("speech", "hermes"):
                with self.subTest(cpu=cpu, dest=dest), tempfile.TemporaryDirectory() as root:
                    data = Path(root)
                    (data / ".architecture").write_text(cpu + " pending\n")
                    with (data / f".{dest}-setup").open("w") as lease:
                        fcntl.flock(lease, fcntl.LOCK_EX)
                        with self.assertRaisesRegex(config.ConfigError, cpu):
                            config.check_architecture(data, other)
                    config.check_architecture(data, other)

    def test_waiting_preloader_does_not_hold_the_install_lock(self):
        with tempfile.TemporaryDirectory() as root:
            data = Path(root)
            (data / ".architecture").write_text(config.architecture() + "\n")
            engine = speech.Speech(config.Config(data_dir=data))
            seen = data / "received"
            command = [
                sys.executable,
                "-c",
                "import sys, time; from pathlib import Path; input(); Path(sys.argv[1]).touch(); time.sleep(20)",
                str(seen),
            ]

            def preload():
                try:
                    engine.speaker.get_ready(lambda: ("joe", lambda: command, {}), 10)
                except RuntimeError as error:
                    if str(error) != "the model did not load":
                        raise

            thread = threading.Thread(target=preload)
            thread.start()
            try:
                deadline = time.monotonic() + 5
                while not seen.exists():
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                fd = os.open(data, os.O_RDONLY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            finally:
                if engine.speaker.process is not None:
                    engine.speaker.process.kill()
                thread.join(6)
                engine.stop()
                self.assertFalse(thread.is_alive())

"""Recognition is passive, including when a matching component stamp survives damage."""

import os
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
import venv
from pathlib import Path
from unittest.mock import patch

from orbitpat import config, install


class RuntimePythonTest(unittest.TestCase):
    def test_selected_and_legacy_environments(self):
        for name, component in config.SETUP_COMPONENTS.items():
            for selected in (False, True):
                with tempfile.TemporaryDirectory() as root:
                    data = Path(root).resolve()
                    settings = config.Config(data_dir=data)
                    (data / ".architecture").write_text(config.architecture())
                    build = data / (f".{name}-build-demo" if selected else name)
                    if selected:
                        (data / f".{name}-current").write_text(build.name)
                    env = build if name == "speech" else build / ".hermes/installs/v2/environments/test/venv"
                    venv.EnvBuilder(symlinks=True).create(env)
                    revision = "test" if name == "hermes" else install.sha256(install.REQUIREMENTS) + sys.version
                    install.stamp(build).write_text(revision)
                    python = env / "bin/python"
                    metadata = env / "pyvenv.cfg"
                    original = metadata.read_bytes()
                    outside = data / "hidden"
                    outside.symlink_to(sys.executable)

                    def ready(settings=settings, component=component, revision=revision):
                        with patch.object(sp, "Popen", side_effect=AssertionError("ran during discovery")):
                            return install.ready_for_install(settings, dict(id=component, revision=revision))

                    for kind in (
                        "relative",
                        "system",
                        "system-alias",
                        "copy",
                        "outside",
                        "script",
                        "wrapper",
                        "wrong-machine",
                        "short",
                        "not-python",
                        "no-cfg",
                        "bad-home",
                    ):
                        with self.subTest(name=name, selected=selected, kind=kind):
                            metadata.write_bytes(original)
                            python.unlink()
                            if kind == "relative":
                                python.symlink_to("python3")
                            elif kind == "system-alias":
                                alias = Path("/bin/python3")
                                python.symlink_to(
                                    alias if alias.exists() and alias.samefile(sys.executable) else sys.executable
                                )
                            elif kind == "outside":
                                python.symlink_to(outside)
                            elif kind in ("script", "wrapper"):
                                python.write_bytes(
                                    b"#!/missing/python\n"
                                    if kind == "script"
                                    else b'#!/bin/sh\nexec /usr/bin/python3 "$@"\n'
                                )
                                python.chmod(0o700)
                            elif kind in ("copy", "short", "wrong-machine"):
                                shutil.copy2(sys.executable, python)
                                if kind == "short":
                                    os.truncate(python, 65)
                                elif kind == "wrong-machine":
                                    with python.open("r+b") as handle:
                                        handle.seek(18)
                                        handle.write(
                                            (62 if config.architecture() == "aarch64" else 183).to_bytes(2, "little")
                                        )
                            else:
                                python.symlink_to("/usr/bin/true" if kind == "not-python" else sys.executable)
                                if kind == "no-cfg":
                                    metadata.unlink()
                                elif kind == "bad-home":
                                    metadata.write_text("home = /unmounted\n")
                            if kind in ("relative", "system", "system-alias", "copy"):
                                self.assertTrue(ready())
                                self.assertEqual(config.setup_runtime(build, name)[1], python)
                            else:
                                self.assertFalse(ready())
                                with self.assertRaisesRegex(config.SetupSelectorError, f"--only {component}"):
                                    config.setup_runtime(build, name)

    def test_hermes_mounted_toolchain(self):
        with tempfile.TemporaryDirectory() as root:
            build = Path(root).resolve()
            home = build / ".hermes"
            env = home / "installs/a/environments/a/venv"
            tools = home / "tools/python-test/bin"
            tools.mkdir(parents=True)
            binary = tools / "python3"
            venv.EnvBuilder(symlinks=True).create(env)
            (env / "pyvenv.cfg").write_text(f"home = {tools}\n")
            python = env / "bin/python"
            python.unlink()
            python.symlink_to(binary)
            shutil.copy2(sys.executable, binary)
            self.assertEqual(config.setup_runtime(build, "hermes")[1], python)
            with binary.open("r+b") as handle:
                handle.seek(18)
                handle.write((62 if config.architecture() == "aarch64" else 183).to_bytes(2, "little"))
            with self.assertRaises(config.SetupSelectorError):
                config.setup_runtime(build, "hermes")
            shutil.copy2(sys.executable, binary)
            os.truncate(binary, 65)
            with self.assertRaises(config.SetupSelectorError):
                config.setup_runtime(build, "hermes")
            shutil.copy2("/usr/bin/true", binary)
            with self.assertRaises(config.SetupSelectorError):
                config.setup_runtime(build, "hermes")

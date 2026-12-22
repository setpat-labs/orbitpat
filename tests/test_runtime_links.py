"""Interpreter links are checked as the kernel sees them, even on a stamped build."""

import fcntl
import os
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
import venv
from pathlib import Path
from unittest.mock import patch

from orbitpat import config, install, interpreter


def location(build, name):
    return build if name == "speech" else build / ".hermes/installs/v2/environments/test/venv"


class RuntimeLinksTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name).resolve()
        (self.data / ".architecture").write_text(config.architecture())

    def test_components_and_kernel_limit(self):
        (self.data / "back").symlink_to(sys.executable)
        for name in config.SETUP_COMPONENTS:
            build = self.data / name
            env = location(build, name)
            venv.EnvBuilder(symlinks=True).create(env)
            python = env / "bin/python"
            folder = python.parent
            (folder / "sub").mkdir()
            (env / "alias").symlink_to("bin")
            (env / "detour").symlink_to(self.data)
            (folder / "broken").symlink_to(sys.executable + "/.")
            (folder / "link1").symlink_to(Path(sys.executable).resolve())
            for count in range(2, 41):
                (folder / f"link{count}").symlink_to(f"link{count-1}")
            for target, expected in (
                (sys.executable + "/", False),
                (sys.executable + "/.", False),
                ("broken", False),
                ("missing/../python3", False),
                ("python3/../python3", False),
                ("../detour/back", False),
                ("sub/../python3", True),
                ("../alias/python3", True),
                ("link40", False),
            ):
                with self.subTest(name=name, target=target), patch.object(sp, "Popen", side_effect=AssertionError):
                    python.unlink()
                    os.symlink(target, python)
                    if expected:
                        self.assertEqual(config.setup_runtime(build, name)[1], python)
                    else:
                        with self.assertRaises(config.SetupSelectorError):
                            config.setup_runtime(build, name)

            # Keep the traversal limit independent of transient kernel ELOOP
            # errors on long chains. The original executable still has to pass
            # the OS check separately, even after a successful walk.
            for hops in (39, 40, 41):
                with self.subTest(name=name, hops=hops):
                    python.unlink()
                    python.symlink_to(f"link{hops - 1}")
                    target = interpreter.link_target(python, [env, Path("/usr")])
                    self.assertEqual(target, Path(sys.executable).resolve() if hops <= 40 else None)
            python.unlink()
            python.symlink_to(sys.executable)
            access = os.access

            def denied(path, mode, original=python, access=access):
                return path != original and access(path, mode)

            with patch.object(os, "access", side_effect=denied), self.assertRaises(config.SetupSelectorError):
                config.setup_runtime(build, name)

    def test_home_and_versioned_reference(self):
        build = self.data / "hermes"
        env = location(build, "hermes")
        venv.EnvBuilder(symlinks=True).create(env)
        cfg = env / "pyvenv.cfg"
        python = env / "bin/python"
        base = Path(sys.executable).resolve().parent
        for key in ("home=", "HOME = "):
            with self.subTest(key=key):
                cfg.write_text(f"{key}{base}\n")
                self.assertEqual(config.setup_runtime(build, "hermes")[1], python)
        cfg.write_text(f"home=/unmounted\nhome = {base}\n")
        with self.subTest(key="conflicting"), self.assertRaises(config.SetupSelectorError):
            config.setup_runtime(build, "hermes")
        version = build / ".hermes/tools/cpython/bin" / f"python{sys.version_info.major}.{sys.version_info.minor}"
        version.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, version)
        cfg.write_text(f"home = {version.parent}\n")
        for linked in (True, False):
            with self.subTest(linked=linked):
                python.unlink()
                if linked:
                    python.symlink_to(version)
                else:
                    shutil.copy2(version, python)
                self.assertEqual(config.setup_runtime(build, "hermes")[1], python)

    def test_version_only_uses_visible_directory_aliases(self):
        build = self.data / "hermes"
        env = location(build, "hermes")
        venv.EnvBuilder(symlinks=False).create(env)
        folder = build / ".hermes/tools/py"
        base = folder / "python3.13/bin"
        base.mkdir(parents=True)
        shutil.copy2(sys.executable, base / "python3.13")
        current = folder / "current"
        current.symlink_to(base.parent.name)
        (env / "pyvenv.cfg").write_text(f"home = {current}/bin\n")
        python = env / "bin/python"
        for linked in (False, True):
            if linked:
                python.unlink()
                python.symlink_to(current / "bin/python3.13")
            with patch.object(sp, "Popen", side_effect=AssertionError):
                self.assertEqual(config.setup_runtime(build, "hermes")[1], python)
        current.unlink()
        (self.data / "back").symlink_to(base.parent)
        current.symlink_to(self.data / "back")
        with patch.object(Path, "iterdir", side_effect=AssertionError), self.assertRaises(config.SetupSelectorError):
            config.setup_runtime(build, "hermes")

    def test_broken_build_never_replaces_selected_or_legacy_environment(self):
        for name, cid in config.SETUP_COMPONENTS.items():
            for selected in (False, True):
                for suffix in ("/", "/.", "gone", "stale"):
                    with (
                        self.subTest(name=name, selected=selected, suffix=suffix),
                        tempfile.TemporaryDirectory() as root,
                    ):
                        self.repair(Path(root).resolve(), name, cid, selected, suffix)

    def repair(self, data, name, cid, selected, suffix):
        settings = config.Config(data_dir=data)
        (data / ".architecture").write_text(config.architecture())
        old = data / (f".{name}-build-old" if selected else name)
        old.mkdir()
        selector = data / f".{name}-current"
        if selected:
            selector.write_text(old.name)
        marker = data / config.SETUP_MARKERS[name]
        revision = "fixture" if name == "hermes" else install.sha256(install.REQUIREMENTS) + sys.version
        component = dict(id=cid, revision=revision)
        builds = []
        pending = []
        original = fcntl.flock

        def relock(fd, flags):
            if pending and marker.exists() and os.path.samestat(marker.stat(), os.fstat(fd)):
                mark = pending.pop()
                mark.unlink()
                if suffix == "stale":
                    mark.write_text(revision + "-old")
            return original(fd, flags)

        def builder(build, *args):
            builds.append(build)
            env = location(build, name)
            self.assertEqual(args[-1]([sys.executable, "-m", "venv", "--without-pip", "--copies", str(env)]), 0)
            if len(builds) == 1 and suffix.startswith("/"):
                python = env / "bin/python"
                python.unlink()
                os.symlink(sys.executable + suffix, python)
            install.stamp(build).write_text(revision)
            if len(builds) == 1 and suffix in ("gone", "stale"):
                pending.append(install.stamp(build))

        with (
            patch.object(fcntl, "flock", side_effect=relock),
            patch.object(install, "install_" + name, side_effect=builder),
            patch.object(install, "download", side_effect=AssertionError),
        ):
            with self.assertRaisesRegex(config.SetupSelectorError, "--only " + cid):
                install.install(settings, component)
            self.assertTrue(marker.exists())
            self.assertEqual(config.setup_folder(data, name), old)
            self.assertFalse(install.ready_for_install(settings, component))
            with self.assertRaisesRegex(config.ConfigError, "unfinished"), config.native_access(data, setup=name):
                self.fail("dispatched before retry")
            install.install(settings, component)
        self.assertNotEqual(*builds)
        self.assertTrue(old.exists())
        self.assertEqual(config.setup_folder(data, name), builds[1])
        self.assertFalse(marker.exists())
        self.assertTrue(install.ready_for_install(settings, component))

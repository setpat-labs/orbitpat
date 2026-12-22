"""Portable configuration, native readers, and interrupted first setup."""

import errno
import fcntl
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import config, install, processes
from orbitpat.wiki import Wiki


class ArchitectureOwnershipTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.env = {"ORBITPAT_DATA_DIR": str(self.data)}
        self.marker = self.data / ".architecture"

    def test_unstamped_legacy_subprocess_output_is_x86(self):
        for name in ("speech/bin/python", "hermes/.hermes/tools/python"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=self.data) as folder:
                data = Path(folder)
                path = data / name
                path.parent.mkdir(parents=True)
                path.touch()
                config.check_architecture(data, "x86_64")
                with self.assertRaisesRegex(config.ConfigError, "installed for x86_64"):
                    config.check_architecture(data, "aarch64")

    def test_active_foreign_reservation_is_not_abandoned(self):
        for machine, other in (("x86_64", "aarch64"), ("aarch64", "x86_64")):
            with self.subTest(machine=machine), mock.patch.object(config, "architecture", return_value=machine):
                self.marker.write_text(other + " pending\n")
                fd = os.open(self.data, os.O_RDONLY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    with self.assertRaises(config.ConfigError):
                        config.load(self.env)
                finally:
                    os.close(fd)
                self.assertEqual(config.load(self.env).data_dir, self.data)

    def test_stale_settings_do_not_authorize_wiki_or_model_import(self):
        for machine, other in (("x86_64", "aarch64"), ("aarch64", "x86_64")):
            with self.subTest(machine=machine), tempfile.TemporaryDirectory(dir=self.data) as folder:
                data = Path(folder)
                env = {"ORBITPAT_DATA_DIR": str(data)}
                with mock.patch.object(config, "architecture", return_value=machine):
                    settings = config.load(env)
                    for name in ("wikipedia/tiny.zim", "libzim/libzim.abi3.so", "colibri/coli", "models/quick.gguf"):
                        path = data / name
                        path.parent.mkdir(exist_ok=True)
                        path.touch()
                    (data / ".architecture").write_text(other + "\n")
                    with self.subTest(use="wiki"), mock.patch.object(processes, "run", return_value=b"[]") as worker:
                        with self.assertRaises(config.ConfigError):
                            Wiki(settings).find("What is Mars?")
                        worker.assert_not_called()
                    with self.subTest(use="import"), mock.patch.object(install.sp, "run") as worker:
                        with self.assertRaises(config.ConfigError):
                            install.import_models(settings)
                        worker.assert_not_called()

    def test_failed_first_spawn_releases_own_residue_only(self):
        for machine in ("x86_64", "aarch64"):
            for name in ("speech-packages", "hermes-agent"):
                with self.subTest(machine=machine, name=name), tempfile.TemporaryDirectory(dir=self.data) as folder:
                    data = Path(folder)
                    settings = config.Config(data_dir=data)
                    components = install.load_manifest(machine=machine)
                    component = next(c for c in components if c["id"] == name)
                    if name == "hermes-agent":
                        part = data / "hermes" / "install.sh.part"
                        part.parent.mkdir()
                        part.write_text("local setup fixture")
                        item = component["file"][0] | {"size": part.stat().st_size, "sha256": install.sha256(part)}
                        component = component | {"file": [item]}
                    with (
                        mock.patch.object(config, "architecture", return_value=machine),
                        mock.patch.object(install.sp, "Popen", side_effect=BlockingIOError(errno.EAGAIN, "no child")),
                        self.assertRaises(BlockingIOError),
                    ):
                        install.install(settings, component)
                    self.assertFalse((data / ".architecture").exists())
                    self.assertFalse((data / "speech").exists())
                    if name == "hermes-agent":
                        self.assertEqual(part.read_text(), "local setup fixture")
                        self.assertFalse(part.with_suffix("").exists())
                    for cpu in ("aarch64", "x86_64"):
                        config.check_architecture(data, cpu)

    @staticmethod
    def hermes_fixture(data):
        part = data / "hermes/install.sh.part"
        part.parent.mkdir()
        part.write_text(
            'set -e\nbin="$HERMES_HOME/installs/v1/environments/test/venv/bin"\n'
            'mkdir -p "$bin"\nln -s /usr/bin/python3 "$bin/python"\necho "home = /usr/bin" > "$bin/../pyvenv.cfg"\n'
        )
        item = {
            "path": "hermes/install.sh",
            "url": "https://example.invalid/local.sh",
            "size": part.stat().st_size,
            "sha256": install.sha256(part),
        }
        return part, {"id": "hermes-agent", "revision": "fixture", "file": [item]}

    def test_hermes_prelaunch_failure_leaves_the_verified_script_portable(self):
        cpu = config.architecture()
        other = "aarch64" if cpu == "x86_64" else "x86_64"
        for phase in ("allocate", "copy", "partial"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory(dir=self.data) as root:
                data = Path(root)
                settings = config.Config(data_dir=data)
                part, component = self.hermes_fixture(data)
                original = part.stat()

                def fail(*args, phase=phase, **_):
                    if phase == "partial":
                        args[1].write_bytes(b"set ")
                    raise OSError(errno.ENOSPC, phase)

                target = "tempfile.mkdtemp" if phase == "allocate" else "shutil.copyfile"
                with mock.patch(target, side_effect=fail), mock.patch.object(install.sp, "Popen") as child:
                    with self.assertRaises(OSError) as caught:
                        install.install(settings, component)
                    self.assertEqual(caught.exception.errno, errno.ENOSPC)
                    child.assert_not_called()
                self.assertEqual(set(data.rglob("*")), {part, part.parent})
                self.assertTrue(os.path.samestat(part.stat(), original))
                self.assertEqual(install.sha256(part), component["file"][0]["sha256"])
                config.check_architecture(data, other)
                with mock.patch.object(config, "architecture", return_value=other):
                    install.install(settings, component)
                    self.assertTrue(install.ready_for_install(settings, component))
                with self.assertRaisesRegex(config.ConfigError, other):
                    config.check_architecture(data, cpu)

    def test_hermes_cleanup_preserves_existing_or_replaced_files(self):
        cpu = config.architecture()
        other = "aarch64" if cpu == "x86_64" else "x86_64"
        for case in ("existing", "unfinished", "replacement", "new part", "possible child"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=self.data) as root:
                data = Path(root)
                part, component = self.hermes_fixture(data)
                script = part.with_suffix("")
                marker, setup = data / ".architecture", data / ".hermes-setup"
                if case in ("existing", "unfinished"):
                    marker.write_text(cpu + "\n")
                    owner = marker.stat()
                    if case == "existing":
                        part.rename(script)
                    else:
                        setup.write_text("earlier attempt")

                def interrupt(source, dest, case=case, part=part):
                    if case == "replacement":
                        dest.write_text("replacement")
                        dest.replace(source)
                    elif case == "new part":
                        part.write_text("later download")
                    raise KeyboardInterrupt

                target = "subprocess.Popen" if case == "possible child" else "shutil.copyfile"
                failure = KeyboardInterrupt if case == "possible child" else interrupt
                with mock.patch(target, side_effect=failure), self.assertRaises(KeyboardInterrupt):
                    install.install(config.Config(data_dir=data), component)
                if case in ("existing", "unfinished"):
                    self.assertTrue(os.path.samestat(marker.stat(), owner))
                    self.assertEqual(marker.stat().st_ctime_ns, owner.st_ctime_ns)
                if case == "unfinished":
                    self.assertEqual(setup.read_text(), "earlier attempt")
                    self.assertFalse(script.exists())
                    self.assertEqual(install.sha256(part), component["file"][0]["sha256"])
                else:
                    self.assertTrue(script.is_file())
                    self.assertEqual(part.exists(), case == "new part")
                    if case == "new part":
                        self.assertEqual(part.read_text(), "later download")
                    if case == "replacement":
                        self.assertEqual(script.read_text(), "replacement")
                    else:
                        self.assertEqual(install.sha256(script), component["file"][0]["sha256"])
                self.assertEqual(setup.exists(), case in ("unfinished", "possible child"))
                self.assertEqual(len(list(data.glob(".hermes-build-*"))), int(case == "possible child"))
                with self.assertRaisesRegex(config.ConfigError, cpu):
                    config.check_architecture(data, other)

    def test_native_reads_hold_the_lock_during_use(self):
        for machine in ("x86_64", "aarch64"):
            with self.subTest(machine=machine), tempfile.TemporaryDirectory(dir=self.data) as folder:
                data = Path(folder)
                settings = config.Config(data_dir=data)
                (data / ".architecture").write_text(machine + "\n")
                for name in ("wikipedia/tiny.zim", "libzim/libzim.abi3.so", "colibri/coli", "models/quick.gguf"):
                    path = data / name
                    path.parent.mkdir(exist_ok=True)
                    path.touch()

                def writer_is_locked_out(folder=data):
                    fd = os.open(folder, os.O_RDONLY)
                    try:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    finally:
                        os.close(fd)

                def wiki_worker(*_):
                    writer_is_locked_out()
                    return b"[]"

                def model_import(*_):
                    writer_is_locked_out()
                    return mock.Mock(returncode=0)

                with mock.patch.object(config, "architecture", return_value=machine):
                    with mock.patch.object(processes, "run", side_effect=wiki_worker) as run:
                        Wiki(settings).find("What is Mars?")
                    run.assert_called_once()
                    with mock.patch.object(install.sp, "run", side_effect=model_import) as run:
                        install.import_models(settings)
                    run.assert_called_once()

    def test_ready_native_retry_commits_its_pending_marker(self):
        for machine in ("x86_64", "aarch64"):
            with self.subTest(machine=machine), tempfile.TemporaryDirectory(dir=self.data) as folder:
                data = Path(folder)
                marker = data / ".architecture"
                marker.write_text(machine + " pending\n")
                (data / "libzim").mkdir()
                component = next(c for c in install.load_manifest(machine=machine) if c["id"] == "libzim")
                with (
                    mock.patch.object(config, "architecture", return_value=machine),
                    mock.patch.object(install, "is_ready", return_value=True),
                ):
                    self.assertTrue(install.ready_for_install(config.Config(data_dir=data), component))
                self.assertEqual(marker.read_text(), machine + "\n")

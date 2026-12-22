"""Recovery of installed native archives and setup metadata."""

import errno
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import config, install
from tests.test_install import tarball


class ArchiveRecoveryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.settings = config.Config(data_dir=self.data)
        self.cpu = config.architecture()
        header = bytearray(64)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[18:20] = install.ELF_MACHINES[self.cpu].to_bytes(2, "little")
        self.header = bytes(header)
        self.folder = self.data / "colibri"
        self.owner = self.data / ".architecture"
        self.archives = {}

    def stage(self, version=b"old"):
        if version not in self.archives:
            files = {"qwen36": self.header + version, "coli": b"launcher", "lib/libsupport.so": b"library"}
            self.archives[version] = tarball(files)
        content = self.archives[version]
        url = "https://example.invalid/fixture.tar.gz"
        archive = self.data / "downloads/fixture.tar.gz.part"
        archive.parent.mkdir(exist_ok=True)
        archive.write_bytes(content)
        item = dict(
            path="colibri",
            url=url,
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            elf="qwen36",
            unpack="tar",
            machine=self.cpu,
        )
        return dict(id="fixture", file=[item])

    def test_inventory_detects_damaged_archive(self):
        component = self.stage()
        install.install(self.settings, component)
        self.assertTrue(install.ready_for_install(self.settings, component))
        for name, replacement in (("qwen36", self.header), ("lib/libsupport.so", None), ("coli", None)):
            with self.subTest(name=name):
                path = self.folder / name
                original = path.read_bytes()
                if replacement is None:
                    path.unlink()
                else:
                    path.write_bytes(replacement)
                self.assertFalse(install.ready_for_install(self.settings, component))
                path.write_bytes(original)
                self.assertTrue(install.ready_for_install(self.settings, component))

    def test_legacy_and_invalid_stamps_require_a_verified_reinstall(self):
        component = self.stage()
        install.install(self.settings, component)
        for value in (component["file"][0]["sha256"].encode(), b"\xff"):
            with self.subTest(stamp=value):
                owner = self.owner.stat()
                install.stamp(self.folder).write_bytes(value)
                self.assertFalse(install.ready_for_install(self.settings, component))
                self.stage()
                with mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")):
                    install.install(self.settings, component)
                self.assertTrue(os.path.samestat(owner, self.owner.stat()))
                self.assertTrue(install.ready_for_install(self.settings, component))

    def test_failed_first_rename_keeps_portable_data_and_can_retry(self):
        component = self.stage()
        portable = self.data / "portable-map"
        portable.write_bytes(b"map")
        rename = os.rename

        def fail_final(source, destination):
            if destination == self.folder:
                raise OSError(errno.EIO, "final rename")
            return rename(source, destination)

        with mock.patch.object(os, "rename", side_effect=fail_final), self.assertRaisesRegex(OSError, "final rename"):
            install.install(self.settings, component)
        self.assertFalse(self.folder.exists())
        self.assertFalse(os.path.lexists(self.owner))
        self.assertEqual(portable.read_bytes(), b"map")
        with mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")):
            install.install(self.settings, component)
        self.assertEqual(self.owner.read_text().strip(), self.cpu)
        self.assertTrue(install.ready_for_install(self.settings, component))

    def test_failed_exchange_keeps_working_install_and_can_retry(self):
        old = self.stage()
        install.install(self.settings, old)
        owner = self.owner.stat()
        program = self.folder / "qwen36"
        working = program.stat()
        new = self.stage(b"new")
        libc = mock.Mock()
        libc.renameat2.return_value = -1
        with (
            mock.patch.object(install.ctypes, "CDLL", return_value=libc),
            mock.patch.object(install.ctypes, "get_errno", return_value=errno.EIO),
            self.assertRaises(OSError) as raised,
        ):
            install.install(self.settings, new)
        self.assertEqual(raised.exception.errno, errno.EIO)
        libc.renameat2.assert_called_once()
        self.assertTrue(os.path.samestat(working, program.stat()))
        self.assertEqual(program.read_bytes(), self.header + b"old")
        self.assertTrue(install.ready_for_install(self.settings, old))
        with mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")):
            install.install(self.settings, new)
        self.assertEqual(program.read_bytes(), self.header + b"new")
        self.assertTrue(os.path.samestat(owner, self.owner.stat()))
        self.assertTrue(install.ready_for_install(self.settings, new))

    def test_notice_failure_preserves_legacy_install_and_verified_companions(self):
        component = self.stage()
        install.install(self.settings, component)
        item = component["file"][0]
        content = b"fixture notice"
        notice = self.folder / "NOTICE"
        notice.write_bytes(content)
        saved = notice.stat()
        stamp = install.stamp(self.folder)
        stamp.write_text(item["sha256"] + "\n")
        installed = self.stage()
        installed["file"] += [
            dict(
                path="colibri/" + name,
                url="https://example.invalid/" + name,
                size=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
            )
            for name in ("NOTICE", "COPYING")
        ]
        with (
            mock.patch.object(install.sp, "run", return_value=mock.Mock(returncode=1)),
            self.assertRaisesRegex(install.InstallError, "COPYING"),
        ):
            install.install(self.settings, installed)
        self.assertTrue(os.path.samestat(saved, notice.stat()))
        self.assertEqual(stamp.read_text(), item["sha256"] + "\n")
        self.assertEqual(notice.read_bytes(), content)
        self.assertFalse((self.folder / "COPYING").exists())
        (self.folder / "COPYING.part").write_bytes(content)
        with mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")):
            install.install(self.settings, installed)
        self.assertTrue(install.ready_for_install(self.settings, installed))

    def test_two_notice_pin_changes_without_the_archive_publish_together(self):
        component = self.stage()
        install.install(self.settings, component)
        old = component["file"][:]
        new = old[:]
        for name in ("NOTICE", "THIRD_PARTY_NOTICES.md"):
            path = self.folder / name
            previous, revised = b"old " + name.encode(), b"revised " + name.encode()
            path.write_bytes(previous)
            item = dict(path=f"colibri/{name}", url=f"https://example.invalid/{name}")
            old.append(item | dict(sha256=hashlib.sha256(previous).hexdigest(), size=len(previous)))
            new.append(item | dict(sha256=hashlib.sha256(revised).hexdigest(), size=len(revised)))
        old_component = component | {"file": old}
        new_component = component | {"file": new}
        (self.folder / "NOTICE.part").write_bytes(b"revised NOTICE")
        unrelated = self.folder / "my-file"
        unrelated.write_bytes(b"keep")
        unrelated.chmod(0o640)
        self.assertTrue(install.ready_for_install(self.settings, old_component))
        with (
            mock.patch.object(install.sp, "run", return_value=mock.Mock(returncode=1)) as transfer,
            self.assertRaisesRegex(install.InstallError, "THIRD_PARTY_NOTICES"),
        ):
            install.install(self.settings, new_component)
        transfer.assert_called_once()
        self.assertTrue(install.ready_for_install(self.settings, old_component))
        second = new[-1]
        (self.data / "downloads" / f"companion-{second['sha256']}").write_bytes(b"revised THIRD_PARTY_NOTICES.md")
        with mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")):
            install.install(self.settings, new_component)
        self.assertTrue(install.ready_for_install(self.settings, new_component))
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertEqual(unrelated.stat().st_mode & 0o777, 0o640)


class SelectorRecoveryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.settings = config.Config(data_dir=self.data)
        (self.data / ".architecture").write_text(config.architecture() + "\n")

    def test_matching_stamp_needs_a_usable_runtime(self):
        for identifier, name in install.SETUP_DESTINATIONS.items():
            folder = self.data / f".{name}-build-test"
            folder.mkdir()
            (self.data / f".{name}-current").write_text(folder.name)
            revision = "fixture" if name == "hermes" else install.sha256(install.REQUIREMENTS) + install.sys.version
            install.stamp(folder).write_text(revision)
            component = dict(id=identifier, revision=revision)
            python = folder / (
                "bin/python" if name == "speech" else ".hermes/installs/v1/environments/test/venv/bin/python"
            )
            for case in ("missing home", "missing Python", "nonexecutable", "dangling symlink"):
                with self.subTest(name=name, case=case):
                    if case == "missing Python":
                        python.parent.mkdir(parents=True)
                    elif case == "nonexecutable":
                        python.write_bytes(b"#!/bin/sh\n")
                        python.chmod(0o600)
                    elif case == "dangling symlink":
                        python.unlink()
                        python.symlink_to(folder / "absent")
                    self.assertFalse(install.ready_for_install(self.settings, component))
                    with self.assertRaisesRegex(config.SetupSelectorError, f"--only {identifier}"):
                        config.setup_runtime(folder, name)
            python.unlink()
            python.symlink_to(install.sys.executable)
            (python.parent.parent / "pyvenv.cfg").write_text("home = /usr/bin\n")
            self.assertTrue(install.ready_for_install(self.settings, component))
            self.assertEqual(config.setup_runtime(folder, name)[1], python)

    def test_unusable_selector_fails_closed_and_can_rebuild_after_consent(self):
        read_text = Path.read_text
        for component_id, name in install.SETUP_DESTINATIONS.items():
            component = dict(id=component_id, revision="fixture", file=[], name=name)
            selector = self.data / f".{name}-current"
            legacy = self.data / name
            legacy.mkdir()
            install.stamp(legacy).write_text("legacy")
            for contents in (
                b"",
                b"\xff",
                f".{name}-build-missing\n".encode(),
                f".{name}-build-".encode() + b"a" * 300,
                b"unreadable",
            ):
                with self.subTest(name=name, contents=contents):
                    selector.write_bytes(contents)
                    identity = selector.stat()

                    def read(path, *args, contents=contents, selector=selector, identity=identity, **kwargs):
                        if path == selector and contents == b"unreadable" and os.path.samestat(path.stat(), identity):
                            raise PermissionError(errno.EACCES, "unreadable selector")
                        return read_text(path, *args, **kwargs)

                    with mock.patch.object(Path, "read_text", read):
                        with self.assertRaisesRegex(config.ConfigError, rf"--only {component_id}"):
                            config.setup_folder(self.data, name)

                        def build(folder, *args, name=name, revision=component["revision"]):
                            if name == "hermes":
                                folder_for_python = folder / ".hermes/installs/v1/environments/test/venv"
                            else:
                                folder_for_python = folder
                            (folder_for_python / "bin").mkdir(parents=True)
                            (folder_for_python / "bin/python").symlink_to(install.sys.executable)
                            (folder_for_python / "pyvenv.cfg").write_text("home = /usr/bin\n")
                            if name == "speech":
                                revision = install.sha256(install.REQUIREMENTS) + install.sys.version
                            install.stamp(folder).write_text(revision)

                        with (
                            mock.patch.object(config, "load", return_value=self.settings),
                            mock.patch.object(install, "load_manifest", return_value=[component]),
                            mock.patch.object(install, "check_system"),
                            mock.patch.object(install.shutil, "disk_usage", return_value=mock.Mock(free=10**10)),
                            mock.patch.object(install, "agreed", side_effect=[False, True]) as agreed,
                            mock.patch.object(install, f"install_{name}", side_effect=build) as setup,
                            mock.patch("builtins.print"),
                        ):
                            args = ["--only", component_id, "--no-launcher"]
                            self.assertEqual(install.main(args), 0)
                            self.assertFalse(setup.called)
                            self.assertEqual(install.main(args), 0)
                            self.assertEqual(agreed.call_count, 2)
                            setup.assert_called_once()
                        self.assertTrue(install.ready_for_install(self.settings, component))
                        self.assertEqual(install.stamp(legacy).read_text(), "legacy")

    def test_directory_conflict_precedes_setup_with_missing_script_and_stale_marker(self):
        for component_id, name in install.SETUP_DESTINATIONS.items():
            component = dict(id=component_id, revision="fixture", file=[{"path": "hermes/install.sh"}])
            selector = self.data / f".{name}-current"
            selector.mkdir()
            user_file = selector / "mine"
            user_file.write_text("keep")
            for stale in (False, True):
                if stale:
                    (self.data / config.SETUP_MARKERS[name]).touch()
                for _ in range(2):
                    with (
                        mock.patch.object(install, "present", side_effect=AssertionError("checked files")),
                        mock.patch.object(install, "setup_attempt", side_effect=AssertionError("started setup")),
                        self.assertRaisesRegex(config.ConfigError, "Move it out"),
                    ):
                        install.ready_for_install(self.settings, component)
                    with self.assertRaisesRegex(config.ConfigError, "Move it out"):
                        install.install(self.settings, component)
                    self.assertEqual(user_file.read_text(), "keep")
                    self.assertFalse(list(self.data.glob(f".{name}-build-*")))

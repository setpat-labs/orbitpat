"""Recovery of components with a native archive and separately pinned notices."""

import hashlib
import io
import json
import os
import stat
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import config, install


class PreservationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = config.Config(data_dir=self.root)
        self.cache = self.root / "downloads"
        self.cache.mkdir()
        self.archive = self.cache / "fixture.tar.gz"
        self.live = self.root / "colibri"
        self.mark = install.stamp(self.live)
        self.notice = self.live / "NOTICE"
        self.partial = self.live / "NOTICE.part"
        self.owner = self.root / ".architecture"
        self.enterContext(mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")))
        self.old = self.stage()
        self.blob = self.archive.read_bytes()
        install.install(self.settings, self.old)
        self.identity = self.owner.stat()
        self.original = self.mark.read_text()
        self.digest, _, self.raw = self.original.partition("\n")
        self.extra = self.live / "lib/mine"
        self.extra.write_bytes(b"private")
        self.extra.chmod(0o600)
        (self.live / "outside").symlink_to("../downloads")

    def stage(self, version=b"old", **more):
        machine = config.architecture()
        header = bytearray(64)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[18:20] = install.ELF_MACHINES[machine].to_bytes(2, "little")
        blob = io.BytesIO()
        with tarfile.open(fileobj=blob, mode="w:gz") as bundle:
            for name, data in {"elf": header + version, "lib/support": b"data", **more}.items():
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                bundle.addfile(entry, io.BytesIO(data))
            link = tarfile.TarInfo("lib/link")
            link.type = tarfile.SYMTYPE
            link.linkname = "support"
            bundle.addfile(link)
        self.archive.write_bytes(blob.getvalue())
        archive = dict(
            path="colibri",
            elf="elf",
            machine=machine,
            unpack="tar",
            url="https://example.invalid/fixture.tar.gz",
            sha256=install.sha256(self.archive),
            size=self.archive.stat().st_size,
        )
        notice = dict(
            path="colibri/NOTICE",
            url="https://example.invalid/notice",
            size=6,
            sha256=hashlib.sha256(b"notice").hexdigest(),
        )
        (self.cache / f"companion-{notice['sha256']}").write_bytes(b"notice")
        return dict(id="colibri", file=[archive, notice])

    def omit(self, key):
        inventory = json.loads(self.raw)
        del inventory[key]
        return json.dumps(inventory)

    def verify(self, component):
        self.assertTrue(install.ready_for_install(self.settings, component))
        self.assertEqual(self.extra.read_bytes(), b"private")
        self.assertEqual(stat.S_IMODE(self.extra.stat().st_mode), 0o600)
        self.assertEqual(os.readlink(self.live / "outside"), "../downloads")
        self.assertEqual(self.notice.read_bytes(), b"notice")
        self.assertTrue(os.path.samestat(self.owner.stat(), self.identity))
        with mock.patch.object(install, "fetch", side_effect=AssertionError("not reusable")):
            install.install(self.settings, component)

    def test_incomplete_and_legacy_inventories_rebuild_once(self):
        for raw in ("{}", self.omit("elf"), self.omit("lib"), self.omit("lib/support"), self.omit("lib/link"), "{", ""):
            with self.subTest(raw=raw):
                self.mark.write_text(self.digest + "\n" + raw)
                self.archive.write_bytes(self.blob)
                self.assertFalse(install.ready_for_install(self.settings, self.old))
                install.install(self.settings, self.old)
                self.assertEqual(self.mark.read_text(), self.original)
                self.verify(self.old)

    def test_omitted_missing_library_is_restored(self):
        self.mark.write_text(self.digest + "\n" + self.omit("lib/support"))
        (self.live / "lib/support").unlink()
        self.archive.write_bytes(self.blob)
        self.assertFalse(install.ready_for_install(self.settings, self.old))
        install.install(self.settings, self.old)
        self.assertEqual((self.live / "lib/support").read_bytes(), b"data")
        self.verify(self.old)

    def refused(self, component):
        old = self.live.stat()
        stamp, cached = self.mark.read_bytes(), self.archive.read_bytes()
        for _ in range(2):
            with self.assertRaisesRegex(install.InstallError, "preserve"):
                install.install(self.settings, component)
            self.assertTrue(os.path.samestat(old, self.live.stat()))
            self.assertTrue(os.path.samestat(self.identity, self.owner.stat()))
            self.assertEqual(self.mark.read_bytes(), stamp)
            self.assertEqual(self.archive.read_bytes(), cached)
            self.assertEqual(self.notice.read_bytes(), b"notice")

    def test_untracked_differences_are_not_overwritten(self):
        self.archive.write_bytes(self.blob)
        for raw in ("{}", "{", ""):
            with self.subTest(raw=raw):
                self.mark.write_text(self.digest + "\n" + raw)
                support = self.live / "lib/support"
                support.write_bytes(b"mine")
                self.refused(self.old)
                self.assertEqual(support.read_bytes(), b"mine")
        support.write_bytes(b"data")
        for path in (support, self.live / "lib"):
            mode = stat.S_IMODE(path.stat().st_mode)
            path.chmod(mode ^ 0o040)
            self.refused(self.old)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode ^ 0o040)
            path.chmod(mode)
        link = self.live / "lib/link"
        link.unlink()
        link.symlink_to("mine")
        self.refused(self.old)
        self.assertEqual(os.readlink(link), "mine")
        link.unlink()
        link.symlink_to("support")
        support.unlink()
        support.symlink_to("mine")
        self.refused(self.old)
        self.assertEqual(os.readlink(support), "mine")
        self.assertEqual(self.extra.read_bytes(), b"private")

    def test_upgrade_conflict_preserves_user_bytes_even_with_legacy_stamp(self):
        user = self.live / "local.txt"
        user.write_bytes(b"user")
        new = self.stage(**{"local.txt": b"upstream"})
        for stamp in (self.original, self.digest + "\n", self.digest + "\n{"):
            self.mark.write_text(stamp)
            self.refused(new)
            self.assertEqual(user.read_bytes(), b"user")
        self.mark.write_text(self.original)
        new = self.stage(b"new")
        install.install(self.settings, new)
        self.assertTrue((self.live / "elf").read_bytes().endswith(b"new"))
        self.assertEqual(user.read_bytes(), b"user")
        self.verify(new)

    def test_unreadable_partial_survives_cache_repair_and_rollback(self):
        self.notice.unlink()
        self.partial.write_bytes(b"unfinished")
        self.partial.chmod(0)
        before = self.partial.stat()
        with (
            mock.patch.object(install, "publish_archive", side_effect=OSError("exchange")),
            self.assertRaisesRegex(OSError, "exchange"),
        ):
            install.install(self.settings, self.old)
        self.assertTrue(os.path.samestat(self.partial.stat(), before))
        self.assertFalse(self.notice.exists())
        install.install(self.settings, self.old)
        self.assertEqual(stat.S_IMODE(self.partial.stat().st_mode), 0)
        self.partial.chmod(0o600)
        self.assertEqual(self.partial.read_bytes(), b"unfinished")
        self.verify(self.old)

    def test_cleanup_in_a_read_only_directory_cannot_chmod_a_partial(self):
        self.notice.unlink()
        self.partial.write_bytes(b"unfinished")
        self.partial.chmod(0)
        self.live.chmod(0o500)
        self.addCleanup(self.live.chmod, 0o700)
        with (
            mock.patch.object(os, "access", side_effect=lambda path, mode: path not in (self.partial, self.live)),
            mock.patch.object(os, "link", side_effect=AssertionError("unsafe hard link")),
            self.assertRaisesRegex(install.InstallError, r"NOTICE\.part.*write access"),
        ):
            install.install(self.settings, self.old)
        self.assertFalse(self.notice.exists())
        self.assertEqual(stat.S_IMODE(self.partial.stat().st_mode), 0)
        self.assertEqual(stat.S_IMODE(self.live.stat().st_mode), 0o500)
        self.partial.chmod(0o600)
        self.assertEqual(self.partial.read_bytes(), b"unfinished")

    def test_partial_link_failure_gives_a_safe_recovery_path(self):
        self.notice.unlink()
        self.partial.write_bytes(b"unfinished")
        self.partial.chmod(0)
        with (
            mock.patch.object(os, "access", side_effect=lambda path, mode: mode != os.R_OK),
            mock.patch.object(os, "link", side_effect=OSError("unsupported")),
            self.assertRaisesRegex(install.InstallError, r"NOTICE\.part.*backup"),
        ):
            install.fetch(self.root, self.old["file"][0], companions=self.old["file"][1:])
        self.assertFalse(self.notice.exists())
        self.assertEqual(stat.S_IMODE(self.partial.stat().st_mode), 0)
        self.partial.chmod(0o600)
        self.assertEqual(self.partial.read_bytes(), b"unfinished")

    def test_a_spurious_inventory_entry_cannot_delete_a_local_file(self):
        inventory = json.loads(self.raw)
        inventory["lib/mine"] = inventory["elf"]
        self.mark.write_text(self.digest + "\n" + json.dumps(inventory))
        self.archive.write_bytes(self.blob)
        install.install(self.settings, self.old)
        self.verify(self.old)

    def test_stamp_directory_is_not_discarded(self):
        self.mark.unlink()
        self.mark.mkdir()
        (self.mark / "notes").write_bytes(b"keep")
        self.archive.write_bytes(self.blob)
        with self.assertRaisesRegex(install.InstallError, "preserve"):
            install.install(self.settings, self.old)
        self.assertEqual((self.mark / "notes").read_bytes(), b"keep")

    def test_known_damage_repairs_without_losing_additions(self):
        (self.live / "elf").write_bytes(b"broken")
        self.archive.write_bytes(self.blob)
        install.install(self.settings, self.old)
        self.verify(self.old)

    def check_link_cleanup(self, *, reextract):
        outside = self.root / "private"
        outside.write_bytes(b"keep")
        outside.chmod(0o640)
        original = outside.stat()
        nested = self.live / "user/nested"
        nested.mkdir(parents=True)
        local = nested / "item"
        os.link(outside, local)
        link = self.live / "user/link"
        link.symlink_to("../../private")
        nested.chmod(0o500)
        nested.parent.chmod(0o500)
        self.notice.unlink()
        if reextract:
            self.archive.write_bytes(self.blob)
            (self.live / "elf").write_bytes(b"broken")

        def intact():
            self.assertTrue(os.path.samestat(original, outside.stat()))
            self.assertEqual(stat.S_IMODE(outside.stat().st_mode), 0o640)
            self.assertEqual(outside.read_bytes(), b"keep")
            self.assertEqual(local.read_bytes(), b"keep")
            self.assertEqual(stat.S_IMODE(local.stat().st_mode), 0o640)
            self.assertEqual(os.readlink(link), "../../private")
            for folder in (nested, nested.parent):
                self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o500)
            self.assertFalse(list(self.root.glob(".colibri-stage-*")))

        with (
            mock.patch.object(install, "publish_archive", side_effect=OSError("exchange")),
            self.assertRaisesRegex(OSError, "exchange"),
        ):
            install.install(self.settings, self.old)
        self.assertTrue(os.path.samestat(original, local.stat()))
        intact()
        install.install(self.settings, self.old)
        intact()
        self.verify(self.old)
        intact()

    def test_notice_cleanup_leaves_external_hard_link_untouched(self):
        self.check_link_cleanup(reextract=False)

    def test_archive_cleanup_leaves_external_hard_link_untouched(self):
        self.check_link_cleanup(reextract=True)

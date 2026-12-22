"""Preservation when the native archive has no companion notices."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import config, install
from tests.test_install import tarball


class NativePreservationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = config.Config(data_dir=self.root)
        self.archive = self.root / "downloads/test.tar.gz"
        self.archive.parent.mkdir()
        self.enterContext(mock.patch.object(install.sp, "run", side_effect=AssertionError("unexpected transfer")))

    def stage(self, version=b"old", **more):
        header = bytearray(64)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[18:20] = install.ELF_MACHINES[config.architecture()].to_bytes(2, "little")
        blob = tarball({self.item["elf"]: header + version, "lib/support": b"support", **more})
        self.archive.write_bytes(blob)
        archive = self.item | dict(
            sha256=install.sha256(self.archive),
            size=len(blob),
            url="https://example.invalid/test.tar.gz",
            unpack="tar",
            strip=0,
        )
        return dict(id=self.name, file=[archive])

    def seed(self, name):
        self.name = name
        self.item = next(c["file"][0] for c in install.load_manifest() if c["id"] == name)
        self.live = self.root / self.item["path"]
        self.mark = install.stamp(self.live)
        self.old = self.stage(**{"retired/program": b"old"})
        self.blob = self.archive.read_bytes()
        install.install(self.settings, self.old)
        self.owner = (self.root / ".architecture").stat()
        self.original = self.mark.read_text()
        self.digest, _, raw = self.original.partition("\n")
        self.inventory = json.loads(raw)
        self.inventory.pop(".installed")
        for key in ("lib", "retired"):
            self.inventory[key] = ["directory"]  # Previous unchecksummed format.
        self.personal = self.live / "personal.txt"
        self.personal.write_bytes(b"private")
        self.personal.chmod(0o640)
        (self.live / "personal-link").symlink_to("personal.txt")
        (self.live / "lib/local").write_bytes(b"nested")
        (self.live / "retired/mine").symlink_to("../personal.txt")

    def kept(self):
        self.assertTrue(os.path.samestat(self.owner, (self.root / ".architecture").stat()))
        self.assertEqual(self.personal.read_bytes(), b"private")
        self.assertEqual(stat.S_IMODE(self.personal.stat().st_mode), 0o640)
        self.assertEqual(os.readlink(self.live / "personal-link"), "personal.txt")
        self.assertEqual((self.live / "lib/local").read_bytes(), b"nested")
        self.assertEqual(os.readlink(self.live / "retired/mine"), "../personal.txt")

    def repair_and_reuse(self, component):
        install.install(self.settings, component)
        self.assertTrue(install.ready_for_install(self.settings, component))
        self.kept()
        with mock.patch.object(install, "fetch", side_effect=AssertionError("not reusable")):
            install.install(self.settings, component)
        self.kept()

    def test_prior_inventory_digest_only_and_missing_support(self):
        for name in ("llama-cpp", "llama-vulkan", "libzim"):
            with self.subTest(name=name):
                self.seed(name)
                for raw in (json.dumps(self.inventory), "", "{}"):
                    self.mark.write_text(self.digest + "\n" + raw)
                    if raw == "{}":
                        (self.live / "lib/support").unlink()
                    self.archive.write_bytes(self.blob)
                    self.repair_and_reuse(self.old)
                    self.assertEqual(self.mark.read_text(), self.original)
                    self.assertEqual((self.live / "lib/support").read_bytes(), b"support")

    def test_known_damage_and_retirement_keep_additions(self):
        self.seed("llama-cpp")
        self.archive.write_bytes(self.blob)
        (self.live / self.item["elf"]).write_bytes(b"broken")
        self.repair_and_reuse(self.old)
        self.assertEqual(self.mark.read_text(), self.original)
        new = self.stage(b"new")
        before = self.live.stat()
        with (
            mock.patch.object(install, "publish_archive", side_effect=OSError("exchange")),
            self.assertRaisesRegex(OSError, "exchange"),
        ):
            install.install(self.settings, new)
        self.kept()
        self.assertTrue(os.path.samestat(before, self.live.stat()))
        self.assertTrue(install.ready_for_install(self.settings, self.old))
        self.repair_and_reuse(new)
        self.assertFalse((self.live / "retired/program").exists())
        self.assertTrue((self.live / self.item["elf"]).read_bytes().endswith(b"new"))

    def test_edited_retired_file_requires_backup(self):
        self.seed("llama-vulkan")
        new = self.stage(b"new")
        program = self.live / "retired/program"
        program.write_bytes(b"personal version")
        for _ in range(2):
            with self.assertRaisesRegex(install.InstallError, "retired/program.*backup"):
                install.install(self.settings, new)
            self.assertEqual(program.read_bytes(), b"personal version")
            self.kept()
        backup = self.root / "backup"
        program.rename(backup)
        self.repair_and_reuse(new)
        self.assertEqual(backup.read_bytes(), b"personal version")

    def test_collision_preserves_whole_install_and_cache(self):
        self.seed("libzim")
        new = self.stage(b"new", **{"personal.txt": b"upstream"})
        cached = self.archive.read_bytes()
        before = self.live.stat()
        for stamp in (self.original, self.digest + "\n", self.digest + "\n" + json.dumps(self.inventory)):
            self.mark.write_text(stamp)
            for _ in range(2):
                with self.assertRaisesRegex(install.InstallError, "Cannot preserve.*Move"):
                    install.install(self.settings, new)
                self.assertTrue(os.path.samestat(before, self.live.stat()))
                self.assertEqual(self.archive.read_bytes(), cached)
                self.assertEqual(self.mark.read_text(), stamp)
                self.kept()

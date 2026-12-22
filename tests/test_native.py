"""Both Linux installers, even when running on only one CPU. No downloads or emulation."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import config, install

from .test_install import tarball


def manifest(machine):
    return {c["id"]: c for c in install.load_manifest(machine=machine)}


class BuildTest(unittest.TestCase):
    def test_only_the_five_native_archives_change(self):
        arm, x86 = manifest("aarch64"), manifest("x86_64")
        self.assertEqual(arm.keys(), x86.keys())
        names = {
            "llama-cpp": ("ubuntu-arm64.tar.gz", "ubuntu-x64.tar.gz"),
            "llama-vulkan": ("ubuntu-vulkan-arm64.tar.gz", "ubuntu-vulkan-x64.tar.gz"),
            "colibri": ("linux-aarch64.tar.gz", "linux-x86_64.tar.gz"),
            "espeak-ng": ("manylinux_2_28_aarch64.whl", "manylinux2014_x86_64.whl"),
            "libzim": ("manylinux_2_28_aarch64.whl", "manylinux_2_28_x86_64.whl"),
        }
        for name, component in arm.items():
            with self.subTest(name):
                if name not in names:
                    self.assertEqual(component, x86[name])
                    continue
                self.assertFalse(component["cleared"])
                self.assertIn("NOT CONFIRMED", install.describe(component))
                self.assertIn("aarch64", install.describe(component))
                self.assertIn("x86_64", install.describe(x86[name]))
                self.assertTrue(x86[name]["cleared"])
                self.assertEqual(component["file"][1:], x86[name]["file"][1:], "keep notices and licence texts")
                a, b = component["file"][0], x86[name]["file"][0]
                self.assertEqual(
                    a["review"],
                    dict(
                        status="pending",
                        reviewer="",
                        date="",
                        sha256=a["sha256"],
                        scope=f"aarch64:{name}:local-install",
                    ),
                )
                self.assertNotIn("review", b)
                self.assertIn("Build review: pending | Reviewer: (empty) | Date: (empty)", install.describe(component))
                for item, ending in zip((a, b), names[name], strict=True):
                    self.assertTrue(item["url"].endswith(ending))
                    self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")
                    self.assertGreater(item["size"], 0)
                    self.assertNotIn("build", item)
                self.assertNotEqual(a["sha256"], b["sha256"])
                self.assertEqual(a["path"], b["path"])
                self.assertNotEqual(install.megabytes(component), install.megabytes(x86[name]))

    def test_hosted_arm_review_is_independent_of_local_install(self):
        x86 = manifest("x86_64")["libzim"]["file"][0]
        with mock.patch.object(config, "architecture", return_value="x86_64"):
            self.assertEqual(install.hosted_libzim_item(), x86)
        arm = manifest("aarch64")["libzim"]
        item = arm["file"][0]
        pending = item["hosted_test_review"].copy()
        approved = pending | dict(status="approved", reviewer="fixture reviewer", date="2024-02-29")
        self.assertEqual(
            pending,
            dict(
                status="pending",
                reviewer="",
                date="",
                sha256=item["sha256"],
                scope="aarch64:libzim:hosted-test",
            ),
        )
        with mock.patch.object(install, "load_manifest", return_value=[arm]):
            item["review"] |= {key: approved[key] for key in ("status", "reviewer", "date")}
            with self.assertRaisesRegex(install.InstallError, "Hosted ARM64"):
                install.hosted_libzim_item()
            item["hosted_test_review"] = approved | {"date": ""}
            with self.assertRaisesRegex(install.InstallError, "Hosted ARM64"):
                install.hosted_libzim_item()
            item["hosted_test_review"] = approved
            item["review"] |= dict(status="pending", reviewer="", date="")
            self.assertEqual(install.hosted_libzim_item(), item)
            for record in (
                None,
                {},
                approved | {"scope": item["review"]["scope"]},
                approved | {"date": "2026-02-29"},
                approved | {"reviewer": " "},
            ):
                item["hosted_test_review"] = record
                with self.assertRaisesRegex(install.InstallError, "invalid or missing"):
                    install.hosted_libzim_item()
            item["hosted_test_review"] = approved
            item["sha256"] = "1" * 64
            with self.assertRaisesRegex(install.InstallError, "invalid or missing"):
                install.hosted_libzim_item()
            item["hosted_test_review"] = approved | {"sha256": item["sha256"]}
            self.assertEqual(install.hosted_libzim_item(), item)

    def test_local_review_requires_matching_build_digest_and_calendar_date(self):
        for component in manifest("aarch64").values():
            for item in component.get("file", []):
                if "review" not in item:
                    continue
                with self.subTest(component=component["id"]):
                    name = component["id"]
                    approved = item["review"] | dict(status="approved", reviewer="fixture reviewer", date="2024-02-29")
                    item["review"] = approved
                    self.assertEqual(install.review_record(item, name)["status"], "approved")
                    item["sha256"] = "1" * 64
                    self.assertEqual(install.review_record(item, name)["status"], "invalid or missing")
                    approved |= {"sha256": item["sha256"]}
                    for record in (
                        None,
                        {},
                        approved | {"scope": "aarch64:libzim:hosted-test"},
                        approved | {"date": "2026-02-29"},
                        approved | {"date": "20240229"},
                    ):
                        item["review"] = record
                        self.assertEqual(install.review_record(item, name)["status"], "invalid or missing")
                    item["review"] = approved
                    self.assertEqual(install.review_record(item, name)["status"], "approved")

    def test_unknown_cpu_or_missing_build_never_selects_another_cpu(self):
        with self.assertRaisesRegex(install.InstallError, "armv7l"):
            manifest("armv7l")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "components.toml"
            text = install.MANIFEST.read_text()
            path.write_text(text.replace("[component.file.build.aarch64]", "[component.file.build.other]", 1))
            with self.assertRaisesRegex(install.InstallError, "No aarch64 build"):
                install.load_manifest(path, machine="aarch64")

    def test_abi_checks_before_install(self):
        for machine, abi, libc, bits, order, gil, error in (
            ("aarch64", "aarch64-linux-gnu", "glibc 2.38", 64, "little", 0, None),
            ("arm64", "aarch64-linux-gnu", "glibc 2.41", 64, "little", 0, None),
            ("x86_64", "x86_64-linux-gnu", "glibc 2.36", 64, "little", 0, None),
            ("aarch64", "x86_64-linux-gnu", "glibc 2.41", 64, "little", 0, "native"),
            ("aarch64", "aarch64-linux-musl", "", 64, "little", 0, "glibc"),
            ("aarch64", "aarch64-linux-gnu", "glibc 2.37", 64, "little", 0, "2.38"),
            ("aarch64", "aarch64-linux-gnu", "glibc 2.41", 64, "little", 1, "GIL"),
            ("aarch64", "aarch64-linux-gnu", "glibc 2.41", 32, "little", 0, "64-bit"),
            ("aarch64", "aarch64-linux-gnu", "glibc 2.41", 64, "big", 0, "little-endian"),
        ):
            values = {"MULTIARCH": abi, "Py_GIL_DISABLED": gil}
            with (
                self.subTest(machine=machine, abi=abi, libc=libc, bits=bits, order=order, gil=gil),
                mock.patch("os.uname", return_value=mock.Mock(machine=machine)),
                mock.patch("os.confstr", return_value=libc),
                mock.patch("os.geteuid", return_value=1000),
                mock.patch("sysconfig.get_config_var", side_effect=values.get),
                mock.patch.multiple(sys, platform="linux", maxsize=2 ** (bits - 1) - 1, byteorder=order),
                mock.patch.dict(sys.modules, {"tkinter": mock.Mock()}),
                mock.patch("shutil.which", return_value="/usr/bin/program"),
            ):
                if error:
                    with self.assertRaisesRegex(install.InstallError, error):
                        install.check_system()
                else:
                    install.check_system()

    def test_vulkan_uses_the_native_library_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (
                "dev/dri/renderD128",
                "usr/share/vulkan/icd.d/test.json",
                "usr/lib/aarch64-linux-gnu/libvulkan.so.1",
            ):
                path = root / name
                path.parent.mkdir(parents=True)
                path.touch()
            with mock.patch("sysconfig.get_config_var", return_value="aarch64-linux-gnu"):
                self.assertTrue(config.vulkan_ready(root))
            with mock.patch("sysconfig.get_config_var", return_value="x86_64-linux-gnu"):
                self.assertFalse(config.vulkan_ready(root))


class NativeInstallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.item = manifest("aarch64")["llama-cpp"]["file"][0]

    def archive(self, header):
        blob = tarball({"top/llama-server": header})
        path = self.data / "downloads" / (self.item["url"].split("/")[-1] + ".part")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(blob)
        return self.item | {"sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob)}

    def test_wrong_elf_even_with_matching_hash_cannot_replace_a_working_install(self):
        header = bytearray(65)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[18] = 183
        good = self.archive(header)
        install.fetch(self.data, good)
        for offset, value in ((18, 62), (4, 1), (5, 2), (0, 0)):
            wrong = header.copy()
            wrong[offset] = value
            with self.assertRaisesRegex(install.InstallError, "aarch64 ELF"):
                install.fetch(self.data, self.archive(wrong))
            self.assertTrue(install.present(self.data, good))
        (self.data / "llama/llama-server").write_bytes(b"truncated")
        self.assertFalse(install.present(self.data, good), "a matching stamp alone is insufficient")

    def test_wrong_checksum_never_unpacks(self):
        item = self.archive(b"wrong")
        with mock.patch.object(install, "unpack") as unpack, self.assertRaisesRegex(install.InstallError, "checksum"):
            install.fetch(self.data, item | {"sha256": self.item["sha256"]})
        unpack.assert_not_called()
        self.assertFalse(list((self.data / "downloads").iterdir()))

    def test_native_install_marks_the_folder_only_after_agreement(self):
        with (
            mock.patch.dict(os.environ, {"HOME": str(self.data), "ORBITPAT_DATA_DIR": str(self.data)}, clear=True),
            mock.patch.object(config, "architecture", return_value="aarch64"),
            mock.patch.object(install, "check_system"),
            mock.patch.object(install, "check_space"),
            mock.patch.object(install, "agreed", side_effect=[False, True]),
            mock.patch.object(install, "fetch") as fetch,
            mock.patch("builtins.print"),
        ):
            args = ["--only", "llama-cpp", "--no-launcher"]
            self.assertEqual(install.main(args), 0)
            marker = self.data / ".architecture"
            self.assertFalse(marker.exists())
            fetch.assert_not_called()
            self.assertEqual(install.main(args), 0)
            self.assertEqual(marker.read_text().strip(), "aarch64")
            fetch.assert_called_once_with(self.data, self.item)

    def test_legacy_native_directories_and_portable_data(self):
        for name in ("llama", "llama-vulkan", "colibri", "espeak-ng", "libzim", "speech", "hermes"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                data = Path(folder)
                (data / name).mkdir()
                (data / name / ".installed").write_text("legacy")
                self.assertEqual(self.load_as(data, "x86_64").data_dir, data)
                with self.assertRaisesRegex(config.ConfigError, "x86_64"):
                    self.load_as(data, "aarch64")
        for name in ("models", "wikipedia", "map", "voices", "whisper", "parakeet", "vad", "downloads"):
            (self.data / name).mkdir()
            (self.data / name / "data").touch()
        for machine in ("aarch64", "x86_64"):
            self.assertEqual(self.load_as(self.data, machine).data_dir, self.data)

    @staticmethod
    def load_as(data, machine):
        with mock.patch.object(config, "architecture", return_value=machine):
            return config.load({"ORBITPAT_DATA_DIR": str(data)})

    def test_failed_first_fetch_does_not_claim_data_folder(self):
        for machine in ("aarch64", "x86_64"):
            for name in ("llama-cpp", "llama-vulkan", "colibri", "espeak-ng", "libzim"):
                with (
                    self.subTest(machine=machine, name=name),
                    tempfile.TemporaryDirectory() as folder,
                    mock.patch.object(config, "architecture", return_value=machine),
                    mock.patch.object(install, "fetch", side_effect=KeyboardInterrupt),
                ):
                    data = Path(folder)
                    with self.assertRaises(KeyboardInterrupt):
                        install.install(config.Config(data_dir=data), manifest(machine)[name])
                    self.assertFalse((data / ".architecture").exists())
                    self.load_as(data, "aarch64")
                    self.load_as(data, "x86_64")

    def test_existing_marker_is_never_rewritten(self):
        for machine in ("aarch64", "x86_64"):
            with self.subTest(machine=machine), tempfile.TemporaryDirectory() as folder:
                data = Path(folder)
                marker = data / ".architecture"
                marker.write_text(machine + "\n")
                before = marker.stat()
                with (
                    mock.patch.object(config, "architecture", return_value=machine),
                    mock.patch.object(install, "fetch"),
                ):
                    install.install(config.Config(data_dir=data), manifest(machine)["libzim"])
                self.assertEqual(marker.stat().st_ino, before.st_ino)
                self.assertEqual(marker.stat().st_mtime_ns, before.st_mtime_ns)

    def test_interrupted_marker_publication_prevents_fetch_and_allows_retry(self):
        for machine in ("aarch64", "x86_64"):
            with self.subTest(machine=machine), tempfile.TemporaryDirectory() as folder:
                data = Path(folder)
                component = manifest(machine)["libzim"]
                settings = config.Config(data_dir=data)
                with (
                    mock.patch.object(config, "architecture", return_value=machine),
                    mock.patch.object(install, "fetch") as fetch,
                ):
                    for error in (OSError("rename failed"), KeyboardInterrupt()):
                        with mock.patch.object(os, "replace", side_effect=error):
                            with self.assertRaises(type(error)):
                                install.install(settings, component)
                        fetch.assert_not_called()
                        self.assertEqual(list(data.iterdir()), [])
                    install.install(settings, component)
                    fetch.assert_called_once()
                    self.assertEqual((data / ".architecture").read_text().strip(), machine)

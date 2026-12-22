import contextlib
import hashlib
import io
import os
import re
import struct
import subprocess as sp
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import APP_NAME, APP_SLUG, ENV_PREFIX, config, install

TEXT_FIELDS = ("id", "name", "purpose", "revision", "homepage", "licence", "licence_url", "attribution", "decision")


def tarball(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as bundle:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return out.getvalue()


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.components = install.load_manifest()

    def test_every_component_is_complete(self):
        ids = [component["id"] for component in self.components]
        self.assertEqual(len(ids), len(set(ids)))
        for component in self.components:
            with self.subTest(component["id"]):
                for field in TEXT_FIELDS:
                    self.assertTrue(component[field].strip(), field)
                self.assertIsInstance(component["cleared"], bool)
                self.assertIsInstance(component["default"], bool)
                for item in component.get("file", ()):
                    self.assertTrue(item["url"].startswith("https://"))
                    self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")
                    self.assertGreater(item["size"], 0)
                    self.assertNotRegex(item["url"], r"/resolve/(main|master)/", "files must be pinned")

    def test_every_component_is_in_the_notices(self):
        notices = (install.ROOT / "THIRD_PARTY.md").read_text()
        for component in self.components:
            with self.subTest(component["id"]):
                self.assertIn(f"`{component['id']}`", notices)
                self.assertIn(component["licence_url"], notices)

    def test_the_app_finds_what_the_installer_writes(self):
        settings = config.Config(data_dir=Path("/data"))
        paths = {str(install.target(Path("/data"), f)) for c in self.components for f in c.get("file", ())}
        for tier in config.TIERS:
            self.assertIn(str(settings.model_path(tier)), paths)
        for name in config.VOICES:
            folder = settings.voice_dir(name)
            for file in (f"{folder.name}.onnx", f"{folder.name}.onnx.json", "MODEL_CARD"):
                self.assertIn(str(folder / file), paths)
        for file in config.PARAKEET_FILES:
            self.assertIn(str(settings.parakeet_dir / file), paths)
        for path in (settings.vad_model, settings.llama_dir, settings.colibri_dir, settings.espeak_dir):
            self.assertIn(str(path), paths)
        for path in (settings.libzim_dir, settings.map_file):
            self.assertIn(str(path), paths)
        self.assertEqual(sum(Path(path).parent == settings.wikipedia_dir for path in paths), 3)

    def test_packages_are_pinned_by_hash(self):
        text = install.REQUIREMENTS.read_text()
        for package in re.findall(r"^\S.*?(?=^\S|\Z)", text, re.M | re.S):
            if not package.startswith("#"):
                self.assertRegex(package, r"^[\w-]+==")
                self.assertIn("--hash=sha256:", package)


class ConsentTest(unittest.TestCase):
    component = install.load_manifest()[0]

    def agree(self, *, accept_all=False, terminal=True, answer=""):
        output = io.StringIO()
        with mock.patch("sys.stdin.isatty", return_value=terminal), contextlib.redirect_stdout(output):
            result = install.agreed(self.component, accept_all, ask=lambda prompt: answer)
        self.assertIn(self.component["licence_url"], output.getvalue())
        return result

    def test_only_a_typed_yes_counts(self):
        self.assertTrue(self.agree(answer=" Yes "))
        for answer in ("", "y", "no"):
            self.assertFalse(self.agree(answer=answer))

    def test_no_terminal_needs_the_flag(self):
        with self.assertRaises(install.InstallError):
            self.agree(terminal=False)
        self.assertTrue(self.agree(terminal=False, accept_all=True))

    def test_status_of_the_licence_is_shown(self):
        self.assertIn("NOT CONFIRMED", install.describe(self.component | {"cleared": False}))
        self.assertNotIn("NOT CONFIRMED", install.describe(self.component | {"cleared": True}))


class DownloadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)

    def item(self, content, path, **extra):
        digest = hashlib.sha256(content).hexdigest()
        return {"url": "https://example.org/file", "sha256": digest, "size": len(content), "path": path, **extra}

    def fetch(self, item, served):
        def curl(cmd):
            Path(cmd[cmd.index("--output") + 1]).write_bytes(served)
            return mock.Mock(returncode=0)

        with mock.patch.object(install.sp, "run", side_effect=curl):
            install.fetch(self.data, item)

    def test_good_file(self):
        item = self.item(b"model", "models/a")
        self.assertFalse(install.present(self.data, item))
        self.fetch(item, b"model")
        self.assertTrue(install.present(self.data, item))

    def test_wrong_checksum_leaves_nothing(self):
        with self.assertRaisesRegex(install.InstallError, "Wrong checksum"):
            self.fetch(self.item(b"model", "models/a"), b"other")
        self.assertEqual(list((self.data / "models").iterdir()), [])

    def test_archive(self):
        content = tarball({"top/program": b"1", "top/lib/x": b"2"})
        item = self.item(content, "llama", unpack="tar", strip=1)
        self.fetch(item, content)
        self.assertEqual((self.data / "llama/lib/x").read_bytes(), b"2")
        self.assertTrue(install.present(self.data, item))
        self.assertFalse(install.present(self.data, item | {"sha256": "0" * 64}), "a new version is fetched")

    def test_archive_cannot_escape(self):
        content = tarball({"top/../../../evil": b"1"})
        with self.assertRaises(tarfile.TarError):
            self.fetch(self.item(content, "llama", unpack="tar", strip=1), content)
        with self.assertRaises(install.InstallError):
            install.target(self.data, {"path": "../outside"})

    def test_colibri_import_writes_only_its_own_folder(self):
        settings = config.Config(data_dir=self.data.resolve())
        (settings.data_dir / ".architecture").write_text(config.architecture() + "\n")
        model, bundle = settings.model_path("quick"), settings.model_path("quick").with_suffix(".colibri")
        for path in (settings.colibri_dir / "coli", model):
            path.parent.mkdir()
            path.touch()
        for code in (1, 0):
            with mock.patch.object(install.sp, "run", return_value=mock.Mock(returncode=code)) as run:
                with contextlib.redirect_stdout(io.StringIO()):
                    install.import_models(settings)
            cmd = run.call_args.args[0]
            writable = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--bind"]
            self.assertEqual(writable, [str(bundle)])
            self.assertEqual(bundle.exists(), code == 0, "a failed import must not look finished")

    def test_a_test_copy_stays_in_its_own_folder(self):
        home, copy = self.data / "home", self.data / "copy"
        for folder in (home, copy):
            folder.mkdir()
        (copy / "config.toml").write_text(f'data_dir = "{copy}/data"')
        env = {"HOME": str(home), "PATH": os.environ["PATH"], ENV_PREFIX + "CONFIG": str(copy / "config.toml")}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(install, "check_system"),
            mock.patch.object(install, "check_space"),
            mock.patch.object(install, "is_ready", return_value=True),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(install.main(["--no-launcher"]), 0)
            self.assertEqual(list(home.iterdir()), [])
            self.assertTrue((copy / "data").is_dir())
            self.assertEqual(install.main([]), 0)
            self.assertTrue((home / ".local/bin" / APP_SLUG).is_file())

    def test_selection(self):
        components = install.load_manifest()

        def ids(*arguments):
            return {component["id"] for component in install.select(components, *arguments)}

        self.assertNotIn("adi-everyday", ids([], [], []))
        self.assertLessEqual({"llama-cpp", "llama-vulkan"}, ids([], [], []), "the processor build is the fallback")
        self.assertIn("adi-everyday", ids([], ["adi-everyday"], []))
        self.assertEqual(ids(["whisper"], [], []), {"whisper"})
        self.assertNotIn("colibri", ids([], [], ["colibri"]))
        self.assertLessEqual({"libzim", "wiki-simple"}, ids([], [], []), "the small Wikipedia is a default")
        self.assertLessEqual({"parakeet", "whisper"}, ids([], [], []), "Parakeet hears, Whisper is its fallback")
        self.assertEqual(ids([], [], ["parakeet"]), ids([], [], []) - {"parakeet"})
        self.assertFalse({"wiki-intros", "wiki-full"} & ids([], [], []), "the large ones are not")
        self.assertEqual(ids(["wiki-full"], [], []), {"wiki-full", "libzim"})
        with self.assertRaises(install.InstallError):
            ids(["typo"], [], [])

    def test_a_large_download_needs_the_space(self):
        settings = config.Config(data_dir=self.data)
        full = [c for c in install.load_manifest() if c["id"] == "wiki-full"]
        with mock.patch.object(install.shutil, "disk_usage", return_value=mock.Mock(free=30e9)):
            with self.assertRaisesRegex(install.InstallError, "53,191 MB needed, 30,000 MB free"):
                install.check_space(settings, full)
        output = io.StringIO()
        with mock.patch.object(install.shutil, "disk_usage", return_value=mock.Mock(free=90e9)):
            with contextlib.redirect_stdout(output):
                install.check_space(settings, full)
        self.assertIn("To download: 52,691 MB", output.getvalue())


class LauncherTest(unittest.TestCase):
    """The command, the menu entry and the icon, in a home folder made for the test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": os.environ["PATH"]}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.command = self.home / ".local/bin" / APP_SLUG
        self.entry = self.home / ".local/share/applications" / f"{APP_SLUG}.desktop"
        self.theme = self.home / ".local/share/icons/hicolor"
        self.icons = [self.theme / "scalable/apps" / f"{APP_SLUG}.svg"]
        self.icons += [self.theme / f"{size}x{size}/apps" / f"{APP_SLUG}.png" for size in install.ICON_SIZES]

    def run_installer(self, *arguments):
        output = io.StringIO()
        with (
            mock.patch.object(install, "check_system"),
            mock.patch.object(install, "check_space"),
            mock.patch.object(install, "is_ready", return_value=True),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(install.main(list(arguments)), 0)
        return output.getvalue()

    def test_checks_explain_how_to_repair_a_missing_installation(self):
        for flag in ("--check", "--check-hermes"):
            with self.subTest(flag):
                result = sp.run(
                    [sys.executable, "-B", "-m", "orbitpat", flag],
                    cwd=install.ROOT,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("Check failed", result.stderr)
                self.assertIn("./install.sh", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_install_adds_the_icon(self):
        self.run_installer()
        lines = self.entry.read_text().splitlines()
        self.assertEqual(lines[0], "[Desktop Entry]")
        self.assertIn(f"Icon={APP_SLUG}", lines)
        self.assertIn(f"StartupWMClass={APP_NAME}", lines, "the task bar matches the window by its class")
        for (source, _), icon in zip(install.icon_files(self.theme), self.icons, strict=True):
            self.assertEqual(icon.read_bytes(), source.read_bytes())

    def test_installing_again_adds_the_icon_to_an_older_install(self):
        self.command.parent.mkdir(parents=True)
        self.command.write_text(f"#!/bin/sh\n{install.MARKER}\n")
        self.entry.parent.mkdir(parents=True)
        self.entry.write_text(f"[Desktop Entry]\n{install.MARKER}\nType=Application\nName={APP_NAME}\n")
        self.icons[0].parent.mkdir(parents=True)
        self.icons[0].write_text("an older drawing")
        for _ in range(2):
            self.run_installer()
            self.assertEqual(self.entry.read_text().count(f"Icon={APP_SLUG}\n"), 1)
            self.assertIn("<svg", self.icons[0].read_text())

    def test_no_launcher_adds_no_icon(self):
        self.run_installer("--no-launcher")
        self.assertFalse(self.theme.exists())

    def test_uninstall_removes_what_the_installer_added(self):
        self.run_installer()
        data = config.default_data_dir()
        other = self.theme / "scalable/apps/other.svg"
        other.write_text("<svg/>")
        output = self.run_installer("--uninstall")
        for path in (self.command, self.entry, *self.icons):
            self.assertFalse(path.exists(), path)
        self.assertTrue(other.is_file(), "icons of other programs stay")
        self.assertTrue(data.is_dir(), "the models stay")
        self.assertIn(str(data), output)
        self.run_installer("--uninstall")  # Nothing left to remove is not an error.

    def test_uninstall_keeps_a_command_it_did_not_make(self):
        self.command.parent.mkdir(parents=True)
        self.command.write_text("#!/bin/sh\necho mine\n")
        self.assertIn("Kept", self.run_installer("--uninstall"))
        self.assertTrue(self.command.is_file())

    def test_the_icon_is_one_drawing_with_nothing_from_outside(self):
        drawing = (install.ICONS / f"{APP_SLUG}.svg").read_text()
        self.assertIn('viewBox="0 0 256 256"', drawing)
        for word in ("<text", "<image", "font", "http://", "https://", "url(http"):
            self.assertNotIn(word, drawing.replace('xmlns="http://www.w3.org/2000/svg"', ""))
        for size in install.ICON_SIZES:
            data = (install.ICONS / f"{APP_SLUG}-{size}.png").read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))

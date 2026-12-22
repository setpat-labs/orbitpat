import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import APP_SLUG, ENV_PREFIX, config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        clean = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        patch = mock.patch.dict(os.environ, clean, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, text):
        path = self.home / ".config" / APP_SLUG / "config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_defaults_follow_xdg(self):
        settings = config.load()
        self.assertEqual(settings.data_dir, self.home / ".local/share" / APP_SLUG)
        self.assertEqual((settings.backend, settings.voice, settings.threads), ("auto", "joe", 4))
        self.assertEqual(settings.model_path("quick"), settings.data_dir / "models/quick.gguf")
        self.assertIsNone(settings.model_path("creative"), "Creative is off until a model is chosen")
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/data", "XDG_CONFIG_HOME": "relative"}):
            self.assertEqual(config.load().data_dir, Path("/data") / APP_SLUG)
            self.assertEqual(config.default_config_file().parent, self.home / ".config" / APP_SLUG)

    def test_environment_overrides_the_file(self):
        self.write('threads = 2\nvoice = "alba"\n[models]\ndeep = "/models/big.gguf"\ncreative = "c.gguf"\n')
        settings = config.load()
        self.assertEqual((settings.threads, settings.voice), (2, "alba"))
        self.assertEqual(settings.model_path("deep"), Path("/models/big.gguf"))
        self.assertEqual(settings.model_path("creative"), settings.data_dir / "models/c.gguf")
        overrides = {"THREADS": "6", "BACKEND": "llama", "DATA_DIR": "~/elsewhere", "MODEL_CREATIVE": ""}
        with mock.patch.dict(os.environ, {ENV_PREFIX + k: v for k, v in overrides.items()}):
            settings = config.load()
        self.assertEqual((settings.threads, settings.voice, settings.backend), (6, "alba", "llama"))
        self.assertEqual(settings.data_dir, self.home / "elsewhere")
        self.assertIsNone(settings.model_path("creative"))

    def test_the_graphics_chip_needs_the_vulkan_build(self):
        settings = config.load()
        self.assertFalse(settings.gpu)
        self.assertEqual(settings.llama_dir, settings.data_dir / "llama")
        program = settings.data_dir / "llama-vulkan/llama-server"
        program.parent.mkdir(parents=True)
        program.touch()
        (settings.data_dir / ".architecture").write_text(config.architecture() + "\n")
        with mock.patch.object(config, "vulkan_ready", return_value=False):
            self.assertFalse(settings.gpu, "both builds are installed, but there is no chip to use")
            self.assertEqual(settings.llama_dir, settings.data_dir / "llama")
        with mock.patch.object(config, "vulkan_ready", return_value=True):
            self.assertTrue(settings.gpu)
            self.assertEqual(settings.llama_dir, program.parent)
            with mock.patch.dict(os.environ, {ENV_PREFIX + "GPU_LAYERS": "0"}):
                settings = config.load()
            self.assertFalse(settings.gpu)
            self.assertEqual(settings.llama_dir, settings.data_dir / "llama")

    def test_vulkan_needs_a_chip_a_driver_and_the_library(self):
        driver = self.home / "sys/class/drm/renderD128/device/driver"
        parts = [
            self.home / p for p in ("dev/dri/renderD128", "usr/share/vulkan/icd.d/a.json", "usr/lib/libvulkan.so.1")
        ]
        for path in (driver, *parts):
            path.parent.mkdir(parents=True)
        for path in parts:
            self.assertFalse(config.vulkan_ready(self.home), f"without {path.name}")
            path.touch()
        for name, usable in (("amdgpu", True), ("nvidia", False)):
            driver.symlink_to(self.home / name)
            self.assertEqual(config.vulkan_ready(self.home), usable, name)
            driver.unlink()

    def test_wikipedia_can_be_switched_off(self):
        self.assertTrue(config.load().wikipedia)
        self.write("wikipedia = false")
        self.assertFalse(config.load().wikipedia)
        with mock.patch.dict(os.environ, {ENV_PREFIX + "WIKIPEDIA": "true"}):
            self.assertTrue(config.load().wikipedia)

    def test_notes(self):
        self.assertEqual((config.load().notes, config.load().vault), (True, config.default_vault()))
        self.write('notes = false\nvault = "~/Vault"\n')
        self.assertEqual((config.load().notes, config.load().vault), (False, self.home / "Vault"))
        with mock.patch.dict(os.environ, {ENV_PREFIX + "NOTES": "true", ENV_PREFIX + "VAULT": "/notes"}):
            self.assertEqual((config.load().notes, config.load().vault), (True, Path("/notes")))

    def test_full_screen_is_on_unless_switched_off(self):
        self.assertTrue(config.load().fullscreen)
        self.write("fullscreen = false\n")
        self.assertFalse(config.load().fullscreen)

    def test_push_to_talk_is_off_unless_chosen(self):
        self.assertFalse(config.load().push_to_talk)
        self.write("push_to_talk = true\n")
        self.assertTrue(config.load().push_to_talk)
        with mock.patch.dict(os.environ, {ENV_PREFIX + "PUSH_TO_TALK": "false"}):
            self.assertFalse(config.load().push_to_talk)

    def test_parakeet_hears_unless_whisper_is_chosen_or_memory_is_short(self):
        meminfo = self.home / "meminfo"
        meminfo.write_text("MemFree:  1 kB\nMemTotal:       15229588 kB\n")
        self.assertEqual((config.memory_gb(meminfo), config.memory_gb(meminfo.with_name("none"))), (15.229588, None))
        for memory, written, expected in (
            (15.2, "", ("parakeet", False)),
            (None, "", ("parakeet", False)),  # No /proc/meminfo: not Linux, and nothing is known.
            (7.6, "", ("parakeet", False)),
            (5.7, "", ("whisper", True)),
            (5.7, 'recogniser = "parakeet"', ("parakeet", False)),
            (5.7, 'recogniser = "whisper"', ("whisper", False)),
            (15.2, 'recogniser = "whisper"', ("whisper", False)),
        ):
            with (
                self.subTest(memory=memory, written=written),
                mock.patch.object(config, "memory_gb", return_value=memory),
            ):
                self.write(written + "\n")
                settings = config.load()
                self.assertEqual((settings.recogniser, settings.little_memory), expected)
        self.assertEqual(config.Config().hearing()[0], "whisper", "nothing is installed here, and that is no error")

    def test_mistakes_are_reported(self):
        for text in (
            "thread = 4",
            'threads = "many"',
            "threads = 0",
            "gpu_layers = -1",
            'wikipedia = "maybe"',
            'backend = "cloud"',
            'voice = "nobody"',
            'recogniser = "cloud"',
            'skin = "plaid"',
            'data_dir = "relative"',
            'vault = "relative"',
            'notes = "maybe"',
            'remember = "maybe"',
            'push_to_talk = "sometimes"',
            "[models]\nhuge = 'x'",
            "[models]\nquick = ''",
            "not toml",
        ):
            with self.subTest(text):
                self.write(text)
                self.assertRaises(config.ConfigError, config.load)
        with mock.patch.dict(os.environ, {ENV_PREFIX + "CONFIG": "/missing.toml"}):
            self.assertRaises(config.ConfigError, config.load)

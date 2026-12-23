"""The skins: complete, readable, remembered, and drawn by the real window."""

import gc
import os
import tempfile
import tomllib
import unittest
from dataclasses import fields, replace
from itertools import combinations
from pathlib import Path
from tkinter import font
from unittest import mock

from orbitpat import audio, config
from orbitpat.skins import SKINS, Skin
from orbitpat.transcript import Turn
from orbitpat.ui import hands_free

from .fakes import open_window

NOT_COLOURS = {"title", "family", "scale", "radius"}
PARTS = {"stars": 3, "planet": 3, "orbit": 2, "rim": 2, "face": 2, "rays": 2, "trail": 2}


def contrast(a, b):
    """The WCAG contrast ratio of two colours."""

    def luminance(colour):
        parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


LONG = "The sky is blue because the air scatters blue light much more than it scatters red light. " * 6


class SkinTest(unittest.TestCase):
    def test_every_skin_defines_every_key(self):
        for name, skin in SKINS.items():
            self.assertTrue(skin.title and skin.family and skin.scale >= 1 and skin.radius >= 0, name)
            for key in {field.name for field in fields(Skin)} - NOT_COLOURS:
                value = getattr(skin, key)
                with self.subTest(skin=name, key=key):
                    if key == "edge" and not value:
                        continue
                    colours = value if key in PARTS else (value,)
                    self.assertEqual(len(colours), PARTS.get(key, 1))
                    for colour in colours:
                        self.assertRegex(colour, r"^#[0-9a-f]{6}$")

    def test_text_is_readable(self):
        for name, skin in SKINS.items():
            least = 7 if name == "contrast" else 4.5
            pairs = [(colour, skin.bg) for colour in (skin.text, skin.body, skin.dim, skin.accent)]
            pairs += [(skin.button_text, skin.button), (skin.primary_text, skin.accent)]
            pairs += [(skin.text, skin.menu), (skin.dim, skin.menu), (skin.bg, skin.accent)]
            pairs += [(colour, skin.surface) for colour in (skin.text, skin.body, skin.dim, skin.accent)]
            pairs += [(skin.text, skin.raised), (skin.accent, skin.raised)]
            for pair in pairs:
                with self.subTest(skin=name, pair=pair):
                    self.assertGreaterEqual(contrast(*pair), least)


class SaveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "orbitpat/config.toml"

    def test_the_rest_of_the_file_stays(self):
        config.save_skin(self.file, "night")
        self.assertEqual(self.file.read_text(), 'skin = "night"\n')
        for before, after in (
            ("# mine\nthreads = 2 # two\n[labels]\nquick = 'Q'\n", None),
            ("threads = 2\nskin = 'night'  # dark\n", 'threads = 2\nskin = "paper"  # dark\n'),
            ('# skin = "orbit"\r\nthreads = 2', None),
        ):
            self.file.write_bytes(before.encode())
            self.file.chmod(0o640)
            config.save_skin(self.file, "paper")
            self.assertEqual(self.file.read_bytes().decode(), after or 'skin = "paper"\n' + before)
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o640)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file], "no temporary file stays behind")

    def test_a_linked_file_stays_a_link(self):
        real = self.file.parent.parent / "real.toml"
        real.write_text("threads = 2\n")
        self.file.parent.mkdir()
        self.file.symlink_to(real)
        config.save_skin(self.file, "paper")
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(tomllib.loads(real.read_text()), {"threads": 2, "skin": "paper"})

    def test_an_unusual_file_is_left_alone(self):
        for text in ('"skin" = "night"\n', "not toml"):
            self.file.parent.mkdir(exist_ok=True)
            self.file.write_text(text)
            self.assertRaises(ValueError, config.save_skin, self.file, "paper")
            self.assertEqual(self.file.read_text(), text)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display, use tests/run.sh")
class SkinWindowTest(unittest.TestCase):
    def test_a_switch_is_saved_the_same_way(self):
        self.file.write_text('remember = true  # facts\nskin = "night"\n')
        config.save_setting(self.file, "remember", False)
        self.assertEqual(self.file.read_text(), 'remember = false  # facts\nskin = "night"\n')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(gc.collect)  # Frees the closed windows in this thread. Tcl aborts if another one does.
        self.file = Path(folder.name) / "config.toml"
        self.file.write_text(f'data_dir = "{folder.name}"\n[models]\ncreative = "mine.gguf"\n')

    def open(self, **extra):
        enough = mock.patch.object(config, "memory_gb", return_value=16)  # Less changes the defaults.
        with enough, mock.patch.dict(os.environ, {"ORBITPAT_CONFIG": str(self.file), **extra}):
            app = open_window(config.load())
        app.refresh()
        app.root.update()
        return app

    def check_drawing(self, app, skin):
        """Every text is inside the window, on its button, and clear of the others."""
        cv = app.cv
        cv.update_idletasks()
        app.update_view()
        self.assertEqual(cv.cget("bg"), skin.bg)
        self.assertEqual(font.Font(font=skin.font(16)).actual("family"), skin.family)
        boxes = {}
        for item in cv.find_all():
            if cv.type(item) == "text" and cv.itemcget(item, "text") and cv.itemcget(item, "state") != "hidden":
                boxes[cv.itemcget(item, "text")] = cv.box(item)
        words = app.words_view
        if cv.itemcget(words.window, "state") != "hidden":
            boxes["the answer"] = cv.box(words.window)
            for item in words.view.find_withtag("answer"):
                left, _, right, _ = words.view.bbox(item)
                self.assertTrue(0 <= left and right <= 1000 * cv.k, "the answer must fit")
        for button in cv.buttons:
            if button.visible:
                left, top, right, bottom = button.frame
                title = cv.box(f"{button.tag}&&title")
                self.assertTrue(left + 6 < title[0] and title[2] < right - 6, button.text)
                boxes[f"[{button.text}]"] = (
                    (left - 8, top - 8, right + 8, bottom + 8) if button.focused else button.frame
                )
                boxes.pop(button.text, None)
        boxes.pop("A", None), boxes.pop("Enter", None)  # They are on a button.
        for name, (left, top, right, bottom) in boxes.items():
            self.assertTrue(0 <= left and right <= 1280 and 0 <= top and bottom <= 800, name)
        for (one, a), (other, b) in combinations(boxes.items(), 2):
            slack = 0.08 * min(a[3] - a[1], b[3] - b[1])  # The empty space above and below the letters.
            apart = a[2] <= b[0] or b[2] <= a[0] or a[3] - slack <= b[1] + slack or b[3] - slack <= a[1] + slack
            self.assertTrue(apart, f"{one!r} {a} and {other!r} {b}")

    def test_the_window_starts_in_every_skin(self):
        self.check_every_skin()

    def test_every_skin_fits_with_larger_text(self):
        # In case the size of a font cannot be measured, see scene.true_size().
        larger = {name: replace(skin, scale=skin.scale * 1.5) for name, skin in SKINS.items()}
        with mock.patch.dict(SKINS, larger):
            self.check_every_skin()

    def check_every_skin(self):
        for name, skin in SKINS.items():
            with self.subTest(skin=name):
                app = self.open(ORBITPAT_SKIN=name)
                try:
                    self.check_drawing(app, skin)
                    for words, answer in (("Why?", "It is red."), (LONG, LONG)):
                        app.words = words
                        app._offer([answer[:100]])
                        app.turns = [Turn(words, "Hermes  •  Deep", True, answer, f"Note “{LONG}”")]
                        for state in ("recording", "thinking", "playing", "review", "done", "error", "idle"):
                            for app.auto in (False, True):
                                app.talked, app.fixed = app.auto, app.turns[0]
                                app.turns[0].sample = state == "thinking"
                                app.show(state, "", "word " * 20)
                                app.scene.tick(state, [0.9] * 60, app.scene.last_tick, 0.5)
                                self.check_drawing(app, skin)
                        app.auto = False
                    app.turns = []
                    app._offer([])
                    for title, text in (hands_free.SILENT[:2], hands_free.BROKEN[:2], audio.mic_trouble("")):
                        app.show("error", title, text)
                        self.check_drawing(app, skin)
                    app.set_mode("creative")
                    self.check_drawing(app, skin)
                    self.check_test(app, skin)
                    self.check_settings(app, skin)
                finally:
                    app.close()

    def check_test(self, app, skin):
        """Every screen of the sound and microphone test."""
        with mock.patch.object(app.speech_engine, "voice", return_value=b""):
            for app.muted in (lambda: True, lambda: False):
                app.audio_check(first=True)
                self.check_drawing(app, skin)
                app.end_check()
        app.audio_check(first=True)
        app.check_event("test_played", None)
        self.check_drawing(app, skin)
        for stop in range(3):  # The step with the track, at each of its stops.
            app.check_heard("What is the capital of China?")
            app.choose_personality(stop)
            self.check_drawing(app, skin)
        app.check_event("fail", "test_voice")
        self.check_drawing(app, skin)
        app.check_microphone()
        self.check_drawing(app, skin)
        for state, view in (("recording", ("", "")), ("hearing", ("", "")), ("error", audio.mic_trouble(""))):
            app.show(state, *view)
            self.check_drawing(app, skin)
        for words in ("What is the capital of China?", LONG):
            app.check_heard(words)
            self.check_drawing(app, skin)
        app.first = False
        app.leave_check()
        app.leave_page()

    def check_settings(self, app, skin):
        """Every row of every page, also in the state where most of it cannot be changed."""
        for mode in ("creative", "hermes"):
            app.set_mode(mode)
            for page in ("settings", "advanced", "clear"):
                app.open_settings(page)
                for row in range(len(app.rows())):
                    app.choose_row(row)
                    self.check_drawing(app, skin)
            app.close_settings()

    def test_a_choice_applies_at_once_and_is_remembered(self):
        app = self.open()
        self.addCleanup(app.close)
        app.words = "What is the capital of China?"
        app.show("review", "You asked", app.words)
        fixed = "!bars&&!glow"  # These are drawn anew in every frame.
        items = len(app.cv.find_withtag(fixed))
        for name in (*SKINS, "terminal"):
            app.select_skin(name)
            self.check_drawing(app, SKINS[name])
        self.assertEqual((app.state, app.view[1]), ("review", app.words))
        self.assertEqual(len(app.cv.find_withtag(fixed)), items, "nothing of the old skin stays")
        with mock.patch.dict(os.environ, {"ORBITPAT_CONFIG": str(self.file)}):
            self.assertEqual(config.load().skin, "terminal")
        app.show("thinking", "On it.", "")
        app.select_skin("paper")
        self.assertEqual(app.skin_name, "terminal", "the skin cannot change during a request")

    def test_a_failed_save_is_shown(self):
        app = self.open()
        self.addCleanup(app.close)
        with mock.patch("orbitpat.ui.settings.save_skin", side_effect=PermissionError):
            app.select_skin("paper")
        self.assertEqual(app.skin_name, "paper")
        self.assertIn("could not be saved", app.cv.itemcget(app.topline, "text"))


if __name__ == "__main__":
    unittest.main()

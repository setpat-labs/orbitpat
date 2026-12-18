"""The skins: complete, readable, remembered, and drawn by the real window."""

import gc
import os
import tempfile
import tomllib
import unittest
from dataclasses import fields, replace
from pathlib import Path
from tkinter import font
from unittest import mock

from orbitpat import config, ui
from orbitpat.skins import SKINS, Skin
from orbitpat.transcript import Turn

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


TEXTS = ("badge", "status", "hint", "topline")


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
        with mock.patch.dict(os.environ, {"ORBITPAT_CONFIG": str(self.file), **extra}):
            app = ui.App(config.load())
        app.muted = lambda: False
        app.refresh()
        app.root.update()
        return app

    def check_drawing(self, app, skin):
        cv, box = app.cv, app.cv.bbox
        self.assertEqual(cv.cget("bg"), skin.bg)
        self.assertEqual(font.Font(font=skin.font(16)).actual("family"), skin.family)
        for button in cv.buttons:
            if cv.itemcget(button.box, "state") == "hidden":
                continue
            title, frame = box(button.title), box(button.box)
            margins = (title[0] - frame[0], frame[2] - title[2])
            self.assertGreaterEqual(min(margins), 6, cv.itemcget(button.title, "text"))
        places = {name: box(getattr(app, name)) for name in TEXTS if cv.itemcget(getattr(app, name), "text")}
        for name, place in places.items():
            self.assertTrue(0 <= place[0] and place[2] <= 1154, name)
        if "topline" in places:
            self.assertLess(places["topline"][3], app.left.frame[1], "the advice must stay above the buttons")
            self.assertGreater(places["topline"][1], app.chat.frame[3] - 4, "and below the conversation")
        view = app.chat.view
        self.assertEqual(view.cget("bg"), skin.surface)
        for item in view.find_all():
            left, _, right, _ = view.bbox(item)
            self.assertTrue(-4 <= left and right <= app.chat.w + 4, "the words must fit in the panel")
        if cv.itemcget(app.route_button.box, "state") != "hidden":
            self.assertLess(places["badge"][2] + 6, box(app.route_button.box)[0])
        wordmark = next(
            item for item in cv.find_all() if cv.type(item) == "text" and cv.itemcget(item, "text") == "orbit."
        )
        self.assertLess(box(wordmark)[2] + 6, box(app.tabs["hermes"].box)[0])

    def test_the_window_starts_in_every_skin(self):
        self.check_every_skin()

    def test_every_skin_fits_with_a_larger_font_dpi(self):
        # The Steam Deck desktop draws text a third larger than asked. Go a little beyond that.
        larger = {name: replace(skin, scale=skin.scale * 1.5) for name, skin in SKINS.items()}
        with mock.patch.dict(SKINS, larger):
            self.check_every_skin()

    def check_every_skin(self):
        for name, skin in SKINS.items():
            with self.subTest(skin=name):
                app = self.open(ORBITPAT_SKIN=name)
                try:
                    self.check_drawing(app, skin)
                    for state in ("recording", "thinking", "playing", "review", "done"):
                        app.words = "word " * 50
                        app.turns = [Turn(app.words, "Hermes", True, app.words, "Note “" + app.words + "”")]
                        app.show(state, "Title", "word " * 50)
                        app.scene.tick(state, [0.9] * 60, app.scene.last_tick, 0.5)
                        self.check_drawing(app, skin)
                    app.set_mode("creative")
                    self.check_drawing(app, skin)
                    app.toggle_auto()
                    self.check_drawing(app, skin)
                    app.audio_check()
                    self.check_drawing(app, skin)
                finally:
                    app.close()

    def test_a_choice_applies_at_once_and_is_remembered(self):
        app = self.open()
        self.addCleanup(app.close)
        app.words = "What is the capital of China?"
        app.show("review", "You asked", app.words)
        fixed = "!bars&&!glow"  # The rest is drawn anew in every frame.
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
        with mock.patch("orbitpat.ui.menus.save_skin", side_effect=PermissionError):
            app.select_skin("paper")
        self.assertEqual(app.skin_name, "paper")
        self.assertIn("could not be saved", app.cv.itemcget(app.topline, "text"))

    def test_the_menu_opens_clear_of_the_pointer(self):
        app = self.open()
        self.addCleanup(app.close)
        left, top, right, bottom = app.menu_button.frame
        # Where the pointer is when somebody opens the Menu. A line can make the Menu wide: "Hears with".
        app.cv.event_generate("<Motion>", warp=True, x=(left + right) // 2, y=(top + bottom) // 2)
        app.root.update()
        app.open_menu()
        app.root.update()
        self.assertGreater(app.menu.winfo_reqwidth(), 300, "wide enough to reach the middle of a small screen")
        menu = app.skin_menu
        self.assertEqual(menu.index("end"), len(SKINS) - 1)
        self.assertTrue(menu.entrycget(0, "accelerator"))
        self.assertGreaterEqual(app.menu.winfo_rooty() - app.root.winfo_rooty(), app.menu_button.frame[3])
        self.assertIsNone(app.menu.index("active"), "letting go of the button must not choose anything")
        app.menu.unpost()


if __name__ == "__main__":
    unittest.main()

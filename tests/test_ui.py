"""The real window on a virtual screen, with stand-ins for the models and the sound system."""

import gc
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import SCREEN_NAME, config, context, processes, ui
from orbitpat.config import Config
from orbitpat.skins import SKINS

TURNS = (
    ("fast", "What is the capital of China?"),
    ("fast", "What city did you just name?"),
    ("balanced", "Explain why the sky is blue."),
    ("deep", "Compare solar and wind power for a remote island."),
    ("deep", "Why?"),
    ("balanced", "Describe a sunset."),
    ("fast", "What is seven plus five?"),
)
TAB_OF = {"fast": "QUICK", "balanced": "EVERYDAY", "deep": "DEEP"}


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display, use tests/run.sh")
class WindowTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.addCleanup(self.forget_window)
        self.open(Config(data_dir=self.data, vault=self.data / "vault"))

    def forget_window(self):
        """Frees the closed window here. Tcl aborts if Python does it later, in the thread of another test."""
        self.app = None
        gc.collect()

    def open(self, config):
        app = self.app = ui.App(config)
        self.addCleanup(app.close)
        app.muted = lambda: False
        app.mic_status = lambda: ("microphone", "")
        app.speech = False
        self.asked = []

        def reply(words, history, tier):
            self.asked.append((words, history, tier))
            return f"Synthetic turn {len(self.asked)}"

        app.hermes_reply = reply

        def ask_model(slot, question, temperature):
            app.ask_question = question
            return f"{slot} {temperature} {question}"

        app.ask_model = ask_model
        app.root.geometry("1184x680+0+0")
        app.root.focus_force()
        app.refresh()
        app.root.update()

    def wait_for(self, condition, what, seconds=20):
        """Runs the window until the condition holds. The deadline is only a safety net."""
        deadline = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out waiting for {what}. State {self.app.state}, title {self.text('heading')!r}")
            self.app.root.update()
            time.sleep(0.005)

    def text(self, name):
        return self.app.cv.itemcget(getattr(self.app, name), "text")

    def review(self, words):
        self.app.words = words
        self.app.show("review", "You asked", words)
        self.app.root.update()
        self.assertLess(self.app.cv.bbox(self.app.badge)[2], 927, "the badge must not reach the model menu")

    def ask(self, words):
        self.review(words)
        self.app.ask()
        self.wait_for(lambda: self.app.state == "done", "the reply")

    @mock.patch.object(config, "vulkan_ready", return_value=True)
    def test_auto_skips_the_smallest_model_on_the_graphics_chip(self, _):
        for name in ("models/everyday.gguf", "llama-vulkan/llama-server"):
            (self.data / name).parent.mkdir()
            (self.data / name).touch()
        self.ask("What is the capital of China?")
        self.app.clear()
        self.app.set_policy("fast")
        self.ask("What is the capital of China?")
        self.assertEqual([tier for _, _, tier in self.asked], ["balanced", "fast"], "a manual choice is kept")

    def test_eleven_hermes_turns(self):
        app = self.app
        for i, (tier, words) in enumerate(TURNS):
            self.review(words)
            self.assertIn(TAB_OF[tier], self.text("badge"), words)
            app.ask()
            app.set_policy("deep")
            self.assertEqual(app.policy, "auto", "the model cannot change while Hermes is busy")
            self.wait_for(lambda: app.state == "done", "the reply")
            self.assertEqual(app.last_tier, tier)
            history = self.asked[-1][1]
            self.assertEqual((len(history), len(app.history)), (min(8, 2 * i), min(8, 2 * i + 2)))
            if i:
                self.assertEqual(history[-1]["content"], f"Synthetic turn {i}")
        for choice in ("fast", "balanced", "deep", "auto"):
            self.review("What is the capital of China?")
            app.set_policy(choice)
            app.ask()
            self.wait_for(lambda: app.state == "done", "the reply")
            self.assertEqual(self.asked[-1][2], "fast" if choice == "auto" else choice)
            self.assertEqual(len(self.asked[-1][1]), 8)
        self.assertEqual(len(self.asked), 11)
        app.reset_chat()
        self.assertFalse(app.history or app.last_tier)

    def test_missing_model_falls_back_to_everyday(self):
        (self.data / "models").mkdir()
        (self.data / "models/everyday.gguf").touch()
        self.ask("What is the capital of China?")
        self.assertEqual(self.asked[-1][2], "balanced")

    def test_ask_once_keeps_no_memory(self):
        app = self.app
        app.set_mode("quick")
        self.ask("How many moons does Mars have?")
        self.assertTrue(app.response.startswith("quick 0.0 How many moons does Mars have? Reply briefly"))
        self.assertFalse(app.history or self.asked)

    def test_model_menu_only_shows_in_hermes(self):
        app = self.app

        def menu_state():
            return app.cv.itemcget(app.route_button.box, "state")

        app.set_mode("quick")
        self.assertEqual(menu_state(), "hidden")
        app.set_mode("hermes")
        self.assertEqual(menu_state(), "normal")
        app.audio_check()
        self.assertEqual(menu_state(), "hidden")
        app.audio_check()
        self.assertEqual(menu_state(), "normal")

    def test_model_button_uses_the_tab_names(self):
        app = self.app
        for choice, name in (("fast", "Quick"), ("balanced", "Everyday"), ("deep", "Deep"), ("auto", "Auto")):
            app.set_policy(choice)
            self.assertEqual(app.cv.itemcget(app.route_button.title, "text"), f"Model: {name} ▾")
            title, box = app.cv.bbox(app.route_button.title), app.cv.bbox(app.route_button.box)
            self.assertTrue(box[0] < title[0] and title[2] < box[2], "the name must fit on the button")

    def test_audio_check_never_reaches_a_model(self):
        app = self.app
        app.audio_check()
        app.handle("heard", "What is the capital of China?")
        self.assertEqual((self.text("heading"), app.words), ("I heard", ""))
        app.audio_check()
        self.assertFalse(self.asked or app.history)

    def test_hands_free_turn_and_spoken_stop(self):
        app = self.app
        app.auto, app.auto_started = True, time.monotonic()
        app.set_policy("deep")
        self.assertEqual(app.policy, "auto")
        app.auto_event("heard", "What is the capital of China?")
        self.wait_for(lambda: app.last_tier == "fast" and app.state == "done", "the hands-free reply")
        app.auto_event("heard", "Stop listening.")
        self.assertEqual((app.auto, app.state), (False, "idle"))

    def test_late_results_are_dropped(self):
        app = self.app
        self.review("What is the capital of China?")
        app.ask()
        app.state = "idle"
        app.clear()
        self.wait_for(lambda: self.asked, "the model call")
        app.events.put((app.turn, "fail", "marker"))
        self.wait_for(lambda: app.state == "error", "the marker")
        self.assertFalse(app.history or app.response)

    def test_start_auto_explains_hermes(self):
        app = self.app
        app.set_mode("deep")
        self.assertEqual(self.text("auto_hint"), "Auto works in Hermes")
        self.assertTrue(self.text("badge").startswith("ASK ONCE"))
        self.assertIn("No memory", self.text("footnote"))
        app.toggle_auto()
        self.assertFalse(app.auto)
        self.assertEqual(self.text("heading"), "Start Auto needs Hermes")
        app.set_mode("hermes")
        self.assertEqual(self.text("auto_hint"), "")

    def test_creative_is_optional_and_tabs_fit(self):
        self.assertNotIn("creative", self.app.tabs)
        self.check_layout()
        self.app.root.withdraw()
        self.open(Config(data_dir=self.data, models={"creative": "mine.gguf"}))
        self.assertIn("creative", self.app.tabs)
        self.check_layout()
        self.app.set_mode("creative")
        self.ask("Tell me a story.")
        self.assertTrue(self.app.response.startswith("creative 0.6"))

    def check_layout(self):
        box = self.app.cv.bbox
        for tab in self.app.tabs.values():
            self.assertLessEqual(box(tab.box)[2], 1150)
            self.assertLessEqual(box(tab.title)[2], box(tab.box)[2])
        self.assertLessEqual(box(self.app.group_hermes)[2] + 12, box(self.app.group_once)[0])

    def test_log_has_steps_and_errors_but_no_words(self):
        app, path = self.app, self.data / "log"
        processes.open_log(path)
        self.addCleanup(setattr, processes, "log_file", None)
        self.addCleanup(processes.log_file.close)
        self.ask("What is the capital of China?")

        def broken(words, history, tier):
            raise RuntimeError("exit 127")

        app.hermes_reply = broken
        self.review("What is the capital of Brazil?")
        app.ask()
        self.wait_for(lambda: app.state == "error", "the failure")
        log = path.read_text()
        for expected in (
            "asking Hermes with Qwen 0.8B",
            "thinking: ",
            "done: ",
            "answer failed: RuntimeError: exit 127",
        ):
            self.assertIn(expected, log)
        self.assertNotIn("capital", log)
        self.assertNotIn("Synthetic", log)

    def test_notes_reach_hermes_but_not_the_chat(self):
        app = self.app
        app.sources[:] = [lambda words: [context.Snippet("Note", "Lockers", "Mine is 42.")]]
        self.ask("What is my locker number?")
        self.assertIn("Mine is 42.", self.asked[-1][0])
        self.assertEqual(app.history[0]["content"], "What is my locker number?")
        self.assertEqual(self.text("topline"), "Looked at: Note “Lockers”")
        app.set_mode("quick")
        self.ask("What is my locker number?")
        self.assertNotIn("42", app.response)
        self.assertNotIn("Looked at", self.text("topline"))

    def test_saving_a_note_needs_no_model(self):
        app, saved = self.app, []
        app.notes.save = lambda text: saved.append(text) or "2026-12-17"
        self.review("Remember that my locker is 42")
        self.assertIn("YOUR NOTES", self.text("badge"))
        self.assertEqual(app.cv.itemcget(app.left.title, "text"), "Save note")
        app.ask()
        self.wait_for(lambda: app.state == "done", "the saved note")
        self.assertEqual((saved, self.asked), (["my locker is 42"], []))

        def broken(text):
            raise OSError("read-only")

        app.notes.save = broken
        self.review("Remember that my locker is 43")
        app.ask()
        self.wait_for(lambda: app.state == "error", "the failure")
        self.assertEqual(self.text("heading"), "The note was not saved")
        app.auto, app.auto_started = True, time.monotonic()
        app.auto_event("heard", "Remember that my locker is 44")
        self.wait_for(lambda: not app.auto, "the end of Auto")
        self.assertEqual(self.text("heading"), "The note was not saved")
        app.toggle_notes()
        self.ask("Remember that my locker is 45")
        self.assertEqual(self.asked[-1][0], "Remember that my locker is 45", "with notes off, Hermes gets the words")

    def test_notes_are_in_the_model_menu(self):
        app = self.app
        for on in (True, False):
            app.choose_policy()
            menu = app.policy_menu
            last = menu.index("end")
            self.assertEqual(menu.entrycget(last - 1, "label").startswith("✓"), on)
            self.assertIn("vault", menu.entrycget(last, "label"))
            menu.unpost()
            menu.invoke(last - 1)
            self.assertEqual(app.notes.on, not on)

    def test_name_is_on_screen(self):
        self.assertTrue(self.app.root.title().startswith(SCREEN_NAME))

    def test_wikipedia_text_is_credited_and_stays_out_of_the_chat(self):
        app = self.app
        source = "Wikipedia (CC BY-SA 4.0)"

        def facts(words):
            return [context.Snippet(source, title, "Two moons.") for title in ("Mars", "Moon")]

        app.sources[:] = app.once_sources[:] = [facts]
        credit = f"Looked at: {source} “Mars”, “Moon”"
        self.ask("How many moons does Mars have?")
        self.assertIn("Two moons.", self.asked[-1][0])
        self.assertEqual(app.history[0]["content"], "How many moons does Mars have?")
        self.assertEqual(self.text("topline"), credit)
        app.set_mode("quick")
        self.ask("Look up Mars")
        self.assertIn("Two moons.", app.ask_question)
        self.assertIn("Question: Tell me about Mars", app.ask_question)
        self.assertEqual(self.text("topline"), credit)
        app.set_mode("hermes")
        app.auto, app.auto_started = True, time.monotonic()
        app.auto_event("heard", "How many moons does Mars have?")
        self.wait_for(lambda: app.state == "done", "the hands-free reply")
        self.assertEqual(self.text("topline"), credit, "hands-free answers are credited too")
        app.stop_auto()
        app.sources[:] = []
        self.ask("Hello there")
        self.assertNotIn("Wikipedia", self.text("topline"))

    def test_long_credits_fit_in_every_skin(self):
        app = self.app
        wikipedia = "Wikipedia (CC BY-SA 4.0)"
        long = "A very long title that goes on and on {} " * 3
        app.sources[:] = [
            lambda words: [context.Snippet("Note", long.format(*"abc"), "x"), context.Snippet("Note", "B" * 60, "x")],
            lambda words: [context.Snippet(wikipedia, long.format(*"def"), "x")],
        ]
        self.ask("What is a long title?")
        for skin in SKINS:
            with self.subTest(skin):
                app.select_skin(skin)
                self.assertIn(wikipedia, self.text("topline").replace("\n", " "))
                left, top, right, bottom = app.cv.bbox(app.topline)
                self.assertLessEqual(right, 1150)
                self.assertGreaterEqual(top, 467, "the credit must stay below the answer")
                self.assertLess(bottom, 525, "the credit must stay above the buttons")

    def test_a_failed_search_does_not_stop_the_answer(self):
        def broken(words):
            raise RuntimeError("exit 1")

        self.app.sources[:] = [broken]
        self.ask("What is Mars?")
        self.assertEqual(self.asked[-1][0], "What is Mars?")

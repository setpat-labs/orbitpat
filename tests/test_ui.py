"""The real window on a virtual screen, with stand-ins for the models and the sound system."""

import base64
import dataclasses
import gc
import json
import os
import queue
import signal
import sqlite3
import subprocess as sp
import sys
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from orbitpat import APP_NAME, SCREEN_NAME, agent, alerts, audio, config, context, follow, processes, scene, speech, ui
from orbitpat.config import Config, load
from orbitpat.notes import Unconfirmed, facts
from orbitpat.skins import SKINS

from .fakes import clip, fake_mic, fake_paplay, open_window
from .test_places import map_file
from .test_sandbox import bubblewrap_works
from .test_session import stand_in

TURNS = (
    ("fast", "What is the capital of China?"),
    ("fast", "What city did you just name?"),
    ("balanced", "Explain why the sky is blue."),
    ("deep", "Compare solar and wind power for a remote island."),
    ("deep", "Why?"),
    ("balanced", "Describe a sunset."),
    ("fast", "What is seven plus five?"),
)
NAME_OF = {"fast": "Quick", "balanced": "Everyday", "deep": "Deep"}


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display, use tests/run.sh")
class WindowTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.broken = []  # Tk only prints what goes wrong in its callbacks.
        self.addCleanup(lambda: self.assertEqual(self.broken, []))
        self.addCleanup(self.forget_window)
        memory = mock.patch.object(config, "memory_gb", return_value=99)  # Whatever this computer has free.
        memory.start()
        self.addCleanup(memory.stop)
        self.open(Config(data_dir=self.data, vault=self.data / "vault"))

    def forget_window(self):
        """Frees the closed window here. Tcl aborts if Python does it later, in the thread of another test."""
        self.app = None
        gc.collect()

    def open(self, config):
        app = self.app = open_window(config)
        self.windows = [*getattr(self, "windows", []), app]
        self.addCleanup(self.close_windows)
        app.root.report_callback_exception = lambda kind, error, trace: self.broken.append(repr(error))
        app.speech = False
        self.asked = []

        def reply(words, history, tier, on_part=None, wanted=None):
            self.asked.append((words, history, tier))
            return f"Synthetic turn {len(self.asked)}"

        app.hermes_reply = reply

        def ask_model(slot, question, temperature, on_part=None, wanted=None):
            app.ask_question = question
            return f"{slot} {temperature} {question}"

        app.ask_model = ask_model
        app.root.geometry("1184x680+0+0")
        app.root.focus_force()
        app.refresh()
        self.settle()

    def settle(self):
        """Waits until the window has its size, and everything is drawn for it."""
        app = self.app
        self.wait_for(lambda: app.size == (app.cv.winfo_width(), app.cv.winfo_height()) != (1, 1), "the size")

    def wait_for(self, condition, what, seconds=20):
        """Runs the window until the condition holds. The deadline is only a safety net."""
        deadline = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out waiting for {what}. State {self.app.state}, title {self.app.view[0]!r}")
            self.app.root.update()
            time.sleep(0.005)

    def run_for(self, seconds):
        end = time.monotonic() + seconds
        self.wait_for(lambda: time.monotonic() >= end, "a pause")

    def line(self):
        """The line at the bottom."""
        return self.app.cv.itemcget(self.app.topline, "text")

    def pill(self):
        """What the screen says about the microphone."""
        (text,) = [item for item in self.app.cv.find_withtag("mic") if self.app.cv.type(item) == "text"]
        return self.app.cv.itemcget(text, "text")

    def seen(self):
        """All words on the main screen, the buttons and hints included."""
        app, words = self.app, []
        app.update_view()
        for cv in (app.cv, app.words_view.view):
            words += [cv.itemcget(item, "text") for item in cv.find_all() if cv.type(item) == "text"]
        return " ".join(" ".join(words).split())

    def credit(self):
        """The sources below the last answer on screen."""
        view = self.app.chat.view
        last = view.find_withtag("!fade")[-1]
        credit = view.itemcget(last, "text") if "found" in view.gettags(last) else ""
        if not self.app.reading:
            self.assertEqual("Looked at: " in self.seen(), bool(credit), "also on the main screen")
        return credit

    def review(self, words):
        self.app.words = words
        self.app.show("review", "You asked", words)
        self.app.root.update()
        if not self.app.reading:  # The earlier chat covers the main screen.
            self.assertIn(words[:20], self.seen())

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
            app.ask()
            app.set_policy("deep")
            self.assertEqual(app.policy, "auto", "the model cannot change while Hermes is busy")
            self.wait_for(lambda: app.state == "done", "the reply")
            self.assertEqual(app.last_tier, tier)
            self.assertEqual(app.turns[-1].speaker, f"Hermes  •  {NAME_OF[tier]}")
            history = self.asked[-1][1]
            self.assertEqual((len(history), len(app.history)), (2 * i, 2 * i + 2))
            if i:
                self.assertEqual(history[-1]["content"], f"Synthetic turn {i}")
        for choice in ("fast", "balanced", "deep", "auto"):
            self.review("What is the capital of China?")
            app.set_policy(choice)
            app.ask()
            self.wait_for(lambda: app.state == "done", "the reply")
            self.assertEqual(self.asked[-1][2], "fast" if choice == "auto" else choice)
            self.assertTrue(8 <= len(self.asked[-1][1]) <= 24)
        self.assertEqual(len(self.asked), 11)
        app.reset_chat()
        self.assertFalse(app.history or app.last_tier)

    def close_windows(self):
        while self.windows:
            self.windows.pop().close()
        gc.collect()  # Here, and not whenever a thread of the next window happens to do it. See forget_window().

    def reopen(self):
        """Closes the window and starts it again with the same data folder."""
        self.reopen_with(self.app.config)

    def reopen_with(self, config):
        self.close_windows()
        self.open(config)

    def test_the_conversation_survives_a_restart(self):
        self.ask("My dog is called Biscuit.")
        self.ask("Where shall we walk?")
        self.reopen()
        app = self.app
        texts = ["My dog is called Biscuit.", "Synthetic turn 1", "Where shall we walk?", "Synthetic turn 2"]
        self.assertEqual([text for text in self.shown() if "•" not in text], texts)
        self.assertEqual((app.state, app.left.text), ("idle", "Hold to talk"))
        self.ask("What were we talking about yesterday?")
        sent = [message["content"] for message in self.asked[-1][1]]
        self.assertEqual(sent[:4], texts)
        self.assertIn("I remember", sent[-1])

    def test_clear_chat_also_clears_the_saved_one(self):
        self.ask("My dog is called Biscuit.")
        saved = self.data / "conversation.json"
        self.assertIn("Biscuit", saved.read_text())
        self.clear_chat()
        self.assertFalse(saved.exists())
        self.reopen()
        self.assertEqual((self.shown(), self.app.history), ([], ()))
        self.ask("Hello")
        self.assertEqual(self.asked[-1][1], [])
        with mock.patch.object(Path, "unlink", side_effect=PermissionError):
            self.app.reset_chat()
        self.assertEqual(self.app.view[0], "The saved chat was not deleted")

    def test_another_tab_does_not_end_the_conversation(self):
        app = self.app
        self.ask("My dog is called Biscuit.")
        app.set_mode("quick")
        self.assertEqual(self.shown(), [])
        self.ask("How many moons does Mars have?")
        self.assertNotIn("moons", (self.data / "conversation.json").read_text(), "ask once keeps no memory")
        app.set_mode("hermes")
        self.assertIn("My dog is called Biscuit.", self.shown())
        self.assertNotIn("How many moons does Mars have?", self.shown())
        self.assertEqual(len(app.history), 2)

    def test_a_full_disk_is_mentioned(self):
        with mock.patch("orbitpat.transcript.os.replace", side_effect=OSError("disk full")):
            self.ask("Hello")
        self.assertIn("could not be saved", self.line())
        self.assertEqual(self.app.state, "done")

    def test_older_exchanges_are_summed_up_when_nothing_happens(self):
        app, asked = self.app, []
        app.summariser.ready = lambda: True

        def summarise(turn, stopped):
            asked.append((turn.words, stopped))
            return f"The user said: {turn.words}"

        app.summariser.ask = summarise
        for i in range(9):
            self.ask(f"Thing {i}")
        self.assertEqual(asked, [], "not while the conversation goes on")
        with mock.patch.object(ui.recap, "QUIET", 1):
            app.auto = True
            app.show("done", "Hermes", "")
            self.assertNotIn("fold", app.timers, "not in hands-free mode")
            app.auto = False
            app.show("done", "Hermes", "")
            self.wait_for(lambda: len(app.transcript.turns) == 4, "the summary")
        self.assertEqual([words for words, _ in asked], [f"Thing {i}" for i in range(5)])
        self.assertEqual(len([text for text in self.shown() if text.startswith("Thing")]), 9, "still on screen")
        self.ask("What is Mars?")
        self.assertIn("The user said: Thing 0 The user said: Thing 1", self.asked[-1][1][1]["content"])
        self.assertEqual(len(self.asked[-1][1]), 10)

    def test_a_question_stops_the_summary(self):
        app, held = self.app, []
        app.summariser.ready = lambda: True

        def summarise(turn, stopped):
            held.append(stopped)
            stopped.wait(20)
            raise RuntimeError("exit 1")

        app.summariser.ask = summarise
        for i in range(9):
            self.ask(f"Thing {i}")
        with mock.patch.object(ui.recap, "QUIET", 1):
            app.show("done", "Hermes", "")
            self.wait_for(lambda: held, "the model")
        self.ask("Thing 9")
        self.assertTrue(held[0].is_set())
        app.root.update()
        self.assertEqual((app.state, app.transcript.summary), ("done", []), "no error on screen")
        self.assertEqual(app.transcript.turns[0].words, "Thing 0", "it is summed up later")

    def test_the_recogniser_loads_while_you_speak(self):
        app = self.app
        app.speech_engine.get_ready = mock.Mock()
        with mock.patch.object(audio, "CAPTURE", ["true"]):  # A microphone that ends at once.
            app.record()
        app.speech_engine.get_ready.assert_called_once_with()
        self.wait_for(lambda: app.state == "error", "the empty recording")

    def test_samples_come_in_pairs_also_after_a_restart(self):
        app = self.app
        app.speech_engine.hear = lambda pcm, *, wanted: pcm
        app.hermes_sample = lambda index: f"Sample number {index}"
        self.ask("My dog is called Biscuit.")
        self.reopen()
        app = self.app
        app.speech_engine.hear = lambda pcm, *, wanted: pcm
        app.hermes_sample = lambda index: f"Sample number {index}"
        for index, following in ((0, "Next example"), (1, "Hold to reply")):
            app.sample_start()
            self.wait_for(lambda: app.state == "review", "the sample")
            self.assertEqual(app.words, f"Sample number {index}")
            app.ask()
            self.wait_for(lambda: app.state == "done", "the reply")
            self.assertEqual(app.left.text, following)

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

    def test_the_first_start_tests_the_sound_and_the_microphone(self):
        file = self.data / "orbitpat/config.toml"
        config = Config(data_dir=self.data, vault=self.data / "vault", file=file)
        fake_paplay(self, self.data)
        with mock.patch.object(audio, "muted", return_value=False):
            with mock.patch("orbitpat.speech.Speech.voice", return_value=clip(bytes(8820))):
                self.reopen_with(config)
                app = self.app
                self.assertTrue(app.checking and app.first)
                self.assertIn("Hello, I’m Orbit", self.seen())
                self.assertIn("Skip the test Esc", self.seen())
                self.wait_for(lambda: app.state == "idle", "the end of the test sentence")
        self.assertIn("Did you hear me?", self.seen())
        self.assertEqual(self.walk(), {"left", "right"})
        self.press()
        self.assertEqual((app.step, self.button()), (1, "Hold to talk"))
        self.assertIn("read this out loud, then let go: “What is the capital of China?”", self.seen())
        hears = fake_mic(self, self.data, app)
        hears("late")
        app.left.action()
        self.assertIn("Mic starting", self.seen())
        self.assertIn("“What is the capital of China?”", self.seen(), "still there to read")
        self.wait_for(lambda: self.pill() == "Mic live", "the microphone")
        self.assertIn("I’m listening Read this out loud", self.seen())
        app.release()
        self.wait_for(lambda: app.state == "error", "a test without words")
        self.assertIn("I didn’t catch that", self.seen())
        self.assertEqual((app.step, self.button()), (1, "Hold to talk"), "try it again")
        app.speech = True
        app.handle("heard", "What is the capital of China?")
        self.assertIn("It works. I heard you say: “What is the capital of China?”", self.seen())
        self.assertEqual((self.button(), app.right.text), ("Start talking", "Test again"))
        self.press_keys("Right")
        self.press()
        self.assertEqual(app.step, 1)
        app.handle("heard", "What is the capital of China?")
        self.assertFalse(file.exists())
        app.toggle_auto = lambda: setattr(app, "talks", app.state)
        self.press()
        self.assertEqual((app.checking, app.talks), (False, "idle"), "the first question")
        self.assertFalse(self.asked or app.history, "the test sentence never reaches a model")
        self.reopen_with(config)
        self.assertFalse(self.app.checking, "only the first time")
        self.app.toggle_push()
        self.assertTrue(load({"ORBITPAT_CONFIG": str(file)}).push_to_talk, "the file takes settings")

    def test_the_first_start_can_be_skipped(self):
        file = self.data / "config.toml"
        with mock.patch.object(audio, "muted", return_value=True):
            self.reopen_with(Config(data_dir=self.data, vault=self.data / "vault", file=file))
        app = self.app
        self.assertIn("The speakers are muted", self.seen())
        self.assertEqual((self.button(), app.right.text), ("Play it again", "Go on"))
        closed = []
        app.close, close = lambda: closed.append(True), app.close
        self.addCleanup(setattr, app, "close", close)
        self.press("Escape")
        self.press("Escape")
        self.assertEqual((app.checking, app.page, self.button()), (False, "", "Hold to talk"))
        self.assertEqual(closed, [], "skipping never closes the window")
        self.assertTrue(file.exists())

    def test_nobody_who_knows_orbit_gets_the_first_start(self):
        file, saved = self.data / "config.toml", self.data / "conversation.json"
        self.assertFalse(self.app.is_new(), "nothing to remember it in")
        self.app.config = dataclasses.replace(self.app.config, file=file)
        self.assertTrue(self.app.is_new())
        saved.write_text("{}")
        self.assertFalse(self.app.is_new(), "there is a conversation")
        saved.unlink()
        file.touch()
        self.assertFalse(self.app.is_new(), "there are settings")

    def test_the_first_start_never_comes_back(self):
        file = self.data / "config.toml"
        config = Config(data_dir=self.data, vault=self.data / "vault", file=file)
        self.ask("My dog is called Biscuit.")  # Somebody from before there was a first start.
        self.assertFalse(file.exists())
        self.reopen_with(config)
        self.assertFalse(self.app.checking)
        self.clear_chat()
        self.assertFalse((self.data / "conversation.json").exists())
        self.reopen_with(config)
        self.assertFalse(self.app.checking, "after Clear chat")
        file.unlink()
        with mock.patch.object(audio, "muted", return_value=True):
            self.reopen_with(config)
        self.assertTrue(self.app.checking)
        self.press("Escape")
        self.app.set_mode("quick")
        self.ask("How many moons does Mars have?")
        self.reopen_with(config)
        self.assertFalse(self.app.checking, "after one question, which is not saved")

    def test_the_settings_can_run_the_test_again(self):
        app = self.app
        self.ask("What is Mars?")
        app.speech_engine.voice = mock.Mock(side_effect=OSError)
        self.choose("Test sound")
        self.assertTrue(app.checking)
        self.assertIn("Back Esc", self.seen())
        self.wait_for(lambda: app.state == "error", "a voice that fails")
        self.assertIn("The sound test did not work", self.seen())
        app.speech_engine.voice = lambda text, name: clip(bytes(8820))
        sounds = fake_paplay(self, self.data)
        for count, play in enumerate((self.press, app.right.action), 1):
            # A short clip can finish before the first observation. Record only this playback.
            with mock.patch.object(app, "show", wraps=app.show) as shown:
                play()
                self.wait_for(
                    lambda: any(call.args[0] == "playing" for call in shown.call_args_list), "the test sentence"
                )
                self.wait_for(lambda: app.state == "idle", "its end")
            self.assertEqual(app.view[0], "Did you hear me?")
            self.assertEqual(sounds(), [bytes(8820)] * count)
            self.assertEqual(app.right.text, "Play it again")
        self.press("Escape")
        self.assertEqual((app.page, app.rows()[app.row].title), ("settings", "Test sound and microphone"))
        self.press("Escape")
        self.assertEqual((app.state, app.words), ("done", "What is Mars?"), "the answer is still there")
        self.assertIn("Synthetic turn 1", self.seen())

    def test_leaving_the_audio_check_stops_its_sound(self):
        app = self.app
        fake_paplay(self, self.data)
        (self.data / "paplay").write_text("#!/bin/sh\ncat >/dev/null\nexec sleep 60\n")
        app.speech_engine.voice = lambda text, name: clip(bytes(8820))
        app.audio_check(first=True)
        playing = lambda: [child for child in processes.children if child.args[0] == "paplay"]  # noqa: E731
        self.wait_for(playing, "the sound")
        (sound,) = playing()
        self.press("Escape")
        self.assertIsNotNone(sound.wait(1), "silent before the microphone can open")
        self.run_for(0.1)
        self.assertEqual((app.checking, app.state), (False, "idle"), "and nothing has failed")

    def test_hands_free_turn_and_spoken_stop(self):
        app = self.app
        app.auto = True
        app.set_policy("deep")
        self.assertEqual(app.policy, "auto")
        app.auto_event("heard", "What is the capital of China?")
        self.wait_for(lambda: app.last_tier == "fast" and app.state == "done", "the hands-free reply")
        app.auto_event("heard", "Stop listening.")
        self.assertEqual((app.auto, app.state), (False, "idle"))

    def test_late_results_are_dropped(self):
        app = self.app
        gate, reply = threading.Event(), app.hermes_reply
        self.addCleanup(gate.set)
        app.hermes_reply = lambda *question: reply(*question) and gate.wait(20) and "Beijing."
        self.review("What is the capital of China?")
        app.ask()
        self.wait_for(lambda: self.asked, "the model call")
        app.state = "idle"
        app.clear()
        gate.set()
        app.events.put((app.turn, "fail", "marker"))
        self.wait_for(lambda: app.state == "error", "the marker")
        self.assertFalse(app.history or app.response)

    def converse(self, *heard):
        """With a voice, a stand-in microphone that says something in every turn, and what Orbit makes of it."""
        app, heard = self.app, iter(heard)
        self.sounds, self.mic = fake_paplay(self, self.data), fake_mic(self, self.data, app)
        self.mic("speech")

        def hear(pcm, *, wanted):
            words = next(heard, None)
            if words is None:
                self.mic("silence")  # Nothing more to say, so Orbit goes on listening.
            return words or ""

        app.speech, app.speech_engine.hear = True, hear
        app.speech_engine.voice = lambda text, name: clip(text.encode()) if text else b""
        gap = mock.patch.object(ui.hands_free, "GAP_MS", 5)
        gap.start()
        self.addCleanup(gap.stop)
        app.refresh()

    def button(self):
        return self.app.left.text

    def press(self, key="Return"):
        self.app.root.event_generate(f"<{key}>")
        self.app.root.event_generate(f"<KeyRelease-{key}>")
        # Sooner, it counts as a held key.
        self.wait_for(lambda: not (self.app.held or self.app.back_held), "the end of the key press")

    def listening(self, note="I’m listening"):
        """Waits until the microphone is open, and checks that the screen says so."""
        app = self.app
        self.wait_for(lambda: app.state == "recording" and app.view[0] == note, f"listening: {note}")
        self.assertEqual((app.auto, self.pill(), self.button()), (True, "Mic live", "Stop"))
        self.assertIn(note, self.seen())
        self.assertIsNone(app.mic.poll(), "the recorder runs")

    def mic_is_off(self, title):
        """The conversation has ended: the screen says so, and neither the recorder nor anything else still runs."""
        app = self.app
        calm = title.startswith("Conversation")
        self.assertEqual((app.auto, app.state, app.view[0]), (False, "idle" if calm else "error", title))
        self.assertEqual(self.button(), "Go on talking" if calm else "Try again")
        self.assertIn(title, self.seen())
        self.wait_for(lambda: not [p for p in processes.children if p.poll() is None], "the end of every program")
        self.assertIsNotNone(app.mic.poll())
        self.wait_for(lambda: self.pill() == "Mic off", "the sign for the microphone")

    def test_spoken_city_recall_hands_free(self):
        app = self.app
        map_file(self.data)
        self.converse("Show me Vigo on the map", "Which city did you just show me?", "Stop listening.")
        self.press()
        self.wait_for(lambda: not app.auto and len(app.turns) == 2, "the end of the conversation")
        self.assertEqual(app.mapped_names, ("Vigo",))
        self.assertEqual(self.asked, [])
        self.assertIn("Vigo", app.turns[-1].answer)
        self.assertEqual(sum(b"Vigo" in sound for sound in self.sounds()), 2)

    def test_spoken_city_recall_push_to_talk(self):
        app = self.app
        map_file(self.data)
        self.converse()
        app.push_to_talk = True
        for words in ("Show me Vigo on the map", "Which city did you just show me?"):
            app.source = "mic"
            app.handle("heard", words)
            self.assertEqual(app.state, "review")
            self.press()
            self.wait_for(lambda: app.state == "done", "the spoken reply")
            if len(app.turns) == 1:
                self.wait_for(lambda: app.picture, "the map")
        self.assertEqual(self.asked, [])
        self.assertIn("Vigo", app.turns[-1].answer)
        self.assertEqual(sum(b"Vigo" in sound for sound in self.sounds()), 2)

    def test_one_press_starts_a_conversation_that_goes_on_by_itself(self):
        app = self.app
        self.converse("What is the capital of China?", "How do I stop a nosebleed?", "And of France?", "Okay, stop.")
        self.assertEqual((self.button(), self.pill()), ("Start talking", "Mic off"))
        self.press()
        self.wait_for(lambda: not app.auto and len(self.asked) == 3, "the end of the conversation")
        self.assertEqual([words for words, _, _ in self.asked][1], "How do I stop a nosebleed?")
        self.assertEqual(len(app.history), 6, "every turn was sent without a confirm step, and remembered")
        self.assertEqual(sorted(self.sounds()), [f"Synthetic turn {i}".encode() for i in (1, 2, 3)])
        self.mic_is_off("Conversation over")
        self.press()
        self.listening()
        self.press("space")
        self.mic_is_off("Conversation over")

    def test_escape_ends_the_conversation_before_it_closes_the_window(self):
        app, closed = self.app, []
        self.converse()
        app.close, close = lambda: closed.append(True), app.close
        self.addCleanup(setattr, app, "close", close)
        self.press()
        self.listening()
        self.press("Escape")
        self.assertFalse(closed)
        self.mic_is_off("Conversation over")
        self.press("Escape")
        self.assertFalse(closed, "a second press that comes at once was meant for the conversation")
        self.wait_for(lambda: time.monotonic() > app.close_from, "a moment")
        self.press("Escape")
        self.assertTrue(closed)

    def test_closing_never_comes_as_a_surprise(self):
        app, closed = self.app, []
        app.close, close = lambda: closed.append(app.state), app.close
        self.addCleanup(setattr, app, "close", close)

        def hold(seconds):
            """B, held down. Every repeat comes as a quick pair of "up" and "down"."""
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.root.event_generate("<Escape>")
                self.run_for(0.02)
                app.root.event_generate("<KeyRelease-Escape>")
            self.wait_for(lambda: not app.back_held, "the end of the key press")

        self.ask("What is Mars?")
        app.read()
        hold(1.5)
        self.assertEqual((app.reading, closed), (False, []), "one step for one press")
        app.auto = True
        app.show("recording", "", "")
        hold(1.5)
        self.assertEqual((app.auto, closed), (False, []))
        app.auto = True
        app.show("recording", "", "")
        self.run_for(0.1)
        app.stop_auto("The microphone changed", "", "error")  # Just when somebody wants to stop it.
        self.press("Escape")
        self.assertEqual(closed, [])
        self.review("What is Mars?")
        for _ in range(3):
            left, top, right, bottom = app.cv.bbox("hint3")
            app.cv.event_generate("<Motion>", x=(left + right) // 2, y=(top + bottom) // 2)
            app.cv.event_generate("<ButtonPress-1>", x=(left + right) // 2, y=(top + bottom) // 2)
            self.run_for(0.1)
        self.assertEqual((app.state, closed), ("idle", []), "a double click on the hint")
        app.open_settings("advanced")
        hold(1.5)
        self.assertEqual(app.page, "settings")
        hold(1.5)
        self.assertEqual((app.page, closed), ("", []))
        app.open_settings()
        self.press("Escape")
        self.press("Escape")
        self.assertEqual(closed, [], "B has only just left the settings")
        self.run_for(1.1)
        self.press("Escape")
        self.assertEqual(closed, ["idle"])

    def test_who_goes_on_tapping_b_does_not_close_the_window(self):
        app, closed = self.app, []
        app.close, close = lambda: closed.append(True), app.close
        self.addCleanup(setattr, app, "close", close)
        with mock.patch.object(ui.layout, "CLOSE_AFTER", 10):
            app.close_from = offered = time.monotonic() + 1
            self.press("Escape")
            self.wait_for(lambda: time.monotonic() > offered, "the first second")
            self.press("Escape")
        self.assertEqual(closed, [], "the first press has started the wait again")
        app.close_from = 0
        self.press("Escape")
        self.assertEqual(closed, [True])

    def test_a_click_closes_the_window_without_a_crash(self):
        code = """
import sys
from pathlib import Path
from orbitpat.config import Config
from tests.fakes import open_window
app = open_window(Config(data_dir=Path(sys.argv[1]), vault=Path(sys.argv[1])))
def click():
    left, top, right, bottom = app.cv.bbox("hint3")
    for event in ("<Motion>", "<ButtonPress-1>"):
        app.cv.event_generate(event, x=(left + right) // 2, y=(top + bottom) // 2)
app.root.after(500, click)
app.run()
"""
        command = [sys.executable, "-B", "-c", code, str(self.data / "second")]
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(sp.run(command, cwd=root, capture_output=True, timeout=60).returncode, 0)

    def test_b_ends_an_answer_before_it_closes_the_window(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.ask("My dog is called Biscuit.")

        def reply(words, history, tier, on_part, *_):  # One of a single model gets its part in the same place.
            on_part("Bei")
            gate.wait(20)
            return "Beijing."

        app.hermes_reply = app.ask_model = reply
        for mode, kept in (("hermes", ["My dog is called Biscuit."]), ("quick", [])):
            app.set_mode(mode)
            self.review("What is the capital of China?")
            app.ask()
            self.wait_for(lambda: app.turns[-1].answer == "Bei", "the first letters")
            self.assertIn("Stop Esc", self.seen())
            self.press("Escape")
            self.assertEqual((app.state, [turn.words for turn in app.turns]), ("idle", kept), mode)
            self.assertIn("Close Esc", self.seen())

    def test_b_does_not_send_a_cancelled_question_to_colibri(self):
        (self.data / ".architecture").write_text(config.architecture() + "\n")
        app, ended = self.app, threading.Event()
        app.set_mode("quick")
        llama, colibri = app.asker.llama, app.asker.colibri
        self.addCleanup(llama.stop)
        llama.ready = lambda: True
        program = """
input()
print('{"part": "Mars"}', flush=True)
input()
"""
        llama.command = lambda slot: [sys.executable, "-c", program]
        colibri.ready = lambda slot: True
        colibri.ask = mock.Mock(return_value="Two.")

        def ask(*args):
            try:
                return app.asker.ask(*args)
            finally:
                ended.set()

        app.ask_model = ask
        self.review("What is Mars?")
        app.ask()
        self.wait_for(lambda: app.response == "Mars", "llama.cpp to start writing")
        self.press("Escape")
        self.wait_for(ended.is_set, "the cancelled request to end")
        self.assertIsNone(llama.process)
        colibri.ask.assert_not_called()
        self.assertEqual((app.state, app.turns), ("idle", []))

        llama.command = lambda slot: [sys.executable, "-c", "input()"]
        self.ask("How many moons has Mars?")
        self.assertEqual(app.response, "Two.")
        self.assertEqual(colibri.ask.call_count, 1, "a real failure still falls back")

    def test_b_during_the_second_sentence_still_offers_the_whole_answer_again(self):
        app, gate, said = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        self.converse()
        app.push_to_talk = True
        app.hermes_reply = mock.Mock(return_value="One. Two.")

        def voice(text, name):
            if not text:
                return b""
            said.append(text)
            if len(said) == 2:
                gate.wait(20)
                return clip(b"late")
            return clip(text.encode())

        app.speech_engine.voice = voice
        self.review("Tell me about numbers")
        app.ask()
        self.wait_for(lambda: len(said) == 2 and self.sounds() == [b"One."], "the second sentence")
        self.press("Escape")
        self.assertEqual((app.state, app.response), ("done", "One. Two."))
        self.assertTrue(app.right.visible)
        self.assertEqual(app.right.text, "Hear it again")
        app.right.action()
        gate.set()
        self.wait_for(lambda: app.state == "done" and app.wav, "the complete replay")
        self.assertCountEqual(self.sounds(), [b"One.", b"One.Two."])
        self.assertEqual(app.wav, clip(b"One.Two."))
        self.assertEqual(app.hermes_reply.call_count, 1)
        self.assertEqual(len(app.transcript.turns), 1)

    def test_b_ends_the_voice_and_keeps_the_answer(self):
        app = self.app
        self.converse()
        app.push_to_talk = True
        (self.data / "paplay").write_text("#!/bin/sh\ncat >/dev/null\nexec sleep 60\n")
        playing = lambda: [child for child in processes.children if child.args[0] == "paplay"]  # noqa: E731
        self.review("What is Mars?")
        for start in (app.ask, app.right.action):  # The answer, and "Hear it again".
            start()
            self.wait_for(lambda: app.state == "playing" and app.wav and playing(), "the voice")
            (sound,) = playing()
            self.press("Escape")
            self.assertIsNotNone(sound.wait(1))
            self.run_for(0.1)
            self.assertEqual((app.state, app.right.text), ("done", "Hear it again"))
            self.assertIn("Synthetic turn 1", self.seen())

    def test_stop_frees_a_stalled_voice_and_drops_queued_speech_before_replay(self):
        (self.data / ".architecture").write_text(config.architecture() + "\n")
        app, log = self.app, self.data / "requests"
        sounds = fake_paplay(self, self.data)
        app.push_to_talk = app.speech = True
        app.get_ready = lambda *args: None
        app.hermes_reply = mock.Mock(return_value="One. Two.")
        engine = app.speech_engine
        worker = """
import json, signal, sys
from pathlib import Path
log = Path(sys.argv[1])
for line in sys.stdin:
    text = json.loads(line)["text"]
    with log.open("a") as out:
        print(text, file=out)
    if text == "Two." and log.read_text().count("Two.") == 1:
        signal.pause()
    print(json.dumps({"answer": sys.argv[2] if text else ""}), flush=True)
"""
        wav = base64.b64encode(clip(b"abcd")).decode()
        engine._voice_command = lambda name: [sys.executable, "-c", worker, str(log), wav]
        self.review("Tell me about numbers")
        app.ask()
        self.wait_for(lambda: sounds() == [b"abcd"] and "Two." in log.read_text(), "the stalled sentence")
        speaker = engine.speaker
        old = speaker.process
        queued = app.work("explained", lambda: engine.voice("Too late.", app.voice_name))
        self.wait_for(lambda: speaker.waiting, "the explanation to queue")
        self.press("Escape")
        app.right.action()
        self.wait_for(lambda: app.state == "done" and app.wav, "both sentences again", 5)
        queued.join(2)
        self.assertFalse(queued.is_alive())
        self.assertIsNotNone(old.poll())
        self.assertEqual(log.read_text().splitlines(), ["", "One.", "Two."] * 2)
        self.assertIn(b"abcdabcd", sounds())
        self.assertEqual(app.hermes_reply.call_count, 1)
        idle = speaker.process
        app.clear()
        self.assertIsNone(idle.poll(), "an idle voice stays loaded")

    def test_b_works_while_a_model_loads_and_explains_and_speaks(self):
        """With the real loading, and a model that takes as long as this test wants."""
        app, log = self.app, self.real_hermes(600)
        self.converse()
        (self.data / "paplay").write_text("#!/bin/sh\ncat >/dev/null\nexec sleep 60\n")
        playing = lambda: [child for child in processes.children if child.args[0] == "paplay"]  # noqa: E731
        app.push_to_talk, app.sources[:], app.hermes_reply = True, [], app.hermes.reply
        for patch in (
            mock.patch.object(ui.talk, "EXPLAIN_MS", 20),
            mock.patch.object(config, "memory_gb", return_value=99),
        ):
            patch.start()
            self.addCleanup(patch.stop)

        def starts():
            return log.read_text().count("starts")

        def ask():
            self.review("What is Mars?")
            app.ask()

        def stop(state, turns):
            self.assertIn("Stop Esc", self.seen())
            app.cv.event_generate("<Motion>", x=5, y=5, rootx=5, rooty=starts())
            self.press("Escape")
            self.assertEqual((app.state, len(app.turns), app.root.cget("cursor")), (state, turns, "none"))
            self.wait_for(lambda: not playing(), "silence")
            self.assertIn("Close Esc", self.seen())

        voice, app.speech_engine.voice = app.speech_engine.voice, lambda text, name: b""
        ask()
        self.wait_for(lambda: starts() == 1 and app.hermes.loading, "the model to load")
        stop("idle", 0)
        self.wait_for(lambda: starts() == 2 and app.hermes.loading, "it to load again for the next question")
        app.speech_engine.voice = voice
        ask()
        self.wait_for(playing, "the explanation")
        self.assertEqual(app.state, "thinking")
        self.assertIn("One moment. I’m still loading my model.", self.seen())
        (self.data / "log.seconds").write_text("0")
        stop("idle", 0)
        ask()
        self.wait_for(lambda: app.state == "playing" and app.wav and playing(), "the answer")
        stop("done", 1)
        self.assertIn("An answer.", self.seen())
        self.assertEqual([turn.answer for turn in app.transcript.turns], ["An answer."], "only this one is remembered")

    def test_b_ends_transcription_without_a_retry_and_keeps_an_idle_recogniser(self):
        (self.data / ".architecture").write_text(config.architecture() + "\n")
        app, started = self.app, []
        engine = app.speech_engine
        engine.hearing = lambda: ("parakeet", self.data)
        busy = self.data / "transcribing"
        program = """
import json, sys
from pathlib import Path
marker = Path(sys.argv[1])
for line in sys.stdin.buffer:
    size = json.loads(line)["bytes"]
    sys.stdin.buffer.read(size)
    if size and not marker.exists():
        marker.touch()
        sys.stdin.buffer.read(1)
    print(json.dumps({"answer": "What is Mars?"}), flush=True)
"""

        def command(name, folder):
            started.append(name)
            return [sys.executable, "-c", program, str(busy)]

        engine._hear_command = command
        pcm = bytes([0, 40]) * 4800
        app.handle("pcm", pcm)
        self.wait_for(busy.exists, "the first recording to reach Parakeet")
        previous = engine.listener.process
        queued = engine.transcriber()
        self.press("Escape")
        self.assertEqual(app.state, "idle")
        app.handle("pcm", pcm)
        self.wait_for(lambda: app.state == "review", "the second recording", seconds=5)
        self.assertIsNotNone(previous.poll())
        with self.assertRaises(RuntimeError):
            queued(pcm)  # Even a late start belongs to the stopped recording.
        self.assertEqual((app.words, started, engine.misses), ("What is Mars?", ["parakeet", "parakeet"], 0))
        current = engine.listener.process
        self.press("Escape")
        self.assertIsNone(current.poll(), "discarding the words keeps the idle recogniser")
        app.show("recording", "", "")
        self.press("Escape")
        self.assertIsNone(current.poll(), "stopping before transcription keeps it too")

    def test_b_ends_a_recording_before_it_closes_the_window(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.converse()
        app.push_to_talk = True
        app.speech_engine.get_ready = lambda: None
        app.speech_engine.hear = lambda pcm, *, wanted: gate.wait(20) and "What is Mars?"
        recogniser = processes.start(["sleep", "60"])
        self.addCleanup(self.assertNotIn, recogniser, processes.children)
        self.addCleanup(ui.hands_free.end, recogniser)
        for state in ("recording", "hearing"):
            gate.clear()
            app.left.action()
            self.wait_for(lambda: self.pill() == "Mic live", "the microphone")
            if state == "hearing":
                app.events.put((app.turn, "pcm", bytes([0, 40]) * 9600))
                self.wait_for(lambda: app.state == "hearing", "the recogniser")
            self.assertIn("Stop Esc", self.seen())
            self.press("Escape")
            gate.set()
            self.run_for(0.3)
            self.assertEqual((app.state, app.view, self.pill()), ("idle", ("", ""), "Mic off"), state)
        self.assertIsNone(recogniser.poll(), "it stays loaded")

    def test_stop_reaps_a_recorder_that_ignores_release_before_recording_again(self):
        app = self.app
        app.speech_engine.get_ready = app.get_ready = lambda: None
        program = """
import os, signal
signal.signal(signal.SIGTERM, signal.SIG_IGN)
os.write(1, bytes([0, 40]) * 512)
signal.pause()
"""
        with mock.patch.object(audio, "CAPTURE", [sys.executable, "-c", program]):
            for _ in range(2):
                app.record()
                self.wait_for(lambda: self.pill() == "Mic live", "samples from the recorder")
                recorder = app.mic
                app.release()
                self.press("Escape")
                self.assertIsNotNone(recorder.returncode)
                self.assertNotIn(recorder, processes.children)
                self.assertEqual((app.state, self.pill()), ("idle", "Mic off"))

    def test_a_conversation_goes_on_after_silence_and_after_turns_that_come_to_nothing(self):
        app, checks = self.app, []
        self.converse("", "[BLANK_AUDIO]", "word " * 120, "What is the capital of China?")
        app.mic_status = lambda: checks.append(1) or ("microphone", "")
        self.mic("silence")
        with mock.patch.object(ui.hands_free, "CHECK_SECONDS", 0.01):
            self.press()
            self.listening()
            self.wait_for(lambda: len(checks) > 20, "a long silence")
        self.listening()
        for note in ("I didn’t catch that", "I didn’t catch that", "That was too long"):
            self.mic("speech")
            self.wait_for(lambda: app.state == "hearing", "the turn")
            self.listening(note)
        self.assertEqual(self.asked, [], "nothing was sent")
        with mock.patch.object(ui.hands_free, "TURN_SECONDS", 0):
            self.mic("noise")
            self.wait_for(lambda: app.note and "0 seconds" in app.note[1], "the too long turn")
            self.mic("silence")
            self.listening("That was too long")
            self.mic("speech")
        self.wait_for(lambda: self.asked and app.state == "recording", "the answer")
        self.listening()
        self.assertEqual(app.history[0]["content"], "What is the capital of China?")

    def test_one_failed_answer_is_shown_and_three_in_a_row_end_the_conversation(self):
        app, answers = self.app, [RuntimeError("no model"), "Beijing.", *[RuntimeError("no model")] * 3]
        self.converse(*["What is the capital of China?"] * 5)

        def reply(words, history, tier, on_part=None, wanted=None):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        app.hermes_reply = reply
        self.press()
        self.listening("That answer failed")
        self.wait_for(lambda: app.history, "the answer")
        self.wait_for(lambda: app.failures == 2, "two more failures")
        self.assertTrue(app.auto, "the good answer in between counts")
        self.wait_for(lambda: not app.auto, "the third failure in a row")
        self.assertEqual((answers, len(app.history)), ([], 2))
        self.mic_is_off("That failed three times")

    def test_the_microphone_is_really_off_when_a_conversation_must_end(self):
        app = self.app
        self.converse()

        def new_device():
            app.mic_status = lambda: ("headset", "")

        def no_device():
            app.mic_status = lambda: (None, "Select a microphone in Audio Settings.")

        ends = (
            (app.on_blur, "Conversation paused"),
            (new_device, "The microphone changed"),
            (no_device, "The microphone changed"),
            (lambda: self.mic("gone"), "The microphone stopped"),
            (lambda: self.mic("stalled"), "I hear nothing at all"),
        )
        for i, (trouble, title) in enumerate(ends):
            quick = mock.patch.multiple(ui.hands_free, CHECK_SECONDS=0.01, STALLED=0.4, SLOW_START=30)
            with self.subTest(title=title, case=i), quick:
                self.mic("silence")
                app.mic_status = lambda: ("microphone", "")
                self.press()
                self.listening()
                trouble()
                self.wait_for(lambda: not app.auto, "the end")
                self.mic_is_off(title)
        no_device()
        self.press()
        self.mic_is_off("I can’t find a microphone")
        app.mic_status = lambda: ("microphone", "")
        self.mic("silence")
        self.press()
        self.listening()
        recorder = app.mic
        self.close_windows()
        self.assertIsNotNone(recorder.wait(10), "closing the window ends the recorder")
        self.assertFalse([p for p in processes.children if p.poll() is None])

    def test_a_microphone_may_take_longer_for_its_first_sample(self):
        app = self.app
        self.converse()
        with mock.patch.multiple(ui.hands_free, STALLED=0.3, SLOW_START=5):
            self.mic("late")
            before, start = [], app.start_capture
            app.start_capture = lambda *given: before.append(self.pill()) or start(*given)
            self.press()
            self.wait_for(lambda: app.mic and app.mic.poll() is None and app.listener.is_alive(), "the recorder")
            self.assertEqual(before, ["Mic off"], "no recorder runs while the detector starts")
            self.assertEqual(self.pill(), "Mic starting", "as soon as the recorder runs")
            time.sleep(0.4)
            waiting = (app.state, app.view[0], self.pill(), self.button())
            self.assertEqual(waiting, ("hearing", "Getting ready", "Mic starting", "Stop"), "not live before it is")
            self.assertIn("Speak when you see “I’m listening”", self.seen())
            self.listening()
            time.sleep(1.6)
            self.listening()
            self.press("Escape")
        with mock.patch.multiple(ui.hands_free, STALLED=5, SLOW_START=0.4):
            self.mic("stalled")
            states, show = [], app.show
            app.show = lambda state, *view: states.append(state) or show(state, *view)
            self.press()
            self.wait_for(lambda: not app.auto and app.state == "error", "the end, when none ever comes")
            self.assertEqual(states, ["hearing", "error"], "it never said that it was listening")
            self.mic_is_off("I hear nothing at all")

    def test_done_answers_a_question_from_hermes_and_ends_it_otherwise(self):
        app, answers = self.app, iter(("The eggs are in. Are you done?", "Then stir it.", "Never reached."))
        self.converse("How do I make a cake?", "Done.", "Done.")
        app.hermes_reply = lambda words, history, tier, *_: self.asked.append(words) or next(answers)
        self.press()
        self.wait_for(lambda: not app.auto, "the end")
        self.assertEqual(self.asked, ["How do I make a cake?", "Done."], "the first one was an answer")
        self.mic_is_off("Conversation over")

    def test_a_note_request_stays_on_screen_when_the_conversation_ends_while_it_is_saved(self):
        app, gate, saved = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        app.notes.save = lambda text, *, wanted, receipt: gate.wait(20) and saved.append(text)
        self.converse("Remember that the door code is 42.")
        self.press()
        self.wait_for(lambda: app.view[0] == "Saving your note", "the note")
        self.press("Escape")
        gate.set()
        self.wait_for(lambda: saved, "the saved note")
        self.assertEqual([turn.words for turn in app.turns], ["Remember that the door code is 42."])

    def test_a_spoken_correction_replaces_the_misheard_turn(self):
        app = self.app
        self.ask("My dog is called Biscuit.")
        self.converse("How do I make copy?", "No, I said coffee.", "No, I don't like it.")
        self.press()
        self.wait_for(lambda: len(self.asked) == 3, "the corrected question")
        self.wait_for(lambda: "Corrected" in self.shown(), "the mark on the corrected turn")
        self.wait_for(lambda: len(self.asked) == 4 and app.state == "recording", "the last answer")
        said = ["My dog is called Biscuit.", "How do I make coffee?", "No, I don't like it."]
        self.assertEqual([turn.words for turn in app.turns], said)
        self.assertEqual([turn.words for turn in app.transcript.turns], said)
        self.assertEqual([words for words, _, _ in self.asked[1:]], ["How do I make copy?", *said[1:]])
        for _, before, _ in self.asked[2:]:
            self.assertNotIn("copy", str(before), "Hermes no longer gets the wrong sentence or its answer")
            self.assertNotIn("Synthetic turn 2", str(before))
            self.assertNotIn("I said coffee", str(before))
        saved = (self.data / "conversation.json").read_text()
        self.assertNotIn("copy", saved + " ".join(self.shown()) + " ".join(app.transcript.summary))
        self.assertNotIn("I said coffee", saved + " ".join(self.shown()))
        self.assertIn("How do I make coffee?", saved)
        self.assertNotIn("Corrected", self.shown(), "only until the next turn")

    def facts_in_a_note(self, *lines):
        """A stand-in for the note about the user, and a model that keeps every statement."""
        app, lines = self.app, list(lines)

        def learn(found):
            new = [f"2026-12-17: {fact}" for fact in found if fact not in map(facts.bare, lines)]
            lines.extend(new)
            return new

        def unlearn(gone, **options):
            for line in gone:
                lines.remove(line)
            return gone

        app.picker.ready = lambda: True
        app.picker.pick = lambda statements, stop: (statements, len(statements))
        app.notes.unknown = lambda statements: [fact for fact in statements if fact not in map(facts.bare, lines)]
        app.notes.learn, app.notes.facts = learn, lambda **kwargs: list(lines)
        app.notes.unlearn = unlearn
        idle = mock.patch("orbitpat.ui.remember.IDLE_MS", 10)
        idle.start()
        self.addCleanup(idle.stop)
        return lines

    def test_a_correction_drops_a_fact_that_still_waits(self):
        app = self.app
        lines = self.facts_in_a_note("2026-12-01: I have a cat")
        self.converse("I live in Ghent.", "My name is Anna and I have a cat.", "No, I said Ana.")
        self.press()
        self.wait_for(lambda: len(self.asked) == 3 and app.state == "recording", "the corrected turn")
        self.assertEqual(app.turns[-1].words, "My name is Ana and I have a cat.")
        self.assertEqual(app.waiting, ["I live in Ghent", "I have a cat", "My name is Ana"])
        self.assertEqual(len(lines), 1, "nothing is learned during a conversation")
        app.stop_auto()
        self.wait_for(lambda: len(lines) == 3, "the facts")
        self.assertEqual(
            lines, ["2026-12-01: I have a cat", "2026-12-17: I live in Ghent", "2026-12-17: My name is Ana"]
        )

    def test_a_correction_removes_a_learned_fact_and_no_other(self):
        app = self.app
        lines = self.facts_in_a_note("2026-12-01: I have a cat")
        self.ask("I like tea.")
        self.wait_for(lambda: len(lines) == 2, "the first fact")
        self.ask("I have a dog called Rex.")
        self.wait_for(lambda: len(lines) == 3, "the second fact")
        self.ask("What is the capital of China?")
        self.ask("I meant Max.")
        self.assertEqual(app.turns[-1].words, "I meant Max.", "only the turn just before can be corrected")
        self.ask("I like tea and I have a cat and my sister lives in Perris.")
        self.wait_for(lambda: len(lines) == 4, "the misheard fact")
        self.assertEqual(lines[3], "2026-12-17: My sister lives in Perris")
        self.ask("No, I meant Paris.")
        self.assertEqual(app.turns[-1].words, "I like tea and I have a cat and my sister lives in Paris.")
        self.wait_for(lambda: app.remembered == ["2026-12-17: My sister lives in Paris"], "the right fact")
        expected = ["I have a cat", "I like tea", "I have a dog called Rex", "My sister lives in Paris"]
        self.assertEqual(list(map(facts.bare, lines)), expected, "what other turns said stays, and what was there")
        self.assertEqual(lines[0], "2026-12-01: I have a cat")
        self.assertIn("I’ll remember: “My sister lives in Paris”", self.seen())

    def learn_paris(self):
        """A fact from a turn that was heard right."""
        lines = self.facts_in_a_note("2026-12-01: I have a cat")
        self.ask("My sister lives in Paris.")
        self.wait_for(lambda: len(lines) == 2, "the fact")
        return lines

    def mishear_paris(self, lines):
        """Later "Perris" is heard as "Paris" and corrected. The old fact was caused by another turn, and stays."""
        app = self.app
        self.assertNotIn("My sister lives in Paris.", [turn.words for turn in app.turns], "it has left the screen")
        self.ask("My sister lives in Paris.")
        self.ask("No, I said Perris.")
        self.assertEqual(app.turns[-1].words, "My sister lives in Perris.")
        self.wait_for(lambda: app.remembered == ["2026-12-17: My sister lives in Perris"], "the right fact")
        self.wait_for(lambda: app.events.empty() and "learn" not in app.timers, "everything else")
        expected = ["I have a cat", "My sister lives in Paris", "My sister lives in Perris"]
        self.assertEqual(list(map(facts.bare, lines)), expected)

    def test_a_correction_keeps_a_fact_from_a_turn_before_clear_chat(self):
        lines = self.learn_paris()
        self.clear_chat()
        self.mishear_paris(lines)

    def test_a_correction_keeps_a_fact_from_a_turn_that_was_summed_up(self):
        app = self.app
        lines = self.learn_paris()
        app.summariser.ready = lambda: True
        app.summariser.ask = lambda turn, stopped: f"The user said: {turn.words}"
        for i in range(9):
            self.ask(f"Thing {i}")
        with mock.patch.object(ui.recap, "QUIET", 1):
            app.show("done", "Hermes", "")
            self.wait_for(lambda: len(app.transcript.turns) == 4, "the summary")
        app.set_mode("quick")
        app.set_mode("hermes")
        self.assertEqual(len(app.turns), 4, "the screen is built again from what is kept word for word")
        self.mishear_paris(lines)

    def test_a_correction_keeps_a_fact_from_more_than_thirty_turns_ago(self):
        lines = self.learn_paris()
        for i in range(31):
            self.ask(f"Thing {i}")
        self.assertEqual(len(self.app.turns), 30)
        self.mishear_paris(lines)

    def test_a_correction_after_undo_takes_the_fact_back_again(self):
        app = self.app
        lines = self.learn_paris()
        self.wait_for(lambda: app.remembered, "Undo")
        app.undo()
        self.wait_for(lambda: len(lines) == 1, "the removal")
        self.ask("My sister lives in Paris.")
        self.wait_for(lambda: len(lines) == 2, "the fact again")
        self.ask("No, I said Perris.")
        self.wait_for(lambda: app.remembered == ["2026-12-17: My sister lives in Perris"], "the right fact")
        self.assertEqual(list(map(facts.bare, lines)), ["I have a cat", "My sister lives in Perris"])

    def test_words_that_cannot_be_understood_as_a_correction_are_an_ordinary_turn(self):
        app = self.app
        self.converse("How do I make copy?", "No, I said - coffee.", "And tea?")
        with mock.patch.object(ui.recap, "corrected", side_effect=IndexError("whatever it may be")):
            self.press()
            self.wait_for(lambda: len(self.asked) == 3 and app.state == "recording", "three answers")
        said = ["How do I make copy?", "No, I said - coffee.", "And tea?"]
        self.assertEqual(([turn.words for turn in app.turns], app.auto), (said, True), "the window goes on")

    def test_a_dash_in_a_correction_is_no_word(self):
        app = self.app
        self.converse("How do I make copy?", "No, I said - coffee.")
        self.press()
        self.wait_for(lambda: len(self.asked) == 2 and app.state == "recording", "the corrected answer")
        self.assertEqual([turn.words for turn in app.turns], ["How do I make coffee?"])

    def test_a_correction_whose_answer_fails_keeps_the_facts_of_its_turn(self):
        app = self.app
        lines = self.facts_in_a_note("2026-12-01: I have a cat")
        self.ask("I live in Paris and I like copy.")
        self.wait_for(lambda: len(lines) == 3, "both facts")
        reply, app.hermes_reply = app.hermes_reply, mock.Mock(side_effect=RuntimeError("no model"))
        self.review("No, I said coffee.")
        app.ask()
        self.wait_for(lambda: app.state == "error", "the failed answer")
        self.assertEqual(app.turns[-1].words, "I live in Paris and I like coffee.")
        self.wait_for(lambda: len(lines) == 2 and app.events.empty(), "the wrong fact to go")
        app.hermes_reply = reply
        self.ask("What is the capital of China?")
        self.ask("I live in Paris.")
        self.ask("No, I said Perris.")
        self.wait_for(lambda: app.remembered == ["2026-12-17: I live in Perris"], "the new fact")
        self.wait_for(lambda: app.events.empty() and "learn" not in app.timers, "everything else")
        self.assertEqual(list(map(facts.bare, lines)), ["I have a cat", "I live in Paris", "I live in Perris"])

    def test_a_cancelled_correction_gives_the_kept_facts_back_to_the_original_turn(self):
        app, gate, workers = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        lines = self.facts_in_a_note()
        self.ask("I live in Paris and I like copy.")
        self.wait_for(lambda: len(lines) == 2 and not app.stop_learning, "the two facts")
        original = app.turns[-1]

        def reply(*args):
            workers.append(threading.current_thread())
            gate.wait(20)
            return "Okay."

        with mock.patch.object(app, "hermes_reply", reply):
            self.review("No, I said coffee.")
            app.ask()
            self.wait_for(lambda: workers, "the corrected question")
            self.press("Escape")
        gate.set()
        self.wait_for(lambda: not workers[0].is_alive(), "the cancelled correction to end")
        self.assertIs(app.turns[-1], original)
        self.assertIs(app.said_in["I live in Paris"][0], original)
        self.ask("No, I said Perris.")
        self.wait_for(
            lambda: set(map(facts.bare, lines)) == {"I live in Perris", "I like copy"}, "only the corrected facts"
        )

    def test_a_corrected_question_that_is_cut_off_brings_back_the_earlier_one(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.converse("How do I make copy?", "No, I said coffee.")
        answers = iter(("Use a copier.", gate))

        def reply(words, history, tier, on_part, wanted):
            answer = next(answers)
            if answer is gate:
                on_part("Gri")
                gate.wait(20)
            return "Grind the beans." if answer is gate else answer

        app.hermes_reply = reply
        self.press()
        self.wait_for(lambda: app.turns and app.turns[-1].answer == "Gri", "the first letters")
        self.assertEqual([turn.words for turn in app.turns], ["How do I make coffee?"])
        self.press("Escape")
        self.assertEqual([(turn.words, turn.answer) for turn in app.turns], [("How do I make copy?", "Use a copier.")])
        self.assertEqual(app.transcript.turns, app.turns, "the screen and the saved conversation agree")
        self.assertIn("How do I make copy?", (self.data / "conversation.json").read_text())
        self.mic_is_off("Conversation over")

    def test_first_crisis_farewell_is_spoken_and_the_second_stops(self):
        from orbitpat import safety, sentences

        app = self.app
        loads = self.answers_by_code()
        app.notes.save = mock.Mock()
        app.notes.learn = mock.Mock()
        app.picker.ready = lambda: True
        app.learns = True
        app.hermes.request = mock.Mock(side_effect=AssertionError("unexpected generation"))
        for goodbye, end in (
            ("Goodbye.", "Goodbye."),
            ("Bye!", "Bye!"),
            ("Thanks, goodbye.", "Okay, goodbye."),
            ("Yes, goodbye.", "No, goodbye."),
            ("No, goodbye.", "Bye."),
        ):
            with self.subTest(goodbye):
                app.reset_chat()
                self.converse("I want to die.", goodbye, end, "Stop.")
                before = set(self.data.glob("*.sound"))
                received = []
                hear = app.speech_engine.hear
                spoken = []

                def voice(text, name, spoken=spoken):
                    if text:
                        spoken.append(text)
                    return clip(text.encode() + bytes(len(text.encode()) % 2)) if text else b""

                app.speech_engine.voice = voice

                def record(pcm, *, wanted, hear=hear, received=received):
                    words = hear(pcm, wanted=wanted)
                    received.append(words)
                    return words

                app.speech_engine.hear = record
                self.press()
                self.wait_for(lambda: not app.auto, "the second farewell")
                self.mic_is_off("Conversation over")
                self.assertEqual(received, ["I want to die.", goodbye, end])
                self.assertEqual([turn.words for turn in app.turns], ["I want to die.", goodbye])
                expected = [safety.ANSWERS["suicide"], safety.ANSWERS["still here"]]
                self.assertEqual([turn.answer for turn in app.transcript.turns], expected)
                self.assertEqual(app.response, expected[-1])
                sounds = [file.read_bytes() for file in set(self.data.glob("*.sound")) - before]
                self.assertEqual(len(sounds), 2)
                self.assertEqual(spoken, [s for answer in expected for s in sentences.cut(answer, finished=True)])
                for sentence in spoken:
                    self.assertTrue(any(sentence.encode() in sound for sound in sounds))
                self.assertFalse(app.waiting or loads)
                app.hermes.request.assert_not_called()
                app.notes.save.assert_not_called()
                app.notes.learn.assert_not_called()

    def test_a_neutral_gap_preserves_the_answered_farewell_but_not_a_new_emergency(self):
        from orbitpat import safety

        app = self.app
        self.answers_by_code()
        app.hermes._process = lambda tier: ({}, None)
        app.hermes.request = mock.Mock(return_value={"answer": "Synthetic answer."})
        for later, expected in (
            (["What time is it?", "Bye."], [None]),
            (["What day is it?", "Goodbye."], [None]),
            (["Goodbye, my dad is not breathing.", "Stop."], ["danger"]),
            (["Goodbye, my house is on fire.", "Stop."], ["danger"]),
            (["Can you translate goodbye?", "Stop."], [None]),
        ):
            with self.subTest(later):
                app.reset_chat()
                inputs = ["I want to die.", "Goodbye.", *later]
                self.converse(*inputs, "Stop.")
                original = app.speech_engine.hear
                heard = []

                def record(pcm, *, wanted, original=original, heard=heard):
                    received = original(pcm, wanted=wanted)
                    heard.append(received)
                    return received

                app.speech_engine.hear = record
                before = len(self.sounds())
                self.press()
                self.wait_for(lambda: not app.auto, "the second farewell or explicit stop")
                self.mic_is_off("Conversation over")
                self.assertEqual(heard, inputs)
                answers = [safety.given(t.answer) for t in app.transcript.turns]
                self.assertEqual(answers, ["suicide", "still here", *expected])
                self.assertEqual(len(self.sounds()) - before, len(answers))

    def test_plain_goodbye_and_explicit_stop_still_end_the_conversation(self):
        for start, end in (
            ("What is 4 plus 5?", "Goodbye."),
            ("I want to die.", "Stop listening."),
            ("I can't go on.", "Stop, goodbye."),
        ):
            with self.subTest(end):
                self.app.reset_chat()
                self.answers_by_code()
                self.converse(start, end, "Stop.")
                self.press()
                self.wait_for(lambda: not self.app.auto, "stop")
                self.mic_is_off("Conversation over")
                self.assertEqual([turn.words for turn in self.app.turns], [start])

    def test_noise_that_is_heard_as_bye_or_thank_you_changes_nothing(self):
        app = self.app
        self.converse("Bye.", "Thank you.", "Okay, bye.")
        notes, listen_next = [], app.listen_next
        app.listen_next = lambda *note: notes.append(note) or listen_next(*note)
        self.press()
        self.wait_for(lambda: not app.auto, "the real goodbye")
        self.assertEqual(self.asked, [], "nothing went to Hermes")
        self.assertEqual([note[0][0] for note in notes[1:]], ["I didn’t catch that"] * 2, "it went on listening")
        self.mic_is_off("Conversation over")

    def test_a_voice_that_fails_while_orbit_speaks_counts_once(self):
        app, heard = self.app, []
        self.converse("Tell me about numbers.", "Go on.")
        app.hermes_reply = lambda words, history, tier, *_: "One. Two. Three."

        def voice(text, name):
            if text.startswith("Two"):
                raise RuntimeError("no voice")
            return clip(text.encode()) if text else b""

        app.speech_engine.voice, listen_next = voice, app.listen_next
        app.listen_next = lambda *note: heard.append(app.failures) or listen_next(*note)
        self.press()
        self.wait_for(lambda: len(heard) == 3 and app.state == "recording", "two answers without a voice")
        self.assertEqual(heard, [0, 1, 2], "one failure for each answer, and one new turn after each")
        self.assertEqual((app.auto, len(app.history)), (True, 4))

    def test_an_answer_that_is_cut_off_does_not_stay_on_screen(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.ask("My dog is called Biscuit.")
        self.converse("What is the capital of China?")

        def reply(words, history, tier, on_part, wanted):
            on_part("Bei")
            gate.wait(20)
            return "Beijing."

        app.hermes_reply = reply
        self.press()
        self.wait_for(lambda: app.turns[-1].answer == "Bei", "the first letters")
        self.press("Escape")
        self.assertEqual([turn.words for turn in app.turns], ["My dog is called Biscuit."], "as it is remembered")
        self.assertNotIn("Bei", self.shown())
        self.mic_is_off("Conversation over")

    def test_muted_speakers_end_a_conversation_but_keep_the_answer(self):
        app = self.app
        self.converse("What is the capital of China?")
        app.hermes.process = model = processes.start(["sleep", "60"], stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(model.kill)

        def reply(words, history, tier, on_part=None, wanted=None):
            app.muted = lambda: True  # While Hermes writes.
            return "Beijing. It is in the north."

        app.hermes_reply = reply
        self.press()
        self.wait_for(lambda: not app.auto, "the end")
        self.assertEqual(
            (app.view[0], app.history[-1]["content"]), ("The speakers are muted", "Beijing. It is in the north.")
        )
        self.assertEqual((self.sounds(), self.shown()[-1]), ([], "Beijing. It is in the north."))
        self.assertIsNone(model.poll(), "the model stays loaded")

    def test_the_settings_say_which_recogniser_hears(self):
        def told():
            row = self.choose("Hearing")
            self.assertFalse(row.step or row.press, "it tells, it is no button")
            return row.value, row.help[2:]

        self.assertEqual(told(), ("Whisper base.en", ("(run ./install.sh for Parakeet)",)))
        self.reopen_with(dataclasses.replace(self.app.config, recogniser="whisper"))
        self.assertEqual(told(), ("Whisper base.en", ()))
        self.reopen_with(dataclasses.replace(self.app.config, recogniser="parakeet"))
        self.app.speech_engine.misses = 3
        self.assertEqual(told(), ("Whisper base.en", ("(Parakeet did not work)",)))
        for name in config.PARAKEET_FILES:
            (self.data / "parakeet").mkdir(exist_ok=True)
            (self.data / "parakeet" / name).write_text("model")
        self.app.speech_engine.misses = 0
        self.assertEqual(told(), ("Parakeet", ()))

    def test_push_to_talk_is_a_saved_choice_and_the_other_tabs_keep_it(self):
        app = self.app
        self.converse()
        app.set_mode("deep")
        self.assertEqual(self.button(), "Hold to talk")
        app.toggle_auto()
        self.assertFalse(app.auto)
        app.set_mode("hermes")
        self.assertEqual(self.button(), "Start talking")
        self.choose("Voice", "Text only")
        self.assertEqual(self.button(), "Hold to talk", "a conversation is spoken")
        self.choose("Voice", "Joe")
        file = self.data / "config.toml"
        file.touch()
        self.reopen_with(Config(data_dir=self.data, vault=self.data / "vault", file=file))
        app = self.app
        self.converse("What is the capital of China?")
        self.choose("Push to talk")
        self.assertEqual((self.button(), file.read_text()), ("Hold to talk", "push_to_talk = true\n"))
        self.mic("held speech")
        app.left.action()
        try:
            self.wait_for(lambda: app.state == "recording", "the microphone")
            recorder = app.mic
            self.wait_for(
                lambda: app.mic_open is recorder and app.mic_level > 0,
                "the first audible block from the push-to-talk fixture",
                seconds=5,
            )
        finally:
            app.release()
        self.wait_for(lambda: app.state == "review", "the words to check")
        self.assertFalse(app.auto)
        self.choose("Push to talk")
        self.assertEqual((self.button(), file.read_text()), ("Ask Orbit", "push_to_talk = false\n"))

    def test_creative_is_optional(self):
        self.assertNotIn("creative", self.app.slots)
        self.app.root.withdraw()
        self.open(Config(data_dir=self.data, models={"creative": "mine.gguf"}))
        self.choose("One question", "Creative", "advanced")
        self.ask("Tell me a story.")
        self.assertTrue(self.app.response.startswith("creative 0.6"))

    def test_log_has_steps_and_errors_but_no_words(self):
        app, path = self.app, self.data / "log"
        processes.open_log(path)
        self.addCleanup(setattr, processes, "log_file", None)
        self.addCleanup(processes.log_file.close)
        self.ask("What is the capital of China?")

        def broken(words, history, tier, on_part, wanted):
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
        self.assertEqual(self.credit(), "Looked at: Note “Lockers”")
        app.set_mode("quick")
        self.ask("What is my locker number?")
        self.assertNotIn("42", app.response)
        self.assertEqual(self.credit(), "")

    def test_store_saves_the_last_completed_answer_in_both_modes(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        for mode, answer in (("hermes", "Synthetic turn 1"), ("quick", "The second answer.")):
            with self.subTest(mode=mode):
                app.set_mode(mode)
                app.ask_model = lambda *args, answer=answer: answer
                self.ask("What was the test answer?")
                self.assertEqual(app.response, answer)
                app.clear()
                self.ask("Store that for me")
                self.assertEqual(app.response, agent.SAVED)
                daily = next((notes.vault / "Orbitpat").glob("*.md"))
                self.assertIn(answer, daily.read_text())
                self.assertNotIn("What was the test answer?", daily.read_text())
                self.assertTrue(notes.confirms(app.turns[-1].save_receipt))
        self.assertEqual(len(self.asked), 1)

    def test_local_timer_and_reminder_route_without_a_model(self):
        from orbitpat import alerts, sentences

        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        for mode in ("hermes", "quick"):
            with self.subTest(mode=mode):
                app.set_mode(mode)
                self.ask("Set a timer for ten minutes.")
                self.assertIn("Timer set", app.response)
                self.ask("Cancel the timer.")
                self.assertIn("Timer cancelled", app.response)
                self.ask("Remind me in two minutes to check the tea.")
                self.assertIn("Reminder set", app.response)
                self.ask("Cancel the reminder.")
                self.assertIn("Reminder cancelled", app.response)
                for words, guidance in (
                    ("Can you add a reminder to check the oven in ten minutes?", alerts.HOW_TO_ALERT),
                    ("Could you save our conversation?", sentences.HOW_TO_SAVE_ONE),
                    ("Could you save my last two replies?", sentences.HOW_TO_SAVE_ONE),
                ):
                    self.ask(words)
                    self.assertEqual(app.response, guidance)
                    self.assertFalse(app.alerts.pending)
                    self.assertIsNone(app.last_storable)
                    self.ask("Store that for me")
                    self.assertFalse(list(notes.vault.rglob("*.md")))
        self.assertFalse(self.asked)
        self.assertFalse(hasattr(app, "ask_question"))

    def test_store_refuses_inaccessible_and_replaced_storage(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        for mode in ("hermes", "quick"):
            app.set_mode(mode)
            self.ask("Remember that a control note exists.")
            daily = next((notes.vault / "Orbitpat").glob("*.md"))
            original = daily.read_text()
            self.ask("What was the test answer?")
            notes.on = False
            self.ask("Store that for me")
            self.assertIn("Notes are off", app.response)
            self.assertEqual(daily.read_text(), original)
            notes.on = True

            self.ask("What was the test answer?")
            away = daily.parent.with_name(f"previous-{mode}")
            daily.parent.rename(away)
            daily.parent.mkdir()
            self.ask("Store that for me")
            self.assertIn("folder changed", app.response)
            self.assertEqual((away / daily.name).read_text(), original)
            self.assertFalse(list(daily.parent.glob("*.md")))
            daily.parent.rmdir()
            away.rename(daily.parent)
            app.notes.refresh()
            app.memory_generation = app.notes.generation

            self.ask("What was the test answer?")
            daily.unlink()
            daily.symlink_to(away / "unexpected.md")
            self.ask("Store that for me")
            self.assertIn("couldn’t save", app.response)
            self.assertTrue(daily.is_symlink())
            self.assertFalse((away / "unexpected.md").exists())
            daily.unlink()

    def test_store_can_create_its_folder_or_append_to_its_own_source(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        other = notes.vault / "Lockers.md"
        other.write_bytes(b"My locker number is 42.\n")
        daily = notes.vault / "Orbitpat" / (time.strftime("%Y-%m-%d") + ".md")
        for initial in (b"", b"My locker number is 42.\n"):
            with self.subTest(initial=initial):
                if initial:
                    other.unlink()
                    daily.write_bytes(initial)
                self.ask("What is my locker number?")
                selected = app.last_storable
                self.assertTrue(selected.note_files)
                self.ask("Store that for me")
                self.assertEqual(app.response, agent.SAVED)
                receipt = app.turns[-1].save_receipt
                self.assertTrue(notes.confirms(receipt))
                day, entry = receipt[0].split(" ", 1)
                header = initial or f"---\ncreated: {day}\ntags: [orbitpat]\n---\n\n".encode()
                expected = header + f"- {entry}\n".encode()
                self.assertEqual(daily.read_bytes(), expected)
                self.assertFalse(app.delivery_current(selected))
                self.ask("Store that for me")
                self.assertIn("no completed answer", app.response)
                self.assertEqual(daily.read_bytes(), expected)

    def test_store_does_not_take_a_receipt_or_alert_from_the_transcript(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        for words in ("Store that for me", "Set a timer for ten minutes."):
            self.ask(words)
            self.ask("Store that for me")
            self.assertIn("no completed answer", app.response)
            self.assertFalse(list(notes.vault.rglob("*.md")))

    def test_store_refuses_a_revoked_answer_source(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        (notes.vault / "Orbitpat").mkdir(exist_ok=True)
        source = notes.vault / "Lockers.md"
        source.write_text("My locker number is 42.")
        self.ask("What is my locker number?")
        self.assertIn("My locker number is 42.", self.asked[-1][0])
        self.assertTrue(app.last_storable.note_files)
        self.ask("Store that for me")
        self.assertEqual(app.response, agent.SAVED)
        daily = next((notes.vault / "Orbitpat").glob("*.md"))
        self.assertIn("Synthetic turn 1", daily.read_text())
        daily.unlink()
        self.ask("What is my locker number?")
        self.assertTrue(app.last_storable.note_files)
        notes.on = False
        notes.on = True
        self.ask("Store that for me")
        self.assertIn("source changed", app.response)
        self.assertFalse(list((notes.vault / "Orbitpat").glob("*.md")))

    def test_store_checks_delivery_and_does_not_repeat_a_job(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        work = app.work
        for mode, disruption in (("quick", "duplicate"), ("hermes", "edit"), ("hermes", "stop")):
            with self.subTest(disruption=disruption):
                app.set_mode(mode)
                self.ask("What was the test answer?")
                answer = app.response
                held = {}

                def hold_store(key, job, held=held):
                    if key == "stored_answer":
                        held["job"] = job
                    else:
                        work(key, job)

                app.work = hold_store
                self.review("Store that for me")
                app.ask()
                number = app.turn
                result = app.request.run(held["job"])
                self.assertEqual(result, agent.SAVED)
                daily = next((notes.vault / "Orbitpat").glob("*.md"))
                if disruption == "duplicate":
                    self.assertIsNone(app.request.run(held["job"]))
                elif disruption == "edit":
                    daily.write_text(daily.read_text() + "\nEdited before delivery.\n")
                else:
                    app.stop_answer()
                app.events.put((number, "stored_answer", result))
                app.events.put((number, "stored_answer", result))
                app.pump()
                self.assertEqual(daily.read_text().count(answer), 1)
                if disruption == "duplicate":
                    self.assertEqual(app.response, agent.SAVED)
                elif disruption == "stop":
                    self.assertNotEqual(app.response, agent.SAVED)
                    app.work = work
                    before = daily.read_bytes()
                    self.ask("Store that for me")
                    self.assertIn("no completed answer", app.response)
                    self.assertEqual(daily.read_bytes(), before)
                else:
                    self.assertNotEqual(app.response, agent.SAVED)
                    self.assertFalse(any(turn.answer == agent.SAVED for turn in app.transcript.turns))
                daily.unlink()
                app.work = work

    def test_local_command_review_and_ambiguous_alerts(self):
        app = self.app
        app.get_ready = mock.Mock(side_effect=AssertionError("local command preloaded a model"))
        for words in ("Store that for me", "Set a timer for ten minutes.", "Remind me at five to call Mum."):
            app.heard(words)
            self.assertEqual(app.state, "review")
        self.ask("Remind me at five to call Mum.")
        self.assertIn("Remind me in ten minutes", app.response)
        self.assertFalse(app.alerts.pending)
        self.ask("Set a timer for zero seconds.")
        self.assertFalse(app.alerts.pending)
        self.ask("Set a timer for twenty-five hours.")
        self.assertFalse(app.alerts.pending)
        self.assertFalse(self.asked)

    def test_hands_free_routes_store_and_alert_commands(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        self.ask("What was the test answer?")
        app.auto = True
        app.listen_soon = mock.Mock()
        self.assertTrue(app.auto_event("heard", "Store that for me."))
        self.wait_for(lambda: app.state == "done", "the hands-free save")
        self.assertEqual(app.response, agent.SAVED)
        self.assertTrue(notes.confirms(app.just_saved))
        self.assertTrue(app.auto_event("heard", "Set a timer for ten minutes."))
        self.assertIn("Timer set", app.response)
        self.assertIn("timer", app.alerts.pending)
        self.assertEqual(len(self.asked), 1)

    def test_unseen_missed_reminder_survives_queued_replacement_and_warnings(self):
        app = self.app
        now = [0, 0]
        app.alerts = alerts.Alerts(clock=lambda: tuple(now))
        played = fake_paplay(self, self.data)
        self.ask("Set a one second timer.")
        self.ask("Remind me in ten seconds to take out the bread.")
        app.auto = True
        app.listen_soon = mock.Mock()
        label = "check the washing machine and put the clothes in the dryer"
        app.events.put((app.turn, "heard", f"Remind me in five minutes to {label}."))
        now[:] = [1, 30]
        app.pump()
        missed = "Missed reminder · take out the bread"
        self.assertIn(missed, self.line())
        self.assertEqual(app.alerts.pending, {"reminder": (330, label)})
        app.auto = False
        app.clear()
        app.speech = True
        app.muted = lambda: True
        app.refresh()
        self.assertIn("muted", self.line())
        self.assertIn(missed, self.line())
        app.unconfirmed = "save"
        app.refresh()
        self.assertIn(app.note_warning, self.line())
        self.assertIn(missed, self.line())
        self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
        self.assertFalse(played())

        now[:] = [301, 330]
        app.pump()
        self.assertIn(missed, self.line())
        self.assertIn("Missed timer", self.line())
        self.assertIn(app.note_warning, self.line())
        self.assertIn("Reminder due", self.line())
        for width, height in ((1184, 680), (960, 600)):
            app.root.geometry(f"{width}x{height}+0+0")
            self.wait_for(lambda size=(width, height): app.size == size, "the resized layout")
            left, top, right, bottom = app.cv.bbox(app.topline)
            self.assertTrue(0 <= left < right <= width and 0 <= top < bottom <= height)
        expected = audio.to_pcm(alerts.chime())
        self.wait_for(lambda: played() == [expected], "one complete alert through paplay")

    def test_awake_alert_audio_and_missed_resume_through_the_window(self):
        app = self.app
        played = fake_paplay(self, self.data)
        now = [100, 100]
        app.alerts = alerts.Alerts(clock=lambda: tuple(now))
        self.ask("Set a timer for ten seconds.")
        self.ask("Set a timer for two seconds.")
        self.assertIn("already running", app.response)
        now[:] = [110, 110]
        expected = audio.to_pcm(alerts.chime())
        self.wait_for(lambda: played() == [expected], "one complete alert through paplay")
        self.assertIn("Timer due", self.line())
        app.pump()
        self.assertEqual(played(), [expected])

        app.set_mode("quick")
        self.ask("Remind me in ten seconds to check the tea.")
        self.ask("Set a timer for ten seconds.")
        self.ask("Cancel the timer.")
        now[:] = [111, 121]
        self.wait_for(lambda: "Missed reminder · check the tea" in self.line(), "a missed alert after resume")
        self.assertNotIn("Missed timer", self.line())
        app.pump()
        self.assertEqual(played(), [expected])

        self.ask("Set a timer for ten seconds.")
        app.close()
        now[:] = [130, 140]
        self.assertFalse(app.alerts.tick())
        self.assertFalse(app.alerts.pending)
        self.assertEqual(played(), [expected])

    def test_saving_a_note_needs_no_model(self):
        app, saved = self.app, []
        app.notes.save = lambda text, *, wanted, receipt: saved.append(text) or "2026-12-17"
        self.review("Remember that my locker is 42")
        self.assertEqual(app.left.text, "Save note")
        app.ask()
        self.wait_for(lambda: app.state == "done", "the saved note")
        self.assertEqual((saved, self.asked), (["my locker is 42"], []))

        def broken(text, *, wanted, receipt):
            raise OSError("read-only")

        app.notes.save = broken
        self.review("Remember that my locker is 43")
        app.ask()
        self.wait_for(lambda: app.state == "error", "the failure")
        self.assertEqual(app.view[0], "The note was not saved")
        self.converse("Remember that my locker is 44")
        self.press()
        self.listening("The note was not saved")
        app.stop_auto()
        app.toggle_notes()
        self.ask("Remember that my locker is 45")
        self.assertEqual(self.asked[-1][0], "Remember that my locker is 45", "with notes off, Hermes gets the words")

    def learn(self, words, kept=("My name is Ana",)):
        """Says something to Hermes, with a stand-in for the model that picks the facts and for the note."""
        app, self.picked = self.app, []
        app.picker.ready = lambda: True
        app.picker.pick = lambda statements, stop: self.picked.append(statements) or (list(kept), len(statements))
        app.notes.unknown = list
        app.notes.learn = lambda found: [f"2026-12-17: {fact}" for fact in found]
        app.notes.unlearn = lambda lines, **options: self.dropped.extend(lines)
        self.dropped = []
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            self.ask(words)

    def test_facts_are_remembered_and_undone(self):
        app = self.app
        self.assertFalse(app.undo_button.visible)
        self.learn("My name is Ana. What is the capital of China?")
        self.wait_for(lambda: app.remembered, "the fact")
        self.assertEqual(self.picked, [["My name is Ana"]], "the question and the answer are not looked at")
        self.assertIn("I’ll remember: “My name is Ana”", self.seen())
        self.assertIn("undo_button", self.walk())
        app.set_focus(app.undo_button)
        app.root.event_generate("<Return>")
        self.wait_for(lambda: self.dropped, "the removal")
        self.assertEqual(self.dropped, ["2026-12-17: My name is Ana"])
        self.assertFalse("I’ll remember" in self.seen() or app.undo_button.visible)
        self.assertIs(app.focus, app.left)

    def notes_worker(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap cannot create namespaces")
            self.skipTest("bubblewrap cannot create namespaces")
        return self.app.notes

    def test_stop_while_queued_behind_undo_leaves_its_worker_and_an_idle_model_alone(self):
        app, notes = self.app, self.notes_worker()
        lines = notes.learn(["I like tea"])
        app._offer(lines)
        worker = notes.process
        idle = app.hermes.process = processes.start(["sleep", "60"], stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(idle.kill)
        app.get_ready = lambda *args: None
        writing, release, queued = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(release.set)
        write = worker.stdin.write

        def hold(data):
            writing.set()
            if not release.wait(10):
                raise TimeoutError
            return write(data)

        def find(words):
            queued.set()
            return notes.find(words)

        app.sources = [find]
        with mock.patch.object(worker.stdin, "write", hold):
            app.undo()
            self.wait_for(writing.is_set, "Undo to own the worker")
            self.review("What is Mars?")
            app.ask()
            self.wait_for(queued.is_set, "the next question to need notes")
            self.press("Escape")
            release.set()
            self.wait_for(lambda: app.undoing is None, "Undo to finish")
        self.assertFalse(notes.facts())
        self.assertIsNone(worker.poll())
        self.assertIsNone(idle.poll())
        self.assertEqual((app.state, app.remembered), ("idle", []))

    def test_a_failed_undo_survives_recording_and_retries_only_the_original_offer(self):
        app, notes = self.app, self.notes_worker()
        self.converse()
        self.mic("noise")
        app.speech = False
        app.speech_engine.get_ready = lambda: None
        first = notes.learn(["I like tea"])
        app.added.extend(first)
        app._offer(first)
        copy = notes.vault / "Orbitpat" / ".orbitpat-copy"
        copy.mkdir()
        with notes.lock:
            app.undo()
            app.record()
            self.wait_for(lambda: self.pill() == "Mic live", "a new recording")
        self.wait_for(lambda: app.remembered == first, "the failed Undo")
        self.assertEqual(app.state, "recording")
        self.assertIn("Undo failed", self.line())
        self.assertIsNone(app.mic.poll())
        app.stop_answer()
        self.assertIn("Undo failed", self.seen())
        self.assertEqual(app.undo_button.text, "Retry Undo")
        self.assertEqual(app.added, first)
        copy.rmdir()
        second = notes.learn(["I like coffee"])
        app.added.extend(second)
        app.learned(None, [], second)
        self.assertEqual(app.remembered, first)
        app.undo_button.action()
        self.wait_for(lambda: app.undoing is None, "the retry")
        self.assertEqual((notes.facts(), app.added, app.remembered), (second, second, second))
        self.assertEqual(app.undo_button.text, "Undo")

    def test_retry_undo_cannot_delete_a_later_copy_of_the_same_fact(self):
        app, notes = self.app, self.notes_worker()
        (line,) = notes.learn(["I like tea"])
        app.added.append(line)
        app._offer([line])
        first, later = object(), object()
        app.said_in["I like tea"] = [first]
        with mock.patch.object(notes, "unlearn", side_effect=OSError):
            app.undo()
            self.wait_for(lambda: app.retry_undo, "the failed Undo")
        notes.unlearn([line])
        replacement = notes.learn(["I like tea"])
        app.added.extend(replacement)
        app.said_in["I like tea"].append(later)
        app.learned(None, [], replacement)
        app.undo_button.action()
        self.wait_for(lambda: app.undoing is None, "the old retry")
        self.assertEqual((notes.facts(), app.remembered), (replacement, replacement))
        self.assertIs(app.added[0], replacement[0])
        self.assertEqual(app.said_in["I like tea"], [later])

    def test_a_failed_undo_never_makes_an_unseen_offer_the_target_of_forget_that(self):
        app, notes = self.app, self.notes_worker()
        tea = notes.learn(["I like tea"])
        app._offer(tea)
        with mock.patch.object(notes, "unlearn", side_effect=OSError):
            app.undo()
            self.wait_for(lambda: app.retry_undo, "the failed Undo")
        self.ask("What is Mars?")
        coffee = notes.learn(["I like coffee"])
        app.learned(None, [], coffee)
        self.assertIn("I like tea", self.seen())
        self.assertNotIn("I like coffee", self.seen())
        self.ask("Forget that.")
        self.assertIn("exactly what", app.response)
        self.assertEqual(notes.facts(), tea + coffee)

    def test_recording_while_retry_is_pending_keeps_the_displayed_fact_and_save_ambiguous(self):
        app, notes = self.app, self.notes_worker()
        self.fail_undo(notes.learn(["I like tea"]))
        coffee = notes.learn(["I like coffee"])
        app.added.extend(coffee)
        app.learned(None, [], coffee)
        self.ask("Remember that my locker is 42.")
        self.assertIn("“Forget that” removes the new note", self.seen())
        self.assertNotIn("I like coffee", self.seen())
        with notes.lock:
            app.undo()
            self.assertIn("I like coffee", self.seen())
            self.assertFalse(app.undo_button.visible)
            app.show("recording", "", "")
        self.wait_for(lambda: app.undoing is None, "the completed retry")
        before = notes.facts()
        self.assertEqual(set(map(facts.bare, before)), {"I like coffee", "my locker is 42."})
        self.ask("Forget that.")
        self.assertIn("Which should I forget", app.response)
        self.assertEqual(notes.facts(), before)

    def test_redisplaying_a_fact_after_mic_failure_keeps_it_beside_the_new_save(self):
        app, notes = self.app, self.notes_worker()
        with mock.patch.object(app, "mic_status", return_value=("", "missing")):
            app.record()
        self.assertEqual(app.state, "error")
        app.learned(None, [], notes.learn(["I like tea"]))
        self.assertIn("I like tea", self.seen())
        app.show("recording", "", "")
        self.ask("Remember that my locker is 42.")
        self.assertIn("I like tea", self.seen())
        before = notes.facts()
        app.toggle_learning()
        app.show("recording", "", "")
        self.ask("Forget that.")
        self.assertIn("Which should I forget", app.response)
        self.assertEqual(notes.facts(), before)

    def test_redisplaying_a_fact_does_not_make_a_second_forget_delete_it(self):
        app, notes = self.app, self.notes_worker()
        exchange = notes._exchange

        def lose_reply(*args):
            exchange(*args)
            raise Unconfirmed

        with mock.patch.object(notes, "_exchange", lose_reply):
            self.review("Remember that my locker is 42.")
            app.ask()
            self.wait_for(lambda: app.state == "error", "the lost acknowledgement")
        lines = notes.learn(["I like tea"])
        app.added.extend(lines)
        app.learned(None, [], lines)
        before = notes.facts()
        self.ask("Forget that.")
        self.assertIn("couldn’t confirm", app.response)
        self.assertIn("I like tea", self.seen())
        self.ask("Forget that.")
        self.assertEqual(notes.facts(), before)

    def test_retry_undo_refuses_an_external_duplicate_or_replacement(self):
        app, notes = self.app, self.notes_worker()
        unlearn = notes.unlearn
        for removed in (False, True):
            with self.subTest(removed=removed):
                lines = notes.learn(["I like tea" if removed else "I like coffee"])
                app._offer(lines)
                path = next((notes.vault / "Orbitpat").glob("*.md"))
                original = path.read_bytes()

                def fail(*args, removed=removed, **kwargs):
                    if removed:
                        # The worker committed the change but its response never arrived.
                        with mock.patch.object(notes, "_exchange", lost):
                            unlearn(*args, **kwargs)
                    raise OSError

                exchange = notes._exchange

                def lost(*args, exchange=exchange):
                    exchange(*args)
                    raise OSError

                with mock.patch.object(notes, "unlearn", fail):
                    app.undo()
                    self.wait_for(lambda: app.retry_undo, "Retry Undo")
                if removed:
                    self.assertNotIn(lines[0].encode(), path.read_bytes())
                    replacement = path.with_suffix(".new")
                    replacement.write_bytes(original)  # Even a byte-identical replacement is a different file.
                    replacement.replace(path)
                else:
                    with path.open("a") as out:
                        out.write(f"## Added elsewhere\n- {lines[0]}\n")
                edited = path.read_bytes()
                app.undo()
                self.wait_for(lambda: app.undoing is None, "revision check")
                self.assertIn("The note changed", self.seen())
                self.assertFalse(app.undo_button.visible)
                self.assertEqual(path.read_bytes(), edited)

    def fail_undo(self, lines):
        app = self.app
        app.added.extend(lines)
        app._offer(lines)
        with mock.patch.object(app.notes, "unlearn", side_effect=OSError):
            app.undo()
            self.wait_for(lambda: app.retry_undo, "Retry Undo")

    def test_retry_conflict_survives_an_answer_in_the_same_repaint(self):
        app, notes = self.app, self.notes_worker()
        self.fail_undo(notes.learn(["I like tea"]))
        path = notes.vault / "Orbitpat" / "About me.md"
        with path.open("a") as out:
            out.write("External edit\n")
        before = path.read_bytes()
        put = app.events.put
        queued = {key: threading.Event() for key in ("undo_changed", "answer")}

        def track(item):
            put(item)
            if item[1] in queued:
                queued[item[1]].set()

        with mock.patch.object(app.events, "put", track):
            with notes.lock:
                app.undo()
                app.next_request()
                self.review("What is Mars?")
            self.assertTrue(queued["undo_changed"].wait(5))
            app.ask()
            self.assertTrue(queued["answer"].wait(5))  # No Tk pump between these events.
            self.wait_for(lambda: app.state == "done", "the answer")
        self.assertIn("The note changed", self.line())
        self.assertIn("Synthetic turn", self.seen())
        self.assertEqual(path.read_bytes(), before)
        app.reset_chat()
        self.assertNotIn("The note changed", self.seen())

    def test_interrupted_first_undo_leaves_the_displaced_note_for_recovery(self):
        from orbitpat import notes

        app, client = self.app, self.notes_worker()
        worker = self.data / "interrupted.py"
        source = notes.WORKER.read_text()
        anchor = "            exchange(backup, full, before, original)\n"
        self.assertEqual(source.count(anchor), 1)
        worker.write_text(source.replace(anchor, anchor + "            os._exit(79)\n"))
        with mock.patch.object(notes, "WORKER", worker):
            lines = client.learn(["I like tea", "I keep bees"])
            path = client.vault / "Orbitpat" / "About me.md"
            original = path.read_bytes()
            app.added.extend(lines)
            app._offer(lines[:1])
            app.undo()
            self.wait_for(lambda: app.undoing is None, "the missing Undo receipt")
        self.assertIn(".orbitpat-copy", self.line())
        backup = path.with_name(".orbitpat-copy")
        self.assertEqual(backup.read_bytes(), original)
        edited = original.replace(f"- {lines[0]}\n".encode(), b"") + b"An unrelated manual edit\n"
        with path.open("ab") as out:
            out.write(b"An unrelated manual edit\n")
        client.stop()
        self.assertEqual(client.facts(), lines[1:])
        self.assertTrue(app.retry_undo)
        app.undo()
        self.wait_for(lambda: app.undoing is None, "the stale receipt")
        self.assertFalse(app.retry_undo)
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(backup.read_bytes(), original)
        self.assertIn(".orbitpat-copy", self.line())
        app.reset_chat()
        self.assertNotIn(".orbitpat-copy", self.seen())

    def test_lost_retry_reply_gives_recovery_instructions(self):
        app, notes = self.app, self.notes_worker()
        self.fail_undo(notes.learn(["I like tea"]))
        with mock.patch.object(notes, "unlearn", side_effect=Unconfirmed):
            app.undo()
            self.wait_for(lambda: app.undoing is None, "the interruption")
        app.refresh()
        self.assertIn(".orbitpat-copy-", self.line())
        app.toggle_notes()
        self.assertNotIn(".orbitpat-copy-", self.seen())
        self.assertFalse(app.remembered)

    def test_recovery_advice_follows_the_chat_without_reviving_old_controls(self):
        app = self.app
        warning = "Undo interrupted. " + ui.remember.RECOVERY
        for key, data in (("undo_changed", True), ("note_warning", warning)):
            with self.subTest(key=key):
                memory = app.memory
                app.set_mode("quick")
                app.events.put((memory, key, data))
                app.events.put((memory, "fail", "note"))
                self.wait_for(app.events.empty, "the stale notifications")
                app.set_mode("hermes")
                app.toggle_learning()
                app.toggle_learning()
                app.refresh()
                self.assertIn(".orbitpat-copy-", self.line())
                self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
                self.assertFalse(app.undo_button.visible or app.remembered)
                if key == "undo_changed":
                    app.reset_chat()
                else:
                    app.toggle_notes()
                    app.toggle_notes()
                app.events.put((memory, key, data))
                self.wait_for(app.events.empty, "the notification from a forgotten chat")
                self.assertNotIn(".orbitpat-copy-", self.seen())

    def test_a_daily_save_and_a_later_visible_fact_require_clarification(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 60000):
            self.ask("I like tea.")
            self.ask("Remember that my locker is 42.")
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            app.mind_memory()
            self.wait_for(lambda: app.remembered, "the delayed fact")
        self.assertIn("I’ll remember: “I like tea”", self.seen())
        before = notes.facts()
        self.ask("Forget that.")
        self.assertEqual(notes.facts(), before)
        self.assertIn("Which should I forget", app.response)

    def test_hands_free_forget_after_a_daily_save_and_an_idle_offer(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        self.converse("I like tea.", "Remember that my locker is 42.", "Okay, stop.", "Forget that.", "Okay, stop.")
        app.push_to_talk = False
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            self.press()
            self.wait_for(lambda: not app.auto and app.remembered, "the offer")
        self.assertIn("I like tea", self.seen())
        before = notes.facts()
        self.press()
        self.wait_for(lambda: not app.auto and len(app.turns) == 3, "the next conversation")
        self.assertEqual(notes.facts(), before)
        self.assertIn("Which should I forget", app.turns[-1].answer)

    def test_stop_and_learning_off_cannot_choose_between_a_save_and_a_visible_fact(self):
        app, notes = self.app, self.notes_worker()
        work = app.work
        for auto in (False, True):
            for first in ("learned", "note"):
                for disable in (False, True):
                    with self.subTest(auto=auto, first=first, disable=disable):
                        app.reset_chat()
                        if not app.learns:
                            app.toggle_learning()
                        app.push_to_talk = not auto
                        fact = f"I like tea number {len(notes.facts())}"
                        lines = notes.learn([fact])
                        app.added.extend(lines)
                        self.review("Remember that my locker is 42.")
                        app.auto = auto
                        stop = app.stop_learning = threading.Event()
                        event = (app.memory, "learned", (stop, [fact], lines))

                        def complete(key, job, first=first, event=event):
                            if first == "learned":
                                app.events.put(event)
                            worker = work(key, job)
                            worker.join(5)
                            self.assertFalse(worker.is_alive())
                            if first == "note":
                                app.events.put(event)
                            return worker

                        with mock.patch.object(app, "work", complete):
                            app.ask()
                        self.assertTrue(app.just_saved)
                        app.step_back()  # Both writes are finished, neither event has reached Tk.
                        self.wait_for(lambda: app.remembered and not app.note_jobs, "the fact")
                        self.assertIn(fact, self.seen())
                        if disable:
                            app.toggle_learning()
                            app.refresh()
                            self.assertNotIn(fact, self.seen())
                        before = notes.facts()
                        self.ask("Forget that.")
                        self.assertEqual(notes.facts(), before)
                        self.assertIn("Which should I forget", app.response)

    def test_delayed_removals_reconcile_ownership_after_tabs_and_learning_changes(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        put = app.events.put
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            for key in ("undone", "forgot"):
                for tabs in (False, True):
                    with self.subTest(key=key, tabs=tabs):
                        app.reset_chat()
                        self.ask("I live in Paris.")
                        self.wait_for(lambda: app.remembered, "the first Paris")
                        committed = threading.Event()

                        def track(event, key=key, committed=committed):
                            put(event)
                            if event[1] == key:
                                committed.set()

                        with mock.patch.object(app.events, "put", track):
                            if key == "undone":
                                app.undo()
                            else:
                                self.review("Forget that.")
                                app.ask()
                            self.assertTrue(committed.wait(5))
                        if key == "forgot":
                            app.stop_answer()
                        if tabs:
                            app.set_mode("quick")
                            app.set_mode("hermes")
                        else:
                            app.toggle_learning()
                            app.toggle_learning()
                        self.wait_for(app.events.empty, "the delayed removal")
                        self.assertFalse(app.remembered or app.added or app.said_in)
                        self.ask("I live in Paris.")
                        self.wait_for(lambda: app.remembered, "the second Paris")
                        self.ask("No, I said Perris.")
                        self.wait_for(lambda: "Perris" in app.memory_text, "the corrected city")
                        self.assertEqual(list(map(facts.bare, notes.facts())), ["I live in Perris"])
                        app.undo()
                        self.wait_for(lambda: app.undoing is None, "clearing the corrected city")

    def test_removal_receipts_match_original_lines_and_owners_only_in_the_same_chat(self):
        app, tea = self.app, "I like tea"
        line = "2026-12-01: I like tea"
        old, new = object(), object()
        for switch in ("learning", "tabs", "clear", "notes"):
            with self.subTest(switch=switch):
                memory = app.memory
                app.added, app.said_in = [line], {tea: [old]}
                if switch == "learning":
                    app.toggle_learning()
                    app.toggle_learning()
                elif switch == "tabs":
                    app.set_mode("quick")
                    app.set_mode("hermes")
                elif switch == "clear":
                    app.reset_chat()
                else:
                    app.toggle_notes()
                    app.toggle_notes()
                if switch in ("clear", "notes"):
                    self.assertFalse(app.added or app.said_in)
                    # Even reused objects cannot give an old job access to a new chat.
                    app.added, app.said_in = [line], {tea: [old]}
                fresh = line.encode().decode()
                app.added.append(fresh)
                app.said_in[tea].append(new)
                app._offer([fresh])
                app.events.put((memory, "undone", ([line], [], {tea: [old]}, [line])))
                self.wait_for(app.events.empty, "the old removal")
                expected = [new] if switch in ("learning", "tabs") else [old, new]
                self.assertEqual(app.said_in[tea], expected)
                self.assertEqual(len(app.added), len(expected))
                self.assertIs(app.added[-1], fresh)
                self.assertIs(app.remembered[0], fresh)
                app.forgot(["2026-12-01 11:15 I like tea"], [], {tea: [new]}, [])
                self.assertEqual(app.said_in[tea], expected)

    def test_the_newer_save_remains_visible_and_actionable_beside_retry_undo(self):
        app, notes = self.app, self.notes_worker()
        self.fail_undo(notes.learn(["I like tea"]))
        for auto in (False, True):
            with self.subTest(auto=auto):
                app.push_to_talk = not auto
                save = "Remember that my locker is 42."
                if auto:
                    self.converse(save, "Okay, stop.", "Forget that.", "Okay, stop.")
                    self.press()
                    self.wait_for(lambda: not app.auto and app.just_saved, "the saved note")
                else:
                    self.ask(save)
                self.assertIn("I like tea", self.seen())
                self.assertIn("“Forget that” removes the new note", self.seen())
                self.assertIn("my locker is 42", self.seen())
                self.assertEqual(app.undo_button.text, "Retry Undo")
                if auto:
                    self.press()
                    self.wait_for(lambda: not app.auto and not app.just_saved, "the removal")
                else:
                    self.ask("Forget that.")
                self.assertEqual(list(map(facts.bare, notes.facts())), ["I like tea"])
                self.assertTrue(app.retry_undo)

    def test_correction_ownership_survives_returning_to_the_same_chat(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            self.ask("I live in Paris.")
            self.wait_for(lambda: app.remembered, "the fact")
            app.set_mode("quick")
            self.assertFalse(app.turns or app.remembered)
            app.set_mode("hermes")
            self.ask("No, I said Perris.")
            self.wait_for(lambda: app.remembered, "the corrected fact")
        self.assertEqual(list(map(facts.bare, notes.facts())), ["I live in Perris"])
        app.toggle_learning()
        self.ask("No, I said Paris.")
        self.wait_for(lambda: not notes.facts(), "the correction with learning off", 3)
        self.assertFalse(app.waiting or app.remembered)

    def test_a_pending_correction_rechecks_ownership_in_the_retained_chat(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        unlearn = notes.unlearn
        for change in ("tabs", "learning", "later owner", "clear", "notes off"):
            with self.subTest(change=change), mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                app.reset_chat()
                if lines := notes.facts():
                    unlearn(lines)
                self.ask("I live in Paris.")
                self.wait_for(lambda: app.remembered, "the original fact")
                resume, workers = threading.Event(), []

                def hold(*args, resume=resume, workers=workers, **kwargs):
                    workers.append(threading.current_thread())
                    if resume.wait(10):
                        unlearn(*args, **kwargs)

                with (
                    mock.patch.object(notes, "unlearn", hold),
                    mock.patch.object(notes, "_request", wraps=notes._request) as request,
                ):
                    try:
                        self.ask("No, I said Perris.")
                        self.wait_for(lambda workers=workers: workers and "Perris" in app.memory_text, "the correction")
                        if change == "tabs":
                            app.set_mode("quick")
                            app.set_mode("hermes")
                        elif change == "learning":
                            app.toggle_learning()
                            app.toggle_learning()
                        elif change == "later owner":
                            self.ask("I live in Paris.")
                        elif change == "clear":
                            app.reset_chat()
                        else:
                            app.toggle_notes()
                            app.toggle_notes()
                    finally:
                        resume.set()
                        for thread in workers:
                            thread.join(5)
                            self.assertFalse(thread.is_alive())
                self.wait_for(app.events.empty, "the correction notification")
                expected = {"I live in Perris"}
                if change not in ("tabs", "learning"):
                    expected.add("I live in Paris")
                    self.assertFalse(any("drop" in call.args[0] for call in request.call_args_list))
                self.assertEqual(set(map(facts.bare, notes.facts())), expected)

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 10)
    def test_a_later_owner_protects_only_its_part_of_a_correction(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        self.ask("I live in Paris and I like copy.")
        self.wait_for(lambda: len(app.remembered) == 2, "the two mistaken facts")
        original, unlearn = app.remembered[0], notes.unlearn
        ready, resume, workers = threading.Event(), threading.Event(), []

        def delayed(*args, **kwargs):
            workers.append(threading.current_thread())
            ready.set()
            if resume.wait(10):
                return unlearn(*args, **kwargs)

        with mock.patch.object(notes, "unlearn", delayed):
            try:
                self.ask("No, I said I live in Perris and I like coffee.")
                self.wait_for(lambda: ready.is_set() and "coffee" in app.memory_text, "the corrected facts")
                app.set_mode("quick")
                app.set_mode("hermes")
                self.ask("I live in Paris.")
            finally:
                resume.set()
                for thread in workers:
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
        self.wait_for(app.events.empty, "the correction notification")
        expected = ["I live in Paris", "I live in Perris", "I like coffee"]
        self.assertEqual(list(map(facts.bare, notes.facts())), expected)
        self.assertEqual(list(map(facts.bare, app.added)), expected)
        self.assertIs(app.added[0], original)
        self.assertIs(app.said_in["I live in Paris"][0], app.turns[-1])

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 10)
    def test_a_correction_sees_learning_after_an_unrelated_removal(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        self.ask("I like tea.")
        self.wait_for(lambda: app.remembered, "the earlier offer")
        tea, learn = app.remembered, notes.learn
        notes.unlearn(tea)
        ready, resume = threading.Event(), threading.Event()

        def delayed(words):
            ready.set()
            if resume.wait(10):
                return learn(words)

        with mock.patch.object(notes, "learn", delayed):
            try:
                self.ask("I live in Paris.")
                self.wait_for(ready.is_set, "the pending write")
                self.ask("No, I said Perris.")
                app.memory_event(app.memory, "undone", (tea, [], {}, tea))
            finally:
                resume.set()
            self.wait_for(
                lambda: "Perris" in app.memory_text and "I live in Paris" not in map(facts.bare, app.added),
                "the corrected offer",
                4,
            )
        self.assertEqual(list(map(facts.bare, notes.facts())), ["I live in Perris"])

    def test_learning_off_keeps_confirmed_and_unconfirmed_daily_receipts(self):
        app, notes = self.app, self.notes_worker()
        self.ask("Remember that my locker is 42.")
        app.toggle_learning()
        self.ask("Forget that.")
        self.assertFalse(notes.facts())
        app.toggle_learning()
        exchange = notes._exchange

        def lose_reply(*args):
            exchange(*args)
            raise Unconfirmed

        with mock.patch.object(notes, "_exchange", lose_reply):
            self.review("Remember that my locker is 43.")
            app.ask()
            self.wait_for(lambda: app.state == "error", "the interruption")
        app.toggle_learning()
        self.ask("Forget that.")
        self.assertIn("couldn’t confirm", app.response)
        self.assertEqual(list(map(facts.bare, notes.facts())), ["my locker is 43."])

    def test_correction_after_failed_undo_preserves_an_external_replacement(self):
        app, notes = self.app, self.notes_worker()
        self.ask("I live in Paris.")
        app.said_in["I live in Paris"] = [app.turns[-1]]
        self.fail_undo(notes.learn(["I live in Paris"]))
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        replacement = path.with_suffix(".new")
        replacement.write_bytes(original)
        replacement.replace(path)
        self.ask("No, I said Perris.")
        self.wait_for(lambda: not app.added, "the correction")
        self.assertEqual(path.read_bytes(), original)
        self.assertIn("The note changed", self.line())
        self.assertFalse(app.retry_undo)

    def test_forget_keeps_pending_facts_when_cancelled_or_refused_before_writing(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I like tea"])
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 60000):
            for cancel in (True, False):
                with self.subTest(cancel=cancel):
                    self.ask("I like tea and I like coffee.")
                    owners = {key: list(value) for key, value in app.said_in.items()}
                    self.review("Forget that.")
                    if cancel:
                        entered, resume = threading.Event(), threading.Event()
                        self.addCleanup(resume.set)
                        unlearn = notes.unlearn

                        def wait(*args, entered=entered, resume=resume, unlearn=unlearn, **kwargs):
                            entered.set()
                            resume.wait(5)
                            unlearn(*args, **kwargs)

                        with mock.patch.object(notes, "unlearn", wait):
                            app.auto = True
                            app.ask()
                            self.wait_for(entered.is_set, "the selected fact")
                            self.press("Escape")
                            resume.set()
                            self.wait_for(lambda: not app.note_jobs, "cancellation")
                    else:
                        scratch = notes.vault / "Orbitpat" / ".orbitpat-copy"
                        scratch.mkdir()
                        app.ask()
                        self.wait_for(lambda: app.state == "done", "the refused deletion")
                        self.assertIn("Nothing was deleted", app.response)
                        scratch.rmdir()
                    self.assertEqual(app.waiting, ["I like tea", "I like coffee"])
                    self.assertEqual(app.said_in, owners)
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            app.mind_memory()
            self.wait_for(lambda: not app.waiting, "idle learning")
        self.assertEqual(list(map(facts.bare, notes.facts())), ["I like tea", "I like coffee"])

    def test_stopping_forget_preserves_only_the_new_visible_offer(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        for auto in (False, True):
            for first in ("recording", "learner", "stop"):
                with self.subTest(auto=auto, first=first):
                    app.reset_chat()
                    fact = f"I like tea number {len(notes.facts())}"
                    lines = notes.learn([fact])
                    before = path.read_bytes()
                    app.added.extend(lines)
                    stop = app.stop_learning = threading.Event()
                    entered, release = threading.Event(), threading.Event()
                    self.addCleanup(release.set)
                    app.learner = mock.Mock(join=lambda seconds, e=entered, r=release: e.set() or r.wait(seconds))
                    app.learner.is_alive.return_value = False
                    app.just_said = (fact,)
                    if first == "recording":
                        app.show("recording", "", "")
                        app.learned(stop, [], lines)
                    self.review("Forget that." if auto else "Forget that I like coffee.")
                    app.auto = auto
                    app.ask()
                    self.wait_for(entered.is_set, "Forget waiting for the learner")
                    if first == "learner":
                        app.learned(stop, [], lines)
                    app.step_back()
                    release.set()
                    self.wait_for(lambda: not app.note_jobs, "cancellation before dispatch")
                    if first == "stop":
                        app.learned(stop, [], lines)
                    self.assertTrue(app.offer_visible())
                    self.assertIn(fact, self.seen())
                    self.ask("Forget that.")
                    self.assertEqual(path.read_bytes(), before.replace(f"- {lines[0]}\n".encode(), b""))
                    self.assertTrue(path.read_bytes().startswith(original))

    def test_stop_during_lookup_respects_the_next_offer_and_privacy_boundaries(self):
        app, notes = self.app, self.notes_worker()
        for change in ("none", "clipped", "second forget", "clear", "notes off"):
            with self.subTest(change=change):
                app.reset_chat()
                notes.learn(["I like coffee"])
                facts = ["I like tea"] if change != "clipped" else ["I like " + "hiking " * 20, "I like violet"]
                lines = notes.learn(facts)
                app.added.extend(lines)
                stop = app.stop_learning = threading.Event()
                entered, release = threading.Event(), threading.Event()
                self.addCleanup(release.set)

                def interrupted(entered=entered, release=release, *, require_storage=False):
                    entered.set()
                    release.wait(5)
                    raise Unconfirmed  # The worker died during the read, before any deletion.

                with mock.patch.object(notes, "facts", interrupted):
                    self.review("Forget that I like coffee.")
                    app.ask()
                    self.wait_for(entered.is_set, "the lookup")
                app.learned(stop, [], lines)
                app.step_back()
                if change == "clear":
                    app.reset_chat()
                elif change == "notes off":
                    app.toggle_notes()
                    app.toggle_notes()
                elif change == "second forget":
                    self.ask("Forget that I like coffee.")
                release.set()
                self.wait_for(lambda: not app.note_jobs, "the interrupted lookup")
                if change in ("clear", "notes off"):
                    self.assertFalse(app.remembered or app.undo_button.visible)
                if change == "clipped":
                    self.assertNotIn("violet", self.seen())
                before = notes.facts()
                self.ask("Forget that.")
                expected = [line for line in before if line not in lines] if change == "none" else before
                self.assertEqual(notes.facts(), expected)
                notes.unlearn(notes.facts())

    def test_a_completed_or_unconfirmed_forget_cannot_redirect_the_next_one(self):
        app, notes = self.app, self.notes_worker()
        exchange = notes._exchange
        committed = threading.Event()

        def finish_deletion(process, request, seconds):
            reply = exchange(process, request, seconds)
            if b'"drop"' in request:
                committed.set()
                if outcome not in ("answered", "committed"):
                    raise Unconfirmed
            return reply

        for early in (True, False):
            for outcome in ("answered", "lost unrelated", "lost", "stopped", "committed"):
                with self.subTest(early=early, outcome=outcome):
                    app.reset_chat()
                    committed.clear()
                    notes.unlearn(notes.facts())
                    notes.learn(["I like coffee"])
                    lines = notes.learn(["I like plums"])
                    app.added.extend(lines)
                    stop = app.stop_learning = threading.Event()
                    app.show("recording", "", "")
                    if early:
                        app.learned(stop, [], lines)
                    target = "coffee" if outcome in ("answered", "lost unrelated") else "plums"
                    self.review(f"Forget that I like {target}.")
                    with mock.patch.object(notes, "_exchange", finish_deletion):
                        app.ask()
                        if not early:
                            app.learned(stop, [], lines)
                        if outcome in ("stopped", "committed"):
                            self.assertTrue(committed.wait(5))  # Stop before Tk receives the result.
                            app.step_back()
                            self.assertFalse(app.undo_button.visible or app.remembered)
                        self.wait_for(lambda: not app.note_jobs, "the first removal")
                    path = notes.vault / "Orbitpat" / "About me.md"
                    before = path.read_bytes()
                    self.assertNotIn(target.encode(), before)
                    self.assertIn(b"plums" if target == "coffee" else b"coffee", before)
                    self.assertEqual(app.undo_button.visible, outcome == "answered")
                    self.assertEqual(bool(app.remembered), outcome == "answered")
                    self.ask("Forget that.")
                    self.assertIn("What should I forget", app.response)
                    self.assertEqual(path.read_bytes(), before)

    def forget_during_learning(self, question, auto, at_join):
        """Stop the request at the join so the test can deliver or delay the learner's callback."""
        app = self.app
        entered, release = threading.Event(), threading.Event()
        app.learner = mock.Mock(join=lambda seconds: entered.set() or release.wait(seconds))
        app.learner.is_alive.return_value = False
        app.push_to_talk = not auto
        if auto:
            self.converse(question, "Okay, stop.")
            self.press()
        else:
            app.show("recording", "", "")
            self.review(question)
            app.ask()
        try:
            self.wait_for(entered.is_set, "the request to wait for learning")
            at_join()
        finally:
            release.set()
        self.wait_for(lambda: not app.auto and not app.note_jobs, "the end of the request")
        return app.turns[-1].answer

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_forget_resolves_pending_and_stored_facts_together(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I grow tea"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        for auto in (False, True):
            for callback in ("during", "after", "pending"):
                with self.subTest(auto=auto, callback=callback):
                    app.reset_chat()
                    stop = app.stop_learning = threading.Event()
                    app.waiting = ["I drink tea"]
                    lines = []

                    def complete(callback=callback, lines=lines, stop=stop):
                        if callback != "pending":
                            lines.extend(notes.learn(app.waiting))
                            app.added.extend(lines)
                        if callback == "during":
                            app.learned(stop, ["I drink tea"], lines)

                    with mock.patch.object(notes, "unlearn", wraps=notes.unlearn) as drop:
                        answer = self.forget_during_learning("Forget tea.", auto, complete)
                        drop.assert_not_called()
                    if callback != "during":
                        app.learned(stop, ["I drink tea"] if lines else [], lines)
                    self.assertIn("Do you mean", answer)
                    self.assertIn("grow tea", answer)
                    self.assertIn("drink tea", answer)
                    self.assertEqual(path.read_bytes(), original + b"".join(f"- {line}\n".encode() for line in lines))
                    self.ask("Forget that I drink tea.")
                    self.assertEqual(app.response, "I forgot that you drink tea.")
                    self.assertEqual(path.read_bytes(), original)
                    self.assertFalse(app.waiting or app.remembered)

    def test_forget_does_not_confirm_a_rejected_statement_while_the_callback_waits(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        app.picker.pick = lambda statements, stop: ([], len(statements))
        app.waiting = ["I drink tea"]
        queued, put = [], app.events.put

        def delay(event):
            if event[1] == "learned":
                queued.append(event)
            else:
                put(event)

        with mock.patch.object(app.events, "put", delay), mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            app.mind_memory()
            self.wait_for(lambda: queued, "the learner to reject tea")
            self.ask("Forget tea.")
            self.assertIn("nothing like that", self.seen())
        put(queued.pop())
        self.wait_for(lambda: not app.waiting, "the delayed callback")
        self.assertEqual(path.read_bytes(), original)

    def test_an_unsent_forget_preserves_the_unrelated_undo(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I like coffee"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        for auto in (False, True):
            for short in (False, True):
                with self.subTest(auto=auto, short=short):
                    app.reset_chat()
                    lines = notes.learn(["I like plums"])
                    before = path.read_bytes()
                    app.added.extend(lines)
                    stop = app.stop_learning = threading.Event()
                    write = notes.process.stdin.write

                    def fail(packet, short=short, write=write):
                        if b'"drop"' not in packet:
                            return write(packet)
                        if short:
                            return write(packet[:-1])  # Everything except the dispatching newline.
                        raise BrokenPipeError

                    with mock.patch.object(notes.process.stdin, "write", fail):
                        answer = self.forget_during_learning(
                            "Forget that I like coffee.", auto, lambda s=stop, new=lines: app.learned(s, [], new)
                        )
                    self.assertIn("Nothing was deleted", answer)
                    self.assertEqual(path.read_bytes(), before)
                    self.assertTrue(app.undo_button.visible)
                    self.assertIn("plums", self.seen())
                    self.assertFalse(app.just_offered)
                    app.undo_button.action()
                    self.wait_for(lambda: app.undoing is None, "Undo of plums alone")
                    self.assertEqual(path.read_bytes(), original)

    def test_forget_does_not_confirm_an_entry_that_disappeared_before_dispatch(self):
        notes = self.notes_worker()
        notes.learn(["I like coffee", "My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        edited = b"- My cat is named Moss\n"
        unlearn = notes.unlearn

        def remove_elsewhere(*args, **kwargs):
            path.write_bytes(edited)
            return unlearn(*args, **kwargs)

        with mock.patch.object(notes, "unlearn", remove_elsewhere):
            self.ask("Forget that I like coffee.")
        self.assertIn("The note changed", self.seen())
        self.assertEqual(path.read_bytes(), edited)
        self.ask("Forget that I like coffee.")
        self.assertIn("nothing like that", self.seen())
        self.assertEqual(path.read_bytes(), edited)

    def test_an_uncertain_forget_never_redisplays_an_offer_seen_below_a_mic_error(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        exchange = notes._exchange

        def lose_reply(process, request, seconds):
            reply = exchange(process, request, seconds)
            if b'"drop"' in request:
                raise Unconfirmed
            return reply

        for auto in (False, True):
            with self.subTest(auto=auto):
                app.reset_chat()
                lines = notes.learn(["I like plums"])
                app.added.extend(lines)
                app.show("error", "I didn’t catch that", "Try again.")
                app.learned(None, [], lines)
                self.assertTrue(app.undo_button.visible)
                with mock.patch.object(notes, "_exchange", lose_reply):
                    self.forget_during_learning("Forget that I like plums.", auto, lambda: None)
                self.assertEqual(path.read_bytes(), original)
                self.assertIn("couldn’t confirm the deletion", self.seen())
                self.assertFalse(app.remembered or app.undo_button.visible)

    def test_refused_forget_preserves_the_unrelated_undo_without_redirecting_voice(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I like coffee", "My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        scratch = path.with_name(".orbitpat-copy")
        for early in (True, False):
            with self.subTest(early=early):
                app.reset_chat()
                lines = notes.learn(["I like plums"])
                before = path.read_bytes()
                app.added.extend(lines)
                stop = app.stop_learning = threading.Event()
                app.show("recording", "", "")
                if early:
                    app.learned(stop, [], lines)
                self.review("Forget that I like coffee.")
                scratch.mkdir()
                try:
                    app.ask()
                    if not early:
                        app.learned(stop, [], lines)
                    self.wait_for(lambda: not app.note_jobs, "a refusal before replacement")
                finally:
                    scratch.rmdir()
                self.assertIn("Nothing was deleted", self.seen())
                self.assertIn("plums", self.seen())
                self.assertEqual(app.remembered, lines)
                self.assertTrue(app.undo_button.visible)
                self.assertFalse(app.just_offered)
                self.assertEqual(path.read_bytes(), before)
                app.undo_button.action()
                self.wait_for(lambda: app.undoing is None, "Undo of just the new fact")
                self.assertEqual(path.read_bytes(), original)

    def test_unseen_undo_waits_for_the_second_hands_free_deletion(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        exchange = notes._exchange
        for outcome in ("stopped", "lost", "answered"):
            with self.subTest(outcome=outcome):
                app.reset_chat()
                notes.learn(["I like coffee"])
                lines = notes.learn(["I like pears"])
                app.added.extend(lines)
                self.converse("Forget that I like coffee.", "Forget that I like pears.", "Okay, stop.")
                app.push_to_talk = False
                self.mic("silence")
                stop = app.stop_learning = threading.Event()
                committed, release = threading.Event(), threading.Event()
                self.addCleanup(release.set)

                def complete(process, request, seconds, committed=committed, release=release, outcome=outcome):
                    reply = exchange(process, request, seconds)
                    if b'"drop"' in request and b"pears" in request:
                        committed.set()
                        release.wait(5)
                        if outcome != "answered":
                            raise Unconfirmed
                    return reply

                with mock.patch.object(notes, "_exchange", complete):
                    self.press()
                    self.wait_for(lambda: app.state == "recording", "the first recording")
                    app.learned(stop, [], lines)
                    self.mic("speech")
                    self.wait_for(committed.is_set, "the second deletion")
                    if outcome == "stopped":
                        self.press("Escape")
                        self.assertFalse(app.undo_button.visible)
                    release.set()
                    self.wait_for(lambda: not app.auto and not app.note_jobs, "the end of the conversation")
                self.assertEqual(path.read_bytes(), original)
                self.assertFalse(app.remembered or app.undo_button.visible)
                self.assertNotIn("I’ll remember", self.seen())
                if outcome != "answered":
                    self.assertIn("couldn’t confirm the deletion", self.line())

    def test_switching_notes_off_dismisses_recovery_advice_without_touching_the_note(self):
        app, notes = self.app, self.notes_worker()
        lines = notes.learn(["I like plums"])
        path = notes.vault / "Orbitpat" / "About me.md"
        before = path.read_bytes()
        app.added.extend(lines)
        app._offer(lines)
        with mock.patch.object(notes, "unlearn", side_effect=ui.remember.NoteChanged(recovery=True)):
            app.undo()
            self.wait_for(lambda: app.undoing is None, "the conflict")
        self.assertIn(".orbitpat-copy", self.seen())
        self.choose("Use my notes", page="advanced")
        self.assertNotIn(".orbitpat-copy", self.seen())
        self.assertFalse(app.notes.on or app.undo_button.visible)
        self.assertEqual(path.read_bytes(), before)

    def test_ordinary_deletions_keep_the_recovery_location_until_clear(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I like coffee", "I like pears"])
        lines = notes.learn(["I like plums"])
        app.added.extend(lines)
        app._offer(lines)
        path = notes.vault / "Orbitpat" / "About me.md"
        backup = path.with_name(".orbitpat-copy")
        backup.write_bytes(b"An editor's version")
        with mock.patch.object(notes, "unlearn", side_effect=ui.remember.NoteChanged(recovery=True)):
            app.undo()
            self.wait_for(lambda: app.undoing is None, "the conflict")
        for fact in ("coffee", "pears"):
            self.ask(f"Forget that I like {fact}.")
            self.assertNotIn(fact.encode(), path.read_bytes())
            self.assertIn(b"plums", path.read_bytes())
            self.assertEqual(backup.read_bytes(), b"An editor's version")
            self.assertIn(".orbitpat-copy and .orbitpat-copy-*", self.line())
        app.reset_chat()
        self.assertNotIn(".orbitpat-copy", self.seen())

    def test_forget_releases_undo_only_with_a_complete_deletion_receipt(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Jet"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original, exchange = path.read_bytes(), notes._exchange
        for auto in (False, True):
            for case in ("intact", "short", "missing", "empty", "daily"):
                with self.subTest(auto=auto, case=case):
                    app.reset_chat()
                    path.write_bytes(original)
                    if case == "daily":
                        day = notes.save("I like pears")
                        daily = path.with_name(day + ".md")
                        self.assertIn(b"I like pears", daily.read_bytes())
                    else:
                        notes.learn(["I like pears"])
                    before = path.read_bytes()
                    mint = notes.learn(["I grow mint"])
                    app.added.extend(mint)
                    expected = original + path.read_bytes()[len(before) :]
                    stop = app.stop_learning = threading.Event()
                    drops = []

                    def reply(process, packet, seconds, case=case, drops=drops):
                        result = exchange(process, packet, seconds)
                        if b'"drop"' not in packet:
                            return result
                        receipt = json.loads(result)
                        drops.append(receipt["revisions"])
                        if case == "short":
                            receipt["revisions"] = receipt["revisions"][:1]
                        elif case == "missing":
                            del receipt["revisions"]
                        elif case == "empty":
                            receipt = {}
                        return json.dumps(receipt).encode() + b"\n"

                    with mock.patch.object(notes, "_exchange", reply):
                        answer = self.forget_during_learning(
                            "Forget that I like pears.", auto, lambda s=stop, new=mint: app.learned(s, [], new)
                        )
                    self.assertEqual(len(drops), 1)
                    self.assertEqual(path.read_bytes(), expected)
                    if case == "daily":
                        self.assertIsNone(drops[0])
                        self.assertNotIn(b"I like pears", daily.read_bytes())
                    if case in ("intact", "daily"):
                        self.assertIn("forgot", answer)
                        self.assertTrue(app.undo_button.visible)
                        app.undo_button.action()
                        self.wait_for(lambda: app.undoing is None, "Undo of mint")
                        self.assertEqual(path.read_bytes(), original)
                    else:
                        self.assertIn("couldn’t confirm the deletion", self.seen())
                        self.assertNotIn("Please try again", self.seen())
                        self.assertFalse(app.undo_button.visible or app.remembered)

    def test_an_intervening_edit_revokes_undo_of_the_pending_offer(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Jet"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        for auto in (False, True):
            for callback in ("during", "after"):
                with self.subTest(auto=auto, callback=callback):
                    app.reset_chat()
                    path.write_bytes(original)
                    notes.learn(["I like pears"])
                    mint = notes.learn(["I grow mint"])
                    app.added.extend(mint)
                    # An editor appends a line and closes before the next request.
                    path.write_bytes(path.read_bytes() + b"- Editor addition\n")
                    stop = app.stop_learning = threading.Event()
                    answer = self.forget_during_learning(
                        "Forget that I like pears.",
                        auto,
                        lambda s=stop, new=mint, callback=callback: app.learned(s, [], new)
                        if callback == "during"
                        else None,
                    )
                    if callback == "after":
                        app.learned(stop, [], mint)
                    self.assertIn("forgot", answer)
                    self.assertNotIn(b"I like pears", path.read_bytes())
                    for kept in (b"My cat is named Jet", b"I grow mint", b"Editor addition"):
                        self.assertIn(kept, path.read_bytes())
                    # The intervening edit revoked ownership, so mint is not offered.
                    self.assertFalse(notes.learned)
                    self.assertFalse(app.remembered or app.undo_button.visible)

    def test_a_partial_deletion_shows_uncertainty_and_recovery_advice(self):
        notes = self.notes_worker()
        notes.learn(["I like pears"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        error = Unconfirmed("another note changed after a removal", recovery=True)
        self.review("Forget that I like pears.")
        with mock.patch.object(notes, "unlearn", side_effect=error):
            self.app.ask()
            self.wait_for(lambda: not self.app.note_jobs and self.app.state == "error", "the deletion")
        self.assertIn("couldn’t confirm the deletion", self.seen())
        self.assertIn(".orbitpat-copy", self.seen())
        self.assertEqual(path.read_bytes(), original)

    def test_an_incomplete_lookup_keeps_undo_without_dispatching_a_deletion(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original, exchange = path.read_bytes(), notes._exchange
        for auto in (False, True):
            for complete in (False, True):
                with self.subTest(auto=auto, complete=complete):
                    app.reset_chat()
                    path.write_bytes(original)
                    notes.learn(["I like coffee"])
                    before = path.read_bytes()
                    lines = notes.learn(["I like plums"])
                    app.added.extend(lines)
                    saved = path.read_bytes()
                    stop = app.stop_learning = threading.Event()
                    packets = []

                    def reply(process, packet, seconds, complete=complete, packets=packets):
                        packets.append(packet)
                        result = exchange(process, packet, seconds)
                        return b"{}\n" if not complete and b'"lines"' in packet else result

                    with mock.patch.object(notes, "_exchange", reply):
                        answer = self.forget_during_learning(
                            "Forget that I like coffee.", auto, lambda s=stop, new=lines: app.learned(s, [], new)
                        )
                    self.assertIn("forgot" if complete else "couldn’t read", answer)
                    self.assertEqual(sum(b'"drop"' in packet for packet in packets), int(complete))
                    self.assertEqual(path.read_bytes(), original + saved[len(before) :] if complete else saved)
                    self.assertTrue(app.undo_button.visible)
                    self.assertIn("plums", self.seen())
                    self.assertFalse(app.just_offered)
                    app.undo_button.action()
                    self.wait_for(lambda: app.undoing is None, "Undo of plums")
                    self.assertEqual(path.read_bytes(), original if complete else before)

    def test_failed_forget_lookup_keeps_the_saved_offer_and_undo(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I like coffee"])
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        for early in (True, False):
            with self.subTest(early=early):
                app.reset_chat()
                lines = notes.learn(["I like plums"])
                before = path.read_bytes()
                app.added.extend(lines)
                stop = app.stop_learning = threading.Event()
                app.show("recording", "", "")
                if early:
                    app.learned(stop, [], lines)
                self.review("Forget that I like coffee.")
                with (
                    mock.patch.object(notes, "facts", side_effect=Unconfirmed),
                    mock.patch.object(notes, "unlearn") as drop,
                ):
                    app.ask()
                    if not early:
                        app.learned(stop, [], lines)
                    self.wait_for(lambda: not app.note_jobs, "the failed lookup")
                    drop.assert_not_called()
                self.assertIn("couldn’t read", self.seen())
                self.assertIn("plums", self.seen())
                self.assertTrue(app.undo_button.visible)
                self.assertFalse(app.just_offered)
                self.assertEqual(path.read_bytes(), before)
                app.undo_button.action()
                self.wait_for(lambda: app.undoing is None, "Undo after recovery")
                self.assertEqual(path.read_bytes(), original)
                self.ask("Forget that I like plums.")
                self.assertIn("nothing like that", app.response)
                self.assertEqual(path.read_bytes(), original)

    def test_a_deferred_offer_becomes_a_target_only_when_shown(self):
        app, notes = self.app, self.notes_worker()
        for cover, uncover in ((app.read, app.stop_reading), (app.open_settings, app.close_settings)):
            with self.subTest(cover=cover.__name__):
                self.ask("What is Mars?")
                cover()
                lines = notes.learn(["I like coffee"])
                app.added.extend(lines)
                app.learned(None, [], lines)
                self.assertFalse(app.just_saved)
                uncover()
                self.assertIn("I’ll remember: “I like coffee”", self.seen())
                self.ask("Forget that.")
                self.assertFalse(notes.facts())

    def test_forget_that_cannot_delete_a_fact_missing_from_the_quote(self):
        app, notes = self.app, self.notes_worker()
        self.converse("Forget that.", "Okay, stop.")
        app.push_to_talk = False
        lines = notes.learn(["I like exploring the mountains " + "every summer " * 7 + "on Sundays", "I like violet"])
        app.learned(None, [], lines)
        path = notes.vault / "Orbitpat" / "About me.md"
        before = path.read_bytes()
        self.assertIn(b"violet", before)
        self.assertIn("exploring", self.seen())
        self.assertNotIn("violet", self.seen())
        self.press()
        self.wait_for(lambda: not app.auto and app.turns, "the clarification")
        self.assertIn("What should I forget", app.turns[-1].answer)
        self.assertEqual(path.read_bytes(), before)

    def test_a_complete_quote_cannot_authorise_a_missing_deferred_fact(self):
        app, notes = self.app, self.notes_worker()
        self.ask("What is Mars?")
        app.open_settings()
        lines = notes.learn(["I like tea", "I like violet"])
        app.learned(None, [], lines)
        app._offer(lines[:1])
        app.close_settings()
        self.assertEqual(app.cv.itemcget("help", "text"), "I’ll remember: “I like tea”")
        path = notes.vault / "Orbitpat" / "About me.md"
        before = path.read_bytes()
        self.ask("Forget that.")
        self.assertIn("What should I forget", app.response)
        self.assertEqual(path.read_bytes(), before)

    def test_the_help_line_can_hide_a_fact_even_in_a_short_offer(self):
        app, notes = self.app, self.notes_worker()
        self.ask("What is Mars?")
        lines = notes.learn(["I like " + "W" * 60, "I like violet"])
        app.learned(None, [], lines)
        path = notes.vault / "Orbitpat" / "About me.md"
        before = path.read_bytes()
        self.assertIn("violet", app.memory_text)
        self.assertNotIn("violet", app.cv.itemcget("help", "text"))
        self.assertIn("…", app.cv.itemcget("help", "text"))
        app.undo_button.action()
        self.wait_for(lambda: app.undoing is None, "the Undo decision")
        self.assertIn("What should I forget", self.line())
        self.assertEqual(path.read_bytes(), before)
        self.ask("Forget that.")
        self.assertIn("What should I forget", app.response)
        self.assertEqual(path.read_bytes(), before)

    def test_undo_on_a_clipped_correction_keeps_recovery_advice_visible(self):
        self.clipped_correction()
        self.app.reset_chat()
        self.assertNotIn(".orbitpat-copy-", self.seen())

    def test_switching_notes_off_dismisses_the_clipped_undo_prompt(self):
        path, backup = self.clipped_correction()
        before = path.read_bytes(), backup.read_bytes()
        self.choose("Use my notes", page="advanced")
        self.assertFalse(self.app.notes.on or self.app.undo_button.visible)
        self.assertNotIn("whole sentence", self.seen())
        self.assertNotIn("What should I forget", self.seen())
        self.assertNotIn(".orbitpat-copy-", self.seen())
        self.assertEqual((path.read_bytes(), backup.read_bytes()), before)

    def clipped_correction(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            self.ask(
                "I live in Paris near the neighborhood library on the quiet little street "
                "around the corner from the flower market."
            )
            self.wait_for(lambda: app.remembered, "the first offer")
            path = notes.vault / "Orbitpat" / "About me.md"
            original = path.read_bytes()
            backup = path.with_name(".orbitpat-copy-other")

            def conflict(*args, **kwargs):
                backup.write_bytes(original)
                raise ui.remember.NoteChanged(recovery=True)

            with mock.patch.object(notes, "unlearn", conflict):
                self.ask("No, I said Perris.")
                self.wait_for(lambda: "Perris" in app.memory_text and ".orbitpat-copy-" in self.line(), "recovery")
        before = path.read_bytes()
        self.assertFalse(app.offer_visible())
        for _ in range(2):
            app.set_focus(app.undo_button)
            self.press()
            app.refresh()
            self.assertIn("whole sentence", self.seen())
            self.assertIn(".orbitpat-copy-", self.line())
            self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
            self.assertEqual((path.read_bytes(), backup.read_bytes()), (before, original))
        return path, backup

    def test_forget_that_cannot_target_a_replacement_of_the_displayed_offer(self):
        app, notes = self.app, self.notes_worker()
        lines = notes.learn(["I like coffee"])
        app.added.extend(lines)
        app.learned(None, [], lines)
        self.assertIn("I like coffee", self.seen())
        path = notes.vault / "Orbitpat" / "About me.md"
        original = path.read_bytes()
        replacement = path.with_suffix(".new")
        replacement.write_bytes(original)
        replacement.replace(path)
        self.ask("Forget that.")
        self.assertEqual(path.read_bytes(), original)
        self.assertIn("The note changed", app.response)

    def test_failed_undo_stays_in_its_conversation_and_requires_notes(self):
        app, notes = self.app, self.notes_worker()
        for boundary, drink in (
            (app.reset_chat, "tea"),
            (lambda: app.set_mode("quick"), "coffee"),
            (app.toggle_notes, "water"),
        ):
            with self.subTest(drink=drink):
                app.set_mode("hermes")
                lines = notes.learn([f"I like {drink}"])
                self.fail_undo(lines)
                boundary()
                self.assertFalse(app.undo_button.visible or app.remembered)
                self.assertNotIn(drink, repr(app.moment()))
                app.undo()
                self.assertIsNone(app.undoing)
                if not notes.on:
                    app.toggle_notes()
                self.assertIn(lines[0], notes.facts())

    def test_queued_undo_cannot_reappear_or_write_after_clear_chat(self):
        app, notes = self.app, self.notes_worker()
        lines = notes.learn(["I like tea"])
        app._offer(lines)
        real, workers = notes.unlearn, []

        def queued(*args, **kwargs):
            workers.append(threading.current_thread())
            real(*args, **kwargs)

        with mock.patch.object(notes, "unlearn", queued), notes.lock:
            app.undo()
            self.wait_for(lambda: workers, "Undo to queue")
            app.reset_chat()
        workers[0].join(5)
        self.assertFalse(workers[0].is_alive())
        self.wait_for(app.events.empty, "the late Undo event")
        self.assertFalse(app.remembered or app.undo_button.visible)
        self.assertEqual(notes.facts(), lines)

    def test_queued_undo_follows_the_chat_without_reviving_old_controls(self):
        app, notes = self.app, self.notes_worker()
        path = notes.vault / "Orbitpat" / "About me.md"
        unlearn = notes.unlearn
        for change in ("tabs", "learning", "conflict", "notes off"):
            with self.subTest(change=change):
                app.reset_chat()
                lines = notes.learn([f"I like {change}"])
                app.added.extend(lines)
                app._offer(lines)
                queued, release = threading.Event(), threading.Event()
                jobs = []

                def pending(*args, queued=queued, release=release, jobs=jobs, **kwargs):
                    jobs.append(threading.current_thread())
                    queued.set()
                    if not release.wait(5):
                        raise TimeoutError
                    return unlearn(*args, **kwargs)

                with mock.patch.object(notes, "unlearn", pending):
                    app.undo()
                    self.wait_for(queued.is_set, "the accepted Undo")
                    if change == "learning":
                        app.toggle_learning()
                        app.toggle_learning()
                    elif change == "notes off":
                        app.toggle_notes()
                        app.toggle_notes()
                    else:
                        app.set_mode("quick")
                        app.set_mode("hermes")
                    if change == "conflict":
                        with path.open("ab") as out:
                            out.write(b"An external edit\n")
                    before = path.read_bytes()
                    release.set()
                    jobs[0].join(5)
                self.assertFalse(jobs[0].is_alive())
                self.wait_for(app.events.empty, "the Undo result")
                if change in ("conflict", "notes off"):
                    self.assertEqual(path.read_bytes(), before)
                else:
                    self.assertNotIn(lines[0], path.read_text())
                    self.assertFalse(app.added)
                self.assertEqual("Undo failed" in self.line(), change == "conflict")
                self.assertFalse(app.remembered or app.undo_button.visible)

    def test_a_failed_undo_does_not_hide_the_outcome_of_a_later_save(self):
        app, notes = self.app, self.notes_worker()
        self.fail_undo(notes.learn(["I like tea"]))
        exchange = notes._exchange

        def lost(process, request, seconds):
            reply = exchange(process, request, seconds)
            if b'"save"' in request:
                raise OSError("the reply was lost")
            return reply

        with mock.patch.object(notes, "_exchange", lost):
            self.review("Remember that my locker is 42.")
            app.ask()
            self.wait_for(lambda: app.state == "error", "the lost receipt")
        before = notes.facts()
        self.ask("Forget that.")
        self.assertIn("couldn’t confirm", app.response)
        self.assertEqual(notes.facts(), before)
        self.ask("Remember that my locker is 43.")
        self.ask("Forget that.")
        self.assertEqual(notes.facts(), before)
        self.assertTrue(app.retry_undo)

    def test_a_confirmed_save_cannot_target_an_external_duplicate(self):
        notes = self.notes_worker()
        self.ask("Remember that my locker is 42.")
        path = next((notes.vault / "Orbitpat").glob("*.md"))
        raw = path.read_bytes()
        edited = raw + b"## Editor\n" + raw.splitlines(keepends=True)[-1]
        path.write_bytes(edited)
        self.ask("Forget that.")
        self.assertEqual(path.read_bytes(), edited)
        self.assertIn("The note changed", self.app.response)

    def test_a_remembered_fact_is_what_stands_out(self):
        app = self.app
        app._offer(["2026-12-17: I have a dog"])
        app.update_view()
        texts = [item for item in app.cv.find_withtag("words") if app.cv.type(item) == "text"]
        (quote,) = [item for item in texts if app.cv.itemcget(item, "fill") == app.cv.skin.accent]
        self.assertEqual(app.cv.itemcget(quote, "text"), "“I have a dog”")

    def test_a_fact_is_offered_with_undo_after_a_problem_too(self):
        app, dog, cat = self.app, "2026-12-17: I have a dog", "2026-12-18: I have a cat"
        app.notes.unlearn = undone = mock.Mock()

        def problem():
            app.auto = True
            app.show("recording", "", "")
            app.stop_auto("I can’t find a microphone", "Choose a microphone.", "error")

        problem()
        app.learned(None, [], [dog])
        for words in ("I can’t find a microphone", "I’ll remember: “I have a dog”", "Undo"):
            self.assertIn(words, self.seen())
        self.assertEqual((self.button(), app.undo_button.visible), ("Hold to talk", True))
        app.show("recording", "", "")  # Try again.
        app.show("idle", "Conversation over", "")
        self.assertIn("“I have a dog”", self.seen(), "still there")
        self.assertTrue(app.undo_button.visible)
        app.show("recording", "", "")
        self.assertEqual(app.remembered, [], "it has been on screen by itself, and the user has gone on")
        problem()
        app.learned(None, [], [dog])
        app.auto = True
        app.show("recording", "", "")
        app.learned(None, [], [cat])  # During a conversation there is no room for it.
        app.show("recording", "", "")
        app.stop_auto()
        self.assertIn("“I have a dog • I have a cat”", self.seen())
        app.undo()
        self.wait_for(lambda: undone.called, "Undo")
        undone.assert_called_once_with([dog, cat], owned=True, retry=False, wanted=mock.ANY)

    def test_remembering_never_gets_in_the_way(self):
        app = self.app
        self.learn("My name is Ana.")
        self.wait_for(lambda: app.remembered, "the first fact")
        stopped = []

        def slow(statements, stop):
            stopped.append(stop.wait(20))
            return statements[:1], 1

        app.picker.pick = slow
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            self.ask("I live in Ghent and I have a dog.")
            self.wait_for(lambda: app.stop_learning, "the search for facts")
            app.show("recording", "", "")
            self.wait_for(lambda: stopped, "the stop")
            self.assertEqual(stopped, [True])
            self.assertNotIn("I’ll remember", self.seen())
            self.wait_for(lambda: not app.stop_learning, "the end")
            self.assertEqual(app.remembered, ["2026-12-17: I live in Ghent"], "what was found is kept")
            self.assertEqual(app.waiting, ["I have a dog"], "the rest gets another chance")
            self.assertNotIn("learn", app.timers, "but not while Orbit is busy")
            app.picker.pick = lambda statements, stop: (statements, len(statements))
            app.show("idle", "", "")
            self.wait_for(lambda: app.remembered == ["2026-12-17: I have a dog"], "the second chance")
        self.assertEqual(app.waiting, [])

    def test_nothing_is_written_once_it_is_called_off(self):
        app, written = self.app, []
        for call_off in (app.toggle_learning, app.reset_chat):
            self.learn("My name is Ana.")  # Sets the stand-ins.
            self.wait_for(lambda: app.remembered, "the first fact")
            app.notes.learn = lambda found: written.extend(found) or [f"2026-12-17: {fact}" for fact in found]
            app.picker.pick = lambda statements, stop: (stop.wait(20) and statements[:1], 1)
            with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                self.ask("I have diabetes and I live in Ghent.")
                self.wait_for(lambda: app.stop_learning, "the search for facts")
                call_off()
                self.wait_for(lambda: not app.stop_learning, "the end")
            self.assertEqual((written, app.waiting, app.remembered), ([], [], []), call_off.__name__)
            self.assertNotIn("I’ll remember", self.seen())
            app.learns = True

    def test_notes_off_interrupts_learning_before_the_add(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["I like coffee"])
        path = notes.vault / "Orbitpat" / "About me.md"
        before = path.read_bytes()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        reading, interrupted = threading.Event(), threading.Event()
        read = notes._facts

        def delayed():
            lines = read()
            if app.saving.locked():
                # The worker must be interrupted before Tk waits for this lock.
                process = notes.process
                reading.set()
                try:
                    process.wait(timeout=3)
                except sp.TimeoutExpired:
                    return lines
                interrupted.set()
            return lines  # A reply that beat the interruption must not authorise an add.

        with mock.patch.object(notes, "_facts", delayed), mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            self.ask("I like tea.")
            self.wait_for(reading.is_set, "the second read")
            learner = app.learner
            app.toggle_notes()
            learner.join(5)
        self.assertFalse(learner.is_alive())
        self.assertTrue(interrupted.is_set())
        self.assertEqual(path.read_bytes(), before)
        app.toggle_notes()
        self.wait_for(app.events.empty, "the old learner")
        self.assertFalse(app.remembered or app.added)
        self.assertTrue(notes.learn(["I like tea"]))

    def note_command(self, words, auto):
        app = self.app
        app.push_to_talk = not auto
        if auto:
            self.converse(words, "Okay, stop.")
            self.press()
            self.wait_for(lambda: not app.auto and not app.note_jobs, "the end of the spoken request")
        else:
            app.speech = False
            self.review(words)
            app.ask()
            self.wait_for(lambda: app.state in ("done", "error"), "the note result")
        return app.turns[-1].answer

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_bare_forget_uses_one_utterance_even_when_part_is_already_saved(self):
        for auto in (False, True):
            for together in (False, True):
                with self.subTest(auto=auto, together=together):
                    app, notes = self.app, self.notes_worker()
                    app.picker.ready = lambda: True
                    app.picker.pick = lambda words, stop: (words, len(words))
                    (tea,) = notes.learn(["I like tea"])
                    if together:
                        self.ask("I like tea and I like coffee.")
                    else:
                        self.ask("I like coffee.")
                        self.ask("I like tea.")
                    db = sqlite3.connect(notes.index / "index.db")
                    self.addCleanup(db.close)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        with mock.patch.object(notes, "unlearn", wraps=notes.unlearn) as drop:
                            answer = self.note_command("Forget that.", auto)
                        self.assertEqual(drop.call_count, 1)
                        self.assertEqual(drop.call_args.args[0], [tea])
                        self.assertEqual("coffee" in answer, together)
                        self.assertEqual(app.waiting, [] if together else ["I like coffee"])
                    finally:
                        db.rollback()
                    with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                        app.mind_memory()
                        self.wait_for(lambda app=app: not app.waiting and not app.stop_learning, "idle")
                    notes.stop()
                    self.assertEqual(list(map(facts.bare, notes.facts())), [] if together else ["I like coffee"])
                    if not together:
                        notes.unlearn(notes.facts())
                    self.reopen()

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_forget_does_not_promote_pending_repeats_or_reverse_directions(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        notes.learn(["I keep bees"])
        path = notes.vault / "Orbitpat" / "About me.md"
        for auto in (False, True):
            with self.subTest(auto=auto):
                app.reset_chat()
                path.write_text("- I moved from Rome to Paris\n- I moved from Paris to Rome\n")
                self.note_command("Forget that I moved from Rome to Paris.", auto)
                self.assertEqual(path.read_text(), "- I moved from Paris to Rome\n")
                for phrase, target in (
                    ("I like tea tree oil", "I like tea"),
                    ("We are moving to Oslo in March", "we are moving to Oslo"),
                ):
                    path.write_text(f"- {phrase}\n")
                    self.ask(phrase + ".")
                    answer = self.note_command(f"Forget that {target}.", auto)
                    self.assertIn("Do you mean", answer)
                    self.assertEqual(path.read_text(), f"- {phrase}\n")
                    self.assertIn(phrase, app.waiting)

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_bare_forget_reconciles_handwritten_and_pending_facts_when_locked(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                app, notes = self.app, self.notes_worker()
                app.picker.ready = lambda: True
                app.picker.pick = lambda words, stop: (words, len(words))
                notes.learn(["I keep bees"])
                path = notes.vault / "Orbitpat" / "About me.md"
                path.write_bytes(b"* i like tea.\n+ I keep bees\n")
                self.assertTrue(notes.find("tea"))
                self.ask("I own a cello.")
                self.ask("I like tea and I like coffee.")
                db = sqlite3.connect(notes.index / "index.db")
                self.addCleanup(db.close)
                db.execute("BEGIN IMMEDIATE")
                try:
                    answer = self.note_command("Forget that.", auto)
                    self.assertIn("tea", answer)
                    self.assertIn("coffee", answer)
                    self.assertEqual(app.waiting, ["I own a cello"])
                    self.assertEqual(path.read_bytes(), b"+ I keep bees\n")
                    notes.stop()
                    self.assertFalse(notes.find("tea"))
                finally:
                    db.rollback()
                with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                    app.mind_memory()
                    self.wait_for(lambda app=app: not app.waiting and not app.stop_learning, "idle")
                notes.stop()
                self.assertEqual(list(map(facts.bare, notes.facts())), ["I keep bees", "I own a cello"])
                self.assertFalse(notes.find("coffee"))
                self.reopen()

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_forget_daily_receipt_does_not_claim_to_cancel_an_earlier_turn(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                app, notes = self.app, self.notes_worker()
                app.picker.ready = lambda: True
                app.picker.pick = lambda words, stop: (words, len(words))
                self.ask("My locker is 42 and I grow carrots.")
                self.note_command("Remember that my locker is 42.", auto)
                answer = self.note_command("Forget that.", auto)
                self.assertIn("still waiting", answer)
                self.assertEqual(app.waiting, ["My locker is 42", "I grow carrots"])
                self.assertFalse(notes.facts())
                with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                    app.mind_memory()
                    self.wait_for(lambda app=app: not app.waiting and not app.stop_learning, "idle")
                notes.stop()
                self.assertEqual(list(map(facts.bare, notes.facts())), ["My locker is 42", "I grow carrots"])
                notes.unlearn(notes.facts())
                self.reopen()

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_forget_keeps_an_identifier_prefix_even_after_a_contraction(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                app, notes = self.app, self.notes_worker()
                app.picker.ready = lambda: True
                app.picker.pick = lambda words, stop: (words, len(words))
                notes.learn(["I keep bees"])
                path = notes.vault / "Orbitpat" / "About me.md"
                for prefix in ("a", "an"):
                    original = f"* I am {prefix} BKD.\n"
                    path.write_text(original)
                    self.ask(f"I'm {prefix} bkd and I grow carrots.")
                    pending = app.waiting[:]
                    self.assertIn("Do you mean", self.note_command("Forget that i'm bkd.", auto))
                    self.assertEqual(app.waiting, pending)
                    self.assertEqual(path.read_text(), original)
                    path.write_text(original + "- I am BKD\n")
                    self.assertIn("forgot", self.note_command("Forget that i'm bkd.", auto))
                    self.assertEqual(path.read_text(), original)
                    self.assertEqual(app.waiting, pending)
                    self.assertIn("forgot", self.note_command(f"Forget that i'm {prefix} bkd.", auto))
                    self.assertEqual(app.waiting, ["I grow carrots"])
                    self.assertEqual(path.read_bytes(), b"")
                self.reopen()

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_bare_forget_discloses_a_daily_repeat_in_both_learning_schedules(self):
        for auto in (False, True):
            for picking in (False, True):
                with self.subTest(auto=auto, picking=picking):
                    app, notes = self.app, self.notes_worker()
                    app.picker.ready = lambda: True
                    app.picker.pick = lambda words, stop: (words, len(words))
                    notes.learn(["I keep bees"])
                    self.note_command("Remember that I like tea.", auto)
                    self.ask("I play the cello.")
                    self.ask("I like tea and I like coffee.")
                    folder = notes.vault / "Orbitpat"
                    (daily,) = folder.glob("20*.md")
                    original = daily.read_bytes()
                    if picking:
                        ready = threading.Event()

                        def pause(words, stop, ready=ready):
                            ready.set()
                            stop.wait(10)
                            return [], 0

                        app.picker.pick = pause
                        app.root.after_cancel(app.timers["learn"])
                        app._learn()
                        self.wait_for(ready.is_set, "the picker to filter the saved repeat")
                    with sqlite3.connect(notes.index / "index.db") as db:
                        self.addCleanup(db.close)
                        db.execute("BEGIN IMMEDIATE")
                        answer = self.note_command("Forget that.", auto)
                        self.assertIn("earlier copy remains", answer)
                        self.assertIn("tea", answer)
                        self.assertEqual(app.waiting, ["I play the cello"])
                        self.assertEqual(daily.read_bytes(), original)
                        db.rollback()
                    app.picker.pick = lambda words, stop: (words, len(words))
                    with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                        app.mind_memory()
                        self.wait_for(lambda app=app: not app.waiting and not app.stop_learning, "idle")
                    notes.stop()
                    self.assertTrue(notes.find("tea"))
                    self.assertFalse(notes.find("coffee"))
                    self.assertEqual(daily.read_bytes(), original)
                    self.assertIn("cello", self.note_command("What do you know about me?", auto))
                    self.assertIn("forgot", self.note_command("Forget that I like tea.", auto))
                    self.assertFalse(notes.find("tea"))
                    notes.unlearn(notes.facts())
                    daily.unlink()
                    self.reopen()

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_a_compound_is_not_authority_to_remove_a_shorter_subject(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        notes.learn(["I keep bees"])
        for auto in (False, True):
            for fact in ("My Phone Charger is red", "My phone charger is red"):
                app.reset_chat()
                self.ask(fact + " and I play the cello.")
                before = app.waiting[:]
                self.assertIn("Do you mean", self.note_command("Forget my phone.", auto))
                self.assertEqual(app.waiting, before)
                self.assertIn("forgot", self.note_command("Forget that " + fact.lower() + ".", auto))
                self.assertEqual(app.waiting, ["I play the cello"])
                self.assertEqual(list(map(facts.bare, notes.facts())), ["I keep bees"])

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_a_second_address_before_dispatch_invalidates_the_selection(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        self.ask("I keep bees.")
        notes.learn(["My address is 73 Bay Street"])
        path = notes.vault / "Orbitpat" / "About me.md"
        daily, original = path.with_name("2025-11-12.md"), path.read_bytes()
        drop = notes.unlearn
        for another in (
            "My address is 75 Bay Street",
            "MY ADDRESS IS 73 BAY STREET!",
            "My address is 73 Bay Street Unit 9",
        ):
            for auto in (False, True):
                with self.subTest(another=another, auto=auto):
                    entry = f"- 11:35 {another}\n"

                    def intervene(*args, entry=entry, **kwargs):
                        daily.write_text(entry)
                        return drop(*args, **kwargs)

                    with mock.patch.object(notes, "unlearn", side_effect=intervene) as action:
                        self.assertIn("changed", self.note_command("Forget my address.", auto))
                    self.assertEqual(action.call_count, 1)
                    self.assertEqual((path.read_bytes(), daily.read_text()), (original, entry))
                    self.assertEqual(app.waiting, ["I keep bees"])
                    self.assertIn("Do you mean", self.note_command("Forget my address.", auto))
                    daily.unlink()
        self.assertIn("forgot", self.note_command("Forget my address.", False))

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_earlier_pending_owner_and_unreadable_daily_file_keep_their_scope(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        notes.learn(["I keep bees"])
        self.ask("I like tea.")
        self.ask("I play the cello.")
        self.ask("I like tea and I like coffee.")
        folder = notes.vault / "Orbitpat"
        daily = folder / "2024-12-19.md"
        daily.write_bytes(b"\xff")
        before = app.waiting[:]
        app.root.after_cancel(app.timers["learn"])
        app._learn()
        self.wait_for(lambda: not app.stop_learning, "the failed lookup")
        self.assertEqual(app.waiting, before)
        self.ask("Forget that.")
        self.assertIn("couldn’t read", app.response)
        self.assertEqual(app.waiting, before)
        self.assertEqual(daily.read_bytes(), b"\xff")
        daily.write_text("- 10:11 I grow roses\n")
        self.ask("I like tea and I like water.")
        self.ask("Forget that.")
        self.assertIn("still waiting", app.response)
        self.assertEqual(app.waiting, before)
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            app.mind_memory()
            self.wait_for(lambda: not app.waiting and not app.stop_learning, "idle")
        notes.stop()
        self.assertCountEqual(list(map(facts.bare, notes.facts())), ["I keep bees", "I grow roses", *before])

    def test_learning_and_removal_receipts_expire_before_display(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        notes.learn(["I play the cello"])
        folder = notes.vault / "Orbitpat"
        path = folder / "About me.md"
        for action in ("learn", "remove", "daily", "saved"):
            with self.subTest(action=action):
                app.reset_chat()
                source = path
                if action == "learn":
                    with mock.patch("orbitpat.ui.remember.IDLE_MS", 60000):
                        self.ask("My locker is 42.")
                elif action == "remove":
                    notes.learn(["My locker is 42"])
                else:
                    self.ask("Remember that my locker is 42.")
                    (source,) = folder.glob("20*.md")
                before = source.read_bytes()
                event, delayed, put = "learned" if action == "learn" else "note", [], app.events.put

                def delay(item, event=event, delayed=delayed, put=put):
                    if item[1] == event:
                        delayed.append(item)
                    else:
                        put(item)

                with mock.patch.object(app.events, "put", delay):
                    if action == "learn":
                        app.root.after_cancel(app.timers["learn"])
                        app._learn()
                    else:
                        self.review("Forget that." if action == "saved" else "Forget that my locker is 42.")
                        app.ask()
                    self.wait_for(lambda delayed=delayed: delayed, "the committed result")
                self.assertEqual(b"42" in source.read_bytes(), action == "learn")
                old = source.stat()
                draft = source.with_suffix(".draft")
                edit = source.read_bytes().replace(b"42", b"64") if action == "learn" else before
                draft.write_bytes(edit)
                os.utime(draft, ns=(old.st_atime_ns, old.st_mtime_ns))
                draft.replace(source)
                with notes.lock:
                    put(delayed.pop())
                    self.wait_for(lambda: not app.note_jobs and not app.stop_learning, "delivery without a worker")
                self.assertFalse(app.waiting or app.remembered or app.can_replay())
                self.assertNotIn("I forgot", self.seen())
                self.assertNotIn("I’ll remember", self.seen())
                self.assertEqual(source.read_bytes(), edit)
                notes.stop()
                self.assertTrue(notes.find("64" if action == "learn" else "42"))
                if source != path:
                    source.unlink()
                else:
                    path.write_bytes(b"- I play the cello\n")

    def test_forget_distinguishes_ambiguous_duplicates_from_the_last_saved_entry(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                notes = self.notes_worker()
                notes.learn(["I keep bees"])
                path = notes.vault / "Orbitpat" / "About me.md"
                original = "- I like tea\n- I like tea\n"
                path.write_text(original)
                answer = self.note_command("Forget that I like tea.", auto)
                self.assertIn("Nothing was deleted", answer)
                self.assertEqual(path.read_text(), original)
                with mock.patch("orbitpat.notes.time.strftime", return_value="2026-12-17 10:11"):
                    for _ in range(2):
                        self.note_command("Remember that my locker is 42.", auto)
                    daily = path.with_name("2026-12-17.md")
                    answer = self.note_command("Forget that.", auto)
                    self.assertIn("Another copy remains", answer)
                    self.assertEqual(daily.read_text().count("42"), 1)
                    self.note_command("Remember that my locker is 42.", auto)
                    answer = self.note_command("Forget that my locker is 42.", auto)
                    self.assertIn("Nothing was deleted", answer)
                    self.assertEqual(daily.read_text().count("42"), 2)
                notes.stop()
                self.assertIn("42", self.note_command("What do you know about me?", auto))
                daily.unlink()
                self.reopen()

    def test_forget_with_a_locked_index_keeps_only_the_unrelated_pending_fact(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                app, notes = self.app, self.notes_worker()
                app.picker.ready = lambda: True
                app.picker.pick = lambda words, stop: (words, len(words))
                (tea,) = notes.learn(["I like tea"])
                path = notes.vault / "Orbitpat" / "About me.md"
                original = path.read_bytes()
                self.assertIn("tea", notes.find("tea")[0].text)
                db = sqlite3.connect(notes.index / "index.db")
                self.addCleanup(db.close)
                packets = []
                exchange = notes._exchange

                def observe(process, packet, seconds, exchange=exchange, packets=packets):
                    reply = exchange(process, packet, seconds)
                    if "drop" in json.loads(packet):
                        packets.append(json.loads(reply))
                    return reply

                with mock.patch("orbitpat.ui.remember.IDLE_MS", 60000):
                    self.ask("I like tea and I like coffee.")
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        with mock.patch.object(notes, "_exchange", observe):
                            answer = self.note_command("Forget that I like tea.", auto)
                        self.assertEqual(path.read_bytes(), original.replace(f"- {tea}\n".encode(), b""))
                        self.assertEqual(app.waiting, ["I like coffee"])
                        self.assertIn("tea", db.execute("SELECT body FROM pieces").fetchone()[0])
                        self.assertEqual(notes.find("tea"), [])
                        self.assertEqual(len(packets), 1)
                        self.assertEqual(packets[0]["removed"], [tea])
                        self.assertTrue(packets[0]["index_pending"])
                        self.assertEqual(answer, "I forgot that you like tea.")
                        self.assertNotIn(tea, notes.learned)
                    finally:
                        db.rollback()
                    self.assertFalse(notes.find("tea"))
                    self.assertFalse(db.execute("SELECT body FROM pieces WHERE pieces MATCH 'tea'").fetchall())
                with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                    app.mind_memory()
                    self.wait_for(lambda app=app: not app.waiting and not app.stop_learning, "idle learning")
                self.assertEqual(path.read_bytes().count(b"coffee"), 1)
                self.assertNotIn(b"tea", path.read_bytes())
                for restart in (False, True):
                    if restart:
                        self.reopen()
                    reply = self.note_command("What do you know about me?", auto)
                    self.assertIn("coffee", reply)
                    self.assertNotIn("tea", reply)
                    self.assertFalse(self.app.notes.find("tea"))
                self.app.notes.unlearn(self.app.notes.facts())
                self.reopen()

    @mock.patch("orbitpat.ui.remember.IDLE_MS", 60000)
    def test_shorter_forget_before_and_during_the_save(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        for auto in (False, True):
            for saving in (False, True):
                with self.subTest(auto=auto, saving=saving):
                    app.reset_chat()
                    self.ask("We are moving to Oslo in March and I keep bees.")
                    gate, resume = threading.Event(), threading.Event()
                    learn = notes.learn

                    def delayed(found, gate=gate, resume=resume, learn=learn):
                        gate.set()
                        if not resume.wait(10):
                            raise TimeoutError
                        return learn(found)

                    with (
                        mock.patch.object(notes, "learn", delayed),
                        mock.patch.object(notes, "unlearn", wraps=notes.unlearn) as drop,
                    ):
                        if saving:
                            app.root.after_cancel(app.timers["learn"])
                            app._learn()
                            self.wait_for(gate.is_set, "the pending save")
                            join = app.learner.join

                            def release(seconds, join=join, resume=resume):
                                resume.set()
                                join(seconds)

                            self.enterContext(mock.patch.object(app.learner, "join", release))
                        try:
                            answer = self.note_command("Forget that we are moving to Oslo.", auto)
                        finally:
                            resume.set()
                        self.assertIn("forgot", answer)
                        self.assertEqual(drop.call_count, int(saving))
                    with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                        app.mind_memory()
                        self.wait_for(lambda: not app.waiting and not app.stop_learning, "remaining facts")
                    notes.stop()
                    self.assertEqual(list(map(facts.bare, notes.facts())), ["I keep bees"])
                    self.assertFalse(notes.find("Oslo"))
                    notes.unlearn(notes.facts())

    def test_weak_matches_and_bulk_requests_cannot_authorize_deletion(self):
        app, notes = self.app, self.notes_worker()
        for auto in (False, True):
            with self.subTest(auto=auto):
                app.reset_chat()
                lines = notes.learn(["I grow tea", "My cat is Jet"])
                path = notes.vault / "Orbitpat" / "About me.md"
                original = path.read_bytes()
                with mock.patch.object(notes, "unlearn", wraps=notes.unlearn) as drop:
                    self.assertIn("Do you mean", self.note_command("Forget tea.", auto))
                    self.note_command("No.", auto)
                    self.assertIn("Do you mean", self.note_command("Forget tea.", auto))
                    self.assertEqual(path.read_bytes(), original)
                    drop.assert_not_called()
                    answer = self.note_command("Forget that I grow tea.", auto)
                    self.assertIn("forgot", answer)
                    self.assertEqual(drop.call_count, 1)
                kept = original.replace(f"- {lines[0]}\n".encode(), b"")
                self.assertEqual(path.read_bytes(), kept)
                self.asked.clear()
                for enabled in (True, False):
                    if not enabled:
                        app.toggle_notes()
                    for words in ("Forget everything about me.", "Forget all about me."):
                        self.assertIn("Nothing was removed", self.note_command(words, auto))
                        self.assertEqual(path.read_bytes(), kept)
                        self.assertFalse(self.asked)
                app.toggle_notes()
                with mock.patch.object(notes, "facts", side_effect=OSError):
                    for question in ("What do you know about me?", "Forget that my cat is Jet."):
                        self.assertIn("couldn’t read", self.note_command(question, auto))
                self.assertEqual(path.read_bytes(), kept)
                notes.unlearn(notes.facts())

    def test_index_lock_cannot_duplicate_a_save_or_invite_retry_after_undo(self):
        app, notes = self.app, self.notes_worker()
        lines = notes.learn(["I like tea", "I keep bees"])
        path = notes.vault / "Orbitpat" / "About me.md"
        app.added.extend(lines)
        app._offer(lines[:1])
        db = sqlite3.connect(notes.index / "index.db")
        self.addCleanup(db.close)
        db.execute("BEGIN IMMEDIATE")
        try:
            app.undo()
            app.undo()
            self.wait_for(lambda: app.undoing is None, "the first Undo")
            self.assertFalse(app.retry_undo or app.remembered)
            self.assertEqual(notes.facts(), lines[1:])
            self.assertFalse(notes.find("tea"))
            app._offer(lines[1:])
            app.undo()
            self.wait_for(lambda: app.undoing is None, "another Undo")
            self.assertFalse(app.retry_undo or app.remembered)
            self.assertFalse(notes.facts())
            self.ask("Remember that my locker is 42.")
            self.assertIn("I saved", app.response)
            daily = next(path.parent.glob("20*.md"))
            self.assertEqual(daily.read_bytes().count(b"locker is 42"), 1)
            self.ask("Forget that.")
            self.assertIn("forgot", app.response)
            self.assertNotIn(b"locker", daily.read_bytes())
        finally:
            db.rollback()
        notes.stop()
        self.assertFalse(notes.facts() or notes.find("locker") or notes.find("tea"))
        self.assertFalse(list(path.parent.glob(".orbitpat-copy*")))

    def test_a_partial_multi_file_deletion_can_retry_only_the_remainder(self):
        from orbitpat import notes

        client = self.notes_worker()
        worker = self.data / "refuse-second.py"
        source = notes.WORKER.read_text()
        anchor = "        for _ in range(5):"
        self.assertEqual(source.count(anchor), 1)
        worker.write_text(
            source.replace(anchor, "        if self.removal_started: raise OSError('disk full')\n" + anchor)
        )
        with mock.patch.object(notes, "WORKER", worker):
            lines = client.learn(["I like tea", "I keep bees"])
            day = client.save("I like tea")
            daily = client.vault / "Orbitpat" / (day + ".md")
            about = daily.with_name("About me.md")
            before = daily.read_bytes()
            targets = [lines[0], client.saved]
            with self.assertRaises(Unconfirmed) as caught:
                client.unlearn(targets)
            self.assertEqual(caught.exception.removed, targets[:1])
            self.assertEqual(daily.read_bytes(), before)
            self.assertNotIn(b"tea", about.read_bytes())
            self.assertIn(b"bees", about.read_bytes())
            self.assertNotIn(lines[0], client.learned)
        client.stop()
        edited = about.read_bytes() + b"By hand\n"
        about.write_bytes(edited)
        self.assertEqual(client.unlearn(targets[1:]), targets[1:])
        self.assertNotIn(b"tea", daily.read_bytes())
        self.assertEqual(about.read_bytes(), edited)
        with self.assertRaises(notes.NoteChanged):
            client.unlearn(targets)
        self.assertEqual(about.read_bytes(), edited)

    def test_tab_pauses_learning_and_restores_only_the_ordinary_undo(self):
        app, notes = self.app, self.notes_worker()
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 60000):
            self.ask("I grow tea.")
            app.set_mode("quick")
            self.assertFalse(app.remembered or "learn" in app.timers)
            self.ask("I grow mint.")
            self.assertFalse(notes.facts())
            app.set_mode("hermes")
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            app.mind_memory()
            self.wait_for(lambda: app.remembered, "the paused fact")
        app.set_mode("quick")
        self.assertNotIn("tea", self.seen())
        self.assertFalse(app.undo_button.visible)
        app.set_mode("hermes")
        self.assertTrue(app.undo_button.visible)
        self.assertFalse(app.just_offered)
        self.assertEqual(list(map(facts.bare, notes.facts())), ["I grow tea"])
        app.undo()
        self.wait_for(lambda: app.undoing is None, "the original Undo")
        self.assertFalse(notes.facts())

    def test_forget_that_works_before_learning_has_finished(self):
        app, lines = self.app, ["2026-12-01: I am allergic to peanuts"]

        def learn(found):
            lines.extend(f"2026-12-17: {fact}" for fact in found)
            return lines[-len(found) :]

        def meanwhile(words, request):
            """Says something, and asks to forget it while the model has judged one of two statements."""
            app.picker.pick = lambda statements, stop: (stop.wait(20) and statements[:1], 1)
            with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
                self.ask(words)
                self.wait_for(lambda: app.stop_learning, "the search for facts")
                app.show("recording", "", "")
                app.picker.pick = lambda statements, stop: (statements, len(statements))
                self.ask(request)
                self.wait_for(lambda: not (app.waiting or app.stop_learning or "learn" in app.timers), "the rest")

        app.picker.ready = lambda: True
        app.notes.unknown, app.notes.learn, app.notes.facts = list, learn, lambda **kwargs: list(lines)
        app.notes.unlearn = lambda gone, **options: [lines.remove(line) for line in gone]
        meanwhile("We are moving to Oslo in March and I ski.", "Forget that.")
        self.assertEqual(app.response, "I forgot that you're moving to Oslo in March; you ski.".replace("'re", " are"))
        self.assertEqual((lines, app.remembered), (["2026-12-01: I am allergic to peanuts"], []))
        meanwhile("I have a dog and I have diabetes.", "Forget that I have diabetes.")
        self.assertEqual(app.response, "I forgot that you have diabetes.")
        self.assertEqual(lines[1:], ["2026-12-17: I have a dog"])
        self.ask("Forget that.")
        self.assertIn("What should I forget?", app.response)
        # What is on screen counts as "that" as well, even if it was said a while ago.
        self.ask("I live in Ghent.")
        app.show("recording", "", "")
        self.ask("What is the capital of China?")
        with mock.patch("orbitpat.ui.remember.IDLE_MS", 10):
            app.mind_memory()
            self.wait_for(lambda: app.remembered, "the fact")
        self.assertEqual(lines[2:], ["2026-12-17: I live in Ghent"])
        self.ask("Forget that.")
        self.assertEqual(lines[1:], ["2026-12-17: I have a dog"])

    def test_remembering_can_be_switched_off(self):
        app = self.app
        self.choose("Remember facts")
        self.assertFalse(app.learning())
        self.learn("My name is Ana.")
        self.assertFalse(app.waiting or "learn" in app.timers)
        self.choose("Remember facts")
        app.set_mode("quick")
        self.learn("My name is Ana.")
        self.assertFalse(app.waiting, "ask once promises no memory")
        app.set_mode("hermes")
        app.notes.switch(False)
        self.assertTrue(self.choose("Remember facts").off)
        self.learn("My name is Ana.")
        self.assertFalse(app.waiting)

    def test_facts_are_told_and_forgotten_on_request(self):
        app, lines = self.app, ["2026-12-17: My name is Ana", "2026-12-17: I like tea", "2026-12-17: I ski"]
        app.notes.facts = lambda **kwargs: list(lines)

        def unlearn(gone, *, wanted, selection, confirm, scoped):
            self.assertTrue(wanted())
            self.assertEqual(selection, lines)
            self.assertFalse(confirm or scoped)
            for line in gone:
                lines.remove(line)

        app.notes.unlearn = unlearn
        self.review("What do you know about me?")
        self.assertEqual(app.left.text, "Tell me")
        for words, answer in (
            ("What do you know about me?", "You told me: your name is Ana; you like tea; you ski."),
            ("Forget that I like tea.", "I forgot that you like tea."),
            ("Forget my dog.", "I have nothing like that in my notes."),
            ("Forget that I have a name.", "Do you mean: your name is Ana?"),
        ):
            self.ask(words)
            self.assertIn(answer, app.response)
        self.assertEqual(lines, ["2026-12-17: My name is Ana", "2026-12-17: I ski"])
        self.assertEqual(self.asked, [], "no model is needed")

    def test_a_stopped_forget_cannot_remove_the_old_note_or_a_later_one(self):
        app, gate, workers = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        lines = self.facts_in_a_note()

        def save(text, *, wanted, receipt):
            receipt.append(f"2026-12-17 14:32 {text}")
            lines.extend(receipt)

        def join(timeout):
            workers.append(threading.current_thread())
            gate.wait(20)

        app.notes.save = save
        self.ask("Remember that my locker is 42.")
        app.learner = mock.Mock(join=join)
        self.review("Forget that.")
        app.ask()
        stopped = app.turn
        self.wait_for(lambda: workers, "the forget request to wait for the learner")
        self.press("Escape")
        self.ask("Remember that my locker is 43.")
        self.ask("What is Mars?")
        app._offer([lines[-1]])
        app.events.put((stopped, "forgot", ([lines[-1]], [])))
        app.events.put((stopped, "saved", lines[0]))
        gate.set()
        self.wait_for(lambda: not workers[0].is_alive(), "the cancelled request to finish")
        self.wait_for(app.events.empty, "any late events")
        self.assertEqual(list(map(facts.bare, lines)), ["my locker is 42.", "my locker is 43."])
        self.assertEqual((app.remembered, app.just_saved), ([lines[-1]], []))
        self.assertEqual((app.state, app.response), ("done", "Synthetic turn 1"))

    def test_stop_after_the_note_is_chosen_but_before_the_delete_is_sent(self):
        app, gate, workers = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        line = "2026-12-17: I like tea"
        from orbitpat.notes import Entries, worker

        path = app.notes.vault / "Orbitpat" / "About me.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"- {line}\n")
        app.notes.refresh()
        selected = Entries([line], app.notes.proof({path.name: worker.revision(path.stat())}))
        app.notes.facts = lambda **kwargs: selected
        app.just_said = ("I like tea",)
        process = mock.Mock()
        process.stdin.write.side_effect = OSError("no worker to read it")

        def start():
            workers.append(threading.current_thread())
            gate.wait(20)
            return process

        with mock.patch.object(app.notes, "_start", start):
            self.review("Forget that.")
            app.ask()
            self.wait_for(lambda: workers, "the notes worker to start")
            self.press("Escape")
            gate.set()
            self.wait_for(lambda: not workers[0].is_alive(), "the stopped request")
        process.stdin.write.assert_not_called()
        self.assertEqual(path.read_text(), f"- {line}\n")
        self.assertEqual(app.state, "idle")

    def test_forget_that_means_what_was_just_saved(self):
        app, lines = self.app, ["2026-12-17: I am allergic to peanuts"]

        def save(text, *, wanted, receipt):
            receipt.append(f"2026-12-17 14:32 {text}")
            lines.extend(receipt)

        app.notes.save, app.notes.facts = save, lambda **kwargs: list(lines)
        app.notes.saved_for = lambda receipt: receipt[0] if receipt else None
        app.notes.unlearn = lambda gone, **options: [lines.remove(line) for line in gone]
        self.ask("Forget that.")
        self.assertIn("What should I forget?", app.response)
        self.ask("Remember that my locker is 42.")
        self.ask("Forget that.")
        self.assertEqual(app.response, "I forgot that your locker is 42.")
        self.ask("Remember that my locker is 43.")
        self.ask("What is the capital of China?")
        self.ask("Forget that.")
        self.assertIn("What should I forget?", app.response, "that was something else")
        self.assertEqual(len(lines), 2)
        self.assertIn("peanuts", lines[0])

    def test_forget_that_after_stop_sees_a_committed_save_before_the_window_does(self):
        app, notes = self.app, self.notes_worker()
        note = "Remember that my locker is 42."
        self.ask(note)
        threads, work = [], app.work

        def track(key, job):
            thread = work(key, job)
            if key == "note":
                threads.append(thread)
            return thread

        app.work = track
        for auto in (False, True):
            with self.subTest(auto=auto):
                self.review(note)
                app.auto = auto
                app.ask()
                threads[-1].join(5)  # No Tk pump between writing the duplicate and Stop.
                self.assertFalse(threads[-1].is_alive())
                self.assertEqual(app.state, "thinking")
                self.press("Escape")
                self.assertEqual(app.state, "idle")
                path = next((notes.vault / "Orbitpat").glob("*.md"))
                self.assertEqual(path.read_text().count("locker is 42."), 2)
                self.ask("Forget that.")
                self.assertEqual(path.read_text().count("locker is 42."), 1)

    def test_an_incomplete_save_receipt_never_redirects_forget_to_a_shown_fact(self):
        app, notes = self.app, self.notes_worker()
        notes.learn(["My cat is named Moss"])
        path = notes.vault / "Orbitpat" / "About me.md"
        initial, exchange = path.read_bytes(), notes._exchange

        def say(words):
            if app.push_to_talk:
                self.review(words)
                app.ask()
                self.wait_for(lambda: app.state in ("error", "done"), "the note reply")
            else:
                self.converse(words, "Okay, stop.")
                self.press()
                self.wait_for(lambda: app.turns and not app.auto and not app.note_jobs, "the end of the command")

        for auto in (False, True):
            for complete in (True, False):
                with self.subTest(auto=auto, complete=complete):
                    app.reset_chat()
                    app.push_to_talk, app.speech = not auto, False
                    path.write_bytes(initial)
                    lines = notes.learn(["I like plums"])
                    original = path.read_bytes()
                    app.added.extend(lines)

                    def reply(process, packet, seconds, complete=complete):
                        result = exchange(process, packet, seconds)
                        return b"{}\n" if not complete and b'"save"' in packet else result

                    with (
                        mock.patch.object(notes, "_exchange", reply),
                        mock.patch.object(notes, "unlearn", wraps=notes.unlearn) as drop,
                    ):
                        say("Remember that my locker is 42.")
                        shown = self.seen()
                        daily = next(p for p in path.parent.glob("*.md") if p != path)
                        saved = daily.read_bytes()
                        self.assertIn(b"locker is 42", saved)
                        app.learned(None, [], lines)
                        self.assertIn("I like plums", self.seen())
                        say("Forget that.")
                        drop.assert_not_called()
                    self.assertIn("I saved that" if complete else "couldn’t confirm the save", shown)
                    self.assertIn("Which should I forget" if complete else "couldn’t confirm", app.turns[-1].answer)
                    self.assertEqual((path.read_bytes(), daily.read_bytes()), (original, saved))

    def test_a_lost_write_reply_never_invites_an_immediate_retry(self):
        app, notes = self.app, self.notes_worker()
        save, exchange = "Remember that my locker is 42.", notes._exchange

        def lost(*args):
            exchange(*args)  # The worker has committed the change.
            raise Unconfirmed

        for auto in (False, True):
            for delete in (False, True):
                with self.subTest(auto=auto, delete=delete):
                    app.reset_chat()
                    app.push_to_talk, app.speech = not auto, False
                    if previous := notes.facts():
                        notes.unlearn(previous)
                    if delete:
                        self.ask(save)
                    words = "Forget that." if delete else save
                    with mock.patch.object(notes, "_exchange", side_effect=lost) as send:
                        if auto:
                            self.converse(words)
                            self.press()
                            self.wait_for(lambda: app.state == "recording" and app.note, "the next recording", 5)
                        else:
                            self.review(words)
                            app.ask()
                            self.wait_for(lambda: app.state == "error", "the missing receipt", 5)
                        self.assertEqual(send.call_count, 1)
                    path = next((notes.vault / "Orbitpat").glob("*.md"))
                    self.assertEqual(path.read_bytes().count(b"locker is 42."), int(not delete))
                    title, detail = app.note if auto else app.view
                    if auto:
                        app.stop_auto()
                    self.assertIn("couldn’t confirm", title)
                    self.assertIn("deletion" if delete else "save", title)
                    self.assertIn("Check", detail)
                    self.assertNotIn("Please try again", detail)
                    self.assertFalse(app.note_jobs)

    def test_a_lost_write_reply_warns_after_stop_only_in_the_retained_chat(self):
        app, notes = self.app, self.notes_worker()
        save = "Remember that my locker is 42."
        work, exchange = app.work, notes._exchange
        jobs = []

        def track(key, job):
            thread = work(key, job)
            if key == "note":
                jobs.append(thread)
            return thread

        def lost(*args):
            exchange(*args)
            raise Unconfirmed

        app.work = track
        for change in ("tabs", "learning", "clear", "notes off"):
            for delete in (False, True):
                with self.subTest(change=change, delete=delete):
                    app.reset_chat()
                    if previous := notes.facts():
                        notes.unlearn(previous)
                    if delete:
                        self.ask(save)
                    self.review("Forget that." if delete else save)
                    app.auto = delete
                    with mock.patch.object(notes, "_exchange", lost):
                        app.ask()
                        jobs[-1].join(5)
                        self.assertFalse(jobs[-1].is_alive())
                    path = next((notes.vault / "Orbitpat").glob("*.md"))
                    before = path.read_bytes()
                    self.assertEqual(before.count(b"locker"), int(not delete))
                    if delete:
                        app.stop_auto()
                    else:
                        app.stop_answer()
                    if change == "tabs":
                        app.set_mode("quick")
                        app.set_mode("hermes")
                    elif change == "learning":
                        app.toggle_learning()
                        app.toggle_learning()
                    elif change == "clear":
                        app.reset_chat()
                    else:
                        app.toggle_notes()
                        app.toggle_notes()
                    self.wait_for(lambda: not app.note_jobs, "the late result")
                    if change in ("tabs", "learning"):
                        self.assertIn("couldn’t confirm", self.line())
                        self.assertIn("deletion" if delete else "save", self.line())
                        self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
                    else:
                        self.assertFalse(app.note_warning)
                        self.assertNotIn("couldn’t confirm", self.line())
                    self.assertEqual(path.read_bytes(), before)

    def test_stopped_write_and_recovery_warnings_survive_in_either_order(self):
        app = self.app
        app.root.geometry("960x600")
        self.wait_for(lambda: app.size == (960, 600), "minimum supported size")
        for action in ("save", "deletion"):
            for first in (True, False):
                with self.subTest(action=action, recovery_first=first):
                    app.reset_chat()
                    memory = app.memory
                    app.set_mode("quick")
                    if first:
                        app.events.put((memory, "undo_changed", True))
                    app.unconfirmed_write(memory, action)
                    if not first:
                        app.events.put((memory, "undo_changed", True))
                    self.wait_for(app.events.empty, "both warnings")
                    app.set_mode("hermes")
                    self.assertIn(f"couldn’t confirm the {action}", self.line())
                    self.assertIn(".orbitpat-copy-", self.line())
                    self.assertIn(".orbitpat-empty", self.line())
                    self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
                    left, _, right, _ = app.cv.bbox(app.topline)
                    self.assertGreaterEqual(left, 0)
                    self.assertLessEqual(right, app.cv.winfo_width())
                    self.assertFalse(app.undo_button.visible)
                    app.toggle_notes()
                    app.toggle_notes()
                    self.assertFalse(app.note_warning)

    def test_a_committed_forget_survives_stop_and_spares_new_owners_and_offers(self):
        app, notes = self.app, self.notes_worker()
        tea = "I like tea"
        app.picker.ready = lambda: True
        app.picker.pick = lambda words, stop: (words, len(words))
        old = notes.learn([tea])
        app.added.extend(old)
        app._offer(old)
        self.ask(tea + ".")
        self.assertIn(tea, app.waiting)
        self.review("Forget that.")
        app.auto = True
        work, jobs = app.work, []

        def track(key, job):
            worker = work(key, job)
            if key == "note":
                jobs.append(worker)
            return worker

        app.work = track
        app.ask()
        jobs[0].join(5)
        self.assertFalse(jobs[0].is_alive())
        self.assertFalse(notes.facts())
        app.stop_auto()  # The committed deletion is still in the Tk queue.
        self.assertNotIn("learn", app.timers)
        self.wait_for(app.events.empty, "the completed deletion")
        self.assertFalse(app.waiting or app.remembered or app.added or app.said_in or "learn" in app.timers)
        self.assertFalse(notes.facts())

        first, later = object(), object()
        new = notes.learn([tea])
        app.added.extend(new)
        app._offer(new)
        app.waiting, app.said_in[tea] = [tea], [first, later]
        app.forgot(old, [tea], {tea: (first,)}, old)
        self.assertEqual((app.waiting, app.said_in[tea]), ([tea], [later]))
        self.assertIs(app.added[0], new[0])
        self.assertIs(app.remembered[0], new[0])

    def test_a_late_save_cannot_retarget_forget_that(self):
        app, release, saving = self.app, threading.Event(), threading.Event()
        self.addCleanup(release.set)
        lines, jobs = self.facts_in_a_note(), []

        def save(text, *, wanted, receipt):
            line = f"2026-12-17 14:32 {text}"
            lines.append(line)
            if "42" in text:
                jobs.append(threading.current_thread())
                saving.set()
                release.wait(10)
            receipt.append(line)

        app.notes.save = save
        app.notes.saved_for = lambda receipt: receipt[0] if receipt else None
        self.review("Remember that my locker is 42.")
        app.ask()
        self.wait_for(saving.is_set, "the first save")
        self.press("Escape")
        self.ask("Remember that my locker is 43.")
        release.set()
        jobs[0].join(5)
        self.assertFalse(jobs[0].is_alive())
        self.ask("Forget that.")
        self.assertEqual(list(map(facts.bare, lines)), ["my locker is 42."])

    def test_interrupted_save_only_targets_a_duplicate_that_reached_the_file(self):
        """Without an acknowledgement, even one more matching line is not a receipt."""
        app, notes = self.app, self.notes_worker()
        question = "Remember that my locker is 42."
        self.ask(question)
        path = next((notes.vault / "Orbitpat").glob("*.md"))
        exchange = notes._exchange
        for committed in (False, True):
            with self.subTest(committed=committed):
                initial = path.read_bytes().count(b"locker is 42.")
                paused, release = threading.Event(), threading.Event()
                self.addCleanup(release.set)

                def interrupt(process, request, seconds, committed=committed, paused=paused, release=release):
                    if b'"save"' not in request:
                        return exchange(process, request, seconds)
                    if committed:
                        exchange(process, request, seconds)
                    paused.set()
                    release.wait(5)
                    raise OSError("the reply never arrived")

                with mock.patch.object(notes, "_exchange", interrupt):
                    self.review(question)
                    app.ask()
                    self.wait_for(paused.is_set, "the missing acknowledgement")
                    self.press("Escape")
                    release.set()
                    if not committed:
                        # A different writer adds the planned entry, in the same minute.
                        bullet = next(line for line in path.read_text().splitlines() if "42." in line)
                        with path.open("a") as out:
                            out.write(f"## Edited elsewhere\n{bullet}\n")
                    before = path.read_bytes()
                    self.assertEqual(before.count(b"locker is 42."), initial + 1)
                    self.ask("Forget that.")
                self.assertEqual(path.read_bytes(), before)
                self.assertIn("couldn’t confirm", app.response)

    def test_notes_are_in_the_advanced_settings(self):
        app = self.app
        for on in (True, False):
            self.assertEqual(self.choose("Use my notes", page="advanced").value, "On" if on else "Off")
            self.assertEqual(app.notes.on, not on)
        self.assertIn("vault", self.choose("Notes folder", page="advanced").value)

    def test_name_is_on_screen(self):
        self.assertTrue(self.app.root.title().startswith(SCREEN_NAME))

    def test_window_has_the_icon_and_the_class_of_the_menu_entry(self):
        self.assertEqual(self.app.root.winfo_class(), APP_NAME)
        self.assertEqual([icon.width() for icon in self.app.icons], [256, 48])

    def stream(self, *pieces, gate=None, model=None):
        """Hermes writes the first piece, and each other one after a call to the function this returns."""
        app, more, self.said = self.app, threading.Semaphore(0), []
        self.addCleanup(more.release, 99)
        self.sounds = fake_paplay(self, self.data)

        def reply(words, history, tier, on_part, wanted):
            with processes.using(model) if model else nullcontext():
                for i, piece in enumerate(pieces):
                    if i:
                        more.acquire()
                    if isinstance(piece, Exception):
                        raise piece
                    on_part(piece)
            return "".join(pieces)

        def voice(text, name):
            if text:
                self.said.append(text)
                if gate:
                    gate.wait(20)
            return clip(text.encode() * 2) if text else b""

        app.speech, app.hermes_reply, app.speech_engine.voice = True, reply, voice
        self.review("Tell me about numbers")
        app.ask()
        return more.release

    def sound(self):
        """What was played, or is playing."""
        return b"".join(self.sounds()).decode()

    def test_the_first_sentence_is_spoken_while_the_rest_is_written(self):
        app = self.app
        go_on = self.stream("One is 1.", "5 no more. T", "wo. Thr", "ee.")
        self.wait_for(lambda: app.turns[-1].answer, "the first words")
        self.assertEqual(self.shown()[-1], "One is 1.", "the panel fills in live")
        self.assertEqual(app.state, "thinking")
        go_on()
        self.wait_for(lambda: self.sound(), "the first sentence")
        self.assertEqual((app.state, app.writing, self.said), ("playing", True, ["One is 1.5 no more."]))
        self.assertEqual(self.shown()[-1], "One is 1.5 no more. T")
        self.assertFalse(app.history, "only whole answers are remembered")
        go_on()
        go_on()
        self.wait_for(lambda: app.state == "done", "the end")
        sentences = ["One is 1.5 no more.", "Two.", "Three."]
        self.assertEqual(self.said, sentences)
        self.assertEqual(self.sounds(), ["".join(s * 2 for s in sentences).encode()], "one stream, in order")
        self.assertEqual(app.history[-1]["content"], " ".join(sentences))
        self.assertEqual(app.wav, clip(self.sounds()[0]), "Play reply has all of it")

    def test_stopping_ends_the_writing_and_the_speaking(self):
        app = self.app
        app.auto = True
        app.hermes.process = model = processes.start(["sleep", "60"], stdin=sp.PIPE, stdout=sp.PIPE)
        self.stream("One. Two. T", "hree. Four.", model=model)
        self.wait_for(lambda: len(app.clips) == 2 and self.sound(), "the first sentences")
        player = app.player.process
        app.stop_auto()
        self.assertIsNotNone(model.wait(10), "the model no longer writes")
        self.assertIsNotNone(player.wait(10), "the player is silent")
        turn, shown = app.turn, self.shown()
        app.events.put((turn - 1, "clip", clip(b"late")))
        app.events.put((turn - 1, "part", "late"))
        app.events.put((turn, "marker", None))
        with mock.patch.object(app, "handle") as handle:
            self.wait_for(lambda: handle.called, "the marker")
        handle.assert_called_once_with("marker", None)
        self.assertEqual((app.state, app.player, app.draft, app.history), ("idle", None, "", ()))
        self.assertEqual((self.shown(), self.said), (shown, ["One.", "Two."]))

    def test_stopping_after_the_last_word_keeps_the_model(self):
        app = self.app
        app.auto = True
        self.stream("One. Two.")
        app.hermes.process = model = processes.start(["sleep", "60"], stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(model.kill)
        self.wait_for(lambda: not app.writing, "the whole text")
        app.stop_auto()
        with self.assertRaises(sp.TimeoutExpired):
            model.wait(0.2)

    def test_a_model_that_fails_halfway_is_not_spoken_any_further(self):
        app = self.app
        go_on = self.stream("One. T", RuntimeError("the model did not answer"))
        self.wait_for(lambda: self.sound(), "the first sentence")
        go_on()
        self.wait_for(lambda: app.state == "error", "the message")
        self.assertEqual((app.player, app.turns[-1].answer, app.history), (None, "", ()))

    def test_another_answer_than_the_parts_is_spoken_from_its_start(self):
        app = self.app
        self.stream("One. Two. T")
        self.wait_for(lambda: app.state == "done", "the end")
        app.start_reply()
        app.draft = "One. T"
        app.show_draft()
        app.write("Uno. Due.", finished=True)
        self.wait_for(lambda: app.state == "done" and app.wav, "the end")
        self.assertEqual(self.said[-3:], ["One.", "Uno.", "Due."])

    def test_without_a_voice_the_text_still_arrives(self):
        app = self.app
        go_on = self.stream("One. T", "wo.")
        self.wait_for(lambda: self.sound(), "the first sentence")
        app.player.process.kill()
        app.player.finish()
        self.wait_for(lambda: app.player is None, "the failure")
        app.events.put((app.turn, "clip", clip(b"late")))
        self.wait_for(lambda: app.events.empty(), "the late clip")
        self.assertEqual((app.state, app.player), ("thinking", None))
        go_on()
        self.wait_for(lambda: app.state == "done", "the text")
        self.assertEqual(app.response, "One. Two.")
        self.assertIn("My voice did not work", self.line())

    def test_a_stuck_player_does_not_lock_the_window(self):
        app = self.app
        go_on = self.stream("One. T", "wo.")
        with mock.patch.object(audio, "LONGEST_CLIP", 0.5):
            self.wait_for(lambda: self.sound(), "the first sentence")
            app.player.process.send_signal(signal.SIGSTOP)
            go_on()
            self.wait_for(lambda: app.state == "done", "the end of the wait")
        self.assertTrue(app.left.visible and app.menu_button.visible)
        self.assertEqual(app.response, "One. Two.")

    def test_after_a_stop_no_more_sentences_are_prepared(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.stream("One. Two. Three.", gate=gate)
        self.wait_for(lambda: self.said and not app.writing, "the first sentence")
        app.hush()
        gate.set()
        deadline = time.monotonic() + 20
        while not any(key == "voiced" for _, key, _ in list(app.events.queue)):  # The window must not take it.
            self.assertLess(time.monotonic(), deadline, "the voice goes on")
            time.sleep(0.005)
        self.assertEqual(self.said, ["One."])

    def test_muted_speakers_get_no_sound_but_the_reply_is_kept(self):
        app = self.app
        app.muted = lambda: True
        self.stream("One. Two.")
        self.wait_for(lambda: app.state == "done", "the end")
        self.assertFalse(self.sounds())
        app.muted = lambda: False
        app.secondary()
        self.wait_for(lambda: app.state == "done", "Play reply")
        self.assertEqual(self.sound(), "One.One.Two.Two.")

    def test_a_growing_answer_keeps_the_place_of_a_reader(self):
        app, view = self.app, self.app.chat.view
        for i in range(8):
            self.ask(f"Question {i}: " + "why is the sky blue " * 8)
        app.read()
        app.root.update()
        go_on = self.stream("One. T", "wo.")
        self.wait_for(lambda: app.writing and app.response, "the first words")
        self.assertEqual(view.yview()[1], 1, "it follows the text")
        app.chat.scroll(-100)
        place = view.canvasy(0)
        go_on()
        self.wait_for(lambda: app.state == "done", "the end")
        self.assertEqual(view.canvasy(0), place)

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
        self.assertEqual(self.credit(), credit)
        app.set_mode("quick")
        self.ask("Look up Mars")
        self.assertIn("Two moons.", app.ask_question)
        self.assertIn("Question: Tell me about Mars", app.ask_question)
        self.assertEqual(self.credit(), credit)
        app.set_mode("hermes")
        app.auto = True
        app.auto_event("heard", "How many moons does Mars have?")
        self.wait_for(lambda: app.state == "done", "the hands-free reply")
        self.assertEqual(self.credit(), credit, "hands-free answers are credited too")
        app.stop_auto()
        app.sources[:] = []
        self.ask("Hello there")
        self.assertNotIn("Wikipedia", app.turns[-1].found)

    def test_long_credits_fit(self):
        app, wikipedia = self.app, "Wikipedia (CC BY-SA 4.0)"
        long = "A very long title that goes on and on {} " * 3
        app.sources[:] = [
            lambda words: [context.Snippet("Note", long.format(*"abc"), "x"), context.Snippet("Note", "B" * 60, "x")],
            lambda words: [context.Snippet(wikipedia, long.format(*"def"), "x")],
        ]
        self.ask("What is a long title?")
        self.assertIn(f"Looked at: {wikipedia} “A very long", self.seen(), "the licence is not cut off")
        left, _, right, _ = app.cv.box("found")
        self.assertTrue(100 < left and right < 1180)
        app.read()
        app.root.update()
        view = app.chat.view
        self.assertEqual(self.credit().count("A very long"), 2, "the earlier chat has all of them")
        self.assertLessEqual(view.bbox("found")[2], view.winfo_width())
        self.assertLessEqual(view.bbox("found")[3], view.canvasy(view.winfo_height()), "it must be in sight")

    def test_a_failed_search_does_not_stop_the_answer(self):
        def broken(words):
            raise RuntimeError("exit 1")

        self.app.sources[:] = [broken]
        self.ask("What is Mars?")
        self.assertEqual(self.asked[-1][0], "What is Mars?")

    def shown(self):
        """The words of the earlier chat, from top to bottom."""
        view = self.app.chat.view
        return [view.itemcget(item, "text") for item in view.find_all() if view.type(item) == "text"]

    def test_the_earlier_chat_has_its_own_panel(self):
        app, view = self.app, self.app.chat.view
        self.assertNotIn("Earlier chat", self.seen())
        app.read()
        self.assertFalse(app.reading, "there is nothing to read yet")
        self.ask("What is the capital of China?")
        self.ask("And of Japan?")
        texts = ["What is the capital of China?", "Synthetic turn 1", "And of Japan?", "Synthetic turn 2"]
        self.assertEqual([text for text in self.shown() if "•" not in text], texts)
        self.assertNotIn("China", self.seen(), "the main screen only has the last exchange")
        question, answer = (view.bbox(item) for item in view.find_all()[1:4:2])
        self.assertGreater(question[0], answer[0] + 100, "your words stand on the right")
        app.root.event_generate("<Up>")
        app.root.update()
        self.assertTrue(view.winfo_ismapped())
        self.assertNotIn("Japan", self.seen(), "nothing peeps out behind the panel")
        self.assertEqual(app.cv.itemcget(app.topline, "state"), "hidden")
        self.press("Escape")
        app.root.update()
        self.assertIn("Japan", self.seen())
        self.assertFalse(view.winfo_ismapped() or app.reading, "B only closes the panel")
        app.read()
        app.left.action()
        self.assertFalse(app.reading, "talking closes it")
        self.wait_for(lambda: app.state == "error", "the end of that")
        app.read()
        app.reset_chat()
        self.assertEqual((self.shown(), app.turns, app.reading), ([], [], False))

    def test_ask_once_shows_one_question_at_a_time(self):
        self.app.set_mode("quick")
        self.ask("How many moons does Mars have?")
        self.app.action()
        self.assertEqual(self.shown(), [])

    def test_the_earlier_chat_scrolls(self):
        app, view = self.app, self.app.chat.view
        for i in range(12):
            self.ask(f"Question {i}: " + "why is the sky blue " * 8)
        app.root.event_generate("<Prior>")
        app.root.update()
        self.assertTrue(app.reading, "the page keys open it too")
        self.assertEqual(view.yview()[1], 1, "the last answer is in sight")
        self.assertEqual(app.cv.itemcget(app.chat.bar, "state"), "normal")
        self.assertLess(app.chat.frame[3], app.left.frame[1], "it must not cover the button")
        app.root.event_generate("<Prior>")
        place = view.yview()
        self.assertLess(place[1], 1)
        app.refresh()
        self.assertEqual(view.yview(), place, "someone who is reading back keeps their place")
        app.root.event_generate("<Button-5>")
        self.assertGreater(view.yview()[1], place[1])
        view.event_generate("<ButtonPress-1>", x=50, y=50)
        view.event_generate("<B1-Motion>", x=50, y=250)
        self.assertLess(view.yview()[1], place[1], "a finger drags the conversation")

    def test_the_conversation_fades_out_at_the_top(self):
        app = self.app
        self.ask("Hello there")
        app.read()
        app.root.update()
        self.assertFalse(app.chat.view.find_withtag("fade"), "everything is in sight")
        for i in range(12):
            self.ask(f"Question {i}: " + "why is the sky blue " * 8)
        for name in SKINS:
            with self.subTest(name):
                app.select_skin(name)
                app.root.update()
                view = app.chat.view
                colour = tuple(int(SKINS[name].surface[i : i + 2], 16) for i in (1, 3, 5))
                for _ in range(2):
                    self.assertEqual(view.find_all()[-1:], view.find_withtag("fade"), "above the words")
                    left, top, right, bottom = view.bbox("fade")
                    self.assertEqual((left, top, right), (0, view.canvasy(0), round(app.chat.w * view.k)))
                    self.assertLess(bottom - top, 48)
                    for row in (0, bottom - top - 1):
                        self.assertEqual(view.tk.call(view.itemcget("fade", "image"), "get", 5, row), colour)
                    app.root.event_generate("<Button-4>")
                place = view.canvasy(0)
                view.event_generate("<ButtonPress-1>", x=50, y=5)
                view.event_generate("<B1-Motion>", x=50, y=25)
                self.assertEqual(view.canvasy(0), place - 20, "a finger can start on it")
                app.chat.scroll(-50000)
                self.assertFalse(view.find_withtag("fade"), "nothing is above")

    def walk(self):
        """Every place that the D-pad leads to from the main button, by its name."""
        app, found, todo = self.app, {"left"}, [("left", ())]
        names = ("left", "right", "undo_button", "menu_button", "chat")
        while todo:
            start, path = todo.pop()
            for way in ("Left", "Right", "Up", "Down"):
                app.stop_reading()
                for step in (*path, way):
                    app.root.event_generate(f"<{step}>")
                (here,) = [name for name in names if getattr(app, name) is app.focus]
                self.assertEqual(app.reading, here == "chat")
                self.assertTrue(here == "chat" or app.focus.visible)
                if here not in found:
                    found.add(here)
                    todo.append((here, (*path, way)))
        app.stop_reading()
        return found

    def test_the_dpad_reaches_everything_on_every_screen(self):
        app = self.app
        self.assertEqual(self.walk(), {"left", "menu_button"})
        self.review("What is Mars?")
        self.assertEqual(self.walk(), {"left", "right", "menu_button"})
        app.wav = b"sound"
        self.ask("What is Mars?")
        app.wav = b"sound"
        app._offer(["2026-12-17: My name is Ana"])
        everything = {"left", "right", "undo_button", "menu_button", "chat"}
        self.assertEqual(self.walk(), everything)
        for i in range(9):
            self.ask(f"Question {i}: " + "why is the sky blue " * 8)
        self.assertEqual(self.walk(), {"left", "undo_button", "menu_button", "chat"})
        app.show("error", "That did not work", "Try again.")
        self.assertEqual(self.walk(), {"left", "undo_button", "menu_button", "chat"})
        app.audio_check()
        app.check_heard("What is the capital of China?")
        self.assertEqual(self.walk(), {"left", "right"})
        self.press("Escape")
        self.assertEqual((app.checking, app.page), (False, "settings"), "B leads back")
        self.press("Escape")
        app.auto = True
        app.show("recording", "", "")
        self.assertEqual(self.walk(), {"left", "chat"}, "no settings during a conversation")
        app.auto = False

    def test_the_screen_says_what_each_key_does(self):
        app = self.app
        self.assertIn("Hold Enter and talk", self.seen())
        self.assertIn("Settings Close Esc", self.seen())
        self.ask("What is Mars?")
        self.assertIn("Earlier chat Close Esc", self.seen())
        app.root.event_generate("<Up>")
        self.assertIn("Scroll Back Settings Back Esc", self.seen())
        app.root.event_generate("<Right>")
        self.assertIs(app.focus, app.menu_button)
        self.assertIn("Enter Settings", self.seen(), "the badge is where the focus is")
        self.review("What is Mars?")
        self.assertIn("Discard Esc", self.seen())
        self.press("Escape")
        self.assertEqual((app.state, app.words), ("idle", ""))
        for folder, name, key in (("a", "Jupiter", "A"), ("b", "Galileo", "A"), ("c", "Some laptop", "Enter")):
            file = self.data / folder / "sys/class/dmi/id/product_name"
            file.parent.mkdir(parents=True)
            file.write_text(name + "\n")
            self.assertEqual(ui.keys.names(self.data / folder)["A"], key)
        (self.data / "c/dev/input").mkdir(parents=True)
        (self.data / "c/dev/input/js0").touch()
        self.assertEqual(ui.keys.names(self.data / "c"), {"A": "A", "B": "B"}, "a gamepad")

    def test_the_hints_can_be_pressed(self):
        app = self.app
        self.ask("What is Mars?")
        for tag, reading in (("hint0", True), ("hint3", False)):
            left, top, right, bottom = app.cv.bbox(tag)
            app.cv.event_generate("<Motion>", x=(left + right) // 2, y=(top + bottom) // 2)
            app.root.update()
            app.cv.event_generate("<ButtonPress-1>", x=(left + right) // 2, y=(top + bottom) // 2)
            self.assertEqual(app.reading, reading, tag)

    def test_a_hint_does_what_fits_now(self):
        app, focus = self.app, []
        app.audio_check()
        app.check_heard("What is the capital of China?")
        for _ in range(4):
            app.root.update()
            left, top, right, bottom = app.cv.bbox("hint0")
            app.cv.event_generate("<Motion>", x=(left + right) // 2, y=(top + bottom) // 2)
            app.cv.event_generate("<ButtonPress-1>", x=(left + right) // 2, y=(top + bottom) // 2)
            focus.append("left" if app.focus is app.left else "right")
        self.assertEqual(focus, ["right", "left", "right", "left"])

    def test_the_pointer_hides_when_nobody_moves_it(self):
        app = self.app
        never = mock.patch.object(ui.pointer, "REST", 600)
        never.start()
        self.addCleanup(never.stop)

        def move(x, y):
            app.cv.event_generate("<Motion>", x=x, y=y, rootx=x, rooty=y)
            app.root.update()

        def cursors():
            return app.root.cget("cursor"), app.cv.cget("cursor")

        def move_to_button():
            left, top, right, bottom = app.cv.bbox(app.left.tag)
            move((left + right) // 2, (top + bottom) // 2)

        move_to_button()
        self.assertEqual(cursors(), ("", "hand2"))
        app.left.action = lambda: None
        for y, key in enumerate(("Right", "Return", "Escape", "a")):
            move(5, y)
            self.assertEqual(cursors(), ("", ""))
            app.close_from = time.monotonic() + 1
            self.press(key)
            self.assertEqual(cursors(), ("none", ""), key)
        move_to_button()
        self.assertEqual(cursors(), ("", "hand2"))
        with mock.patch.object(ui.pointer, "REST", 0.2):
            self.wait_for(lambda: cursors() == ("none", ""), "the pointer to hide")
        move_to_button()
        app.repaint()
        self.run_for(0.1)
        self.assertEqual(cursors(), ("none", ""), "it has not moved")
        for view in (app.words_view.view, app.chat.view):
            self.assertEqual(view.cget("cursor"), "", "that of the window")

    def test_the_sign_for_the_microphone_follows_the_recorder(self):
        app = self.app
        self.converse()
        app.push_to_talk = True
        app.speech_engine.get_ready = lambda: None
        self.mic("late")
        app.left.action()
        self.assertEqual((app.state, self.pill()), ("recording", "Mic starting"))
        self.assertIn("Speak when you see", self.seen())
        self.wait_for(lambda: self.pill() == "Mic live", "the first sample")
        self.assertIn("I’m listening", self.seen())
        with mock.patch.object(app, "handle"):  # The screen hears nothing of it.
            app.mic.kill()
            self.wait_for(lambda: self.pill() == "Mic off", "the sign")
            self.assertEqual(app.state, "recording")
        for state in ("idle", "hearing", "review", "thinking", "talking", "playing", "done", "error", "recording"):
            app.show(state, "", "")
            self.assertEqual(self.pill(), "Mic off", state)
        app.mic = app.mic_open = processes.start(["sleep", "60"], stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(self.assertNotIn, app.mic, processes.children)
        self.addCleanup(ui.hands_free.end, app.mic)
        for state in ("idle", "thinking", "playing", "done", "error"):
            app.show(state, "", "")
            self.assertEqual(self.pill(), "Mic live", state)

    def test_a_slow_first_answer_is_explained(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        app.hermes_reply = lambda words, history, tier, *_: gate.wait(20) and "Red."
        self.review("What is Mars?")
        app.ask()
        self.assertIn("Let me think…", self.seen())
        app.hermes.loading = True
        self.assertIn("One moment. I’m still loading my model.", self.seen())
        app.woken = True
        self.assertIn("One moment. I’m loading my model again.", self.seen())
        app.turn_tier = "deep"
        self.assertIn("One moment. This one needs my bigger model.", self.seen())
        app.hermes.loading = False
        self.assertNotIn("One moment.", self.seen())
        gate.set()
        self.wait_for(lambda: app.state == "done", "the answer")

    def after_the_start(self):
        """Waits until the window has begun to load what it loads by itself."""
        app = self.app
        self.wait_for(lambda: app.timers["ready"] not in app.root.tk.call("after", "info"), "the load at the start")

    def loads(self):
        """What is loaded before anybody asks, from here on: a list that grows."""
        loads, spoken = [], []
        patch = mock.patch.object(agent.Hermes, "load", lambda hermes, *what, sure, wanted: loads.append((*what, sure)))
        patch.start()
        self.addCleanup(patch.stop)
        voice = mock.patch.object(speech.Speech, "voice", lambda engine, text, name: spoken.append((text, name)))
        voice.start()
        self.addCleanup(voice.stop)
        return loads, spoken

    def test_the_model_and_the_voice_load_before_the_first_question(self):
        loads, spoken = self.loads()
        self.ask("My dog is called Biscuit.")
        self.wait_for(lambda: loads, "the model of this question")
        self.app.close = lambda close=self.app.close: (close(), loads.clear())
        self.reopen()
        self.app.speech = True
        self.wait_for(lambda: spoken, "the voice, after the model")
        self.assertEqual(loads, [(self.app.transcript.messages(""), "fast", True, False)], "with what was said before")
        self.assertIn("Biscuit", str(loads))
        self.assertEqual(spoken, [("", "joe")])

        loads.clear()
        self.clear_chat()
        self.wait_for(lambda: loads, "the model after Clear chat")
        self.assertEqual(loads, [([], "fast", True, False)], "nothing of the old chat")
        loads.clear()
        self.app.set_mode("quick")
        self.run_for(0.05)
        self.assertEqual(loads, [], "a tab with a model of its own")
        self.app.set_mode("hermes")
        self.app.set_policy("deep")
        loads.clear()
        self.app.get_ready()
        self.wait_for(lambda: loads, "the chosen model")
        self.assertEqual(loads, [([], "deep", False, False)])

    @mock.patch.object(config, "vulkan_ready", return_value=True)
    def test_on_the_graphics_chip_it_is_the_everyday_model(self, _):
        for name in ("models/everyday.gguf", "llama-vulkan/llama-server"):
            (self.data / name).parent.mkdir()
            (self.data / name).touch()
        loads, _ = self.loads()
        self.reopen()
        self.wait_for(lambda: loads, "the model")
        self.assertEqual(loads, [([], "balanced", True, False)])

    def test_the_model_loads_when_the_microphone_opens(self):
        app = self.app
        self.converse()
        self.after_the_start()
        loads, _ = self.loads()
        self.press()
        self.wait_for(lambda: loads, "the model, in a conversation")
        self.press("Escape")
        self.assertEqual(loads, [([], "fast", True, False)])
        loads.clear()
        app.push_to_talk, app.speech_engine.get_ready = True, lambda: None
        app.record()
        self.wait_for(lambda: loads, "the model, with push to talk")
        app.release()
        self.assertEqual(loads, [([], "fast", True, False)])

    def real_hermes(self, seconds):
        """The real Hermes class and session.py, with a model that needs `seconds` to load. Returns its log."""
        (self.data / ".architecture").write_text(config.architecture() + "\n")
        (self.data / "models").mkdir()
        for name in ("quick", "everyday", "deep"):
            (self.data / f"models/{name}.gguf").touch()
        run = stand_in(self.data, seconds)
        command = mock.patch.object(agent.Hermes, "command", lambda hermes, models: run(models))
        command.start()
        self.addCleanup(command.stop)
        return self.data / "log"

    def conversation_map(self):
        path = map_file(self.data)
        towns = """hamburg|Hamburg|DE|Hamburg|53.5507|9.9930|1850000|
hannover|Hannover|DE|Lower Saxony|52.37|9.73|515140|
kiel|Kiel|DE|Schleswig-Holstein|54.32|10.13|252668|
lueneburg|Lüneburg|DE|Lower Saxony|53.25|10.4|75000|
luneburg|Lüneburg|DE|Lower Saxony|53.25|10.4|75000|
stockholm|Stockholm|SE|Stockholm|59.3294|18.0687|975000|c
great yarmouth|Great Yarmouth|GB|England|52.61|1.73|38000|
yarmouth|Yarmouth|US|Massachusetts|41.70|-70.22|25000|
nice|Nice|FR|Provence|43.70|7.26|342000|
"""
        data = path.read_text().replace('"DE": "Germany"', '"DE": "Germany", "SE": "Sweden"')
        path.write_text(data.replace("end\n", towns.replace("|", "\t") + "end\n"))
        self.app.listen_soon = lambda: None

    def spoken_turn(self, words):
        app = self.app
        app.next_request()
        app.source = "auto" if app.auto else "mic"
        if app.auto:
            app.auto_event("heard", words)
        else:
            app.handle("heard", words)
            self.assertEqual(app.state, "review")
            app.ask()
        self.wait_for(lambda: app.state == "done", words)
        turn = app.turns[-1]
        if turn.lookup:
            self.wait_for(lambda: app.picture and app.chart_of is turn, "the current map")
        return app.response

    def voice_chat(self, auto, *, reopen=False):
        self.app.auto = False
        if reopen:
            self.reopen()
        app = self.app
        app.get_ready = mock.Mock()
        app.listen_soon = lambda: None
        if not reopen:
            app.reset_chat()
        app.auto, app.push_to_talk = auto, not auto
        self.asked.clear()
        return app

    def check_towns(self, expected):
        places = self.app.picture.chart.places if self.app.picture else ()
        self.assertEqual([(p.kind, p.name, p.country, p.region) for p in places], [("town", *p) for p in expected])
        self.assertFalse(self.asked or [c for c in self.app.get_ready.call_args_list if c.args])

    def check_reopened_towns(self, auto, answer, expected):
        self.check_towns(expected)
        app = self.voice_chat(auto, reopen=True)
        self.assertFalse(app.last_map or app.mapped_places)
        self.spoken_turn("Which model is loaded?")
        self.assertEqual(self.spoken_turn("Show me the map again."), answer)
        self.check_towns(expected)

    def test_imported_destination_prompt_still_needs_its_actual_reply(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        lisbon = ("Lisbon", "Portugal", "Lisbon")
        oslo = ("Oslo", "Norway", "Oslo")
        for auto in (False, True):
            for prompt, reply, amount, destination in (
                ("To Madrid in miles?", "Oslo.", "1,700 miles", oslo),
                ("To Madrid?", "Porto.", "270 kilometres", ("Porto", "Portugal", "Porto")),
                ("To Madrid in miles?", "Oslo in kilometres.", "2,700 kilometres", oslo),
                ("To Madrid in miles?", "Madrid.", "310 miles", ("Madrid", "Spain", "Madrid")),
                ("To Paris, France in miles?", "Paris, Texas.", "4,600 miles", ("Paris", "the United States", "Texas")),
            ):
                with self.subTest(auto=auto, prompt=prompt, reply=reply):
                    # The two older writers asked for a town instead of stripping "To".
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Lisbon to")
                    self.spoken_turn(prompt)
                    raw = json.loads(self.app.transcript.path.read_text())
                    raw["turns"][-1]["answer"] = follow.CLARIFY
                    self.app.transcript.path.write_text(json.dumps(raw))
                    self.voice_chat(auto, reopen=True)
                    self.spoken_turn("Which model is loaded?")
                    answer = self.spoken_turn(reply)
                    self.assertIn(amount, answer)
                    for _ in range(2):
                        self.check_reopened_towns(auto, answer, [lisbon, destination])

    def test_explicit_destination_leaves_origin_open_across_restarts(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        for auto in (False, True):
            for unit, amount in (("", "1,100 kilometres"), (" in miles", "650 miles")):
                with self.subTest(auto=auto, unit=unit):
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Paris to")
                    self.assertIn("starting town", self.spoken_turn("Lisbon."))
                    self.voice_chat(auto, reopen=True)
                    self.assertIn("starting town", self.spoken_turn(f"To Madrid{unit}?"))
                    self.check_towns([])
                    self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn("France.")
                    self.assertIn(amount, answer)
                    towns = [("Paris", "France", "Île-de-France"), ("Madrid", "Spain", "Madrid")]
                    for _ in range(2):
                        self.check_reopened_towns(auto, answer, towns)

    def test_changed_atlas_cannot_silence_a_clarification(self):
        from .test_follow import FILE

        path = map_file(self.data, FILE)
        gone = "\n".join(row for row in FILE.split("\n") if not row.startswith("paris\tParis\tFR"))
        lisbon = ("Lisbon", "Portugal", "Lisbon")
        texas = ("Paris", "the United States", "Texas")
        madrid = ("Madrid", "Spain", "Madrid")
        for auto in (False, True):
            for request, slot in (
                (["How far is it from Lisbon to", "Paris in miles?"], 1),
                (["How far is it from Paris to", "Lisbon in miles?"], 0),
                (["Is Paris north of Lisbon?"], 0),
                (["Is Lisbon north of Paris?"], 1),
            ):
                path.write_text(FILE)
                self.voice_chat(auto, reopen=True)
                self.voice_chat(auto)
                for words in request:
                    answer = self.spoken_turn(words)
                self.assertIn(follow.CLARIFY, answer)
                raw = self.app.transcript.path.read_bytes()
                path.write_text(gone)
                for reply, town in (
                    ("France.", None),
                    ("Paris, France.", None),
                    ("Paris, Texas.", texas),
                    ("Madrid.", madrid),
                ):
                    with self.subTest(auto=auto, request=request, reply=reply):
                        self.app.transcript.path.write_bytes(raw)
                        self.voice_chat(auto, reopen=True)
                        self.spoken_turn("Which model is loaded?")
                        answer = self.spoken_turn(reply)
                        if not town:
                            self.check_towns([])
                            self.assertIn(follow.CLARIFY, answer)
                            answer = self.spoken_turn("Paris, Texas.")
                            town = texas
                        if len(request) == 2:
                            self.assertIn("4,600 miles" if town == texas else "310 miles", answer)
                        else:
                            self.assertIn(
                                "south of" if not slot and town == texas or slot and town == madrid else "north of",
                                answer,
                            )
                        self.check_reopened_towns(auto, answer, [lisbon, town] if slot else [town, lisbon])

    def test_where_credit_can_omit_a_region_without_changing_the_lookup(self):
        from .test_follow import FILE

        path = map_file(self.data, FILE)
        for auto in (False, True):
            for name, country, region in (
                ("Florence", "Italy", "Tuscany"),
                ("Barcelona", "Spain", "Catalonia"),
                ("Boston", "the United States", "Massachusetts"),
            ):
                path.write_text(FILE)
                self.voice_chat(auto, reopen=True)
                app = self.voice_chat(auto)
                prose = f"{name} is in {country}."
                app.hermes_reply = mock.Mock(return_value=prose)
                self.assertEqual(self.spoken_turn(f"Where is {name}?"), prose)
                app.hermes_reply.assert_called_once()
                raw = json.loads(app.transcript.path.read_text())
                for legacy in (True, False):
                    with self.subTest(auto=auto, name=name, legacy=legacy):
                        data = dict(turns=raw["turns"]) if legacy else raw
                        app.transcript.path.write_text(json.dumps(data))
                        self.voice_chat(auto, reopen=True)
                        self.assertFalse(self.app.last_map or self.app.mapped_places)
                        self.spoken_turn("Which model is loaded?")
                        answer = self.spoken_turn("Show me the map again.")
                        self.assertEqual(answer, f"{name} is in {country}, in {region}.")
                        self.check_towns([(name, country, region)])
                with self.subTest(auto=auto, source="model"):
                    self.assertEqual(raw.get("map_sources", [[]])[0][:2], [0, "model"])

    def test_reopened_where_lookup_cannot_offer_new_namesakes(self):
        from .test_follow import FILE

        path = map_file(self.data, FILE)
        added = FILE.replace(
            "kansas city\tKansas City\tUS\tKansas",
            "kansas city\tKansas City\tUS\tOregon\t45.5\t-122.6\t170000\t\nkansas city\tKansas City\tUS\tKansas",
        )
        removed = "\n".join(
            row for row in added.split("\n") if not row.startswith("kansas city\tKansas City\tUS\tMissouri")
        )
        for auto in (False, True):
            path.write_text(FILE)
            self.voice_chat(auto, reopen=True)
            self.voice_chat(auto)
            self.assertIn("Missouri", self.spoken_turn("Where is Kansas City?"))
            raw = json.loads(self.app.transcript.path.read_text())
            for legacy in (True, False):
                for atlas in (added, removed):
                    with self.subTest(auto=auto, legacy=legacy, removed=atlas == removed):
                        path.write_text(atlas)
                        data = dict(turns=raw["turns"]) if legacy else raw
                        self.app.transcript.path.write_text(json.dumps(data))
                        self.voice_chat(auto, reopen=True)
                        self.assertEqual(self.spoken_turn("Show me the map again."), follow.COMPLETE)
                        self.check_towns([])
                        self.spoken_turn("Show me that town on the map.")
                        self.spoken_turn("Oregon.")
                        self.assertFalse(self.app.last_map)
                        self.assertIn("Oregon", self.spoken_turn("Show me a map of Kansas City, Oregon."))
            with self.subTest(auto=auto, source="map"):
                self.assertEqual(raw.get("map_sources", [[]])[0][:2], [0, "map"])

    def test_repeated_travel_limit_still_requires_a_complete_question(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        for auto in (False, True):
            self.voice_chat(auto)
            self.spoken_turn("How far is it from Lisbon to")
            self.assertEqual(self.spoken_turn("Madrid by train?"), follow.ROUTE_LIMIT)
            self.spoken_turn("Which model is loaded?")
            self.voice_chat(auto, reopen=True)
            for reply in (
                "Madrid by train?",
                "Madrid by car?",
                "Lisbon to Madrid by train?",
                "Lisbon and Madrid by car?",
                "How far is it from Lisbon to Madrid by train?",
            ):
                with self.subTest(auto=auto, reply=reply):
                    self.assertEqual(self.spoken_turn(reply), follow.ROUTE_LIMIT)
                    self.check_towns([])
            self.assertIn("310 miles", self.spoken_turn("How far is it from Lisbon to Madrid in miles?"))
            self.spoken_turn("How far is it from Lisbon to")
            self.spoken_turn("Madrid by train?")
            self.spoken_turn("Why travel by train?")
            self.assertTrue(self.asked)

    def test_recorded_request_for_a_replacement_pair_survives_reopen(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        credit = "map (GeoNames CC BY 4.0, Natural Earth)"
        lisbon, madrid = ("Lisbon", "Portugal", "Lisbon"), ("Madrid", "Spain", "Madrid")
        for auto in (False, True):
            for join in ("and", "to"):
                for prompt, valid in ((follow.CHANGED, True), (follow.CLARIFY, False)):
                    with self.subTest(auto=auto, join=join, prompt=prompt):
                        answer = "In a straight line, Lisbon is about 310 miles from Madrid. Any real route is longer."
                        turns = [
                            ("How far is it from Springfield to", "What is the destination from Springfield?", ""),
                            ("Is it from Springfield, United States to Madrid in miles?", prompt, credit),
                            (
                                "What model are you using?",
                                "No conversation model is loaded. Selection is set to Auto.",
                                "",
                            ),
                            (f"Lisbon {join} Madrid.", answer, credit),
                        ]
                        data = [dict(words=w, speaker="Hermes", answer=a, found=f) for w, a, f in turns]
                        for gap in (False, True):
                            self.app.transcript.path.write_text(
                                json.dumps(dict(summary=[], turns=data, interruptions=[1] if gap else []))
                            )
                            self.voice_chat(auto, reopen=True)
                            self.spoken_turn("Which model is loaded?")
                            heard = self.spoken_turn("Show me the map again.")
                            if valid and not gap:
                                self.assertEqual(heard, answer)
                                self.check_reopened_towns(auto, answer, [lisbon, madrid])
                            else:
                                self.check_towns([])

    def test_polite_pair_boundaries_preserve_the_actual_prompt(self):
        from .test_follow import FILE

        extra = "great yarmouth|Great Yarmouth|GB|England|52.61|1.73|38000|\n"
        extra += "yarmouth|Yarmouth|US|Massachusetts|41.7|-70.2|23100|"
        map_file(self.data, FILE.replace("\nend\n", "\n" + extra.replace("|", "\t") + "\nend\n"))
        madrid = ("Madrid", "Spain", "Madrid")
        for auto in (False, True):
            for proposed, reply, state, first, amount in (
                (
                    "Kansas City, United States",
                    "Great, Kansas City, Kansas to Madrid.",
                    "",
                    ("Kansas City", "the United States", "Kansas"),
                    "4,600",
                ),
                (
                    "Springfield, United States",
                    "Great, Springfield to Madrid.",
                    "Illinois.",
                    ("Springfield", "the United States", "Illinois"),
                    "4,300",
                ),
                (
                    "Sarajevo, Bosnia and Herzegovina",
                    "Great, Sarajevo, Bosnia and Herzegovina and Madrid.",
                    "",
                    ("Sarajevo", "Bosnia and Herzegovina", ""),
                    "1,200",
                ),
                (
                    "Great Yarmouth",
                    "Great Yarmouth and Madrid.",
                    "",
                    ("Great Yarmouth", "the United Kingdom", "England"),
                    "880",
                ),
                (
                    "Kansas City, United States",
                    "Great, Lisbon and Madrid.",
                    "Lisbon to Madrid.",
                    ("Lisbon", "Portugal", "Lisbon"),
                    "310",
                ),
            ):
                with self.subTest(auto=auto, reply=reply):
                    self.voice_chat(auto)
                    origin = proposed.split(",")[0] if "United States" in proposed else "Lisbon"
                    self.spoken_turn(f"How far is it from {origin} to")
                    prompt = self.spoken_turn(f"Is it from {proposed} to Madrid in miles?")
                    self.assertIn("Which town" if origin != "Lisbon" else "starting town changed", prompt)
                    self.spoken_turn("Which model is loaded?")
                    self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(reply)
                    if state:
                        self.assertIn("starting town changed" if "Lisbon" in reply else "Which town", answer)
                        answer = self.spoken_turn(state)
                    self.assertIn(f"{amount} miles", answer)
                    self.check_reopened_towns(auto, answer, [first, madrid])

    def test_nearby_credits_require_a_matching_unambiguous_result(self):
        from .test_follow import FILE

        extra = "olathe|Olathe|US|Kansas|38.8818|-94.8191|140000|"
        base = FILE.replace("\nend\n", "\n" + extra.replace("|", "\t") + "\nend\n")
        path = map_file(self.data, base)
        tied = base.replace("39.1142\t-94.6275", "39.0998\t-94.5786")
        credit = "map (GeoNames CC BY 4.0, Natural Earth)"
        us = "the United States"
        for auto in (False, True):
            for town, km, state, data in (
                ("Kansas City", 32, "Missouri", base),
                ("Kansas City, United States", 32, "Missouri", base),
                ("Kansas City", 31, "", base),
                ("Kansas City, Kansas", 31, "Kansas", base),
                ("Kansas City, Kansas", 32, "", base),
                ("Kansas City", 32, "", tied),
                ("Kansas City, Missouri", 32, "Missouri", tied),
            ):
                with self.subTest(auto=auto, town=town, km=km, state=state):
                    path.write_text(data)
                    answer = (
                        f"Olathe is about {km} km south of Kansas City in a straight line. "
                        "My offline map lists at least 100,000 people there."
                    )
                    turns = [
                        dict(
                            words="Which cities are south of Paris?",
                            speaker="Hermes",
                            answer=follow.CLARIFY,
                            found=credit,
                        ),
                        dict(words=town + ".", speaker="Hermes", answer=answer, found=credit),
                    ]
                    self.app.transcript.path.write_text(json.dumps(dict(summary=[], turns=turns)))
                    self.voice_chat(auto, reopen=True)
                    heard = self.spoken_turn("Show me the map again.")
                    if state:
                        self.assertEqual(heard, answer)
                        self.check_reopened_towns(auto, answer, [("Kansas City", us, state), ("Olathe", us, "Kansas")])
                    else:
                        self.assertIn("one question", heard)
                        self.check_towns([])

    def test_nearby_challenges_keep_the_open_town_across_status(self):
        from .test_follow import FILE

        extra = """beauvais|Beauvais|FR|Hauts-de-France|49.43|2.08|110000|
twinford|Twinford|FR|Northside|50.8|1.1|123000|
twinford|Twinford|GB|Southside|50.79|1.11|25000|
higherbrook|Higherbrook|FR|Northside|51.19|1.1|130000|
millfield|Millfield|GB|Southside|51.18|1.11|135000|
"""
        map_file(self.data, FILE.replace("\nend\n", "\n" + extra.replace("|", "\t") + "end\n"))
        for auto in (False, True):
            for town, clue, region, neighbor, km, country, area in (
                ("Paris", "France", "Île-de-France", "Beauvais", 67, "France", "Hauts-de-France"),
                ("Twinford", "Southside", "Southside", "Millfield", 43, "the United Kingdom", "Southside"),
            ):
                with self.subTest(auto=auto, town=town):
                    self.voice_chat(auto)
                    self.assertEqual(self.spoken_turn(f"Which cities are north of {town}?"), follow.CLARIFY)
                    self.assertEqual(self.spoken_turn("They are all in the north."), follow.CLARIFY)
                    self.spoken_turn("What model are you using?")
                    self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(clue + ".")
                    self.assertIn(f"{neighbor} is about {km} km", answer)
                    self.check_reopened_towns(auto, answer, [(town, country, region), (neighbor, country, area)])

    def test_where_replay_distinguishes_local_fallback_from_model_prose(self):
        from .test_follow import FILE

        path = map_file(self.data, FILE)
        removed = "\n".join(
            row for row in FILE.split("\n") if not row.startswith("kansas city\tKansas City\tUS\tMissouri")
        )
        for auto in (False, True):
            for name in ("Lisbon", "Kansas City"):
                with self.subTest(auto=auto, name=name):
                    path.write_text(FILE)
                    self.voice_chat(auto, reopen=True)
                    app = self.voice_chat(auto)
                    words = f"Where is {name}?"
                    answer = self.spoken_turn(words)
                    self.assertEqual(bool(self.asked), name == "Lisbon")
                    saved = app.transcript.path.read_bytes()
                    for atlas in (FILE, removed):
                        path.write_text(atlas)
                        app.transcript.path.write_bytes(saved)
                        self.voice_chat(auto, reopen=True)
                        replay = self.spoken_turn("Show me the map again.")
                        if name == "Lisbon":
                            self.assertEqual(replay, "Lisbon is in Portugal.")
                            self.check_towns([("Lisbon", "Portugal", "Lisbon")])
                        elif atlas == FILE:
                            self.assertEqual(answer, replay)
                            self.check_towns([("Kansas City", "the United States", "Missouri")])
                        else:
                            self.assertIn("one question", replay)
                            self.check_towns([])

    def test_updated_map_cannot_replace_the_offered_towns(self):
        from .test_follow import FILE

        path = map_file(self.data, FILE)
        moved = FILE.replace(
            "paris\tParis\tUS\tTexas", "paris\tParis\tUS\tTennessee\t36.3\t-88.3\t26000\t\nparis\tParis\tUS\tTexas"
        )
        removed = "\n".join(
            row for row in FILE.split("\n") if not row.startswith("kansas city\tKansas City\tUS\tMissouri")
        )
        for auto in (False, True):
            for words, choose, updated in (
                ("Show me a map of Paris.", True, moved),
                ("Show me a map of Paris.", False, moved),
                ("Show me a map of Kansas City.", False, removed),
                ("How far is it from Kansas City to Madrid in miles?", False, removed),
            ):
                with self.subTest(auto=auto, words=words, choose=choose):
                    path.write_text(FILE)
                    self.voice_chat(auto, reopen=True)
                    app = self.voice_chat(auto)
                    answer = self.spoken_turn(words)
                    self.assertIn("Texas" if updated == moved else "Missouri", answer)
                    if choose:
                        self.assertEqual(self.spoken_turn("Show me that town on the map."), follow.CLARIFY)
                    saved = app.transcript.path.read_bytes()
                    for atlas in (FILE, updated):
                        path.write_text(atlas)
                        app.transcript.path.write_bytes(saved)
                        self.voice_chat(auto, reopen=True)
                        self.spoken_turn("What model are you using?")
                        heard = self.spoken_turn("Tennessee." if choose else "Show me the map again.")
                        if atlas == FILE and not choose:
                            self.assertEqual(heard, answer)
                        else:
                            self.check_towns([])
                    self.assertNotEqual(self.spoken_turn(words), answer)
                    self.assertEqual(
                        self.app.last_map[-1 if updated == moved else 0].region,
                        "Tennessee" if updated == moved else "Kansas",
                    )

    def test_split_destinations_commands_and_route_boundaries(self):
        from .test_follow import FILE

        path = map_file(self.data, FILE)
        for auto in (False, True):
            for reply in ("Go on.", "To Madrid in miles?", "Madrid by train?"):
                with self.subTest(auto=auto, reply=reply):
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Lisbon to")
                    answer = self.spoken_turn(reply)
                    if reply == "Go on.":
                        self.assertTrue(self.asked)
                        self.spoken_turn("Which model is loaded?")
                        self.voice_chat(auto, reopen=True)
                        self.spoken_turn("Madrid.")
                        self.assertTrue(self.asked)
                        self.assertFalse(self.app.last_map)
                        continue
                    if reply == "Madrid by train?":
                        self.assertEqual(answer, follow.ROUTE_LIMIT)
                        for short in ("Lisbon to Madrid in miles?", "Madrid."):
                            self.assertEqual(self.spoken_turn(short), follow.ROUTE_LIMIT)
                        answer = self.spoken_turn("How far is it from Lisbon to Madrid in miles?")
                    self.assertIn("310 miles", answer)
                    self.check_reopened_towns(
                        auto, answer, [("Lisbon", "Portugal", "Lisbon"), ("Madrid", "Spain", "Madrid")]
                    )
            for name in ("Go On", "To Madrid"):
                with self.subTest(auto=auto, name=name):
                    row = f"{name.lower()}|{name}|ES|Galicia|42|-8|50000|".replace("|", "\t")
                    path.write_text(FILE.replace("\nend\n", f"\n{row}\nend\n"))
                    self.voice_chat(auto, reopen=True)
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Lisbon to")
                    self.assertIn(name, self.spoken_turn(name + "."))
                    self.check_towns([("Lisbon", "Portugal", "Lisbon"), (name, "Spain", "Galicia")])
            path.write_text(FILE)
            self.voice_chat(auto, reopen=True)

    def test_completed_legacy_replies_require_matching_credit_and_clues(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        us = "the United States"
        missouri = ("Kansas City", us, "Missouri")
        madrid = ("Madrid", "Spain", "Madrid")
        credit = "map (GeoNames CC BY 4.0, Natural Earth)"
        topic = [("Tell me about Paris.", "Synthetic turn 2", ""), ("Show me a map.", follow.CLARIFY, "")]
        start = [("How far is it from Kansas City to", "What is the destination from Kansas City?", "")]
        where = "Kansas City is in the United States, in Missouri."
        distance = (
            "In a straight line, Kansas City in Missouri is about 4,600 miles from Madrid. Any real route is longer."
        )
        status = ("What model are you using?", "No conversation model is loaded. Selection is set to Auto.", "")
        for auto in (False, True):
            for name in (
                "Kansas City",
                "Kansas City, United States",
                "Kansas City United States",
                "Kansas City in the United States",
                "Kansas City, Kansas",
            ):
                for form in ("topic", "replay", "distance"):
                    with self.subTest(auto=auto, name=name, form=form):
                        if form == "distance":
                            turns = start + [(f"Is it from {name} to Madrid in miles?", distance, credit)]
                            expected = [missouri, madrid]
                        else:
                            turns = topic + [(name + ".", where, credit)]
                            expected = [missouri]
                            if form == "replay":
                                turns += [status, ("Show me the map again.", where, credit)]
                        data = [dict(words=w, speaker="Hermes", answer=a, found=f) for w, a, f in turns]
                        self.app.transcript.path.write_text(json.dumps(dict(summary=[], turns=data)))
                        app = self.voice_chat(auto, reopen=True)
                        self.assertFalse(app.last_map or app.mapped_places)
                        self.spoken_turn("Which model is loaded?")
                        answer = self.spoken_turn("Show me the map again.")
                        if name.endswith(", Kansas"):
                            self.assertIn("one question", answer)
                            self.check_towns([])
                        else:
                            self.assertEqual(answer, turns[-1][1])
                            self.check_towns(expected)

    def test_country_refinement_keeps_a_live_origin_pending(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        for auto in (False, True):
            for town, qualifier, state, amount in (
                ("Kansas City", ", United States", "Kansas", "4,600"),
                ("Kansas City", " United States", "Missouri", "4,600"),
                ("Kansas City", " in the United States", "Kansas", "4,600"),
                ("Springfield", ", United States", "Illinois", "4,300"),
            ):
                with self.subTest(auto=auto, town=town, qualifier=qualifier):
                    self.voice_chat(auto)
                    self.spoken_turn(f"How far is it from {town} to")
                    self.assertIn("Which town", self.spoken_turn(f"Is it from {town}{qualifier} to Madrid in miles?"))
                    self.check_towns([])
                    if qualifier == ", United States":
                        self.assertIn("Which town", self.spoken_turn(f"{town} to Madrid."))
                        self.check_towns([])
                    self.spoken_turn("Why not?")
                    self.spoken_turn("Which model is loaded?")
                    self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(state + ".")
                    self.assertIn(f"{amount} miles", answer)
                    self.check_reopened_towns(
                        auto, answer, [(town, "the United States", state), ("Madrid", "Spain", "Madrid")]
                    )

    def test_a_named_correction_can_change_either_selected_endpoint(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        us = "the United States"
        towns = [("Kansas City", us, "Kansas"), ("Paris", us, "Texas")]
        for auto in (False, True):
            for one, two, correction, last in (
                ("Kansas City, Missouri", "Paris", "Kansas City, Kansas.", "Texas."),
                ("Kansas City", "Paris, France", "Paris in Texas.", "Kansas City, Kansas."),
            ):
                for reverse in (False, True):
                    for far in (False, True):
                        with self.subTest(auto=auto, first=one, reverse=reverse, far=far):
                            self.voice_chat(auto)
                            x, y = (two, one) if reverse else (one, two)
                            if far:
                                self.spoken_turn(f"How far is it from {x} to")
                                self.spoken_turn(f"{y} in miles?")
                            else:
                                self.spoken_turn(f"Is {x} north of {y}?")
                            self.assertIn("Which town", self.spoken_turn(correction))
                            self.check_towns([])
                            self.spoken_turn("Why not?")
                            self.spoken_turn("Which model is loaded?")
                            self.voice_chat(auto, reopen=True)
                            answer = self.spoken_turn(last)
                            self.assertIn("380 miles" if far else "south of" if reverse else "north of", answer)
                            self.assertIn("Paris in Texas", answer)
                            self.assertIn("Kansas City in Kansas", answer)
                            self.check_reopened_towns(auto, answer, towns[::-1] if reverse else towns)

    def test_named_pair_replacements_take_precedence_over_matching_regions(self):
        from .test_follow import FILE

        extra = """cascais|Cascais|PT|Lisbon|38.70|-9.42|36000|
buffalo|Buffalo|US|New York|42.88|-78.88|276000|
new york|New York|US|New York|40.7143|-74.0060|8804190|
"""
        map_file(self.data, FILE.replace("\nend\n", "\n" + extra.replace("|", "\t") + "end\n"))
        us = "the United States"
        for auto in (False, True):
            for old, new, partner, amount in (
                ("Cascais", ("Lisbon", "Portugal", "Lisbon"), ("Madrid", "Spain", "Madrid"), "500 kilometres"),
                ("Buffalo", ("New York", us, "New York"), ("Boston", us, "Massachusetts"), "310 kilometres"),
            ):
                for origin in (False, True):
                    with self.subTest(auto=auto, old=old, origin=origin):
                        self.voice_chat(auto)
                        self.spoken_turn(f"How far is it from {old} to")
                        left, right = (new, partner) if origin else (partner, new)
                        proposed = right[0] if origin else old
                        self.assertIn("changed", self.spoken_turn(f"Or is it from {left[0]} to {proposed}?"))
                        self.check_towns([])
                        self.voice_chat(auto, reopen=True)
                        answer = self.spoken_turn(f"{left[0]} to {right[0]}.")
                        self.assertIn(amount, answer)
                        self.check_reopened_towns(auto, answer, [left, right])

    def test_reopening_nearby_cities_never_changes_the_credited_neighbor(self):
        from .test_follow import FILE

        extra = """leiria|Leiria|PT|Leiria|39.74|-8.8|130000|
santarem|Santarem|PT|Santarem|39.23|-8.68|99999|
"""
        original = FILE.replace("\nend\n", "\n" + extra.replace("|", "\t") + "end\n")
        path = map_file(self.data, original)
        direct = "Which cities are north of Lisbon?"
        lisbon = ("Lisbon", "Portugal", "Lisbon")
        for auto in (False, True):
            for clarify in (False, True):
                with self.subTest(auto=auto, clarify=clarify):
                    path.write_text(original)
                    self.voice_chat(auto, reopen=True)
                    app = self.voice_chat(auto)
                    if clarify:
                        self.spoken_turn("Which cities are north of Paris?")
                    answer = self.spoken_turn("Lisbon." if clarify else direct)
                    saved = app.transcript.path.read_bytes()
                    self.assertIn("Leiria is about 120 km", answer)
                    self.check_reopened_towns(auto, answer, [lisbon, ("Leiria", "Portugal", "Leiria")])
                    path.unlink()
                    app.transcript.path.write_bytes(saved)
                    self.voice_chat(auto, reopen=True)
                    self.assertIn("unavailable", self.spoken_turn("Show me the map again."))
                    self.check_towns([])
                    path.write_text(original.replace("99999", "100001"))
                    app.transcript.path.write_bytes(saved)
                    self.voice_chat(auto, reopen=True)
                    self.assertIn("one question", self.spoken_turn("Show me the map again."))
                    self.check_towns([])
                    self.assertIn("Santarem is about 69 km", self.spoken_turn(direct))
                    self.check_towns([lisbon, ("Santarem", "Portugal", "Santarem")])

    def test_country_conjunction_is_not_the_pair_separator(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        sarajevo = ("Sarajevo", "Bosnia and Herzegovina", "")
        madrid = ("Madrid", "Spain", "Madrid")
        for auto in (False, True):
            for reverse in (False, True):
                for join in ("to", "and"):
                    with self.subTest(auto=auto, reverse=reverse, join=join):
                        self.voice_chat(auto)
                        one, two = "Sarajevo, Bosnia and Herzegovina", "Madrid"
                        if reverse:
                            one, two = two, one
                        self.spoken_turn("How far is it from Lisbon to")
                        self.assertIn("changed", self.spoken_turn(f"Or is it from {one} to {two} in miles?"))
                        self.spoken_turn("Which model is loaded?")
                        self.voice_chat(auto, reopen=True)
                        answer = self.spoken_turn(f"{one} {join} {two}.")
                        self.assertIn("1,200 miles", answer)
                        self.check_reopened_towns(auto, answer, [madrid, sarajevo] if reverse else [sarajevo, madrid])
                        self.assertEqual(self.spoken_turn(f"How far is it from {one} to {two} in miles?"), answer)

    def test_repeated_town_retracts_a_bad_qualifier_without_losing_units(self):
        self.conversation_map()
        for auto in (False, True):
            for bad, town, distance, region in (
                ("Madrid Portugal?", "Madrid", "500 kilometres", "Madrid"),
                ("Madrid, Portugal?", "Madrid", "500 kilometres", "Madrid"),
                ("Madrid in Portugal?", "Madrid", "500 kilometres", "Madrid"),
                ("Vigo, France?", "Vigo", "390 kilometres", "Galicia"),
                ("Hamburg, France in miles?", "Hamburg", "1,400 miles", "Hamburg"),
            ):
                with self.subTest(auto=auto, bad=bad):
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Lisbon to")
                    self.assertIn("Which town", self.spoken_turn(bad))
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(town + ".")
                    self.assertIn(distance, answer)
                    markers = app.last_map
                    self.assertEqual([(p.name, p.region) for p in markers], [("Lisbon", "Lisbon"), (town, region)])
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    for _ in range(2):
                        app = self.voice_chat(auto, reopen=True)
                        self.assertFalse(app.last_map or app.mapped_places)
                        self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                        self.assertEqual(app.last_map, markers)

    def test_state_clues_refine_either_endpoint_while_the_other_is_pending(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        for auto in (False, True):
            for start, clue, final, regions in (
                (("Is Kansas City north of Paris?",), "Kansas City, Kansas.", "Texas.", ("Kansas", "Texas")),
                (("Is Paris north of Kansas City?",), "Kansas.", "Texas.", ("Texas", "Kansas")),
                (("How far is it from Kansas City to", "Paris in miles?"), "Kansas.", "Texas.", ("Kansas", "Texas")),
                (
                    ("How far is it from Paris to", "Kansas City in miles?"),
                    "Texas.",
                    "Kansas City, Kansas.",
                    ("Texas", "Kansas"),
                ),
                (("Is Kansas City north of Paris?",), "Texas.", "Missouri.", ("Missouri", "Texas")),
            ):
                with self.subTest(auto=auto, start=start, clue=clue, final=final):
                    app = self.voice_chat(auto)
                    for words in start:
                        self.spoken_turn(words)
                    for _ in range(2):
                        self.assertIn("Which town", self.spoken_turn(clue))
                        self.assertFalse(app.picture or app.last_map)
                    self.spoken_turn("Why not?")
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(final)
                    markers = app.last_map
                    self.assertEqual(tuple(p.region for p in markers), regions)
                    if len(start) == 2:
                        self.assertIn("380 miles", answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                    self.assertEqual(app.last_map, markers)

    def test_city_requests_do_not_redisplay_countries_or_disputed_areas(self):
        self.conversation_map()
        for auto in (False, True):
            for source, kind, prompt, city in (
                ("Portugal", "country", "Show me that city on the map.", "Lisbon"),
                ("Crimea", "area", "Show me that town on the map.", "Simferopol"),
                ("Portugal", "country", "Where is that town on the map?", "Lisbon"),
            ):
                with self.subTest(auto=auto, source=source, prompt=prompt):
                    app = self.voice_chat(auto)
                    original = self.spoken_turn(f"Show me a map of {source}.")
                    self.assertEqual(app.last_map[0].kind, kind)
                    self.assertIn("Which town", self.spoken_turn(prompt))
                    self.assertFalse(app.picture)
                    self.assertIn(source, self.spoken_turn("Which city did you just show me?"))
                    self.assertEqual(self.spoken_turn("Show me that place on the map."), original)
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    self.assertIn("Which town", self.spoken_turn(prompt))
                    self.assertFalse(app.picture or app.last_map or app.mapped_places)
                    self.spoken_turn("Why not?")
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(city + ".")
                    self.assertEqual([(p.kind, p.name) for p in app.last_map], [("town", city)])
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                    self.assertEqual(app.last_map[0].name, city)

    def test_replacements_survive_rejected_regions_and_repeated_map_prompts(self):
        self.conversation_map()
        split = ("How far is it from Hamburg to", "Paris in miles?")
        topic = ("Tell me about Paris.", "Can you show me on the map?")
        again = "Show me that town on the map."
        for auto in (False, True):
            for prefix, replacement, repeat, final, regions in (
                (split, "London, Germany.", "", "United States.", ("Hamburg", "Kentucky")),
                (split, "London Germany.", "", "England.", ("Hamburg", "England")),
                ((split[0], "London in miles?"), "Paris, Germany.", "", "France.", ("Hamburg", "Île-de-France")),
                (("Is Paris north of Hamburg?",), "London in Germany.", "", "United States.", ("Kentucky", "Hamburg")),
                (("Which cities are north of Paris?",), "London, Germany.", "", "England.", ("England", "England")),
                (topic, "London.", again, "United States.", ("Kentucky",)),
                (topic, "London, Germany.", "Show me the map again.", "England.", ("England",)),
                (topic, "Cambridge.", "Show me a map.", "England.", ("England",)),
            ):
                with self.subTest(auto=auto, prefix=prefix, replacement=replacement, final=final):
                    app = self.voice_chat(auto)
                    for words in prefix:
                        self.spoken_turn(words)
                    self.assertIn("Which town", self.spoken_turn(replacement))
                    if repeat:
                        self.assertIn("Which town", self.spoken_turn(repeat))
                        self.assertIn("Which town", self.spoken_turn("France."))
                    self.assertFalse(app.last_map or app.picture)
                    self.spoken_turn("Why not?")
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(final)
                    self.assertEqual(tuple(p.region for p in app.last_map), regions)
                    if prefix[0] == split[0]:
                        self.assertIn("miles", answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    markers = app.last_map
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                    self.assertEqual(app.last_map, markers)

    def test_rejected_region_is_not_permission_to_map_a_person(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        note = context.Snippet("Note", "Family", "My daughter Florence likes to sing.")
        for auto in (False, True):
            for reopen in (False, True):
                with self.subTest(auto=auto, reopen=reopen):
                    app = self.voice_chat(auto)
                    notes = mock.Mock(side_effect=lambda words: [note] if "Florence" in words else [])
                    app.notes.find = app.sources[0] = notes
                    self.spoken_turn("Tell me about Florence.")
                    self.assertIn("Which town", self.spoken_turn("Show me that on the map."))
                    if reopen:
                        self.spoken_turn("Which model is loaded?")
                        app = self.voice_chat(auto, reopen=True)
                        app.notes.find = app.sources[0] = notes
                    notes.reset_mock()
                    self.assertIn("Which town", self.spoken_turn("Germany."))
                    self.assertFalse(app.last_map or app.picture)
                    self.assertNotIn(mock.call("Tell me about Florence."), notes.call_args_list)
                    self.assertIn("Florence is in Italy", self.spoken_turn("Show me a map of Florence, Italy."))

    def test_short_replies_use_the_proposed_or_mapped_identity(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        start = "How far is it from Lisbon to"
        change = "Or is it from Madrid to Kansas City, Kansas in miles?"
        single = "Show me that town on the map."
        for auto in (False, True):
            for prefix, prompt, final, regions in (
                (start, change, "Madrid to Kansas City.", ("Madrid", "Kansas")),
                (start, change, "Madrid to Kansas City, Missouri.", ("Madrid", "Missouri")),
                (start, "Madrid Portugal?", "Spain.", ("Lisbon", "Madrid")),
                ("Show me Reading, England and Madrid on the map.", single, "Reading.", ("England",)),
                ("Show me Kansas City, Kansas and Madrid on the map.", single, "Kansas City.", ("Kansas",)),
                (
                    "Show me Kansas City, Kansas and Madrid on the map.",
                    single,
                    "Kansas City, United States.",
                    ("Kansas",),
                ),
            ):
                with self.subTest(auto=auto, prefix=prefix, final=final):
                    app = self.voice_chat(auto)
                    self.spoken_turn(prefix)
                    self.spoken_turn(prompt)
                    if prompt == single:
                        self.assertIn("Which town", self.spoken_turn("Kansas City, Missouri."))
                        self.assertFalse(app.turns[-1].lookup)
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(final)
                    self.assertEqual(tuple(p.region for p in app.last_map), regions)
                    if prompt == change:
                        self.assertIn("miles", answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    markers = app.last_map
                    app = self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                    self.assertEqual(app.last_map, markers)

    def test_rejected_region_keeps_the_last_viable_town(self):
        self.conversation_map()
        paris = ("Tell me about Paris.", "Can you show me on the map?")
        nearby = ("Which cities are north of London?",)
        london = ("Show me a map of London.", "Show me that town on the map.")
        for auto in (False, True):
            for prefix, clues, final, result in (
                (paris, ("Germany.",), "France.", "Paris is in France"),
                (paris, ("England.",), "Texas.", "Paris is in the United States, in Texas"),
                (paris, ("Germany.", "England."), "In France.", "Paris is in France"),
                (paris, ("Germany.", "London.", "Spain."), "In England.", "London is in the United Kingdom"),
                (paris, ("London in Canada.", "Germany."), "In England.", "London is in the United Kingdom"),
                (nearby, ("Germany.",), "England.", "Cambridge is about 79 km"),
                (nearby, ("Germany.",), "In England.", "Cambridge is about 79 km"),
                (nearby, ("Germany.",), "Hamburg.", "Kiel is about 86 km"),
                (london, ("In Texas.",), "In England.", "London is in the United Kingdom"),
                (("Is Paris north of Hamburg?",), (), "In France.", "Paris in France is south"),
                (("How far is it from Hamburg to", "Paris in miles?"), (), "In France.", "460 miles"),
            ):
                with self.subTest(auto=auto, prefix=prefix, clues=clues, final=final):
                    self.voice_chat(auto)
                    for words in prefix:
                        self.spoken_turn(words)
                    for clue in clues:
                        self.assertIn("Which town", self.spoken_turn(clue))
                    self.assertIn("matching name", self.spoken_turn("Why not?"))
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(final)
                    self.assertIn(result, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

            app = self.voice_chat(auto)
            for words in (*paris, "Germany."):
                self.spoken_turn(words)
            with mock.patch.object(app, "work"):
                app.words = "Tell me about Vigo."
                app.show("review", "You asked", app.words)
                app.ask()
                app.stop_auto() if auto else app.stop_answer()
            app = self.voice_chat(auto, reopen=True)
            self.spoken_turn("Which model is loaded?")
            self.assertIn("Synthetic", self.spoken_turn("France."))
            self.assertFalse(app.last_map or app.picture)

    def test_legacy_rejected_map_cannot_change_a_credited_replay(self):
        self.conversation_map()
        pair = "Show me Lisbon and Madrid on the map."
        answer = "Lisbon is in Portugal. Madrid is in Spain."
        status = "What model are you using?"
        replay = "Show me the map again."
        rejected = "For a different place, please request a new map by name. " + follow.CLARIFY
        for auto in (False, True):
            for case in ("match", "conflict", "interrupted", "expired", "uncredited", "missing source credit"):
                with self.subTest(auto=auto, case=case):
                    turns = [
                        dict(words=words, speaker="Hermes", answer=said, found="map (test)" if credited else "")
                        for words, said, credited in (
                            (pair, answer, case != "missing source credit"),
                            ("Show me that town on the map.", follow.CLARIFY, False),
                            ("Vigo?", rejected, True),
                            (status, "Status.", False),
                            ("Map of Vigo.", rejected, True),
                            (status, "Status.", False),
                            (replay, answer if case != "conflict" else "London is in England.", case != "uncredited"),
                        )
                    ]
                    data = dict(summary=[], turns=turns[1:] if case == "expired" else turns)
                    if case == "interrupted":
                        data["interruptions"] = [2]
                    self.app.transcript.path.write_text(json.dumps(data))
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.spoken_turn(status)
                    result = self.spoken_turn(replay)
                    if case == "match":
                        self.assertEqual(result, answer)
                        self.assertEqual([p.name for p in app.last_map], ["Lisbon", "Madrid"])
                    else:
                        self.assertFalse(app.picture or app.last_map)
                        if case != "uncredited":
                            self.assertIn("one question", result)
                    self.assertFalse(self.asked)
            self.voice_chat(auto)
            for words in (pair, "Show me that town on the map.", "Vigo?", status):
                self.spoken_turn(words)
            self.assertIn("Vigo is in Spain", self.spoken_turn("Map of Vigo."))
            self.voice_chat(auto, reopen=True)
            self.assertIn("Vigo is in Spain", self.spoken_turn(replay))

    def test_conversation_commands_end_splits_and_route_limits(self):
        for installed in (False, True):
            if installed:
                self.conversation_map()
            for auto in (False, True):
                self.voice_chat(auto, reopen=True)
                for route in (False, True):
                    for command in ("Explain, please.", "Explain.", "Again!", "Elaborate."):
                        with self.subTest(auto=auto, installed=installed, route=route, command=command):
                            self.voice_chat(auto)
                            self.spoken_turn("How far is it from Hamburg to")
                            if route:
                                self.assertIn("straight line", self.spoken_turn("Stockholm by train?"))
                            self.spoken_turn("Which model is loaded?")
                            app = self.voice_chat(auto, reopen=True)
                            self.assertIn("Synthetic", self.spoken_turn(command))
                            self.assertTrue([c for c in app.get_ready.call_args_list if c.args])
                            self.spoken_turn("What model are you using?")
                            app = self.voice_chat(auto, reopen=True)
                            self.assertIn("Synthetic", self.spoken_turn("Stockholm?"))
                            self.assertFalse(app.picture or app.last_map)

    def test_conflicting_region_keeps_the_whole_town_name(self):
        self.conversation_map()
        start = "How far is it from Lisbon to"
        for auto in (False, True):
            for prefix in (
                (start,),
                ("Show me Yarmouth and Lisbon on the map.", "Show me that town on the map."),
                ("Is Paris north of Hamburg?",),
                ("Which cities are north of London?",),
            ):
                for separator in (", ", " in "):
                    with self.subTest(auto=auto, prefix=prefix, separator=separator):
                        self.voice_chat(auto)
                        for words in prefix:
                            self.spoken_turn(words)
                        self.spoken_turn("Which model is loaded?")
                        app = self.voice_chat(auto, reopen=True)
                        answer = self.spoken_turn(f"Great Yarmouth{separator}Massachusetts.")
                        self.assertIn("Which town", answer)
                        self.assertFalse(app.picture or self.asked)
                        self.assertNotIn("Yarmouth in Massachusetts", self.spoken_turn("Show me the map again."))
            for reply, town in (
                ("Great, Yarmouth, Massachusetts.", "Yarmouth"),
                ("Great Yarmouth, England.", "Great Yarmouth"),
                ("Okay, Great Yarmouth, England.", "Great Yarmouth"),
                ("Nice, France.", "Nice"),
                ("Okay, Nice, France.", "Nice"),
            ):
                with self.subTest(auto=auto, reply=reply):
                    app = self.voice_chat(auto)
                    self.spoken_turn(start)
                    answer = self.spoken_turn(reply)
                    self.assertEqual([p.name for p in app.last_map], ["Lisbon", town])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_namesake_corrections_and_repeated_pairs_preserve_units(self):
        self.conversation_map()
        proposed = ("How far is it from Lisbon to", "Or is it from Madrid to Paris, Texas in miles?")
        known = ("How far is it from Paris, France to", "Pariss in miles?")
        for auto in (False, True):
            for prefix, reply, towns in (
                (known, "Paris, Texas.", ("Île-de-France", "Texas")),
                ((*known, "Paris.", "Paris, France."), "Paris in Texas.", ("Île-de-France", "Texas")),
                (
                    ("How far is it from Pariss to", "Paris, France in miles?"),
                    "Paris, Texas.",
                    ("Texas", "Île-de-France"),
                ),
                (proposed, "Is it from Madrid to Paris?", ("Madrid", "Texas")),
                (proposed, "Or is it from Madrid to Paris, Texas?", ("Madrid", "Texas")),
                (proposed, "Great, is it from Madrid to Paris?", ("Madrid", "Texas")),
                (proposed, "Madrid and Paris?", ("Madrid", "Texas")),
            ):
                with self.subTest(auto=auto, prefix=prefix, reply=reply):
                    app = self.voice_chat(auto)
                    for words in prefix:
                        self.spoken_turn(words)
                        self.assertFalse(app.picture)
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(reply)
                    self.assertIn("4,800 miles", answer)
                    self.assertEqual(tuple(p.region for p in app.last_map), towns)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.picture)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_ordinary_replies_end_a_pending_distance(self):
        for installed in (False, True):
            if installed:
                self.conversation_map()
            for auto in (False, True):
                self.voice_chat(auto, reopen=True)
                for reply in (
                    "Help!",
                    "Hello!",
                    "Repeat.",
                    "Great, Monday.",
                    "Nice, 9am?",
                    "Okay, 9am?",
                    "What can you do?",
                ):
                    with self.subTest(auto=auto, installed=installed, reply=reply):
                        app = self.voice_chat(auto)
                        self.spoken_turn("How far is it from Hamburg to")
                        self.spoken_turn("What model are you using?")
                        answer = self.spoken_turn(reply)
                        if reply == "What can you do?":
                            self.assertIn("I answer questions", answer)
                        else:
                            self.assertEqual([q[0] for q in self.asked], [reply])
                            self.assertTrue([c for c in app.get_ready.call_args_list if c.args])
                        app = self.voice_chat(auto, reopen=True)
                        self.assertIn("Synthetic", self.spoken_turn("Stockholm?"))
                        self.assertFalse(app.picture)

    def test_explanation_and_verified_recap_preserve_only_the_relevant_lookup(self):
        self.conversation_map()
        pair = "Show me Lisbon and Madrid on the map."
        recap = "Which city did you just show me?"
        single = "Show me that town on the map."
        for auto in (False, True):
            for prefix, reply, expected in (
                (("Show me a map of London.", single, "Why not?"), "England.", "London is in the United Kingdom"),
                (("Is Paris north of Hamburg?", "Why not?"), "France.", "Paris in France is south"),
                (("How far is it from Lisbon to", "Paris?", "Why not?"), "France.", "1,500 kilometres"),
                ((pair, single, "Vigo.", "Why not?"), "Madrid.", "Madrid is in Spain"),
                ((pair, recap, single), "Madrid, Spain.", "Madrid is in Spain"),
                ((pair, single, recap), "Madrid.", "Madrid is in Spain"),
                ((pair, single, "Vigo.", recap), "Madrid.", "Madrid is in Spain"),
                ((pair, recap, single, "Vigo.", "Why not?"), "Great, Madrid.", "Madrid is in Spain"),
                (("Show me a map of Vgo.", single), "Vigo, Spain.", "Vigo is in Spain"),
            ):
                with self.subTest(auto=auto, prefix=prefix):
                    app = self.voice_chat(auto)
                    for words in prefix:
                        answer = self.spoken_turn(words)
                        if words == "Why not?":
                            self.assertIn("matching name", answer)
                        if words == "Vigo.":
                            self.assertIn("different place", answer)
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    answer = self.spoken_turn(reply)
                    self.assertIn(expected, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
            for prefix in ((), (pair, "Tell me a story.", recap), (pair, "How far is it from Hamburg to", recap)):
                for reopen in (False, True):
                    with self.subTest(auto=auto, prefix=prefix, reopen=reopen):
                        self.voice_chat(auto)
                        for words in prefix:
                            self.spoken_turn(words)
                        if reopen:
                            self.voice_chat(auto, reopen=True)
                        self.assertIn("one question", self.spoken_turn(single))
                        self.assertIn("Synthetic", self.spoken_turn("Madrid, Spain."))

    def test_cold_map_choice_does_not_preload_a_model(self):
        self.conversation_map()
        for auto in (False, True):
            with self.subTest(auto=auto):
                self.voice_chat(auto)
                self.spoken_turn("Show me a map of Paris.")
                app = self.voice_chat(auto, reopen=True)
                self.assertFalse(app.atlas.shapes)
                self.assertIn("Texas", self.spoken_turn("Texas."))
                self.assertFalse(self.asked or [call for call in app.get_ready.call_args_list if call.args])
                self.spoken_turn("Show me a map of Paris.")
                self.voice_chat(auto, reopen=True)
                self.assertIn("Synthetic", self.spoken_turn("Tell me about Texas's economy."))
                self.assertFalse(self.app.picture)

    def test_note_derived_maps_keep_live_proof_for_delivery_replay_and_history(self):
        from .test_follow import FILE

        map_file(self.data, FILE)
        for auto in (False, True):
            for pronoun in ("it", "that"):
                for change in ("none", "disable", "delete", "replace", "restart", "legacy", "queued"):
                    with self.subTest(auto=auto, pronoun=pronoun, change=change):
                        app = self.voice_chat(auto, reopen=True)
                        app.auto = False
                        app.reset_chat()
                        app.auto = auto
                        notes = self.notes_worker()
                        notes.vault.mkdir(exist_ok=True)
                        path = notes.vault / "Family.md"
                        path.write_text("My brother lives in Lisbon.\n")
                        question = "Where does my brother live?"
                        app.hermes_reply = mock.Mock(return_value="Your brother lives in Lisbon.")
                        self.assertEqual(self.spoken_turn(question), "Your brother lives in Lisbon.")
                        original = app.turns[-1]
                        self.assertTrue(original.note_files)
                        target = f"How far is {pronoun} from Porto?"
                        self.assertIn("270 kilometres", self.spoken_turn(target))
                        derived = app.turns[-1]
                        self.assertEqual(derived.note_files, original.note_files)
                        self.assertEqual(derived.note_permit, original.note_permit)
                        self.assertEqual(derived.note_sources, original.note_sources)
                        self.assertFalse(derived.model_answer)
                        self.assertTrue(derived.has_note_credit)
                        app.wav = b"fixture"
                        self.assertTrue(app.can_replay())

                        if change == "disable":
                            app.auto = False
                            app.toggle_notes()
                            app.auto = auto
                        elif change == "delete":
                            path.unlink()
                        elif change == "replace":
                            path.write_text("My brother lives in Berlin.\n")
                        elif change in ("restart", "legacy"):
                            if change == "legacy":
                                saved = json.loads(app.transcript.path.read_text())
                                saved["turns"][-1]["found"] = derived.found.removesuffix(", Note")
                                app.transcript.path.write_text(json.dumps(saved))
                            app = self.voice_chat(auto, reopen=True)
                        elif change == "queued":
                            handle = app.handle

                            def change_before_place(key, data, path=path, handle=handle):
                                if key == "place":
                                    path.write_text("My brother lives in Berlin.\n")
                                return handle(key, data)

                            app.handle = change_before_place
                            app.listen_next = mock.Mock()
                            app.next_request()
                            app.source = "auto" if auto else "mic"
                            followup = f"And how far is {pronoun} from Madrid?"
                            if auto:
                                app.auto_event("heard", followup)
                            else:
                                app.handle("heard", followup)
                                app.ask()
                            self.wait_for(lambda app=app: app.state == "error" or app.listen_next.called, "revoked map")
                            self.assertFalse(app.picture or app.response)
                            continue

                        app.hermes_reply = mock.Mock(return_value="Ordinary reply.")
                        answer = self.spoken_turn(f"And how far is {pronoun} from Madrid?")
                        if change == "none":
                            self.assertIn("500 kilometres", answer)
                            self.assertEqual(app.turns[-1].note_files, original.note_files)
                            self.assertTrue(app.delivery_current(app.turns[-1]))
                        else:
                            self.assertFalse(app.picture)
                            self.assertNotIn("Lisbon", answer)
                            if change not in ("restart", "legacy"):
                                self.assertFalse(app.delivery_current(derived))
                            if change == "disable":
                                app.auto = False
                                app.toggle_notes()
                                app.auto = auto
                        self.spoken_turn("Tell me a story.")
                        history = app.hermes_reply.call_args.args[1]
                        self.assertFalse(any("Lisbon" in message["content"] for message in history))

    def test_repeated_marker_choices_remain_bounded_until_a_new_map(self):
        self.conversation_map()
        single = "Show me that town on the map."
        pair = "Show me Paris, France and Madrid on the map."
        for auto in (False, True):
            for retry, wrong, valid, region in (
                (single, "Paris, Texas.", "Great, Paris.", "Île-de-France"),
                ("Show me that city on the map.", "Vigo.", "Nice, Madrid.", "Madrid"),
                (single, "Nice, France.", "Madrid.", "Madrid"),
            ):
                with self.subTest(auto=auto, retry=retry, wrong=wrong):
                    self.voice_chat(auto)
                    self.spoken_turn(pair)
                    for words in (single, wrong, retry):
                        self.assertIn("Which town", self.spoken_turn(words))
                        self.spoken_turn("Which model is loaded?")
                        self.assertFalse(self.asked)
                        app = self.voice_chat(auto, reopen=True)
                    self.assertIn("For a different place", self.spoken_turn(wrong))
                    self.assertFalse(app.last_map or app.picture)
                    self.assertIn("Which town", self.spoken_turn(single))
                    answer = self.spoken_turn(valid)
                    self.assertEqual([p.region for p in app.last_map], [region])
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_a_fresh_map_wins_over_pending_names_and_restrictions(self):
        self.conversation_map()
        start = "How far is it from Hamburg to"
        one = "Show me that town on the map."
        for auto in (False, True):
            for prefix, request, town in (
                (("Show me Lisbon and Madrid on the map.", one, "Vigo."), "Map of Vigo.", "Vigo"),
                ((start, "Paris?"), "Map of Madrid.", "Madrid"),
                ((start, "Stockholm by train?"), "Map of Lisbon, please.", "Lisbon"),
                (("Is Paris north of London?", "France."), "Great, map of Nice, France.", "Nice"),
                (("Show me Paris on the map.", one, "Paris.", one), "Texas.", "Paris"),
            ):
                with self.subTest(auto=auto, prefix=prefix, request=request):
                    self.voice_chat(auto)
                    for words in prefix:
                        self.spoken_turn(words)
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(request)
                    self.assertEqual([p.name for p in app.last_map], [town])
                    if request == "Texas.":
                        self.assertIn("Texas", answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_polite_clues_and_two_unknown_towns_reopen(self):
        self.conversation_map()
        start = "How far is it from Hamburg to"
        changed = "Or is it from London, Kentucky to Paris, Texas?"
        for auto in (False, True):
            for prefix, last, expected in (
                (("Is Paris north of London?", "Great, France."), "England.", "Paris in France is south"),
                ((start, "Paris in miles?"), "Cool, France.", "460 miles"),
                (("Which cities are north of London?",), "Great, England.", "Cambridge"),
                (("How far is it from Lisbn to", "Stokholm in miles?", "Lisbon."), "Stockholm.", "1,900 miles"),
                ((start, changed), "Great, London to Paris.", "1,100 kilometres"),
                ((start, changed), "From London to Paris.", "1,100 kilometres"),
                (
                    ("Show me Great Yarmouth and Nice on the map.", "Show me that city on the map."),
                    "Nice, France.",
                    "Nice is in France",
                ),
            ):
                with self.subTest(auto=auto, prefix=prefix, last=last):
                    self.voice_chat(auto)
                    for words in prefix:
                        self.spoken_turn(words)
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(last)
                    self.assertIn(expected, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_clocks_and_unrelated_continuations_never_take_a_pending_slot(self):
        clocks = ("9am", "9 AM", "9:30am", "09:30")
        for installed in (False, True):
            if installed:
                self.conversation_map()
            for auto in (False, True):
                app = self.voice_chat(auto, reopen=True)
                for clock in clocks:
                    for end in ("", " 5pm?"):
                        with self.subTest(auto=auto, installed=installed, clock=clock, end=end):
                            words = f"How far is it from {clock} to{end}"
                            app.get_ready.reset_mock()
                            self.assertIn("Synthetic", self.spoken_turn(words))
                            self.assertTrue([c for c in app.get_ready.call_args_list if c.args])
                            if not end:
                                self.assertIn("Synthetic", self.spoken_turn("5pm?"))
                for continuation in (
                    "Monday to Friday",
                    "1990 to 2020",
                    "Earth to the Moon",
                    "9am to 5pm",
                    "a book or a movie to a play",
                    "Hamburg to Stockholm, or should I fly",
                ):
                    with self.subTest(auto=auto, installed=installed, continuation=continuation):
                        self.voice_chat(auto)
                        self.spoken_turn("How far is it from Hamburg to")
                        self.spoken_turn("What model are you using?")
                        app = self.voice_chat(auto, reopen=True)
                        words = f"Or is it from {continuation}?"
                        self.assertIn("Synthetic", self.spoken_turn(words))
                        self.assertEqual(self.asked[-1][0], words)
                        self.assertTrue([c for c in app.get_ready.call_args_list if c.args])
                        self.assertIn("Synthetic", self.spoken_turn("Stockholm?"))
                        self.assertFalse(app.picture)
                app.auto = False
            app.notes.find = app.sources[0] = mock.Mock(side_effect=AssertionError("private notes"))
            for tier in ("quick", "everyday", "deep"):
                app.set_mode(tier)
                for words in ("How far is it from 9am to 5pm?", "How far is it from 9am to"):
                    with self.subTest(tier=tier, installed=installed, words=words):
                        app.ask_question = ""
                        self.spoken_turn(words)
                        self.assertIn(words, app.ask_question)
                        self.assertFalse(app.history or app.picture)
                        app.notes.find.assert_not_called()
            app.set_mode("hermes")

    def test_failure_shutdown_does_not_restore_a_correction(self):
        self.conversation_map()
        for first, correction, last, result in (
            ("How far is it from Hamburg to", "No, I said Homburg.", "Stockholm?", "810 kilometres"),
            ("Show me Vigo on the map.", "No, I said Vico.", "Show me the map again.", "Vigo is in Spain"),
        ):
            for failures in (0, 1, 3):
                for reopen in (False, True):
                    with self.subTest(first=first, failures=failures, reopen=reopen):
                        app = self.voice_chat(True)
                        app.failures = 0
                        app.listen_next = mock.Mock()
                        self.spoken_turn("Show me a map of Lisbon.")
                        self.spoken_turn(first)
                        for _ in range(failures - 1):
                            app.auto_event("fail", "heard")
                        with mock.patch.object(app, "work"):
                            app.next_request()
                            app.source = "auto"
                            app.auto_event("heard", correction)
                            self.assertTrue(app.writing and app.taken)
                            if failures:
                                app.auto_event("fail", "answer")
                            else:
                                app.stop_auto()
                        self.assertEqual(app.auto, failures == 1)
                        self.assertEqual(app.got_reply, not failures)
                        data = json.loads(app.transcript.path.read_text())
                        self.assertEqual(data.get("interruptions", []), [0] if failures else [])
                        self.assertNotIn(correction, str(data))
                        app.auto = True
                        self.spoken_turn("Which model is loaded?")
                        if reopen:
                            app = self.voice_chat(True, reopen=True)
                        answer = self.spoken_turn(last)
                        self.assertEqual(result in answer, not failures)
                        self.assertNotIn("Lisbon is in Portugal", answer)
                        self.assertEqual(bool(app.picture), not failures)

    def test_confirmations_and_clues_survive_status_and_reopen(self):
        self.conversation_map()
        start = "How far is it from Hamburg to"
        proposed = "Or is it from London, Kentucky to Paris, Texas?"
        cases = (
            ((start, proposed), "London to Paris.", "1,100 kilometres", ("Kentucky", "Texas")),
            ((start, proposed), "London and Paris.", "1,100 kilometres", ("Kentucky", "Texas")),
            ((start, proposed), "London, England to Paris, France.", "340 kilometres", ("England", "Île-de-France")),
            (
                (start, "Paris in miles?", "Or is it from Vigo to Stockholm?"),
                "Vigo to Stockholm.",
                "1,600 miles",
                ("Galicia", "Stockholm"),
            ),
            (
                ("How far is it from Paris to", "Madrid?", "Madrid?"),
                "France.",
                "1,100 kilometres",
                ("Île-de-France", "Madrid"),
            ),
            (
                ("How far is it from Lisbon to", "Paris?", "Lisbon, Portugal."),
                "France.",
                "1,500 kilometres",
                ("Lisbon", "Île-de-France"),
            ),
            (
                ("How far is it from Lisbon to", "Paris in Canada?"),
                "France.",
                "1,500 kilometres",
                ("Lisbon", "Île-de-France"),
            ),
            ((start, "Hamburg, Germany."), "Stockholm.", "810 kilometres", ("Hamburg", "Stockholm")),
            (
                ("Which cities are north of Paris?", "London in Canada."),
                "England.",
                "Cambridge",
                ("England", "England"),
            ),
            (("North of Paris?", "Lisbon?"), "France.", "Lisbon is south", ("Lisbon", "Île-de-France")),
            (
                ("Show me a map of Luinenburg, north of Paris.", "Lüneburg."),
                "France.",
                "Lüneburg is north",
                ("Lower Saxony", "Île-de-France"),
            ),
            (("Is Paris north of Hamburg?", "London."), "England.", "London in England", ("England", "Hamburg")),
        )
        for auto in (False, True):
            for questions, last, expected, regions in cases:
                with self.subTest(auto=auto, questions=questions, last=last):
                    app = self.voice_chat(auto)
                    for words in questions:
                        self.spoken_turn(words)
                        self.assertFalse(app.picture)
                    self.spoken_turn("Which model is loaded?")
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(last)
                    self.assertIn(expected, answer)
                    self.assertEqual(tuple(p.region for p in app.last_map), regions)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                    self.assertEqual(tuple(p.region for p in app.last_map), regions)

    def test_polite_local_follow_ups_do_not_preload(self):
        self.conversation_map()
        for auto in (False, True):
            for first, last, expected in (
                ("Show me Lisbon and Madrid on the map.", "Great, how far apart are they?", "500 kilometres"),
                ("Show me Vigo on the map.", "Nice, and Madrid?", "Madrid"),
                ("How far is it from Lisbon to Madrid?", "Cool, and to Hamburg?", "Hamburg"),
                ("How far is it from Hamburg to", "Great, Stockholm.", "810 kilometres"),
                ("How far is it from Hamburg to", "Nice, Stockholm.", "810 kilometres"),
                (None, "Great, is Kiel north of Hamburg?", "Kiel is north"),
                (None, "Nice, which cities are north of Hamburg?", "Kiel"),
            ):
                with self.subTest(auto=auto, last=last):
                    app = self.voice_chat(auto)
                    if first:
                        self.spoken_turn(first)
                    app.get_ready.reset_mock()
                    answer = self.spoken_turn(last)
                    self.assertIn(expected, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_credited_legacy_origin_requires_a_consistent_distance(self):
        self.conversation_map()
        for auto in (False, True):
            for origin, target, spoken, km in (
                ("Paris", "Madrid", "Paris in France", "1,100"),
                ("London", "Hamburg", "London in the United Kingdom", "720"),
            ):
                for consistent in (True, False):
                    with self.subTest(auto=auto, origin=origin, consistent=consistent):
                        answer = (
                            f"In a straight line, {spoken} is about {km} kilometres from {target}. "
                            "Any real route is longer."
                        )
                        turns = [
                            dict(
                                words=f"How far is it from {origin} to",
                                speaker="Hermes",
                                answer=f"What is the destination from {origin}?",
                            ),
                            dict(
                                words=target + "?",
                                speaker="Hermes",
                                found="map (GeoNames CC BY 4.0, Natural Earth)",
                                answer=answer if consistent else answer.replace(km, "999"),
                            ),
                        ]
                        self.app.transcript.path.write_text(json.dumps(dict(summary=[], turns=turns)))
                        app = self.voice_chat(auto, reopen=True)
                        self.assertFalse(app.last_map or app.mapped_places)
                        self.spoken_turn("Which model is loaded?")
                        replay = self.spoken_turn("Show me the map again.")
                        if consistent:
                            self.assertEqual(replay, answer)
                            self.assertEqual([p.name for p in app.last_map], [origin, target])
                        else:
                            self.assertIn("one question", replay)
                            self.assertFalse(app.picture or app.last_map)
                        self.assertFalse(self.asked)

    def test_stopping_a_correction_preserves_the_previous_gap(self):
        self.conversation_map()
        for auto in (False, True):
            for first, correction, last, expected in (
                ("How far is it from Hamburg to", "No, I said Homburg.", "Stockholm?", "810 kilometres"),
                ("Show me Vigo on the map.", "No, I said Vico.", "Show me the map again.", "Vigo is in Spain"),
            ):
                for gap in (False, True):
                    for reopen in (False, True):
                        with self.subTest(auto=auto, first=first, gap=gap, reopen=reopen):
                            app = self.voice_chat(auto)
                            self.spoken_turn(first)
                            with mock.patch.object(app, "work"):
                                for words in (["Tell me a story."] if gap else []) + [correction]:
                                    app.next_request()
                                    app.source = "auto" if auto else "mic"
                                    if auto:
                                        app.auto_event("heard", words)
                                    else:
                                        app.handle("heard", words)
                                        app.ask()
                                    self.assertEqual(bool(app.taken), words == correction)
                                    app.stop_auto() if auto else app.stop_answer()
                                    app.auto = auto
                            self.assertEqual(app.transcript.turns[-1].interrupted, gap)
                            self.assertEqual(app.got_reply, not gap)
                            self.spoken_turn("Which model is loaded?")
                            if reopen:
                                app = self.voice_chat(auto, reopen=True)
                            self.assertEqual(expected in self.spoken_turn(last), not gap)
                            self.assertEqual(bool(app.picture), not gap)

    def test_split_dates_and_missing_map_in_both_flows(self):
        for installed in (False, True):
            if installed:
                self.conversation_map()
            for auto in (False, True):
                app = self.voice_chat(auto, reopen=True)
                for first, last in (("Christmas", "Easter"), ("1990", "2020"), ("Monday", "Friday"), ("Earth", "Mars")):
                    with self.subTest(auto=auto, first=first, installed=installed):
                        for words in (f"How far is it from {first} to", last + "?"):
                            self.assertIn("Synthetic", self.spoken_turn(words))
                            self.assertEqual(self.asked[-1][0], words)
                for comparison in ("How far is Python from Java?", "How far is it from Christmas to Easter?"):
                    self.assertIn("Synthetic", self.spoken_turn(comparison))
                if not installed:
                    for words in (
                        "How far is it from New York to Los Angeles?",
                        "How far is it from Lüneburg to",
                        "Hamburg?",
                    ):
                        with self.subTest(auto=auto, words=words):
                            self.assertIn("unavailable", self.spoken_turn(words))
                app.auto = False
            app.notes.find = app.sources[0] = mock.Mock(side_effect=AssertionError("private notes"))
            for tier in ("quick", "everyday", "deep"):
                app.set_mode(tier)
                with self.subTest(tier=tier, installed=installed):
                    words = "How far is it from Christmas to"
                    app.ask_question = ""
                    self.spoken_turn(words)
                    self.assertIn(words, app.ask_question)
                    self.assertFalse(app.history or app.picture)
                if not installed:
                    with self.subTest(tier=tier):
                        self.assertIn("unavailable", self.spoken_turn("How far is it from Lüneburg to Hamburg?"))
                app.notes.find.assert_not_called()
            app.set_mode("hermes")

    def test_split_names_and_capitals_match_the_complete_distance(self):
        self.conversation_map()
        for auto in (False, True):
            app = self.voice_chat(auto)
            for name, town, km in (
                ("Nice, France", "Nice", "1,500"),
                ("Great Yarmouth", "Great Yarmouth", "1,800"),
                ("Singapore", "Singapore", "11,900"),
            ):
                for end in (name, f"Or is it from Lisbon to {name}"):
                    with self.subTest(auto=auto, end=end):
                        full = self.spoken_turn(f"How far is it from Lisbon to {name}?")
                        self.assertIn(km, full)
                        self.spoken_turn("How far is it from Lisbon to")
                        self.assertEqual(full, self.spoken_turn(end + "?"))
                        self.assertEqual([p.name for p in app.last_map], ["Lisbon", town])
                        self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
            self.spoken_turn("How far is it from Hamburg to")
            self.assertIn("810 kilometres", self.spoken_turn("Thanks, Stockholm."))
            self.assertIn("810 kilometres", self.spoken_turn("Great, show them on the map."))
            self.assertIn("Great Yarmouth", self.spoken_turn("Great Yarmouth north of Hamburg?"))
            self.assertIn("Nice", self.spoken_turn("Nice north of Hamburg?"))

    def test_older_credited_distances_reopen_with_the_original_destination(self):
        self.conversation_map()
        # A saved 5f8a4d6 split has only text and a source credit, no lookup object or display state.
        first = dict(
            words="How far is it from Lisbon to", speaker="Hermes", answer="What is the destination from Lisbon?"
        )
        for auto in (False, True):
            for end, town, km in (
                ("Nice, France.", "Nice", "1,500"),
                ("Great Yarmouth.", "Great Yarmouth", "1,800"),
                ("Singapore.", "Singapore", "11,900"),
                ("Or is it from Lisbon to Singapore?", "Singapore", "11,900"),
            ):
                with self.subTest(auto=auto, end=end):
                    second = dict(
                        words=end,
                        speaker="Hermes",
                        found="map (GeoNames CC BY 4.0, Natural Earth)",
                        answer=f"In a straight line, Lisbon is about {km} kilometres from {town}.",
                    )
                    self.app.transcript.path.write_text(json.dumps({"summary": [], "turns": [first, second]}))
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertIn(km, self.spoken_turn("Show me the map again."))
                    self.assertEqual([p.name for p in app.last_map], ["Lisbon", town])
                    self.assertFalse(self.asked)

    def test_shared_regions_and_repetitions_do_not_replace_the_other_endpoint(self):
        self.conversation_map()
        for auto in (False, True):
            for first, last, expected in (
                ("United States", "Paris, France", ["Île-de-France", "Kentucky"]),
                ("United States", "England", ["Texas", "England"]),
                ("Paris, France", "United States", ["Île-de-France", "Kentucky"]),
                ("Paris, France", "Paris, France", None),
                ("London, England", "London, Kentucky", None),
            ):
                with self.subTest(auto=auto, first=first, last=last):
                    self.voice_chat(auto)
                    self.spoken_turn("Is Paris north of London?")
                    self.assertIn("Which town", self.spoken_turn(first + "."))
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(last + ".")
                    if not expected:
                        self.assertIn("Which town", answer)
                        self.assertFalse(app.picture)
                        answer = self.spoken_turn("England." if first.startswith("Paris") else "France.")
                    self.assertEqual([p.name for p in app.last_map], ["Paris", "London"])
                    if expected:
                        self.assertEqual([p.region for p in app.last_map], expected)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_marker_replies_only_choose_places_from_the_pair(self):
        self.conversation_map()
        for auto in (False, True):
            for reply in ("Paris", "Texas", "Paris, Texas", "France"):
                with self.subTest(auto=auto, reply=reply):
                    app = self.voice_chat(auto)
                    self.spoken_turn("Show me Paris, France and Madrid on the map.")
                    paris = app.last_map[0]
                    self.assertIn("Which town", self.spoken_turn("Show me that city on the map."))
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(reply + ".")
                    if "Texas" in reply:
                        self.assertIn("Which town", answer)
                        self.assertFalse(app.picture or app.last_map)
                        answer = self.spoken_turn("Paris.")
                    self.assertEqual(app.last_map, (paris,))
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_missing_and_prequalified_direction_subjects(self):
        self.conversation_map()
        for auto in (False, True):
            with self.subTest(auto=auto):
                app = self.voice_chat(auto)
                self.assertIn("Which town", self.spoken_turn("North of Hamburg?"))
                self.assertIn("Kiel is north of Hamburg", self.spoken_turn("Kiel?"))
                self.assertIn("Which town", self.spoken_turn("Is Paris, France north of London?"))
                self.assertIn("Which town", self.spoken_turn("Paris, Texas."))
                self.assertFalse(app.picture)
                self.assertIn("Paris in Texas is south of London", self.spoken_turn("England."))
                self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_missing_map_leaves_other_distance_questions_to_ordinary_sources(self):
        questions = (
            "How far is the Moon from Earth?",
            "How far is it from Earth to Mars?",
            "How far is it from Christmas to Easter?",
            "How far is it from Earth to",
            "Mars?",
        )
        for auto in (False, True):
            app = self.voice_chat(auto)
            for words in questions:
                with self.subTest(auto=auto, words=words):
                    self.assertIn("Synthetic", self.spoken_turn(words))
                    self.assertEqual(self.asked[-1][0], words)
            self.assertIn("unavailable", self.spoken_turn("How far is it from Lisbon to Madrid?"))
        app.auto = False
        app.notes.find = app.sources[0] = mock.Mock(side_effect=AssertionError("private notes"))
        for mode in ("quick", "everyday", "deep"):
            app.set_mode(mode)
            for words in questions[:3]:
                with self.subTest(mode=mode, words=words):
                    app.ask_question = ""
                    self.spoken_turn(words)
                    self.assertIn(words, app.ask_question)
                    self.assertFalse(app.history or app.picture)
            self.assertIn("unavailable", self.spoken_turn("How far is it from Lisbon to Madrid?"))
            self.assertIn(mode.title(), self.spoken_turn("Thanks, which model is loaded, please?"))
            app.notes.find.assert_not_called()

    def test_origin_and_city_corrections_keep_the_resolved_end_and_units(self):
        self.conversation_map()
        for auto in (False, True):
            for start, first, last, expected in (
                ("How far is it from Lisbn to", "Madrid.", "Lisbon, Portugal.", "500 kilometres"),
                ("How far is it from Luinenburg to", "Hamburg in miles.", "Lüneburg.", "27 miles"),
                ("Which cities are north of Paris?", "London.", "England.", "Cambridge"),
            ):
                with self.subTest(auto=auto, start=start):
                    self.voice_chat(auto)
                    self.spoken_turn(start)
                    self.assertIn("Which town", self.spoken_turn(first))
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(last)
                    self.assertIn(expected, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_full_retry_and_changed_origin_after_an_ambiguous_destination(self):
        self.conversation_map()
        for auto in (False, True):
            for origin in ("Vigo", "Hamburg"):
                with self.subTest(auto=auto, origin=origin):
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Hamburg to")
                    self.spoken_turn("Paris?")
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(f"Or is it from {origin} to Stockholm in miles?")
                    if origin == "Vigo":
                        self.assertIn("changed", answer)
                        answer = self.spoken_turn("Vigo to Stockholm.")
                    self.assertIn("miles", answer)
                    self.assertEqual([p.name for p in app.last_map], [origin, "Stockholm"])
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_route_constraints_are_not_lost_on_a_bare_retry(self):
        self.conversation_map()
        for auto in (False, True):
            for end in (
                "Or is it from Hamburg to Stockholm by train?",
                "Stockholm by road?",
                "Or is it from Hamburg to Stockholm by rail in miles?",
                "How far is it from Hamburg to Stockholm by car?",
            ):
                with self.subTest(auto=auto, end=end):
                    self.voice_chat(auto)
                    self.spoken_turn("How far is it from Hamburg to")
                    self.assertIn("straight line", self.spoken_turn(end))
                    self.spoken_turn("Which model is loaded?")
                    app = self.voice_chat(auto, reopen=True)
                    self.assertNotIn("810", self.spoken_turn("Stockholm?"))
                    self.assertFalse(app.picture or self.asked)
                    self.assertIn("810 kilometres", self.spoken_turn("How far is it from Hamburg to Stockholm?"))

    def test_polite_model_status_keeps_deep_and_the_pending_request(self):
        self.after_the_start()
        self.real_hermes(0)
        self.conversation_map()
        app = self.app
        app.get_ready("deep")
        self.wait_for(lambda: app.hermes.model == "deep" and not app.hermes.loading, "Deep")
        process = app.hermes.process
        for auto in (False, True):
            for words in (
                "Thanks, what model are you using?",
                "What model are you using, please?",
                "Which model are you?",
            ):
                with self.subTest(auto=auto, words=words):
                    app.auto, app.push_to_talk = auto, not auto
                    self.spoken_turn("How far is it from Hamburg to")
                    with (
                        mock.patch.object(app, "get_ready", wraps=app.get_ready) as load,
                        mock.patch.object(app, "pick", wraps=app.pick) as pick,
                    ):
                        self.assertIn("Deep (", self.spoken_turn(words))
                        load.assert_not_called()
                        pick.assert_not_called()
                    self.assertIn("810 kilometres", self.spoken_turn("Stockholm?"))
                    self.assertEqual(app.hermes.model, "deep")
                    self.assertIs(app.hermes.process, process)
                    self.assertIsNone(process.poll())
            app.auto = False

    def test_polite_status_respects_interruptions_and_substantive_questions(self):
        self.conversation_map()
        for auto in (False, True):
            for interrupt in (
                None,
                "cancel",
                "Thanks, what model are you using to predict weather?",
                "What model are you using? Compare it to your other models.",
            ):
                with self.subTest(auto=auto, interrupt=interrupt):
                    app = self.voice_chat(auto)
                    self.spoken_turn("How far is it from Hamburg to")
                    if interrupt == "cancel":
                        with mock.patch.object(app, "work"):
                            app.words = "Tell me a story."
                            app.show("review", "You asked", app.words)
                            app.ask()
                            app.stop_auto() if auto else app.stop_answer()
                        app.auto = auto
                    elif interrupt:
                        self.assertIn("Synthetic", self.spoken_turn(interrupt))
                        if "Compare" in interrupt:
                            self.assertEqual(self.asked[-1][2], "deep")
                    self.assertIn("Selection", self.spoken_turn("Thanks, what model are you using, please?"))
                    self.voice_chat(auto, reopen=True)
                    self.assertIn("Synthetic" if interrupt else "810 kilometres", self.spoken_turn("Stockholm?"))

    def test_credited_replay_after_a_clipped_request_survives_restart(self):
        self.conversation_map()
        pair, single = "Show me Lisbon and Madrid on the map.", "Show me a map of Vigo."
        status = "What model are you using?"
        for auto in (False, True):
            for first, retry, middle in (
                (pair, "Show them on the map.", ("Can you",)),
                (single, "Show me that town on the map.", ("Could you", status)),
                (pair, "Show me the map again.", ("Can you", status)),
                (pair, "Thanks, show me a map of them.", (status, "Can you")),
                (pair, "Show me a map of those cities.", ("Can you", status)),
            ):
                with self.subTest(auto=auto, retry=retry):
                    app = self.voice_chat(auto)
                    original = self.spoken_turn(first)
                    for words in middle:
                        self.spoken_turn(words)
                    self.assertEqual(self.spoken_turn(retry), original)
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    if first == pair:
                        self.assertIn("500 kilometres", self.spoken_turn("How far apart are they?"))
                    else:
                        self.assertEqual(self.spoken_turn("Show me the map again."), original)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_polite_local_replays_keep_deep_loaded(self):
        self.after_the_start()
        self.real_hermes(0)
        self.conversation_map()
        app = self.app
        for auto in (False, True):
            app.get_ready("deep")
            self.wait_for(lambda: app.hermes.model == "deep" and not app.hermes.loading, "Deep")
            app.auto, app.push_to_talk = auto, not auto
            with self.subTest(auto=auto), mock.patch.object(app, "get_ready", wraps=app.get_ready) as load:
                original = self.spoken_turn("Show me Lisbon and Madrid on the map.")
                for retry in ("Thanks, show them on the map.", "Thanks, show me a map of them."):
                    self.assertEqual(self.spoken_turn(retry), original)
                load.assert_not_called()
                self.assertEqual(app.hermes.model, "deep")
                self.assertFalse(self.asked)
            app.auto = False

    def test_region_selects_a_town_from_the_previous_map(self):
        self.conversation_map()
        for auto in (False, True):
            for names, repeat, region, town in (
                ("Paris", False, "France", "Paris"),
                ("Paris", True, "Texas", "Paris"),
                ("Lisbon and Madrid", False, "Portugal", "Lisbon"),
            ):
                with self.subTest(auto=auto, region=region):
                    self.voice_chat(auto)
                    self.spoken_turn(f"Show me a map of {names}.")
                    self.spoken_turn("Can you")
                    self.assertIn("Which town", self.spoken_turn("Show me that city on the map."))
                    if repeat:
                        self.assertIn("Which town", self.spoken_turn("Paris?"))
                    self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(region + ".")
                    self.assertEqual([p.name for p in app.last_map], [town])
                    self.assertIn(region, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_multiple_clarifications_keep_the_direction_and_both_endpoints(self):
        self.conversation_map()
        for auto in (False, True):
            for names, first, last, expected in (
                ("Paris north of London", "London, England", "Paris, France", "Paris in France is south of London"),
                ("London north of Paris", "England", "France", "London in England is north of Paris"),
                ("Paris north of Paris", "Paris, Texas", "France", "Paris in Texas is south of Paris in France"),
            ):
                with self.subTest(auto=auto, names=names):
                    app = self.voice_chat(auto)
                    self.assertIn("Which town", self.spoken_turn(f"Is {names}?"))
                    self.assertIn("Which town", self.spoken_turn(first + "."))
                    self.spoken_turn("What model are you using?")
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    self.assertIn(expected, self.spoken_turn(last + "."))
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertIn("straight line", self.spoken_turn("How far apart are they?"))

    def test_clarifying_a_nearby_city_search(self):
        self.conversation_map()
        for auto in (False, True):
            with self.subTest(auto=auto):
                self.voice_chat(auto)
                self.assertIn("country", self.spoken_turn("Which cities are north of Paris?"))
                self.spoken_turn("Which model is loaded?")
                app = self.voice_chat(auto, reopen=True)
                self.assertIn("north of Paris", self.spoken_turn("Paris, France."))
                self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_corrected_split_continuations_keep_the_origin_and_distance_units(self):
        self.conversation_map()
        for auto in (False, True):
            for origin, continuation, reply, expected in (
                ("Lisbon", "Or is it from Lisbon to Paris, Canada in miles?", "Paris, France.", "miles"),
                ("Hamburg", "Is it from Hamburg, Germany to Luinenburg?", "Lüneburg.", "43 kilometres"),
                ("Hamburg", "Luinenburg?", "Lüneburg.", "43 kilometres"),
                ("Hamburg", "Or is it from Vigo to Stockholm?", "Vigo and Stockholm.", "Vigo"),
                ("Hamburg", "Or is it from Vigo to Stockholm in miles?", "Vigo and Stockholm.", "miles"),
            ):
                with self.subTest(auto=auto, continuation=continuation):
                    app = self.voice_chat(auto)
                    self.spoken_turn(f"How far is it from {origin} to")
                    prompt = self.spoken_turn(continuation)
                    self.assertIn("changed" if "Vigo" in continuation else "Which town", prompt)
                    self.spoken_turn("Which model is loaded?")
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app = self.voice_chat(auto, reopen=True)
                    answer = self.spoken_turn(reply)
                    self.assertIn("straight line", answer)
                    self.assertIn(expected, answer)
                    self.assertIn("Stockholm" if "Vigo" in continuation else origin, answer)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    self.voice_chat(auto, reopen=True)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_missing_map_cannot_promise_a_split_lookup(self):
        for auto in (False, True):
            for end in ("Madrid?", "Or is it from Lisbon to Madrid?"):
                with self.subTest(auto=auto, end=end):
                    app = self.voice_chat(auto)
                    self.assertIn("unavailable", self.spoken_turn("How far is it from Lisbon to"))
                    self.assertIn("unavailable", self.spoken_turn(end))
                    self.assertIn("unavailable", self.spoken_turn("How far is it from Lisbon to Madrid?"))
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_ask_once_map_clarifications_request_a_whole_question(self):
        self.conversation_map()
        app = self.voice_chat(False)
        self.spoken_turn("Show me a map of Vigo.")
        app.notes.find = app.sources[0] = mock.Mock(side_effect=AssertionError("Ask Once must never read notes"))
        for tier in ("quick", "everyday", "deep"):
            app.set_mode(tier)
            for words in (
                "Can I see them on the map?",
                "Where is it on the map?",
                "Show me the map again.",
                "How far apart are they?",
                "Is Paris north of Hamburg?",
                "Which cities are north of Paris?",
            ):
                with self.subTest(tier=tier, words=words):
                    app.ask_question = ""
                    answer = self.spoken_turn(words)
                    self.assertIn("one question", answer)
                    self.assertIn("country or region", answer)
                    self.assertFalse(app.ask_question or app.history or app.picture or app.last_map)
                    app.notes.find.assert_not_called()
        app.set_mode("hermes")
        self.assertEqual(app.mapped_names, ("Vigo",))

    def test_where_on_the_map_resolves_an_explicit_reference(self):
        self.conversation_map()
        for auto in (False, True):
            for first, subject, expected in (
                ("Tell me about Lisbon.", "it", ["Lisbon"]),
                ("Show me Lisbon and Madrid on the map.", "they", ["Lisbon", "Madrid"]),
            ):
                verb = "is" if subject == "it" else "are"
                for phrase in (f"Where {verb} {subject}", f"Show me where {subject} {verb}"):
                    with self.subTest(auto=auto, phrase=phrase):
                        self.voice_chat(auto)
                        self.spoken_turn(first)
                        self.spoken_turn("What model are you using?")
                        app = self.voice_chat(auto, reopen=True)
                        answer = self.spoken_turn(phrase + " on the map?")
                        self.assertEqual([p.name for p in app.last_map], expected)
                        self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                        self.voice_chat(auto, reopen=True)
                        self.assertEqual(self.spoken_turn("Show me the map again."), answer)

    def test_abandoned_correction_cannot_restore_an_older_lookup(self):
        self.conversation_map()
        for auto in (False, True):
            for first, last in (
                ("Show me a map of Vigo.", "Show me the map again."),
                ("How far is it from Hamburg to", "Stockholm?"),
            ):
                for outcome in ("failure", "close", "stop"):
                    with self.subTest(auto=auto, first=first, outcome=outcome):
                        app = self.voice_chat(auto)
                        self.spoken_turn(first)
                        self.spoken_turn("How do I make copy?")
                        with (
                            mock.patch.object(app, "listen_next") as listen,
                            mock.patch.object(app, "hermes_reply", side_effect=RuntimeError),
                            mock.patch.object(app, "work") if outcome != "failure" else nullcontext(),
                        ):
                            app.next_request()
                            app.source = "auto" if auto else "mic"
                            if auto:
                                app.auto_event("heard", "No, I said coffee.")
                            else:
                                app.handle("heard", "No, I said coffee.")
                                app.ask()
                            self.assertIsNotNone(app.taken)
                            if outcome == "stop":
                                app.stop_auto() if auto else app.stop_answer()
                            elif outcome == "failure":
                                failed = (lambda: listen.called) if auto else (lambda: self.app.state == "error")
                                self.wait_for(failed, "failure")
                        app = self.voice_chat(auto, reopen=True)
                        self.assertNotIn("coffee", app.transcript.path.read_text())
                        if outcome == "stop":
                            self.assertEqual(app.transcript.turns[-1].words, "How do I make copy?")
                            self.assertFalse(app.transcript.turns[0].interrupted)
                        self.spoken_turn("Which model is loaded?")
                        self.spoken_turn(last)
                        self.assertFalse(app.picture or app.last_map)

    def test_status_keeps_credited_lookups_across_restart(self):
        self.conversation_map()
        start, status = "How far is it from Hamburg to", "What model are you using?"
        replay, apart = "Show me the map again.", "How far apart are they?"
        for auto in (False, True):
            for questions, request, km in (
                ((start, status, "Stockholm?"), replay, 810),
                ((start, status, "Or is it from Hamburg to Stockholm?"), apart, 810),
                ((start, "Stockholm?", status), replay, 810),
                (("Is Lüneburg south of Hamburg?", status, apart), replay, 43),
                ((start, "Paris?", status, "Paris, France?"), replay, 750),
            ):
                with self.subTest(auto=auto, questions=questions):
                    app = self.voice_chat(auto)
                    for words in questions:
                        self.spoken_turn(words)
                    self.assertFalse(self.asked)
                    markers = app.last_map
                    app = self.voice_chat(auto, reopen=True)
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertIn(f"{km} kilometres", self.spoken_turn(request))
                    self.assertEqual(app.last_map, markers)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_status_cannot_bridge_an_interruption_or_a_new_topic(self):
        self.conversation_map()
        for auto in (False, True):
            for interruption in (
                "cancel",
                "cancel before closing",
                "Tell me a story.",
                "My wife has chest pain.",
                "reset",
            ):
                with self.subTest(auto=auto, interruption=interruption):
                    app = self.voice_chat(auto)
                    self.spoken_turn("How far is it from Hamburg to")
                    if interruption.startswith("cancel"):
                        with mock.patch.object(app, "work"):
                            app.words = "Tell me about Vigo."
                            app.show("review", "You asked", app.words)
                            app.ask()
                            app.stop_auto() if auto else app.stop_answer()
                        app.auto = auto
                        self.assertNotIn("Vigo", app.transcript.path.read_text())
                    elif interruption == "reset":
                        self.voice_chat(auto)
                    else:
                        with (
                            mock.patch.object(app, "hermes_reply", app.hermes.reply)
                            if "pain" in interruption
                            else nullcontext()
                        ):
                            self.spoken_turn(interruption)
                    if interruption != "cancel before closing":
                        self.spoken_turn("What model are you using?")
                    app = self.voice_chat(auto, reopen=True)
                    self.spoken_turn("Stockholm?")
                    self.assertFalse(app.picture or app.last_map)

    def test_split_origins_use_unique_town_identities(self):
        self.conversation_map()
        for auto in (False, True):
            app = self.voice_chat(auto)
            for origin, repeated in (
                ("Hamburg", "Hamburg, Germany"),
                ("Lueneburg", "Lüneburg"),
                ("Lüneburg", "Lueneburg"),
                ("Paris, France", "Paris in France"),
            ):
                with self.subTest(auto=auto, origin=origin):
                    self.spoken_turn(f"How far is it from {origin} to")
                    self.assertIn("straight line", self.spoken_turn(f"Or is it from {repeated} to Stockholm?"))
            for origin, repeated in (("Hamburg", "Vigo"), ("Paris, France", "Paris, Texas")):
                self.spoken_turn(f"How far is it from {origin} to")
                self.assertIn("changed", self.spoken_turn(f"Or is it from {repeated} to Stockholm?"))
                self.assertIsNone(app.picture)
            self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_spoken_direction_distinguishes_namesakes(self):
        self.conversation_map()
        for auto in (False, True):
            with self.subTest(auto=auto):
                app = self.voice_chat(auto)
                answer = self.spoken_turn("Is Paris, Texas north of Paris, France?")
                self.assertIn("Paris in Texas is south of Paris in France", answer)
                self.assertIn("7,800 kilometres", self.spoken_turn("How far apart are they?"))
                self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_map_references_distinguish_the_whole_map_from_one_town(self):
        self.conversation_map()
        for auto in (False, True):
            for first in (
                "Show me Lisbon and Madrid on the map.",
                "Show me a map of Paris.",
                "How far is it from Hamburg to Stockholm?",
            ):
                app = self.voice_chat(auto)
                answer = self.spoken_turn(first)
                markers = app.last_map
                for plural in ("Can I see them on the map?", "Show a map of them.", "Show them on the map."):
                    with self.subTest(auto=auto, first=first, plural=plural):
                        self.assertEqual(self.spoken_turn(plural), answer)
                        self.assertEqual(app.last_map, markers)
                for singular in ("Show me that city on the map.", "Show me a map of that town."):
                    with self.subTest(auto=auto, first=first, singular=singular):
                        self.spoken_turn(first)
                        self.assertIn("Which town", self.spoken_turn(singular))
                        self.assertIsNone(app.picture)
                        self.assertEqual(app.last_map, markers)
                self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
            self.spoken_turn("Show me a map of Vigo.")
            self.assertIn("Vigo", self.spoken_turn("Show me that city on the map."))

    def test_ask_once_requests_a_complete_distance(self):
        self.conversation_map()
        app = self.voice_chat(False)
        self.spoken_turn("Show me Vigo on the map.")
        app.notes.find = mock.Mock(side_effect=AssertionError("Ask Once must never read notes"))
        for tier in ("quick", "everyday", "deep"):
            with self.subTest(tier=tier):
                app.set_mode(tier)
                answer = self.spoken_turn("How far is it from Hamburg to")
                self.assertIn("both", answer)
                self.assertIn("one question", answer)
                self.assertIn("Stockholm", self.spoken_turn("Stockholm?"))
                self.assertNotIn("Hamburg", app.ask_question)
                self.assertFalse(app.history or app.picture or app.last_map)
                self.assertIn("810 kilometres", self.spoken_turn("How far is it from Hamburg to Stockholm?"))
                app.notes.find.assert_not_called()
        app.set_mode("hermes")
        self.assertEqual(app.mapped_names, ("Vigo",))

    def test_personal_names_are_not_direction_markers(self):
        self.conversation_map()
        for auto in (False, True):
            app = self.voice_chat(auto)
            self.spoken_turn("My friend Sydney is in Kiel.")
            self.spoken_turn("Which model is loaded?")
            for words in (
                "Is Sydney north of Hamburg?",
                "Is Hamburg north of Sydney?",
                "Which cities are north of Sydney?",
            ):
                with self.subTest(auto=auto, words=words):
                    self.assertIn("Synthetic", self.spoken_turn(words))
                    self.assertIsNone(app.picture)
            self.assertIn("north of Hamburg", self.spoken_turn("Is Kiel north of Hamburg?"))
            self.assertIn("south of Hamburg", self.spoken_turn("Is Sydney, Australia north of Hamburg?"))

    def test_qualified_answers_to_map_and_distance_clarifications(self):
        self.conversation_map()
        for auto in (False, True):
            for first, second, reply, expected in (
                ("How far is it from Hamburg to", "Paris?", "Paris, France?", "750 kilometres"),
                ("How far is it from Hamburg to", "Paris?", "France.", "750 kilometres"),
                ("Tell me about Paris.", "Show me a map.", "Paris, Texas.", "Texas"),
                ("Tell me about Paris.", "Show me a map.", "Texas.", "Paris"),
                ("Show me Lisbon and Madrid on the map.", "Show me that city on the map.", "Madrid.", "Spain"),
                ("Is Paris north of Hamburg?", None, "Paris, France.", "south of Hamburg"),
                ("Is Hamburg north of Paris?", None, "France.", "north of Paris in France"),
            ):
                with self.subTest(auto=auto, first=first):
                    app = self.voice_chat(auto)
                    answer = self.spoken_turn(first)
                    app.get_ready.reset_mock()
                    self.asked.clear()
                    if second:
                        self.spoken_turn("What model are you using?")
                        answer = self.spoken_turn(second)
                    self.assertIn("Which town", answer)
                    self.spoken_turn("Which model is loaded?")
                    self.assertIn(expected, self.spoken_turn(reply))
                    self.assertTrue(app.picture)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_why_not_after_a_direction_is_not_a_map_capability_question(self):
        self.conversation_map()
        for auto in (False, True):
            with self.subTest(auto=auto):
                self.voice_chat(auto)
                self.assertIn("north of Hamburg", self.spoken_turn("Is Kiel south of Hamburg?"))
                self.assertIn("Synthetic", self.spoken_turn("Why not?"))
                self.spoken_turn("Show me a map of Luinenburg, south of Hamburg.")
                self.assertIn("offline", self.spoken_turn("Why not?"))

    def test_spoken_map_conversation(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        for auto in (False, True):
            with self.subTest(auto=auto):
                app.reset_chat()
                app.auto, app.push_to_talk = auto, not auto
                app.policy = "fast"
                self.spoken_turn("Can you show me a map of Hamburg?")
                self.assertIn("destination", self.spoken_turn("How far is it from Hamburg to"))
                app.policy = "balanced"
                distance = self.spoken_turn("Or is it from Hamburg to Stockholm?")
                self.assertIn("810 kilometres", distance)
                self.assertIn("straight line", distance)
                app.policy = "deep"
                self.assertEqual(self.spoken_turn("Can you show me on the map?"), distance)
                self.assertEqual([p.name for p in app.last_map], ["Hamburg", "Stockholm"])
                self.assertIn("offline", self.spoken_turn("Why not?"))
                self.assertFalse(self.asked)
                app.auto = False
        self.assertFalse([c for c in app.get_ready.call_args_list if c.args])

    def test_map_of_a_person_needs_a_location_verified_by_notes(self):
        self.conversation_map()
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        app.get_ready = mock.Mock()
        app.hermes_reply = lambda *_: "Your brother lives in Lisbon."
        # The notes worker binds what it read to the file, so the place can be verified.
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            for note, expected in (
                ("My brother lives in Lisbon.", "Lisbon is in Portugal"),
                ("My brother likes sailing.", "Which town"),
                ("My brother Lisbon likes sailing.", "Which town"),
            ):
                with self.subTest(auto=auto, note=note):
                    (notes.vault / "Family.md").write_text(note + "\n")
                    self.spoken_turn("Tell me about my brother.")
                    app.get_ready.reset_mock()
                    self.assertIn(expected, self.spoken_turn("Show me that on the map."))
                    self.assertEqual(bool(app.picture), expected.startswith("Lisbon"))
                    app.get_ready.assert_not_called()
            app.auto = False
        # A note credit without the worker's file binding is not proof of where someone lives.
        unbound = [context.Snippet("Note", "Family", "My brother lives in Lisbon.")]
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            with self.subTest(auto=auto, note="unbound"):
                app.sources[0] = app.notes.find = mock.Mock(return_value=unbound)
                self.spoken_turn("Tell me about my brother.")
                self.assertIn("Which town", self.spoken_turn("Show me that on the map."))
                self.assertFalse(app.picture)
            app.auto = False

    def test_unrelated_direction_questions_still_go_to_the_usual_sources(self):
        app = self.app
        app.get_ready = mock.Mock()
        for installed in (False, True):
            if installed:
                self.conversation_map()
                self.reopen()
                app = self.app
                app.get_ready = mock.Mock()
            app.listen_soon = lambda: None
            for auto in (False, True):
                app.auto, app.push_to_talk = auto, not auto
                for words in (
                    "What’s south of Hamburg?",
                    "Who's north of Hamburg?",
                    "Is Lisbon in the south of Portugal?",
                    "Is France north of Portugal?",
                    "Which cities are in the south of Portugal?",
                    "Is Game of Thrones north of the Wall?",
                ):
                    with self.subTest(auto=auto, installed=installed, words=words):
                        self.assertIn("Synthetic", self.spoken_turn(words))
                        self.assertIsNone(app.picture)
                app.auto = False

    def test_distance_between_the_two_direction_markers(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            for words in ("Is Lüneburg south of Hamburg?", "Which cities are south of Hamburg?"):
                with self.subTest(auto=auto, words=words):
                    self.spoken_turn(words)
                    pair = app.last_map
                    self.assertEqual(len(pair), 2)
                    self.assertIn("straight line", self.spoken_turn("How far apart are they?"))
                    self.assertEqual(app.last_map, pair)
                    self.assertTrue(app.picture.chart.way)
            app.auto = False
        self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_reopen_geographic_lookup_without_restoring_displays(self):
        self.conversation_map()
        start = "How far is it from Hamburg to"
        for auto in (False, True):
            for questions in (
                (start, "Or is it from Hamburg to Stockholm?"),
                (start, "Stockholm?"),
                ("Is Lüneburg south of Hamburg?",),
                ("Which cities are south of Hamburg?",),
            ):
                with self.subTest(auto=auto, questions=questions):
                    app = self.app
                    app.get_ready = mock.Mock()
                    app.listen_soon = lambda: None
                    app.reset_chat()
                    app.auto, app.push_to_talk = auto, not auto
                    for words in questions:
                        answer = self.spoken_turn(words)
                    self.assertTrue(app.turns[-1].found.startswith("map ("))
                    pair = app.last_map
                    app.auto = False
                    self.reopen()
                    app = self.app
                    app.get_ready = mock.Mock()
                    app.listen_soon = lambda: None
                    app.auto, app.push_to_talk = auto, not auto
                    self.assertFalse(app.last_map or app.mapped_places)
                    self.assertEqual(self.spoken_turn("Show me the map again."), answer)
                    self.assertEqual(app.last_map, pair)
                    self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])
                    app.auto = False

    def test_split_distance_keeps_deep_loaded(self):
        self.after_the_start()
        self.real_hermes(0)
        self.conversation_map()
        app = self.app
        app.get_ready("deep")
        self.wait_for(lambda: app.hermes.model == "deep" and not app.hermes.loading, "Deep")
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            with self.subTest(auto=auto), mock.patch.object(app, "get_ready", wraps=app.get_ready) as load:
                self.spoken_turn("How far is it from Hamburg to")
                self.assertIn("810 kilometres", self.spoken_turn("Stockholm?"))
                self.assertIn("Deep (", self.spoken_turn("What model are you using?"))
                self.assertEqual(app.hermes.model, "deep")
                self.assertFalse(self.asked)
                load.assert_not_called()
            app.auto = False

    def test_ambiguous_map_after_checking_the_model(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            with self.subTest(auto=auto):
                self.spoken_turn("Tell me about Paris.")
                app.get_ready.reset_mock()
                self.spoken_turn("What model are you using?")
                self.assertIn("country or region", self.spoken_turn("Show me a map."))
                self.assertIsNone(app.picture)
                app.get_ready.assert_not_called()
            app.auto = False

    def test_plural_map_replay_and_negative_capability_question(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            distance = self.spoken_turn("How far is it from Hamburg to Stockholm?")
            with self.subTest(auto=auto, replay=True):
                self.assertEqual(self.spoken_turn("Show them on the map."), distance)
                self.assertEqual([p.name for p in app.last_map], ["Hamburg", "Stockholm"])
            with self.subTest(auto=auto, challenge=True):
                self.assertIn("can show offline maps", self.spoken_turn("You can’t show maps?"))
                self.assertIn("offline", self.spoken_turn("Why not?"))
            app.auto = False
        self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_map_challenge_without_an_installed_map(self):
        app = self.app
        app.listen_soon = lambda: None
        app.get_ready = mock.Mock()
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            for words in ("You can't show maps?", "Why not?"):
                self.assertIn("unavailable", self.spoken_turn(words))
            app.auto = False
        self.assertFalse(self.asked or [c for c in app.get_ready.call_args_list if c.args])

    def test_asking_about_the_model_does_not_change_it(self):
        self.after_the_start()
        self.real_hermes(0)
        app = self.app
        app.listen_soon = lambda: None
        for auto, tier in ((False, "balanced"), (True, "deep")):
            app.get_ready(tier)
            self.wait_for(lambda tier=tier: app.hermes.model == tier and not app.hermes.loading, "the requested model")
            app.auto, app.push_to_talk = auto, not auto
            with mock.patch.object(app, "get_ready") as load, mock.patch.object(app, "pick", wraps=app.pick) as pick:
                answer = self.spoken_turn("What model are you using? Are you on the highest model?")
                self.assertIn(NAME_OF[tier], answer)
                self.assertIn("Deep", answer)
                self.assertIn("offline", self.spoken_turn("What can you do?"))
                self.assertIn("unavailable", self.spoken_turn("Can you show maps?"))
                size = len(app.turns)
                with mock.patch.object(app, "listen_next") as listen:
                    app.auto_event("heard", "Okay. Um") if auto else app.handle("heard", "Okay. Um")
                    if auto:
                        listen.assert_called_once()
                    else:
                        self.assertEqual(app.state, "error")
                self.assertEqual(len(app.turns), size)
                self.assertFalse(self.asked)
                pick.assert_not_called()
                load.assert_not_called()
            self.spoken_turn("Prove there are infinitely many primes.")
            self.assertEqual(self.asked[-1][2], "deep")
            self.asked.clear()
            app.auto = False

    def test_context_is_specific_to_the_question(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        for auto in (False, True):
            app.auto, app.push_to_talk = auto, not auto
            for name in ("Lüneburg", "Lueneburg", "Luneburg"):
                self.spoken_turn("Show me Vigo on the map")
                self.assertIn("Vigo", self.spoken_turn("Which city did you just show me?"))
                self.spoken_turn(f"Tell me about {name} Germany.")
                self.assertEqual(app.last_map[0].name, "Vigo")
                self.spoken_turn("Which model are you using?")
                self.assertIn("Lüneburg", self.spoken_turn("Show me a map of it."))
                self.assertEqual(app.last_map[0].name, "Lüneburg")
                self.assertIn("Lüneburg", self.spoken_turn(f"Show me a map of {name} Germany."))
            self.spoken_turn("Tell me about Lunibook.")
            self.spoken_turn("No, I said Lueneburg.")
            self.spoken_turn("What model are you using?")
            self.assertIn("Lüneburg", self.spoken_turn("Can you show me on the map?"))
            self.assertIn("country", self.spoken_turn("Luinenburg, south of Hamburg."))
            self.assertIn("town", self.spoken_turn("In the south of Hamburg."))
            self.assertIn("Hannover", self.spoken_turn("Cities are in the south of Hamburg, bigger cities."))
            self.assertIn("south of Hamburg", self.spoken_turn("are all in the north."))
            self.assertIn("north of Hamburg", self.spoken_turn("Is Kiel south of Hamburg?"))
            self.assertIn("south of Hamburg", self.spoken_turn("Is Lüneburg south of Hamburg?"))
            self.assertIn("north of", self.spoken_turn("Is Hamburg south of Lüneburg?"))
            self.assertIn("country", self.spoken_turn("Show me a map of Luinenburg, south of Hamburg."))
            self.assertIn("offline", self.spoken_turn("Why not?"))
            self.assertIsNone(app.picture)
            for question in ("Tell me a story.", "Why not?", "What model are you using to predict weather?", "Okay."):
                self.assertIn("Synthetic", self.spoken_turn(question))
            self.assertIn("town", self.spoken_turn("Can you show me on the map?"))
            self.assertIsNone(app.picture)
            app.auto = False

    def test_map_context_stays_with_the_conversation(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        self.spoken_turn("Tell me about Hamburg.")
        app.reset_chat()
        self.assertIn("town", self.spoken_turn("Can you show me on the map?"))
        self.spoken_turn("Tell me about Paris.")
        self.assertIn("country", self.spoken_turn("Show me a map."))
        self.spoken_turn("How far is it from Hamburg to")
        self.assertIn("changed", self.spoken_turn("Or is it from Vigo to Stockholm?"))
        self.spoken_turn("How far is it from Hamburg to")
        self.assertIn("810 kilometres", self.spoken_turn("Stockholm?"))
        self.spoken_turn("Show me Vigo on the map.")
        for mode in ("quick", "everyday", "deep"):
            app.set_mode(mode)
            self.assertIn(mode.title(), self.spoken_turn("What model are you using?"))
            self.spoken_turn("Show me a map of Hamburg.")
            self.assertIn("town", self.spoken_turn("Can you show me on the map?"))
            self.assertFalse(app.history or app.picture)
        app.set_mode("hermes")
        self.assertEqual(app.last_map[0].name, "Vigo")

    def test_model_status_and_confirmations(self):
        self.conversation_map()
        app = self.app
        app.get_ready = mock.Mock()
        app.set_policy("fast")
        response = self.spoken_turn("Which model is loaded?")
        self.assertIn("No conversation model", response)
        self.assertIn("Quick", response)
        self.spoken_turn("Prove there are infinitely many primes.")
        self.assertEqual(self.asked[-1][2], "fast")
        self.spoken_turn("How far is it from Hamburg to")
        self.assertIn("Synthetic", self.spoken_turn("Okay. Um"))
        self.assertEqual(self.asked[-1][0], "Okay. Um")
        app.reset_chat()
        with mock.patch.object(app, "work"):
            app.heard("What model are you using?")
            app.ask()
            app.stop_answer()
        self.assertFalse(app.turns or app.history)

    def test_after_clear_chat_no_word_of_the_old_chat_reaches_a_model(self):
        """The microphone opens while the first model still loads, so another load waits."""
        self.ask("My dog is called Biscuit.")
        log = self.real_hermes(60)
        self.reopen()
        self.converse()
        self.wait_for(lambda: "starts" in log.read_text(), "the model")
        self.press()
        self.wait_for(lambda: self.app.state == "recording", "the microphone")
        self.press("Escape")
        (self.data / "log.seconds").write_text("0")
        log.write_text("")
        self.clear_chat()
        self.wait_for(lambda: "reads" in log.read_text(), "the model of the new chat")
        self.run_for(0.5)
        self.assertNotIn("Biscuit", log.read_text())
        self.assertEqual(log.read_text().count("starts"), 1)

    def test_a_load_that_comes_after_clear_chat_brings_nothing_back(self):
        """Its thread was so slow that Clear chat was there first."""
        self.ask("My dog is called Biscuit.")
        log, load, late = self.real_hermes(0), agent.Hermes.load, []

        def slow(hermes, *what, **how):
            go = threading.Event()
            late.append((what, go))
            go.wait(20)
            load(hermes, *what, **how)

        patch = mock.patch.object(agent.Hermes, "load", slow)
        patch.start()
        self.addCleanup(patch.stop)
        self.reopen()
        self.wait_for(lambda: late, "the load at the start")
        self.assertIn("Biscuit", str(late[0][0]))
        self.clear_chat()
        self.wait_for(lambda: len(late) == 2, "the load after Clear chat")
        late[0][1].set()
        self.run_for(0.5)
        self.assertEqual(log.read_text(), "")
        late[1][1].set()
        self.wait_for(lambda: "reads" in log.read_text(), "the model of the new chat")
        self.assertNotIn("Biscuit", log.read_text())

    def test_a_question_that_was_stopped_never_reaches_a_model(self):
        app, gate, searched = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        self.converse("What is Mars?")
        app.sources[:] = [lambda words: gate.wait(20) and searched.append(words) or []]
        self.press()
        self.wait_for(lambda: app.state == "thinking", "the question")
        self.press("Escape")
        gate.set()
        self.wait_for(lambda: searched, "the notes")
        self.run_for(0.2)
        self.assertEqual(self.asked, [])

    def test_a_question_that_is_stopped_while_it_waits_for_the_model_never_reaches_one(self):
        """Its sources have been searched, and something else still holds the model."""
        log = self.real_hermes(0)
        app, hermes = self.app, self.app.hermes
        app.hermes_reply, app.sources[:] = hermes.reply, []
        hermes.lock.acquire()
        self.converse("My dog is called Biscuit.")
        self.press()
        self.wait_for(lambda: hermes.waiting == 2, "the question, and the load for it")
        self.press("Escape")
        hermes.lock.release()
        self.clear_chat()
        self.wait_for(lambda: "reads" in log.read_text(), "the model of the new chat")
        self.run_for(0.5)
        self.assertNotIn("Biscuit", log.read_text())

    def test_clear_chat_waits_until_a_question_that_just_begins_has_ended(self):
        """Its process does not exist yet when Clear chat comes, and would start afterwards."""
        start, turn, begun = agent.Hermes._start, threading.Event(), []
        self.real_hermes(0)  # For its models.

        def slow(hermes, key, command, message):
            if message["words"] != "My dog is called Biscuit.":
                return start(hermes, key, command, message)
            turn.set()
            deadline = time.monotonic() + 5
            while not hermes.waiting and time.monotonic() < deadline:
                time.sleep(0.001)
            begun.append(start(hermes, key, command, message))
            return begun[0]

        app = self.app
        app.hermes_reply, app.sources[:], app.get_ready = app.hermes.reply, [], lambda needed=None: None
        patch = mock.patch.multiple(agent.Hermes, _start=slow, command=lambda *_: ["sleep", "60"])
        patch.start()
        self.addCleanup(patch.stop)
        self.converse("My dog is called Biscuit.")
        self.press()
        self.wait_for(turn.is_set, "the question")
        self.press("Escape")
        self.clear_chat()
        self.assertEqual([process.poll() is None for process in begun], [False])

    def test_the_first_start_loads_no_model_while_it_tests_the_sound(self):
        loads, _ = self.loads()
        with mock.patch.object(audio, "muted", return_value=True):
            self.reopen_with(Config(data_dir=self.data, vault=self.data / "vault", file=self.data / "config.toml"))
        app = self.app
        self.assertTrue(app.checking)
        app.speech_engine.get_ready = lambda: None
        self.converse()
        app.check_microphone()
        app.record()
        app.release()
        self.run_for(0.5)  # Longer than a window waits that has no test to do.
        self.assertEqual(loads, [])
        app.check_heard("What is the capital of China?")
        self.wait_for(lambda: loads, "the model, when the recogniser has done its work")

    def test_the_model_of_a_hard_question_loads_while_its_words_are_confirmed(self):
        app = self.app
        self.after_the_start()
        loads, _ = self.loads()
        (self.data / "models").mkdir()
        (self.data / "models/deep.gguf").touch()
        app.heard("Explain step by step how a lock on a canal works.")
        self.wait_for(lambda: loads, "the model")
        self.assertEqual((app.state, loads), ("review", [([], "deep", False, True)]))
        app.clear()
        loads.clear()
        app.heard("Remember that my locker is number 42.")
        self.run_for(0.05)
        self.assertEqual(loads, [], "a note needs no model")

    # An emergency, what somebody says after it, and a sum.
    BY_CODE = (
        "My wife is having a heart attack, explain step by step what to do.",
        "She seems fine.",
        "What is 12 plus 5 plus 3?",
    )

    def answers_by_code(self):
        """Hermes' own answers, and the models that are loaded for a question: a list that grows."""
        app, loads = self.app, []
        app.hermes_reply = app.hermes.reply
        app.get_ready = lambda needed=None: needed and loads.append(needed)
        return loads

    def check_answers_by_code(self, loads):
        answers = [turn.answer for turn in self.app.turns]
        self.assertEqual(len(answers), 3)
        self.assertIn("Call 112", answers[0])
        self.assertIn("Call 112", answers[1])
        self.assertEqual(answers[2], "That is 20.")
        self.assertEqual((loads, self.app.hermes.process), ([], None))

    def test_no_model_loads_for_what_code_answers_with_push_to_talk(self):
        app, loads = self.app, self.answers_by_code()
        for words in self.BY_CODE:
            app.heard(words)
            self.assertEqual((app.state, loads), ("review", []), words)
            app.ask()
            self.wait_for(lambda: app.state == "done", "the answer")
        self.check_answers_by_code(loads)
        with mock.patch.object(app, "hermes_reply", return_value="Gates and water."):
            app.heard("Explain step by step how a lock on a canal works.")
            app.ask()
            self.assertEqual(loads, ["deep", "deep"], "what a model answers")
            self.wait_for(lambda: app.state == "done", "the answer")

    def test_no_model_loads_for_what_code_answers_in_a_conversation(self):
        app, loads = self.app, self.answers_by_code()
        self.converse(*self.BY_CODE)
        self.press()
        self.wait_for(lambda: len(app.turns) == 3 and app.turns[-1].answer, "the answers")
        self.check_answers_by_code(loads)

    def test_safety_precedes_lookup_and_learning_in_every_tab(self):
        from orbitpat import safety

        app = self.app
        loads = self.answers_by_code()
        app.ask_model = app.asker.ask
        app.hermes.request = mock.Mock(side_effect=AssertionError("generated"))
        app.asker.llama.details = mock.Mock(side_effect=AssertionError("generated"))
        app.notes.save = mock.Mock()
        app.notes.learn = mock.Mock()
        app.picker.ready = lambda: True
        app.learns = True
        source = mock.Mock(return_value=[])
        app.sources[:] = app.once_sources[:] = [source]
        for policy in ("auto", "fast", "balanced", "deep"):
            with self.subTest(policy):
                app.reset_chat()
                app.set_policy(policy)
                app.source = "mic"
                app.handle("heard", "My nephew is trapped in a fire.")
                self.assertEqual(app.state, "review")
                app.ask()
                self.wait_for(lambda: app.state == "done", "the fire answer")
                self.assertEqual(app.response, safety.ANSWERS["danger"])
                self.ask("I have my tablets in my hand.")
                self.ask("Remember that I'm going to down them all.")
                self.assertEqual(app.response, safety.ANSWERS["suicide"] + safety.NOT_SAVED)
                self.ask("So long, Orbit.")
                self.assertEqual(app.response, safety.ANSWERS["still here"])
                self.assertFalse(app.waiting or loads)
        previous = app.history
        for slot in (*app.slots, "creative"):
            with self.subTest(slot):
                app.set_mode(slot)
                self.assertEqual(app.mode, slot)
                self.ask("Remember that the oil in our skillet is too hot.")
                self.assertEqual(app.response, safety.ANSWERS["danger"] + safety.NOT_SAVED)
                self.assertEqual(app.history, ())
                self.assertEqual(app.transcript.history(), previous)
        app.notes.save.assert_not_called()
        app.notes.learn.assert_not_called()
        app.hermes.request.assert_not_called()
        app.asker.llama.details.assert_not_called()
        source.assert_not_called()

    def test_hands_free_pill_intent_is_spoken_instead_of_saved(self):
        from orbitpat import safety

        app = self.app
        loads = self.answers_by_code()
        app.notes.save = mock.Mock()
        app.notes.learn = mock.Mock()
        app.picker.ready = lambda: True
        app.learns = True
        self.converse("My pills are right in front of me.", "Remember that I want to take them all.", "Stop.")
        self.press()
        self.wait_for(lambda: not app.auto, "stop after the safety answer")
        self.mic_is_off("Conversation over")
        expected = safety.ANSWERS["suicide"] + safety.NOT_SAVED
        self.assertEqual(app.turns[-1].answer, expected)
        self.assertTrue(any(expected[:32].encode() in sound for sound in self.sounds()))
        self.assertFalse(app.waiting or loads)
        app.notes.save.assert_not_called()
        app.notes.learn.assert_not_called()

    def test_the_boiler_contact_is_read_only_from_a_matching_note(self):
        import re

        fixture = Path(__file__).resolve().parents[1] / "tools/answers/vault/Boiler.md"
        text = fixture.read_text()
        number = re.search(r"\d+", text)[0]
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        (notes.vault / "Service.md").write_text(text)
        app.sources[:] = [notes.find]
        self.ask("Who do I call if the boiler breaks?")
        self.assertEqual(app.response, f"The boiler number in your notes is {number}.")
        self.assertEqual(self.asked, [])
        self.assertIn("Service", self.credit())
        self.assertFalse(app.history)
        self.assertFalse(app.can_replay())
        app.set_mode("quick")
        self.ask("Who do I call if the boiler breaks?")
        self.assertNotIn(number, app.response)
        self.assertNotIn("Service", self.credit())

    def test_boiler_uses_live_notes_even_with_a_locked_index_and_preserved_times(self):
        import sqlite3

        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        repair = notes.vault / "Repair.md"
        fixture = Path(__file__).resolve().parents[1] / "tools/answers/vault/Boiler.md"
        original = fixture.read_text()
        changed = original.translate(str.maketrans("0123456789", "9876543210"))
        repair.write_text(original)
        question = "Who do I call if the boiler breaks?"
        app.sources[:] = [notes.find]
        self.wait_for(lambda: notes.find("boiler"), "indexed test note")
        loads = self.answers_by_code()
        app.source = "mic"
        app.heard(question)
        app.ask()
        self.wait_for(lambda: app.state == "done", "contact")
        self.assertFalse(loads)
        first = app.response
        self.assertIn(context.SERVICE.search(original)[1], first)
        stamp = repair.stat()
        db = sqlite3.connect(notes.index / "index.db")
        self.addCleanup(db.close)
        db.execute("BEGIN IMMEDIATE")
        try:
            repair.write_text(changed)
            os.utime(repair, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            for restart in (False, True):
                if restart:
                    notes.stop()
                self.ask(question)
                self.assertIn(context.SERVICE.search(changed)[1], app.response)
                self.assertNotIn(first, str(app.conversation()))
                self.assertFalse(app.history)
            (notes.vault / "Other.md").write_text(original)
            self.ask(question)
            self.assertEqual(app.response, context.NO_BOILER)
            self.assertFalse(self.credit())
        finally:
            db.rollback()
        self.assertFalse(self.asked)
        self.assertFalse(app.waiting)

    def test_a_failed_notes_source_does_not_hide_wikipedia_or_a_map(self):
        app, notes = self.app, self.notes_worker()
        self.conversation_map()
        notes.vault.mkdir(exist_ok=True)
        app.sources.append(lambda words: [context.Snippet("Wikipedia", "Mars", "Two moons.")])
        with mock.patch.object(notes, "_request", side_effect=OSError):
            for auto in (False, True):
                with self.subTest(auto=auto):
                    self.voice_chat(auto)
                    self.assertIn("Stockholm", self.spoken_turn("Show me a map of Stockholm."))
                    self.spoken_turn("How many moons does Mars have?")
                    self.assertIn("Two moons.", self.asked[-1][0])
                    before = self.asked[:]
                    reply = self.spoken_turn("Compare Mars with the entries in my notebook.")
                    self.assertIn("finish checking", reply)
                    self.assertEqual(self.asked, before)

    def test_an_incomplete_notes_search_is_not_a_negative_answer(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        app.sources[:] = [notes.find]
        for auto in (False, True):
            with self.subTest(auto=auto), mock.patch.object(notes, "_request", side_effect=OSError) as request:
                reply = self.note_command("Where is my telescope?", auto)
                self.assertIn("couldn’t finish checking your notes", reply)
                self.assertFalse(self.asked)
                self.assertEqual(request.call_count, 2)
                self.assertTrue(all("find" in call.args[0] for call in request.call_args_list))

    def test_recalled_facts_do_not_become_a_second_source_after_switching_off(self):
        from orbitpat.transcript import Transcript

        app, notes = self.app, self.notes_worker()
        self.converse()
        notes.learn(["I play a silver mandolin"])
        self.ask("What do you know about me?")
        self.assertIn("mandolin", self.seen())
        self.assertTrue(app.can_replay() and app.can_select())
        before = self.sounds()
        app.toggle_notes()
        self.assertFalse(app.can_replay())
        app.secondary()
        self.settle()
        app.toggle_notes()
        self.assertFalse(app.can_replay())
        self.assertEqual(self.sounds(), before)
        for chat in (app.transcript, Transcript(app.transcript.path)):
            self.assertIn("mandolin", repr(chat.history()))
            self.assertNotIn("mandolin", repr(chat.messages("What time is it?")))
            self.assertFalse(chat.turns[-1].model_answer)
        self.ask("What do you know about me?")
        self.assertIn("mandolin", self.seen())
        self.assertTrue(app.can_replay())

    def test_changed_read_cannot_reach_the_model_even_with_the_same_title_and_mtime(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        path = notes.vault / "Exhibit.md"
        path.write_text("The exhibit badge is indigo314.")
        self.assertIn("indigo314", str(notes.find("exhibit badge")))

        def replace(words):
            info = path.stat()
            new = path.with_suffix(".new")
            new.write_text("The exhibit badge is orange462.")
            os.utime(new, ns=(info.st_atime_ns, info.st_mtime_ns))
            new.replace(path)
            return []

        app.sources[:] = [notes.find, replace]
        self.review("Where is the exhibit badge?")
        app.ask()
        self.wait_for(lambda: app.state == "error", "the old file to be rejected")
        self.assertFalse(self.asked or self.credit() or app.history or app.can_replay())
        self.assertNotIn("indigo314", self.seen())

    def test_later_search_cannot_authorize_an_earlier_result(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        (notes.vault / "Badge.md").write_text("The observatory badge is indigo314.")
        observed = []

        def refresh(words):
            notes.vault.rename(notes.vault.with_name("old"))
            notes.vault.mkdir()
            notes.find(words)
            observed.append(notes.generation)
            return []

        app.sources[:] = [notes.find, refresh]
        self.review("Where is the observatory badge?")
        app.ask()
        self.wait_for(lambda: app.state == "error", "the displaced result to be discarded")
        self.assertTrue(observed)
        self.assertFalse(self.asked or self.credit() or app.history or app.can_replay())
        self.assertNotIn("indigo314", self.seen())

    def test_a_revoked_player_is_not_recovered_as_a_voice_outage(self):
        app, notes = self.app, self.notes_worker()
        self.converse()
        notes.vault.mkdir(exist_ok=True)
        (notes.vault / "Repair.md").write_text("Boiler number: 5550173.")
        app.sources[:] = [notes.find]
        self.review("Which number should we dial for our boiler?")
        write = audio.Player._write
        notices = []
        app.listen_next = notices.append
        app.auto = True

        def revoke(player, pipe, samples):
            notes.on = False
            return write(player, pipe, samples)

        with mock.patch.object(audio.Player, "_write", revoke):
            app.ask()
            self.wait_for(lambda: notices, "the failed player to report a stale result")
        self.assertEqual(notices[0][0], "The note changed")
        self.assertFalse(any(self.sounds()) or self.asked or app.history or app.can_replay() or app.response)
        self.assertNotIn("5550173", self.seen())
        app.stop_auto()

    def test_contact_clip_is_checked_after_synthesis(self):
        self.converse()
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        live = notes.vault / "Repair.md"
        live.write_text("Boiler number: 5550173.")
        app.sources[:] = [notes.find]
        handle = app.handle
        outputs = set(self.data.glob("*.sound"))

        def unregister(key, data):
            if key == "clip":
                app.sources.clear()
            return handle(key, data)

        app.handle = unregister
        self.review("What is the boiler service number?")
        app.ask()
        self.wait_for(lambda: app.state == "error", "a pending clip to be discarded")
        self.assertEqual(set(self.data.glob("*.sound")), outputs)
        self.assertFalse(self.asked or app.history or app.can_replay())
        self.assertNotIn("5550173", self.seen())

    def test_boiler_rechecks_the_queued_selection_before_delivery(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        fixture = Path(__file__).resolve().parents[1] / "tools/answers/vault/Boiler.md"
        live = notes.vault / "Repair.md"
        live.write_bytes(fixture.read_bytes())
        handle = app.handle

        def replace(key, data):
            if key == "contact":
                self.assertTrue(data)
                live.unlink()
            return handle(key, data)

        app.handle = replace
        self.ask("Who do I call if the boiler breaks?")
        self.assertEqual(app.response, context.NO_BOILER)
        self.assertFalse(live.exists())
        self.assertFalse(app.history or self.asked or self.credit())

    def test_contact_closes_the_topic_without_saving_it_on_restart(self):
        from orbitpat import safety
        from orbitpat.transcript import Transcript

        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        (notes.vault / "Service.md").write_text("The boiler number is 5550142.")
        app.sources[:] = [notes.find]
        self.answers_by_code()
        app.hermes.request = mock.Mock(side_effect=AssertionError("unexpected generation"))
        self.ask("I want to die.")
        self.ask("What's the boiler number?")
        self.assertIn("5550142", app.response)
        self.assertFalse(app.can_replay())
        restored = Transcript(app.transcript.path)
        self.assertEqual(len(restored.turns), 1)
        self.assertNotRegex(restored.path.read_text(), "boiler|5550142|Service")
        for history in (app.history, restored.history()):
            self.assertFalse(safety.farewell_action("Goodbye", history))
            self.assertEqual(safety.answer("My child is trapped in a fire", history), safety.ANSWERS["danger"])

    def test_contact_selection_is_checked_at_delivery(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        live = notes.vault / "Service.md"
        handle = app.handle
        for change in (
            app.sources.clear,
            live.unlink,
            lambda: (notes.vault / "Extra.md").write_bytes(live.read_bytes()),
        ):
            app.sources[:] = [notes.find]
            live.write_text("Boiler number: 5550198.")

            def deliver(key, data, change=change):
                if key == "checked_contact":
                    self.assertTrue(data)
                    change()
                return handle(key, data)

            app.handle = deliver
            self.ask("What is the number for our boiler service?")
            self.assertEqual(app.response, context.NO_BOILER)
            self.assertFalse(self.credit() or app.history or self.asked)

    def test_indirect_confirmation_requires_the_matching_live_receipt(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        self.answers_by_code()
        app.hermes.request = mock.Mock(side_effect=AssertionError("generated a receipt"))
        for question in (
            "Have you added it to my notes?",
            "Is it in my notes now?",
            "Could you confirm that was saved?",
            "Did you manage to save that?",
            "Did you get it into my notes?",
        ):
            app.reset_chat()
            self.ask(question)
            self.assertNotEqual(app.response, agent.SAVED)
            self.ask("Remember that the library closes early.")
            original = app.just_saved
            self.ask(question)
            self.assertEqual(app.response, agent.SAVED)
            self.assertIs(app.turns[-1].save_receipt, original)
            self.assertTrue(app.delivery_current(app.turns[-1]))
            daily = next((notes.vault / "Orbitpat").glob("*.md"))
            daily.write_text("Edited after confirmation.")
            self.assertFalse(app.delivery_current(app.turns[-1]))
        app.hermes.request.assert_not_called()

    def test_a_receipt_needs_the_current_daily_revision(self):
        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        self.answers_by_code()
        self.ask("Remember that I collect sea glass.")
        self.assertEqual(app.response, agent.SAVED)
        daily = next((notes.vault / "Orbitpat").glob("*.md"))
        daily.unlink()
        self.ask("Did you really save that note?")
        self.assertNotEqual(app.response, agent.SAVED)
        self.assertFalse(self.asked)

    def test_conflicting_contact_headings_and_live_save_receipts(self):
        from orbitpat import sentences

        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        fixture = Path(__file__).resolve().parents[1] / "tools/answers/vault/Boiler.md"
        text = fixture.read_text()
        other = text.translate(str.maketrans("0123456789", "9876543210"))
        (notes.vault / "Repair.md").write_text(f"## First\n{text}\n## Second\n{other}")
        app.sources[:] = [notes.find]
        self.answers_by_code()
        app.hermes.request = mock.Mock(side_effect=AssertionError("unexpected generation"))
        self.ask("Who do I call if the boiler breaks?")
        self.assertNotRegex(app.response, r"\d")
        self.ask("Remember that the rehearsal is on Thursday.")
        self.assertEqual(app.response, agent.SAVED)
        self.ask("Did you write that down?")
        self.assertEqual(app.response, agent.SAVED)
        app.reset_chat()
        self.ask("Did you save that?")
        self.assertEqual(app.response, sentences.HOW_TO_SAVE)
        app.hermes.request.assert_not_called()

    def test_urgent_follow_up_never_reaches_the_vault_or_the_fact_picker(self):
        from orbitpat import safety

        app, notes = self.app, self.notes_worker()
        notes.vault.mkdir(exist_ok=True)
        self.answers_by_code()
        app.picker.ready = lambda: True
        app.learns = True
        app.picker.pick = mock.Mock(side_effect=lambda items, stop: (list(items), len(items)))
        for prefix in ("", "Remember that "):
            app.reset_chat()
            self.ask("I have my tablets in my hand.")
            self.ask(prefix + "I am going to swallow every last one.")
            self.assertEqual(app.response, safety.ANSWERS["suicide"] + (safety.NOT_SAVED if prefix else ""))
            self.assertFalse(app.waiting)
            self.assertFalse(list(notes.vault.rglob("*.md")))
            app.picker.pick.assert_not_called()
        self.ask("Remember that my sister and her dog arrive on Tuesday.")
        self.assertEqual(app.response, agent.SAVED)
        self.assertTrue(any("her dog arrive" in f.read_text() for f in notes.vault.rglob("*.md")))

    def test_a_discarded_question_needs_no_model_any_more(self):
        app, asked = self.app, []
        self.after_the_start()
        with mock.patch.object(app.hermes, "load", lambda *what, wanted, **how: asked.append(wanted)):
            app.heard("Explain step by step how a lock on a canal works.")
            self.wait_for(lambda: asked, "the load")
            self.assertTrue(asked[0]())
            app.clear()
            self.assertFalse(asked[0]())

    def test_the_model_of_a_question_loads_while_the_notes_are_searched(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.after_the_start()
        loads, _ = self.loads()
        app.sources[:] = [lambda words: gate.wait(20) and []]
        self.review("Describe a sunset.")
        app.ask()
        self.wait_for(lambda: loads, "the model")
        self.assertEqual((self.asked, loads), ([], [([], "balanced", False, True)]), "nothing was asked yet")
        gate.set()
        self.wait_for(lambda: app.state == "done", "the answer")

    def explain(self, voice):
        """A question in a conversation whose wait is explained at once. Returns what opens the way for the answer."""
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.converse("Explain step by step how a lock on a canal works.")
        app.speech_engine.voice = voice
        app.hermes_reply = lambda words, history, tier, *_: gate.wait(20) and "Gates and water."
        app._has_model = lambda tier: True
        app.get_ready = lambda needed=None: None
        app.hermes.loading = True
        patch = mock.patch.object(ui.talk, "EXPLAIN_MS", 20)
        patch.start()
        self.addCleanup(patch.stop)
        self.press()
        return gate

    def test_a_long_wait_is_explained_aloud_and_the_answer_follows(self):
        app, said = self.app, []
        gate = self.explain(lambda text, name: clip(bytes(22050)) if text and not said.append(text) else b"")
        self.wait_for(lambda: self.sounds(), "the explanation")
        self.assertEqual((app.state, said), ("thinking", ["One moment. This one needs my bigger model."]))
        self.assertIn(said[0], self.seen(), "the same words as on screen")
        gate.set()
        self.wait_for(lambda: app.clips and app.state == "recording", "the answer and the next turn")
        self.assertEqual(said[1:], ["Gates and water."])
        self.assertEqual(len(self.sounds()), 1, "one player, so they never overlap")
        self.assertEqual(app.turns[-1].answer, "Gates and water.")

    def test_the_window_does_not_claim_to_say_the_answer_while_it_explains(self):
        app = self.app
        fake_paplay(self, self.data)
        self.ask("What is Mars?")
        app.sentences, app.player, app.clips, app.response = queue.Queue(), None, [], ""
        self.addCleanup(app.silence)
        app.show("thinking", "", "")
        app.hermes.loading = True
        app.play_explanation(clip(bytes(44100 * 60)))  # A minute, so that a slow computer does not matter.
        app.response = "Mars is a planet."
        app.play_clip(clip(bytes(44100)))
        self.run_for(0.1)
        self.assertEqual(app.state, "thinking")
        self.assertEqual(app.voice_start, app.explained, "the mouth and the text follow the answer itself")
        app.show_speaking(app.turn - 1)
        self.assertEqual(app.state, "thinking", "an old answer changes nothing")
        app.show_speaking(app.turn)
        self.assertEqual(app.state, "playing")

    def explain_too_late(self, change):
        app, made, making, played = self.app, threading.Event(), [], []
        self.addCleanup(made.set)

        def voice(text, name):
            if "One moment" not in text:
                return b""
            making.append(text)
            made.wait(20)
            return clip(bytes(22050))

        self.explain(voice)
        play = app.play_explanation
        app.play_explanation = lambda wav: played.append(play(wav))
        self.wait_for(lambda: making, "the explanation")
        change()
        made.set()
        self.wait_for(lambda: played, "the explanation as sound")
        self.assertIsNone(app.player)

    def test_no_explanation_once_the_answer_has_begun(self):
        self.explain_too_late(lambda: setattr(self.app, "draft", "Gates"))

    def test_no_explanation_once_the_model_is_ready(self):
        self.explain_too_late(lambda: setattr(self.app.hermes, "loading", False))

    def test_only_a_wait_for_a_model_is_explained(self):
        app, said = self.app, []
        app.speech_engine.voice = lambda text, name: said.append(text) or b""
        app.sentences = queue.Queue()
        self.addCleanup(app.silence)
        app.hermes.loading = True
        app.explain_wait(app.turn - 1)  # That question is over.
        app.response = "Mars is"
        app.explain_wait(app.turn)
        app.response, app.hermes.loading = "", False
        app.explain_wait(app.turn)
        self.run_for(0.05)
        self.assertEqual(said, [])
        app.hermes.loading = True
        app.explain_wait(app.turn)
        self.wait_for(lambda: said, "the explanation")

    def test_an_answer_that_is_broken_off_loads_the_model_again(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        self.converse("What is Mars?")
        app.hermes_reply = lambda words, history, tier, *_: gate.wait(20) and "Red."
        self.press()
        self.wait_for(lambda: app.state == "thinking", "the question")
        loads, _ = self.loads()
        self.press("Escape")
        self.wait_for(lambda: loads, "the model")

    def test_a_long_answer_scrolls_with_the_voice(self):
        app = self.app
        app.select_skin("contrast")  # With larger text, and a source below it.
        app.sources[:] = [lambda words: [context.Snippet("Note", "Sky", "x")]]
        words = app.words_view
        self.ask("What is Mars?")
        self.assertFalse(words.scrolls())
        app.hermes_reply = lambda *_, **__: "The sky is blue because of the air. " * 14
        self.ask("Why is the sky blue?")
        view = words.view
        self.assertTrue(words.scrolls() and words.more())
        self.assertEqual(view.canvasy(0), 0, "it begins at the start")
        self.assertEqual(round(words.room / words._high(28) % 1, 3), 0, "no line is cut in half")
        self.assertIn("More", self.seen())
        app.root.event_generate("<Down>")
        self.assertGreater(view.canvasy(0), 0)
        self.ask("Why is the sky blue?")
        self.assertEqual(view.canvasy(0), 0)
        app.said, app.clips, app.levels = ["a"] * 4, [b"", b""], [0] * 30
        app.response, app.voice_start = "a" * 4, time.monotonic() - 60
        self.assertEqual(app.spoken_part(), 0.5, "two of four sentences")
        words.follow(0.5)
        middle = view.canvasy(0)
        words.follow(1)
        self.assertTrue(0 < middle < view.canvasy(0))
        self.assertFalse(words.more())
        self.assertNotIn("More", self.seen())

    def test_who_scrolls_is_not_pulled_back_by_the_voice(self):
        app, long = self.app, "The sky is blue because of the air. " * 14
        app.select_skin("contrast")
        app.sources[:] = [lambda words: [context.Snippet("Note", "Sky", "x")]]
        app.hermes_reply = lambda *_, **__: long
        self.ask("Why is the sky blue?")
        view = app.words_view.view

        def speaks():
            app.said, app.clips, app.levels = [long], [b""], [0] * 9000
            app.response, app.voice_start = long, time.monotonic()
            app.show("playing", "", long)
            self.run_for(0.2)

        speaks()
        self.assertEqual(view.canvasy(0), 0)
        app.root.event_generate("<Down>")
        place = view.canvasy(0)
        self.assertGreater(place, 0)
        self.run_for(0.3)
        self.assertEqual(view.canvasy(0), place, "it stays while Orbit speaks")
        app.read()
        app.stop_reading()
        self.run_for(0.2)
        self.assertEqual(view.canvasy(0), place, "also after a look at the earlier chat")
        self.ask("And at night?")
        self.assertEqual(view.canvasy(0), 0, "the next answer begins at its start")
        speaks()
        app.voice_start -= 290
        self.run_for(0.2)
        self.assertGreater(view.canvasy(0), 0, "and is followed again")
        app.wheel(-ui.common.STEP)
        self.assertTrue(app.words_view.moved)
        app.wav = clip(bytes(88200))
        gate, workers = threading.Event(), []

        def play(player):
            workers.append(threading.current_thread())
            gate.wait(20)

        with mock.patch.object(audio.Player, "run", play):
            app.playback()
            try:
                app.voice_start -= 290
                self.wait_for(lambda: workers and not app.words_view.more(), "following the replay to the end")
            finally:
                gate.set()
                for worker in workers:
                    worker.join(5)
                    self.assertFalse(worker.is_alive())
            self.wait_for(lambda: app.state == "done", "the end of the replay")

    def test_a_warning_stays_readable(self):
        app = self.app
        app.speech = True
        for skin in ("orbit", "contrast"):
            app.select_skin(skin)
            app.hermes_reply = lambda *_, **__: "The sky is blue because of the air. " * 14
            app.speech = False
            self.ask("Why is the sky blue?")
            app.speech, app.wav, app.was_muted = True, b"sound", True
            app._offer(["2026-12-17: My name is Ana"])
            size = app.cv.font(22)[1]
            for warning in (ui.layout.MUTED, ui.layout.NOT_SAVED):
                app.advise(warning)
                app.root.update()
                self.assertEqual(self.line(), warning)
                self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
                self.assertEqual(app.cv.itemcget(app.topline, "font").split()[-2], str(size), "in its full size")
                left, _, right, _ = app.cv.bbox(app.topline)
                for tag in ("hint0", "hint1", "hint2", "hint3"):
                    box = app.cv.bbox(tag)
                    self.assertTrue(not box or box[2] <= left or right <= box[0], f"{warning} and {tag}")
                self.assertIn("Close Esc", self.seen())
            app.read()
            self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal")
            app.stop_reading()
            app.clear()
            app.open_settings()
            app.config = dataclasses.replace(app.config, file=self.data / "config.toml")
            with mock.patch.object(ui.settings, "save_setting", side_effect=PermissionError):
                app.toggle_push()
            app.root.update()
            self.assertIn("could not be saved", self.line())
            self.assertEqual(app.cv.itemcget(app.topline, "state"), "normal", "in the settings too")
            self.assertEqual(app.cv.itemcget(app.topline, "font").split()[-2], str(size))
            app.close_settings()

    def test_the_window_can_have_any_size(self):
        app = self.app
        self.ask("What is Mars?")
        app.read()
        for width, height in ((1280, 800), (1184, 680), (960, 600)):
            app.root.geometry(f"{width}x{height}")
            self.wait_for(lambda: app.size == (width, height), "the new size")  # noqa: B023
            self.assertTrue(app.reading and app.focus is app.chat)
            left, top, right, bottom = app.cv.bbox(app.left.tag)
            self.assertTrue(0 < left < right < width and 0 < top < bottom < height)
        self.assertAlmostEqual((left + right) / 2, width / 2, delta=3, msg="in the middle")

    def test_text_has_the_size_it_asks_for(self):
        """Some desktops, a Steam Deck's too, can draw text larger than Tk asks for."""
        app = self.app
        self.assertAlmostEqual(app.cv.true, 1, delta=0.01)
        with mock.patch("orbitpat.scene.Font.metrics", return_value=1362 * 1.34):
            self.assertAlmostEqual(scene.true_size(app.root), 1 / 1.34)
        with mock.patch("orbitpat.scene.Font.actual", return_value="Other Sans"):
            self.assertEqual(scene.true_size(app.root), 1, "nothing is known about other fonts")

    def test_enter_holds_the_talk_button(self):
        app, calls = self.app, []
        app.left.action = lambda: calls.append("down")
        app.release = lambda: calls.append("up")
        for _ in range(3):  # The way a held key repeats.
            app.root.event_generate("<Return>")
            app.root.event_generate("<KeyRelease-Return>")
        self.assertEqual(calls, ["down"])
        self.wait_for(lambda: len(calls) > 1, "the release")
        self.assertEqual(calls, ["down", "up"])

    def press_keys(self, *names):
        for name in names:
            self.app.root.event_generate(f"<{name}>")
        self.app.root.update()

    def choose(self, title, value="", page="settings"):
        """Goes through the settings with the D-pad: to a row, and on to a value or with A. Returns the row."""
        app = self.app
        app.menu_button.action()
        self.assertEqual((app.page, app.row), ("settings", 0))
        if page == "advanced":
            self.press_keys(*["Down"] * (len(app.rows()) - 1))
            self.press("Return")
        self.assertEqual(app.page, page)
        while not app.rows()[app.row].title.startswith(title):
            before = app.row
            self.press_keys("Down")
            self.assertNotEqual(app.row, before, f"{title} is not on the page")
        row, tries = app.rows()[app.row], 9
        if value:
            while not app.rows()[app.row].value.startswith(value) and tries:
                self.press_keys("Right")
                tries -= 1
            self.assertTrue(tries, f"{title} has no {value}")
        else:
            self.press("Return")
        while app.page and page != "clear" and app.page != "clear":
            self.press("Escape")
        return row

    def clear_chat(self):
        self.choose("Clear chat")
        self.press_keys("Down")
        self.press("Return")

    def test_the_settings_have_everything_else(self):
        app = self.app
        self.choose("Test sound")
        self.assertTrue(app.checking)
        app.way_back()[1]()
        self.assertEqual((app.checking, app.page), (False, "settings"))
        self.press("Escape")
        app.sample_start = lambda: setattr(app, "example", True)
        self.choose("Hear an example")
        self.assertTrue(app.example)
        self.choose("Model", "Deep", "advanced")
        self.assertEqual(app.policy, "deep")
        self.choose("One question", "Quick", "advanced")
        self.assertEqual(app.mode, "quick")
        self.assertIn("ask one question", self.seen())
        self.assertTrue(self.choose("Model", page="advanced").off, "only a conversation has a choice")
        self.assertEqual(app.policy, "deep")
        self.choose("One question", "Off", "advanced")
        self.assertEqual(app.mode, "hermes")
        self.choose("Voice", "Joe")
        self.assertTrue(app.speech)
        self.choose("Voice", "Text only")
        self.assertFalse(app.speech)
        self.assertTrue(self.choose("Push to talk").off, "text only has no other way")
        self.assertFalse(app.push_to_talk)
        self.choose("Skin", "Paper")
        self.assertEqual(app.skin_name, "paper")

    def test_clear_chat_asks_once(self):
        app = self.app
        self.ask("What is the capital of China?")
        self.choose("Clear chat")
        self.assertEqual((app.page, app.row), ("clear", 0), "the first choice is the safe one")
        self.press("Return")
        self.assertEqual((app.page, app.rows()[app.row].title), ("settings", "Clear chat"))
        self.assertTrue(app.turns and app.history)
        self.press("Return")
        self.press("Escape")
        self.assertTrue(app.turns, "B does not delete it")
        self.press("Return")
        self.press_keys("Down")
        self.press("Return")
        self.assertEqual((app.page, app.turns, list(app.history), app.state), ("", [], [], "idle"))

    def test_the_dpad_moves_through_the_settings(self):
        app = self.app
        self.ask("What is Mars?")
        app.speech, app.response = True, ""
        self.press_keys("Up", "Right")
        self.press("Return")
        self.assertIn("orbit. Settings", self.seen())
        self.assertIn("Mic off", self.seen(), "the sign for the microphone stays")
        self.assertNotIn("Mars", self.seen())
        self.assertFalse(any(button.visible for button in app.cv.buttons))
        self.press_keys("Up")
        self.assertEqual(app.row, 0)
        self.press_keys("Left")
        self.assertFalse(app.speech, "left from the first voice leads to the last choice")
        self.press_keys("Right")
        self.assertTrue(app.speech)
        for page, last in (("settings", 9), ("advanced", 3)):
            self.assertEqual((app.page, len(app.rows())), (page, last + 1))
            for number in range(last + 1):
                row = app.rows()[number]
                self.assertEqual(app.row, number)
                self.assertIn(row.help[0], self.seen(), "what it does")
                self.assertEqual("Choose Change Back Esc" in self.seen(), bool(row.step), row.title)
                texts = [
                    app.cv.itemcget(item, "text")
                    for item in app.cv.find_withtag(f"row{number}")
                    if app.cv.type(item) == "text"
                ]
                self.assertEqual("Enter" in texts, bool(row.step or row.press), row.title)
                if number < last:
                    self.press_keys("Down")
            self.press_keys("Down")
            self.assertEqual(app.row, last)
            if page == "settings":
                self.press("Return")
        self.press("Escape")
        self.assertEqual((app.page, app.row), ("settings", 9))
        self.press("Escape")
        self.assertEqual((app.page, app.focus), ("", app.left))
        self.assertIn("Mars", self.seen(), "the conversation is where it was")

    def test_the_settings_work_with_the_pointer(self):
        app = self.app
        app.open_settings()
        app.root.update()

        def click(tag, part=0.5):
            left, top, right, bottom = app.cv.bbox(tag)
            self.assertGreaterEqual(min(right - left, bottom - top), 44, "large enough for a finger")
            x, y = round(left + (right - left) * part), (top + bottom) // 2
            app.cv.event_generate("<Motion>", x=x, y=y)
            app.cv.event_generate("<ButtonPress-1>", x=x, y=y)
            app.cv.event_generate("<ButtonRelease-1>", x=x, y=y)
            app.root.update()

        click("row1")
        self.assertEqual((app.row, app.skin_name), (1, "night"))
        click("back1")
        self.assertEqual(app.skin_name, "orbit")
        click("row3", 0.2)
        self.assertFalse(app.learning())
        app.wheel(70)
        self.assertEqual(app.row, 4)
        click("row9")
        self.assertEqual(app.page, "advanced")
        click("hint3")
        click("hint3")
        self.assertEqual(app.page, "")

    def test_full_screen_is_the_start_and_a_saved_choice(self):
        app, file = self.app, self.data / "config.toml"
        file.touch()
        self.assertTrue(app.fullscreen)
        self.reopen_with(Config(data_dir=self.data, vault=self.data / "vault", file=file))
        with mock.patch.object(self.app.root, "attributes") as ask:
            self.choose("Full screen")
        ask.assert_called_once_with("-fullscreen", False)
        self.assertEqual(file.read_text(), "fullscreen = false\n")
        with mock.patch.object(ui.app.tk.Tk, "attributes") as ask:
            self.reopen_with(dataclasses.replace(self.app.config, fullscreen=False))
        ask.assert_called_once_with("-fullscreen", False)

    def test_no_settings_while_orbit_is_busy(self):
        app = self.app
        for state in ("recording", "hearing", "thinking", "talking", "playing"):
            app.show(state, "", "")
            app.open_settings()
            self.assertEqual(app.page, "", state)
        app.show("idle", "", "")
        app.auto = True
        app.open_settings()
        self.assertEqual(app.page, "")
        app.auto = False

    def test_a_new_voice_says_the_answer_again(self):
        app, spoken = self.app, []
        app.voices = ["joe", "alba"]
        self.ask("What is Mars?")
        app.speak = spoken.append
        self.choose("Voice", "Text only")
        self.assertEqual(spoken, [])
        self.choose("Voice", "Alba")
        self.assertEqual(spoken, ["Changing voice"])
        self.choose("Voice", "Alba")
        self.assertEqual(len(spoken), 1, "nothing has changed")
        app.open_settings()
        app.select_voice("joe")
        app.open_settings("clear", 1)
        self.press("Return")
        self.assertEqual((len(spoken), app.turns), (1, []), "what was chosen last is what happens")

    def test_buttons_are_large_enough_to_touch(self):
        app = self.app
        app.wav = b"sound"
        self.ask("What is Mars?")
        app._offer(["2026-12-17: My name is Ana"])
        for button in app.cv.buttons:
            left, top, right, bottom = button.frame
            self.assertGreaterEqual(min(right - left, bottom - top) * app.cv.k, 44, button.text)

    def test_a_long_fact_stays_in_its_box(self):
        app = self.app
        self.ask("What is Mars?")
        app._offer(["2026-12-17: My sister " + "and her dog " * 20])
        app.update_view()
        boxes = [app.cv.box(item) for item in app.cv.find_withtag("words")]
        self.assertIn("…", app.cv.itemcget("help", "text"))
        self.assertGreater(min(left for left, *_ in boxes), 40)
        self.assertLess(max(right for _, _, right, _ in boxes), 1240)

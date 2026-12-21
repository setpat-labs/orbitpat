"""The saved conversation and its summary, without a window."""

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import processes
from orbitpat.config import Config
from orbitpat.transcript import RECENT, SUMMARY, WINDOW, Summariser, Transcript, Turn


def turn(i):
    return Turn(f"Question {i}", "Hermes", answer=f"Answer {i}", found="Note “Lockers”")


class TranscriptTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data/conversation.json"
        self.chat = Transcript(self.path)

    def fill(self, count):
        for i in range(count):
            self.chat.add(turn(i))
        self.chat.save()

    def test_a_misheard_exchange_can_be_taken_back(self):
        self.fill(WINDOW + 1)
        skipped, last, early = self.chat.skipped, self.chat.turns[-1], self.chat.turns[0]
        self.assertTrue(self.chat.remove(last))
        self.assertFalse(self.chat.remove(last) or self.chat.remove(turn(3)), "only the exchange itself, not its twin")
        self.assertEqual((self.chat.skipped, len(self.chat.turns)), (skipped, WINDOW))
        self.assertNotIn(last.words, [message["content"] for message in self.chat.messages("Why?")])
        self.assertTrue(self.chat.remove(early))
        self.assertEqual(self.chat.skipped, skipped - 1, "Hermes still gets the same exchanges")

    def test_everything_survives_a_restart(self):
        self.fill(6)
        self.chat.fold(self.chat.turns[0], "The user likes “Öl” & tea.")
        again = Transcript(self.path)
        self.assertEqual((again.turns, again.summary), (self.chat.turns, ["The user likes “Öl” & tea."]))
        self.assertEqual(again.turns[0], turn(1))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600, "nobody else on the device can read it")
        self.assertEqual(os.listdir(self.path.parent), [self.path.name])

    def test_map_sources_follow_retained_turns_without_restoring_a_display(self):
        self.fill(3)
        prompt, answer = self.chat.turns[1:]
        prompt.map_source, answer.map_source = ("prompt", "1"), ("model", "a" * 64)
        self.chat.remove(self.chat.turns[0])
        self.chat.save()
        data = json.loads(self.path.read_text())
        self.assertEqual(data["map_sources"], [[0, "prompt", "1"], [1, "model", "a" * 64]])
        for item in data["turns"]:
            Turn(**item)  # Older readers accept the unchanged per-turn schema.
        again = Transcript(self.path)
        self.assertTrue(all(not (t.last_map or t.mapped_places or t.lookup) for t in again.turns))
        again.fold(again.turns[0], "A prompt.")
        self.assertEqual(Transcript(self.path).turns[0].map_source, answer.map_source)
        for invalid in ([2, "prompt", "0"], [0, "prompt", "3"], [0, "model", "Italy"], [0, "unknown", "0"]):
            self.path.write_text(json.dumps(dict(data, map_sources=[invalid])))
            self.assertFalse(Transcript(self.path).turns)

    def test_a_damaged_file_is_ignored_and_replaced(self):
        self.fill(1)
        whole = self.path.read_bytes()
        good = json.loads(whole)["turns"][0]
        damaged = [b"", whole[:-20], b"\xff\xfe", b"[]", b"null", b"{}", b"[" * 100000]
        damaged += [
            json.dumps(data).encode()
            for data in (
                {"summary": None, "turns": []},
                {"summary": [1], "turns": [good]},
                {"summary": [], "turns": "no"},
                {"summary": [], "turns": [{**good, "answer": None}]},
                {"summary": [], "turns": [{**good, "other": 1}]},
            )
        ]
        for data in damaged:
            with self.subTest(data[:60]):
                self.path.write_bytes(data)
                chat = Transcript(self.path)
                self.assertEqual((chat.turns, chat.summary, chat.messages("Remember?")), ([], [], []))
                chat.add(turn(7))
                chat.save()
                self.assertEqual(Transcript(self.path).turns, [turn(7)])

    def test_a_file_without_a_summary_is_fine(self):
        self.fill(1)
        self.path.write_text(json.dumps({"turns": json.loads(self.path.read_text())["turns"]}))
        self.assertEqual(Transcript(self.path).turns, [turn(0)])

    def test_a_crash_while_saving_keeps_the_old_file(self):
        self.fill(1)
        self.chat.add(turn(1))
        with mock.patch("orbitpat.transcript.json.dump", side_effect=OSError("disk full")):
            self.chat.save()
        self.assertTrue(self.chat.failed)
        self.assertEqual(Transcript(self.path).turns, [turn(0)])
        self.chat.clear()
        self.assertEqual(os.listdir(self.path.parent), [], "the half-written copy is deleted too")
        self.chat.clear()

    def test_hermes_gets_the_summary_and_what_came_after(self):
        self.fill(RECENT + 1)
        oldest = self.chat.turns[0]
        self.chat.fold(oldest, "The user has a dog named Biscuit.")
        self.chat.fold(oldest, "Twice.")
        messages = self.chat.messages("What is seven times eight?")
        self.assertEqual(messages[2:], [*self.chat.history()])
        self.assertTrue(messages[1]["content"].endswith("a dog named Biscuit."))
        self.assertEqual([m["content"] for m in messages[2:4]], ["Question 1", "Answer 1"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"] * (1 + RECENT))

    def test_only_questions_about_the_past_get_a_reminder(self):
        self.fill(2)
        for words in ("What were we talking about yesterday?", "Do you remember my dog?", "What is Mars?"):
            self.assertEqual(len(self.chat.messages(words)), 4, "a new conversation has no past")
            again = Transcript(self.path).messages(words)
            self.assertEqual(len(again), 4 if "Mars" in words else 6)
        reminder = Transcript(self.path).messages("What did I tell you?")[-1]["content"]
        self.assertIn("Yes, I remember", reminder)
        self.assertIn("Question 0 Question 1", reminder)

    def test_the_beginning_rarely_changes(self):
        """What llama.cpp has read before costs no time, as long as everything before it is the same."""
        changes, before = 0, []
        for i in range(34):
            self.chat.add(turn(i))
            now = self.chat.messages("What is Mars?")
            changes += now[: len(before)] != before
            self.assertTrue(RECENT <= len(now) / 2 <= WINDOW or i < RECENT)
            self.assertEqual(now[-1]["content"], f"Answer {i}")
            before = now
        self.assertLessEqual(changes, 4)

    def test_the_summary_stays_short_and_drops_the_oldest(self):
        self.fill(30)
        for i in range(30):
            self.chat.fold(self.chat.turns[0], f"Sentence {i} " + "word " * 100)
            self.assertLessEqual(len(" ".join(self.chat.summary)), SUMMARY)
        self.assertTrue(self.chat.summary[-1].startswith("Sentence 29"))

    def test_exchanges_do_not_pile_up_without_a_model(self):
        self.fill(200)
        self.assertEqual(self.chat.turns[-1], turn(199))
        self.assertLess(len(self.chat.turns), 50)


# Stands in for the sandboxed Quick model.
MODEL = """
import json, sys
request = json.loads(sys.stdin.readline())
print(json.dumps({"answer": " The  user: " + request["question"].split("\\n\\n")[0]}))
"""


class SummariserTest(unittest.TestCase):
    def setUp(self):
        processes.closing.clear()
        self.summariser = Summariser(Config(data_dir=Path("/nowhere")))
        self.summariser.llama.command = lambda slot: [sys.executable, "-c", MODEL]

    def test_it_runs_on_the_processor_and_leaves_hermes_loaded(self):
        self.assertFalse(self.summariser.ready())
        self.assertFalse(self.summariser.llama.config.gpu)
        with mock.patch("orbitpat.warm.WarmModel.loaded", "Hermes"):
            self.assertEqual(
                self.summariser.ask(turn(1), self.summariser.start()), "The user: User: Question 1 Assistant: Answer 1"
            )
            refused = Turn("I have 600 dollars.", "Hermes", answer="I’m sorry, I can’t manage budgets.")
            summary = self.summariser.ask(refused, self.summariser.start())
            self.assertEqual(summary, "The user: User: I have 600 dollars.", "a refusal is not worth remembering")
            self.assertEqual(self.summariser.llama.loaded, "Hermes")
        self.assertFalse(processes.children)

    def test_it_can_be_stopped_at_any_time(self):
        self.summariser.llama.command = lambda slot: [sys.executable, "-c", "import time; time.sleep(60)"]
        stopped = self.summariser.start()
        self.summariser.stop()
        with self.assertRaises(RuntimeError):
            self.summariser.ask(turn(1), stopped)  # It was stopped before the process existed.
        stopped, errors = self.summariser.start(), []

        def ask():
            try:
                self.summariser.ask(turn(1), stopped)
            except RuntimeError as error:
                errors.append(error)

        before, thread = self.summariser.process, threading.Thread(target=ask)
        thread.start()
        while self.summariser.process is before:
            self.assertTrue(thread.is_alive())
        self.summariser.stop()
        thread.join(20)
        self.assertEqual(len(errors), 1)
        self.assertFalse(processes.children)

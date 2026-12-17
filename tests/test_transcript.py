"""The saved conversation, without a window."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat.transcript import Transcript, Turn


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

    def test_everything_survives_a_restart(self):
        self.fill(6)
        again = Transcript(self.path)
        self.assertEqual(again.turns, [turn(i) for i in range(6)])
        self.assertEqual(len(again.history()), 8, "Hermes gets the last four")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600, "nobody else on the device can read it")
        self.assertEqual(os.listdir(self.path.parent), [self.path.name])

    def test_a_damaged_file_is_ignored_and_replaced(self):
        self.fill(1)
        whole = self.path.read_bytes()
        good = json.loads(whole)["turns"][0]
        damaged = [b"", whole[:-20], b"\xff\xfe", b"[]", b"null", b"{}", b"[" * 100000]
        damaged += [
            json.dumps(data).encode()
            for data in (
                {"turns": "no"},
                {"turns": [{**good, "answer": None}]},
                {"turns": [{**good, "other": 1}]},
            )
        ]
        for data in damaged:
            with self.subTest(data[:60]):
                self.path.write_bytes(data)
                chat = Transcript(self.path)
                self.assertEqual((chat.turns, chat.messages("Remember?")), ([], []))
                chat.add(turn(7))
                chat.save()
                self.assertEqual(Transcript(self.path).turns, [turn(7)])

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

    def test_only_questions_about_the_past_get_a_reminder(self):
        self.fill(2)
        for words in ("What were we talking about yesterday?", "Do you remember my dog?", "What is Mars?"):
            self.assertEqual(len(self.chat.messages(words)), 4, "a new conversation has no past")
            again = Transcript(self.path).messages(words)
            self.assertEqual(len(again), 4 if "Mars" in words else 6)
        reminder = Transcript(self.path).messages("What did I tell you?")[-1]["content"]
        self.assertIn("Yes, I remember", reminder)
        self.assertIn("Question 0 Question 1", reminder)

    def test_exchanges_do_not_pile_up_without_a_model(self):
        self.fill(200)
        self.assertEqual(self.chat.turns[-1], turn(199))
        self.assertLess(len(self.chat.turns), 50)

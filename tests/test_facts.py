"""Facts about the user: what counts as one, how the note stores them, and how to take them back."""

import json
import os
import sqlite3
import subprocess as sp
import threading
import time
import unittest
from unittest import mock

from orbitpat import config, processes
from orbitpat.config import Config
from orbitpat.notes import FOLDER, Notes, facts, worker

from .test_notes import VaultFixture
from .test_sandbox import bubblewrap_works

HEAD = "---\ncreated: 2026-12-17\ntags: [orbitpat]\n---\n\n"


class FilterTest(unittest.TestCase):
    def test_statements_are_the_users_own_words(self):
        for words, found in (
            ("Hi Orbit, my name is Ana and I live in Ghent.", ["My name is Ana", "I live in Ghent"]),
            ("I’m vegetarian. What can I cook tonight?", ["I'm vegetarian"]),
            ("I have two kids, Emma and Noah.", ["I have two kids, Emma and Noah"]),
            ("We are getting married this summer.", ["We are getting married this summer"]),
        ):
            self.assertEqual(facts.statements(words), found)

    def test_questions_and_requests_give_nothing(self):
        for words in (
            "What is my name?",
            "what is my name",
            "Is my sister older than me?",
            "And where do I live?",
            "Tell me about my town.",
            "I want to know how tall Mount Everest is.",
            "If I were a pilot, I would fly to Rome.",
            "Forget that I'm vegetarian.",
        ):
            self.assertEqual(facts.statements(words), [], words)

    def test_wikipedia_and_talk_about_the_answer_give_nothing(self):
        for words in (
            "Lisbon is the capital of Portugal. It lies on the Tagus.",
            "The Steam Deck was released in February 2022.",
            "I read that Lisbon is the capital of Portugal.",
            "I think that's wrong.",
            "I like your answer.",
            "I just had lunch.",
        ):
            self.assertEqual(facts.statements(words), [], words)

    def test_known_facts_are_not_repeated(self):
        lines = ["2026-12-17: My name is Ana Lopes", "I like tea", "2026-12-17: I do not like coffee"]
        self.assertEqual(facts.new(["I'm Ana", "We like tea.", "I don't like coffee"], lines), [])
        fresh = ["I like coffee", "I don't like tea", "I have a dog"]
        self.assertEqual(facts.new([*fresh, "I have a dog"], lines), fresh)


class RequestTest(unittest.TestCase):
    def test_what_is_asked(self):
        for words, asked in (
            ("What do you know about me?", ("tell", "")),
            ("Tell me what you remember about me.", ("tell", "")),
            ("Forget that.", ("forget", "")),
            ("Please forget the last fact", ("forget", "")),
            ("Forget that I'm vegetarian.", ("forget", "I'm vegetarian")),
            ("Can you forget my sister?", ("forget", "my sister")),
            ("What do you know about Mars?", None),
            ("Don't forget my sister.", None),
            ("Forget it.", None),
            ("Forget that, what is the moon?", None),
            ("Forget Mars, tell me about Venus.", None),
            ("Forget what I said about Mars.", None),
        ):
            self.assertEqual(facts.request(words), asked, words)

    def test_which_line_to_forget(self):
        lines = ["2026-12-16: I have a dog", "2026-12-17: My dogs are called Rex and Bo", "I like tea"]
        self.assertEqual(facts.matching(lines, ""), lines[1], "lines without a date were written by hand")
        self.assertEqual(facts.matching(lines, "my dog"), lines[1])
        self.assertEqual(facts.matching(lines, "that I like tea"), lines[2])
        self.assertEqual(facts.matching(lines, "I don't like tea"), "")
        self.assertEqual(facts.matching([], ""), "")

    def test_spoken_answers(self):
        self.assertEqual(facts.spoken("2026-12-17: My name is Ana"), "your name is Ana")
        self.assertEqual(facts.spoken("I was born in Rome and I'm 30"), "you were born in Rome and you're 30")
        self.assertIn("do not know anything", facts.told([]))
        self.assertEqual(facts.told(["2026-12-17: I like tea", "I ski"]), "You told me: you like tea; you ski.")
        many = facts.told([f"2026-12-17: My friend number {i} is called Robin" for i in range(30)])
        self.assertLessEqual(len(many), 250, "the window cuts longer answers")
        self.assertIn("number 29", many)
        self.assertRegex(many, r"has \d+ more")


class NoteTest(VaultFixture):
    def test_format_and_removal(self):
        db = sqlite3.connect(self.home / "index.db")
        self.addCleanup(db.close)
        index = worker.Index(str(self.vault), FOLDER, db)
        (self.vault / FOLDER).mkdir()
        self.assertEqual(index.read("About me"), ([], {}))
        index.drop("About me", ["nothing"])
        self.assertEqual(list((self.vault / FOLDER).iterdir()), [], "there is no note yet")
        index.append("About me", "2026-12-17", "- 2026-12-17: My name is Ana\n- 2026-12-17: I like tea\n")
        path = self.vault / FOLDER / "About me.md"
        self.assertEqual(path.read_text(), HEAD + "- 2026-12-17: My name is Ana\n- 2026-12-17: I like tea\n")
        self.assertEqual(index.find("What is my name?")[0]["title"], "About me")
        # Edited in Obsidian: the tags became a list, and there is a heading and a line of the user's own.
        head = "---\ntags:\n  - orbitpat\n---\n# Me\r\n* I ski\n"
        path.write_bytes((head + "- 2026-12-17: My name is Ana\n- 2026-12-17: I like tea\nThe end").encode())
        path.chmod(0o640)
        entries = list(index.read("About me")[1].values())
        self.assertEqual(entries, ["I ski", "2026-12-17: My name is Ana", "2026-12-17: I like tea"])
        index.drop("About me", ["2026-12-17: My name is Ana", "not there"])
        self.assertEqual(path.read_bytes().decode(), head + "- 2026-12-17: I like tea\nThe end")
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(index.find("What is my name?"), [], "the index forgets it too")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["About me.md"])

    def test_in_the_sandbox(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap does not work here, but REQUIRE_SANDBOX is set")
            self.skipTest("bubblewrap cannot create namespaces here")
        notes = Notes(Config(data_dir=self.home / "data", vault=self.vault))
        self.addCleanup(notes.stop)
        self.assertEqual(notes.facts(), [])
        today = time.strftime("%Y-%m-%d")
        lines = notes.learn(["My name is Ana", "I like tea"])
        self.assertEqual(lines, [f"{today}: My name is Ana", f"{today}: I like tea"])
        self.assertEqual(notes.learn(["I'm Ana", "We like tea"]), [], "known already")
        self.assertEqual([s.title for s in notes.find("What is my name?")], ["About me"])
        self.assertEqual(notes.unknown(["My name is Ana", "I ski", "I ski"]), ["I ski"])
        notes.unlearn(lines[:1])
        self.assertEqual(notes.facts(), lines[1:])
        notes.on = False
        self.assertEqual(notes.learn(["I ski"]), [])


class PickerTest(VaultFixture):
    def setUp(self):
        super().setUp()
        self.picker = facts.Picker(Config(data_dir=self.home, gpu_layers=99))

    def test_needs_the_model(self):
        self.assertFalse(self.picker.ready())
        for name in ("llama/llama-server", "llama-vulkan/llama-server", f"models/{facts.SLOT}.gguf"):
            (self.home / name).parent.mkdir()
            (self.home / name).touch()
        self.assertTrue(self.picker.ready())
        with mock.patch.object(config, "vulkan_ready", return_value=True):
            command = self.picker.model.command(facts.SLOT)
        self.assertEqual(command[-1], "0", "not on the graphics chip, where the model of Hermes is")

    def test_keeps_only_what_the_model_is_sure_of(self):
        chances = ({"KE": 0.9, " keep": 0.08, "DROP": 0.01}, {"KEEP": 0.7, "DROP": 0.3}, {"My": 0.9}, {"KEEP": 0.5})
        replies = b"".join(json.dumps({"answer": "KEEP", "first": first}).encode() + b"\n" for first in chances)
        with (
            mock.patch.object(self.picker.model, "command", return_value=["model"]),
            mock.patch.object(processes, "run", return_value=replies) as run,
        ):
            statements = ["My name is Ana", "I'm cold", "I like the moon", "I ski"]
            self.assertEqual(self.picker.pick(statements, None), (["My name is Ana", "I ski"], 4))
            self.assertEqual(len(run.call_args[0][1].splitlines()), 4)
            # Stopped in the middle of the second answer.
            run.side_effect = sp.TimeoutExpired("model", 0, replies[: replies.index(b"\n") + 5])
            self.assertEqual(self.picker.pick(statements, None), (["My name is Ana"], 1))
            run.side_effect = sp.TimeoutExpired("model", 0)
            self.assertEqual(self.picker.pick(statements, None), ([], 0))

    def test_stops_at_once(self):
        stop = threading.Event()
        threading.Timer(0.2, stop.set).start()
        began = time.monotonic()
        with self.assertRaises(sp.TimeoutExpired) as stopped:
            processes.run(["sh", "-c", "echo first; exec sleep 30"], timeout=30, stop=stop)
        self.assertEqual(stopped.exception.output, b"first\n", "what it said until then")
        self.assertLess(time.monotonic() - began, 5)
        slow = ["sh", "-c", "sleep 0.3; cat"]
        self.assertEqual(processes.run(slow, b"text", stop=threading.Event()), b"text")

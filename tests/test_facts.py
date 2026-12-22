"""Facts about the user: what counts as one, how the note stores them, and how to take them back."""

import json
import os
import sqlite3
import sys
import threading
import time
import unittest
from unittest import mock

from orbitpat import config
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
            "Translate this to French. My name is Peter and I live in London.",
            "My name is Peter. Can you translate that to French?",
            "Play a pirate. My name is Jack.",
            "I want you to act as a pirate. My name is Jack.",
            "You are a pirate now. My name is Jack.",
            "Please rephrase: we are moving to Oslo in March.",
            "Correct this sentence: I has two dog.",
            "Anna told me I should quit my job.",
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
        self.assertEqual(facts.about_user(["2026-12-17 09:00 call Ana", "2026-12-17 09:01 I ski"])[0][-5:], "I ski")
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
        for lines, thing, gone, maybe in (
            # What the thing names, never the opposite and nobody else's.
            (["I like coffee", "I don't like coffee"], "I like coffee", [0], []),
            (["I like coffee", "I don't like coffee"], "I do not like coffee", [1], []),
            (["I don't like coffee"], "I like coffee", [], []),
            (["I live in Ghent", "My sister lives in Ghent"], "I live in Ghent", [0], []),
            (["My sister lives in Ghent"], "I live in Ghent", [], [0]),
            (["I have a son who has a dog"], "I have a dog", [], [0]),
            (["My name is Ana", "My dog's name is Rex"], "my name", [0], []),
            (["My dog's name is Rex"], "my name", [], [0]),
            # Part of a sentence is enough when it can only mean one of them.
            (["My sister Laura lives in Ghent", "I ski"], "my sister", [0], []),
            (["I have a dog", "The dog is called Rex"], "the dog", [], [0, 1]),
            (["the gate code is 7", "I ski"], "the gate code", [0], []),
            (["I am allergic to nuts", "I am allergic to cats"], "I am allergic", [], [0, 1]),
            (["I'm vegetarian", "I am a vegetarian"], "I'm vegetarian", [0, 1], []),
            (["I was a nurse"], "I am a nurse", [], [0]),
            ([], "my dog", [], []),
        ):
            lines = [f"2026-12-17: {line}" for line in lines]
            with self.subTest(lines=lines, thing=thing):
                self.assertEqual(facts.choose(lines, thing), ([lines[i] for i in gone], [lines[i] for i in maybe]))

    def test_a_capitalized_word_need_not_be_a_persons_name(self):
        for subject, compound in (
            ("address", "Address Book is downstairs"),
            ("home", "Home Office is upstairs"),
            ("cat", "Cat Carrier is blue"),
            ("phone", "Phone Charger was on the desk"),
            ("office", "Office Door has a keypad"),
            ("family", "Family Tree lives in an album"),
            ("sister", "Sister City is near Bath"),
            ("sister", "Sister Company is 20 years old"),
            ("partner", "partner organization was born in Oslo"),
        ):
            for text in (compound, compound.lower(), compound.swapcase()):
                line = "My " + text
                self.assertEqual(facts.choose([line], "my " + subject), ([], [line]))
                self.assertEqual(facts.choose([line], line.lower()), ([line], []))
        names = ["My brother Robin lives in Bath", "My brother Lee lives in York"]
        self.assertEqual(facts.choose(names[:1], "my brother"), (names[:1], []))
        self.assertEqual(facts.choose([names[0].lower()], "my brother"), ([names[0].lower()], []))
        self.assertEqual(facts.choose(names, "my brother"), ([], names))
        self.assertEqual(facts.choose(names, names[1]), ([names[1]], []))

    def test_forget_preserves_identifiers_qualifiers_and_direction(self):
        for other, target in (
            ("My parking space is A-12", "My parking space is 12"),
            ("I teach C#", "I teach C++"),
            ("My badge is A 12", "My badge is 12"),
            ("I am A BKD", "I'm BKD"),
            ("I'm An XYZ", "I am XYZ"),
            ("I am A POSITIVE", "I am POSITIVE"),
            ("I'm an engineer", "I'm engineer"),
            ("I use R&D", "I use RD"),
            ("I use Q.7", "I use Q7"),
            ("My key is Z/8", "My key is Z-8"),
            ("I leave on 2026-03-04", "I leave on 2026-04-03"),
            ("I moved from Rome to Paris", "I moved from Paris to Rome"),
            ("I like tea tree oil", "I like tea"),
        ):
            with self.subTest(target=target):
                self.assertNotEqual(facts.statement_key(other), facts.statement_key(target))
                for first, second in ((other, target), (target, other)):
                    self.assertFalse(facts.choose([first], second)[0])
                    self.assertEqual(facts.choose([first, second], second)[0], [second])
                    self.assertEqual(facts.new([second], [first]), [second])
        self.assertEqual(facts.statement_key("I am an engineer"), facts.statement_key("I'm an engineer."))
        self.assertEqual(facts.statement_key("I am a nurse"), facts.statement_key("I'm a nurse."))
        self.assertNotEqual(facts.statement_key("2026-03-04 trip"), facts.statement_key("trip"))
        self.assertEqual(facts.choose(["i LIKE tea."], "I like tea"), (["i LIKE tea."], []))

    def test_daily_notes_count_when_they_are_about_the_user(self):
        lines = ["2026-12-16 14:32 I am vegetarian", "2026-12-17 09:00 call Ana", "2026-12-17: I ski"]
        self.assertEqual(facts.told(lines), "You told me: you are vegetarian; you ski.")
        self.assertEqual(facts.choose(lines, "I'm a vegetarian")[0], lines[:1])
        self.assertEqual(facts.forgotten(lines[:1]), "I forgot that you are vegetarian.")
        self.assertEqual(facts.forgotten(lines[1:2]), "I removed this from your notes: call Ana.")
        self.assertEqual([facts.day(line) for line in [*lines, "I ski"]], ["2026-12-16", *["2026-12-17"] * 2, ""])
        self.assertLessEqual(len(facts.which([f"2026-12-17: I like {'long ' * 30}words"] * 5)), 250)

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
        self.assertCountEqual([p.name for p in path.parent.iterdir()], ["About me.md", ".orbitpat-empty"])
        self.assertEqual(path.with_name(".orbitpat-empty").read_bytes(), b"")

    def test_an_edit_during_the_removal_is_kept(self):
        db = sqlite3.connect(self.home / "index.db")
        self.addCleanup(db.close)
        index = worker.Index(str(self.vault), FOLDER, db)
        path = self.write(f"{FOLDER}/About me.md", "- I ski\n- I like tea\n")
        sync, edits = os.fsync, ["- I ski\n- I like tea\n- I swim\n"]

        def edit(handle):  # Obsidian saves while the copy is written.
            sync(handle)
            if edits:
                path.write_text(edits.pop())

        with mock.patch.object(worker.os, "fsync", edit):
            index.drop("About me", ["I ski"])
        self.assertEqual(path.read_text(), "- I like tea\n- I swim\n")
        with mock.patch.object(worker.os, "fsync", lambda handle: path.write_text(path.read_text() + "more\n")):
            self.assertRaises(OSError, index.drop, "About me", ["I swim"])
        self.assertIn("- I swim\n", path.read_text())
        self.assertCountEqual([p.name for p in path.parent.iterdir()], ["About me.md", ".orbitpat-empty"])
        self.assertEqual(path.with_name(".orbitpat-empty").read_bytes(), b"")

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
        self.assertEqual(notes.find("What is my name?"), [])
        notes.save("that I am  vegetarian")
        self.write(f"{FOLDER}/2026-01-02.md", "- 10:00 my locker is 42\n- not saved by Orbitpat\n")
        found = ["2026-01-02 10:00 my locker is 42", lines[1], notes.saved]
        self.assertEqual(notes.facts(), found, "oldest first")
        notes.unlearn([found[0], found[2]])
        self.assertEqual(notes.facts(), lines[1:])
        self.assertEqual((self.vault / FOLDER / "2026-01-02.md").read_text(), "- not saved by Orbitpat\n")
        notes.on = False
        self.assertEqual(notes.learn(["I ski"]), [])


class PickerTest(VaultFixture):
    def setUp(self):
        super().setUp()
        (self.home / ".architecture").write_text(config.architecture() + "\n")
        self.picker = facts.Picker(Config(data_dir=self.home, gpu_layers=99))

    def test_needs_the_model(self):
        self.assertFalse(self.picker.ready())
        for name in ("llama/llama-server", "llama-vulkan/llama-server", f"models/{facts.SLOT}.gguf"):
            (self.home / name).parent.mkdir()
            (self.home / name).touch()
        self.assertTrue(self.picker.ready())
        with mock.patch.object(config, "vulkan_ready", return_value=True):
            command = self.picker.llama.command(facts.SLOT)
        self.assertEqual(command[-1], "0", "not on the graphics chip, where the model of Hermes is")

    def test_keeps_only_what_the_model_is_sure_of(self):
        chances = ({"KE": 0.9, " keep": 0.08, "DROP": 0.01}, {"KEEP": 0.7, "DROP": 0.3}, {"My": 0.9}, {"KEEP": 0.5})
        replies = b"".join(
            b'{"part": "KEEP"}\n' + json.dumps({"answer": "KEEP", "first": first}).encode() + b"\n" for first in chances
        )
        statements = ["My name is Ana", "I'm cold", "I like the moon", "I ski"]
        with mock.patch.object(self.picker, "run", return_value=replies) as run:
            self.assertEqual(self.picker.pick(statements, self.picker.start()), (["My name is Ana", "I ski"], 4))
        self.assertEqual([message["question"] for message in run.call_args[0][0]], statements)

    def test_stopping_keeps_what_was_found(self):
        reply = json.dumps({"answer": "KEEP", "first": {"KEEP": 1.0}})
        script = f"import time; print({reply!r}, flush=True); print('half', end='', flush=True); time.sleep(60)"
        stopped, began = self.picker.start(), time.monotonic()
        threading.Timer(0.7, self.picker.stop).start()
        with mock.patch.object(self.picker.llama, "command", return_value=[sys.executable, "-c", script]):
            self.assertEqual(self.picker.pick(["My name is Ana", "I ski"], stopped), (["My name is Ana"], 1))
            self.assertLess(time.monotonic() - began, 30)
        with mock.patch.object(self.picker.llama, "command", return_value=["false"]):
            self.assertRaises(RuntimeError, self.picker.pick, ["I ski"], self.picker.start())

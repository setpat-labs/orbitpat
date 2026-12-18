"""Facts about the user: how the note stores them, how to ask for them, and how to take them back."""

import os
import sqlite3
import unittest
from unittest import mock

from orbitpat.config import Config
from orbitpat.notes import FOLDER, Notes, facts, worker

from .test_notes import VaultFixture
from .test_sandbox import bubblewrap_works

HEAD = "---\ncreated: 2026-12-17\ntags: [orbitpat]\n---\n\n"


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
        self.assertEqual([p.name for p in path.parent.iterdir()], ["About me.md"])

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
        self.assertEqual([p.name for p in path.parent.iterdir()], ["About me.md"])

    def test_in_the_sandbox(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap does not work here, but REQUIRE_SANDBOX is set")
            self.skipTest("bubblewrap cannot create namespaces here")
        notes = Notes(Config(data_dir=self.home / "data", vault=self.vault))
        self.addCleanup(notes.stop)
        self.assertEqual(notes.facts(), [])
        lines = ["2026-12-17: My name is Ana", "2026-12-17: I like tea"]
        self.write(f"{FOLDER}/About me.md", HEAD + "".join(f"- {line}\n" for line in lines))
        self.assertEqual(notes.facts(), lines)
        self.assertEqual([s.title for s in notes.find("What is my name?")], ["About me"])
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

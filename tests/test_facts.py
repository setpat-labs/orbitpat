"""Facts about the user: how the note stores them, how to ask for them, and how to take them back."""

import os
import sqlite3
import unittest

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
        lines = ["2026-12-17: My name is Ana", "2026-12-17: I like tea"]
        self.write(f"{FOLDER}/About me.md", HEAD + "".join(f"- {line}\n" for line in lines))
        self.assertEqual(notes.facts(), lines)
        self.assertEqual([s.title for s in notes.find("What is my name?")], ["About me"])
        notes.unlearn(lines[:1])
        self.assertEqual(notes.facts(), lines[1:])
        self.assertEqual(notes.find("What is my name?"), [])

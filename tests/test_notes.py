"""The index of the notes vault."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from orbitpat.notes import worker

FOLDER = "Orbitpat"


class VaultFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.vault = self.home / "My vault"
        self.vault.mkdir()

    def write(self, name, text):
        path = self.vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class IndexTest(VaultFixture):
    def open(self):
        db = sqlite3.connect(self.home / "index.db")
        self.addCleanup(db.close)
        return worker.Index(str(self.vault), FOLDER, db)

    def titles(self, index, words):
        list(index.scan())
        return [found["title"] for found in index.find(words)]

    def test_finds_the_right_piece(self):
        filler = "\n\n".join(f"Paragraph {i} about nothing in particular." for i in range(40))
        self.write("Trips/Lisbon.md", f"# Plan\n{filler}\n## Hotel\nWe stay at [[Casa Azul]] near the river.\n")
        self.write("Boat.md", "---\ncreated: 2026-01-01\ntags: [sailing, summer]\n---\nThe mooring is number twelve.\n")
        self.write(".obsidian/hotel.md", "hotel hotel hotel")
        index = self.open()
        list(index.scan())
        (found,) = index.find("Which hotel do we stay at in Lisbon?")
        self.assertEqual(found, {"title": "Lisbon", "text": "Hotel\nWe stay at [[Casa Azul]] near the river."})
        self.assertEqual(self.titles(index, "Anything about sailing?"), ["Boat"], "tags count")
        self.assertEqual(self.titles(index, "Who wrote the opera about Egypt with elephants?"), [])
        self.assertEqual(self.titles(index, 'What is "the" AND * ( NEAR?'), [])

    def test_follows_changes(self):
        note = self.write("Car.md", "The car is parked on level three.")
        index = self.open()
        self.assertEqual(self.titles(index, "Where did I park the car?"), ["Car"])
        self.assertEqual(index.changes, 1)
        self.assertEqual(self.titles(self.open(), "Where did I park the car?"), ["Car"])
        self.write("Car.md", "The bicycle has a blue lock with four digits.")
        self.assertEqual(self.titles(index, "Where is it parked?"), [])
        self.assertEqual(self.titles(index, "bicycle lock"), ["Car"])
        list(index.scan())
        self.assertEqual(index.changes, 2, "an unchanged note is not read again")
        note.unlink()
        self.assertEqual(self.titles(index, "bicycle lock"), [])

    def test_another_vault_replaces_the_index(self):
        self.write("Car.md", "The car is on level three.")
        self.titles(self.open(), "car")
        self.vault = self.home / "Other"
        self.vault.mkdir()
        self.assertEqual(self.open().find("car"), [])

    def test_saving_appends_to_the_daily_note(self):
        index = self.open()
        (self.vault / FOLDER).mkdir()
        index.save("my locker is\n42", "2026-12-17", "14:32")
        path = self.vault / FOLDER / "2026-12-17.md"
        start = "---\ncreated: 2026-12-17\ntags: [orbitpat]\n---\n\n- 14:32 my locker is 42\n"
        self.assertEqual(path.read_text(), start)
        path.write_text(start + "Added by hand")
        index.save("the gate code is 7", "2026-12-17", "15:00")
        self.assertEqual(path.read_text(), start + "Added by hand\n- 15:00 the gate code is 7\n")
        self.assertIn("gate code is 7", index.find("What is the gate code?")[0]["text"])

    def test_saving_does_not_follow_links(self):
        (self.vault / FOLDER).mkdir()
        target = self.write("Mine.md", "untouched")
        (self.vault / FOLDER / "2026-12-17.md").symlink_to(target)
        with self.assertRaises(OSError):
            self.open().save("text", "2026-12-17", "14:32")
        self.assertEqual(target.read_text(), "untouched")

    def test_a_damaged_index_is_removed(self):
        database = self.home / "index.db"
        database.write_bytes(b"not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            worker.main(str(self.vault), FOLDER, str(database))
        self.assertFalse(database.exists())

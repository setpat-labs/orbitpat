"""The notes vault: what counts as a note, the index, and the sandboxed program that owns it."""

import contextlib
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import context, processes
from orbitpat.config import Config
from orbitpat.notes import FOLDER, NoteChanged, Notes, Unconfirmed, note_in, worker

from .test_sandbox import bubblewrap_works


class PhraseTest(unittest.TestCase):
    def test_requests_to_save(self):
        for words, text in (
            ("Remember that my locker is 42.", "my locker is 42."),
            ("Please remember to buy milk", "buy milk"),
            ("Take a note: call Ana", "call Ana"),
            ("Note the gate code is 7", "the gate code is 7"),
            ("Can you remember that I am Ana?", "I am Ana"),
        ):
            self.assertEqual(note_in(words), text)

    def test_questions_are_not_notes(self):
        for words in (
            "Remember my name?",
            "Do you remember that I like tea?",
            "Remember what I said",
            "Notebooks are useful",
            "What is a note?",
            "Remember",
        ):
            self.assertEqual(note_in(words), "", words)


class ContextTest(unittest.TestCase):
    def test_prompt_names_the_source_and_survives_a_broken_one(self):
        def broken(words):
            raise OSError("gone")

        snippets = context.gather([broken, lambda words: [context.Snippet("Note", "Lockers", "It is 42.")]], "Which?")
        text = context.prompt("Which?", snippets)
        self.assertIn("[Note “Lockers”]\nIt is 42.", text)
        self.assertTrue(text.endswith("Question: Which?"))
        self.assertEqual(context.prompt("Which?", []), "Which?")


class VaultFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.vault = self.home / "My vault"
        self.vault.mkdir()
        processes.closing.clear()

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

    def test_a_truncated_note_cannot_establish_a_complete_negative(self):
        index = self.open()
        for text in ("Water.\n" * 40000, "# A\nWater.\n" * (worker.PIECES + 1)):
            self.write("Long.md", text + "The telescope is on the shelf.")
            for _ in range(2):
                scan = index.scan()
                with self.assertRaises(StopIteration) as finished:
                    while True:
                        next(scan)
                self.assertFalse(finished.exception.value)
                self.assertFalse(index.find("telescope"))

    def test_first_search_scans_again_if_the_folder_was_already_listed(self):
        index = self.open()
        events = iter((False, True, True))

        def select(*args):
            if not next(events):
                return [], [], []
            return [0], [], []

        def read(*args):
            if not (self.vault / "Equipment.md").exists():
                self.write("Equipment.md", "The telescope is in the attic.")
                return b'{"find":"telescope"}\n'
            return b""

        with (
            mock.patch.object(worker.select, "select", select),
            mock.patch.object(worker.os, "read", read),
            mock.patch.object(worker.os, "write") as send,
            mock.patch.object(worker, "CATCH_UP", 1),
        ):
            worker.serve(index)
        answer = json.loads(send.call_args.args[1])
        self.assertTrue(answer["complete"])
        self.assertEqual(answer["found"][0]["text"], "The telescope is in the attic.")

    def test_finds_the_right_piece(self):
        filler = "\n\n".join(f"Paragraph {i} about nothing in particular." for i in range(40))
        self.write("Trips/Lisbon.md", f"# Plan\n{filler}\n## Hotel\nWe stay at [[Casa Azul]] near the river.\n")
        self.write("Boat.md", "---\ncreated: 2026-01-01\ntags: [sailing, summer]\n---\nThe mooring is number twelve.\n")
        self.write(".obsidian/hotel.md", "hotel hotel hotel")
        index = self.open()
        list(index.scan())
        (found,) = index.find("Which hotel do we stay at in Lisbon?")
        self.assertEqual(found.pop("path"), "Trips/Lisbon.md")
        self.assertEqual(found.pop("revision"), worker.revision((self.vault / "Trips/Lisbon.md").stat()))
        self.assertEqual(found, {"title": "Lisbon", "text": "Hotel\nWe stay at [[Casa Azul]] near the river."})
        self.assertEqual(self.titles(index, "Anything about sailing?"), ["Boat"], "tags count")
        self.assertEqual(self.titles(index, "Who wrote the opera about Egypt with elephants?"), [])
        self.assertEqual(self.titles(index, 'What is "the" AND * ( NEAR?'), [])

    def test_search_does_not_relabel_ranked_text_after_file_id_reuse(self):
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n- I keep bees\n")
        reader, writer = self.open(), self.open()
        list(reader.scan())
        before = reader.db.execute("SELECT id, stamp FROM files").fetchone()
        real = reader.db
        replaced = []

        def intervene(query, *args):
            if "rowid IN (" in query and not replaced:
                hits = real.execute(query, *args).fetchall()
                replaced.append(writer.drop("About me", ["I like tea"]))
                return hits
            return real.execute(query, *args)

        with mock.patch.object(reader, "db", mock.Mock(execute=intervene)):
            self.assertEqual(reader.find("tea"), [])
        self.assertEqual(len(replaced), 1)
        after = real.execute("SELECT id, stamp FROM files").fetchone()
        self.assertEqual(before[0], after[0])
        self.assertNotEqual(before[1], after[1])
        self.assertEqual(path.read_bytes(), b"- I keep bees\n")
        self.assertEqual(reader.find("bees")[0]["text"], "- I keep bees")

    def test_save_verifies_the_live_path_and_the_appended_bytes(self):
        index, sync = self.open(), os.fsync
        for action in ("replace", "edit", "flush"):
            with self.subTest(action=action):
                path = self.write(f"{FOLDER}/2026-12-17.md", "- Bees\n")

                def change(fd, action=action, path=path):
                    if action == "flush":
                        raise OSError("flush failed")
                    sync(fd)
                    other = path.with_suffix(".new") if action == "replace" else path
                    other.write_bytes(path.read_bytes().replace(b"42", b"54"))
                    if action == "replace":
                        other.replace(path)

                with mock.patch.object(worker.os, "fsync", change), self.assertRaises(OSError):
                    index.save("Locker 42", "2026-12-17", "12:00")
                self.assertEqual(
                    path.read_bytes(), b"- Bees\n- 12:00 Locker " + (b"42\n" if action == "flush" else b"54\n")
                )

    def test_what_a_note_is_called_does_not_hide_it(self):
        self.write("Pancakes.md", "Two eggs, 250 g of flour.\n")
        self.write("Lisbon.md", "We stay near the river.\n")
        index = self.open()
        self.assertEqual(self.titles(index, "Read me my pancake recipe."), ["Pancakes"])
        self.assertEqual(self.titles(index, "Read me my lasagne recipe."), [])
        self.assertEqual(self.titles(index, "Show me the recipe list."), [])
        self.write("Cake.md", "A recipe for chocolate cake.\n")
        self.assertEqual(self.titles(index, "Which recipe do I have?"), ["Cake"], "a word that a note has counts")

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

    def test_ordinary_deletions_never_overwrite_an_earlier_recovery_copy(self):
        index = self.open()
        original = "- tea\n- coffee\n- plums\n"
        path = self.write(f"{FOLDER}/About me.md", original)
        fsync = os.fsync
        retained = {}

        def substitute(fd):
            fsync(fd)
            scratch = next(p for p in path.parent.glob(".orbitpat-copy*") if os.path.samestat(p.stat(), os.fstat(fd)))
            editor = path.with_suffix(".new")
            retained[scratch] = f"Editor change {len(retained)}"
            editor.write_text(retained[scratch])
            editor.replace(scratch)

        for _ in range(2):
            with mock.patch.object(worker.os, "fsync", substitute), self.assertRaises(worker.Recovery):
                index.drop("About me", ["tea"], worker.revision(path.stat()))
            self.assertEqual(path.read_text(), original)
        self.assertEqual(len(retained), 2)
        for text in ("coffee", "plums"):
            index.drop("About me", [text])
            self.assertEqual({p: p.read_text() for p in retained}, retained)
        self.assertEqual(path.read_text(), "- tea\n")

    def test_incomplete_or_changing_daily_inventory_cannot_confirm_a_deletion(self):
        index = self.open()
        about = self.write(f"{FOLDER}/About me.md", "- I like tea.\n")
        daily = self.write(f"{FOLDER}/2026-12-17.md", "- 12:34 I like tea\n")
        original, read = about.read_bytes(), index.read
        for change in ("unreadable", "missing", "new", "damaged"):
            with self.subTest(change=change):
                daily.write_text("- 12:34 I like tea\n")

                def intervene(title, *, required=False, change=change):
                    if title == daily.stem:
                        if change == "unreadable":
                            raise PermissionError
                        if change == "missing":
                            daily.unlink()
                        if change == "new":
                            self.write(f"{FOLDER}/2026-12-18.md", "- 12:34 I like tea\n")
                        if change == "damaged":
                            daily.write_bytes(b"\xff")
                    return read(title, required=required)

                with mock.patch.object(index, "read", intervene), self.assertRaises(OSError):
                    index.entries("About me")
                self.assertEqual(about.read_bytes(), original)

    def test_an_alternative_in_another_daily_file_during_preparation_stops_removal(self):
        index = self.open()
        line = "My address is 73 Bay Street"
        path = self.write(f"{FOLDER}/About me.md", f"- {line}\n")
        daily = path.with_name("2025-11-12.md")
        selection = index.inventory("About me")
        request = {"drop": [line], "from": "About me", "selection": selection, "confirm": True}
        fsync = os.fsync

        def add_address(fd):
            fsync(fd)
            daily.write_text("- 12:34 My address is 75 Bay Street\n")

        with (
            mock.patch.object(worker.os, "fsync", add_address),
            mock.patch.object(worker.select, "select", return_value=([0], [], [])),
            mock.patch.object(worker.os, "read", side_effect=[json.dumps(request).encode() + b"\n", b""]),
            mock.patch.object(worker.os, "write") as send,
        ):
            worker.serve(index)
        answer = json.loads(send.call_args.args[1])
        self.assertTrue(answer["changed"])
        self.assertEqual(answer["removed"], [])
        self.assertEqual(path.read_text(), f"- {line}\n")
        self.assertEqual(daily.read_text(), "- 12:34 My address is 75 Bay Street\n")
        empty = path.with_name(".orbitpat-empty")
        self.assertCountEqual(path.parent.iterdir(), [path, daily, empty])
        self.assertEqual(empty.read_bytes(), b"")

    def test_confirmed_named_removal_requires_the_original_inventory_at_exchange(self):
        index = self.open()
        line = "My address is 73 Bay Street"
        original = f"- {line}\n"
        path = self.write(f"{FOLDER}/About me.md", original)
        daily = path.with_name("2025-11-12.md")
        exchange = worker.exchange

        def late_address(*args, **kwargs):
            daily.write_text("- 12:34 My address is 75 Bay Street\n")
            return exchange(*args, **kwargs)

        for selection in ({}, {"selection": index.inventory("About me")}):
            with self.subTest(selection=selection):
                request = {"drop": [line], "from": "About me", "confirm": True, **selection}
                with (
                    mock.patch.object(worker, "exchange", side_effect=late_address) as publish,
                    mock.patch.object(worker.select, "select", return_value=([0], [], [])),
                    mock.patch.object(worker.os, "read", side_effect=[json.dumps(request).encode() + b"\n", b""]),
                    mock.patch.object(worker.os, "write") as send,
                ):
                    worker.serve(index)
                answer = json.loads(send.call_args.args[1])
                self.assertTrue(answer["changed"])
                self.assertEqual(answer["removed"], [])
                self.assertEqual(path.read_text(), original)
                self.assertEqual(publish.call_count, bool(selection))
                if selection:
                    self.assertIn("75 Bay Street", daily.read_text())
                    self.assertEqual(path.with_name(".orbitpat-empty").read_bytes(), b"")
                else:
                    self.assertFalse(daily.exists())

    def test_a_post_write_index_failure_is_not_a_refusal(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- tea\n- coffee\n")
        request = b'{"drop":["tea"],"from":"About me"}\n'
        with (
            mock.patch.object(worker.select, "select", return_value=([0], [], [])),
            mock.patch.object(worker.os, "read", side_effect=[request, request, b""]),
            mock.patch.object(worker.os, "write") as send,
            mock.patch.object(index, "update", side_effect=sqlite3.OperationalError("locked")),
            mock.patch.object(index, "entries", side_effect=[{"tea": ("About me", "tea")}, {}, OSError("no access")]),
        ):
            worker.serve(index)
        self.assertEqual(path.read_text(), "- coffee\n")
        first, second = [json.loads(call.args[1]) for call in send.call_args_list]
        self.assertTrue(first["index_pending"])
        self.assertEqual(first["removed"], ["tea"])
        self.assertEqual(first["revisions"][1], worker.revision(path.stat()))
        self.assertTrue(second["refused"])
        self.assertEqual(second["removed"], [])

    def test_a_missing_entry_cannot_confirm_a_partial_or_empty_removal(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- tea\n- coffee\n")
        with self.assertRaises(worker.Changed):
            index.drop("About me", ["tea", "missing"], require_all=True)
        self.assertEqual(path.read_text(), "- tea\n- coffee\n")
        daily = self.write(f"{FOLDER}/2026-12-17.md", "- 12:00 coffee\n")
        request = b'{"drop":["tea","2026-12-17 12:00 coffee"],"from":"About me"}\n'
        # The second note disappears after lookup. One removal did commit,
        # so the worker must not report either success or an outright refusal.
        drop = index.drop

        def lose_second(title, texts, **options):
            if index.removal_started:
                (path if title == "About me" else daily).unlink()
            return drop(title, texts, **options)

        with (
            mock.patch.object(worker.select, "select", return_value=([0], [], [])),
            mock.patch.object(worker.os, "read", side_effect=[request, b""]),
            mock.patch.object(worker.os, "write") as send,
            mock.patch.object(index, "drop", lose_second),
        ):
            worker.serve(index)
        self.assertNotEqual(path.exists(), daily.exists())
        if path.exists():
            self.assertEqual(path.read_text(), "- coffee\n")
        else:
            self.assertEqual(daily.read_text(), "")
        result = json.loads(send.call_args.args[1])
        self.assertIn("error", result)
        self.assertFalse(result.get("refused"))
        self.assertEqual(result["removed"], ["tea"])

    def test_a_partial_removal_reports_the_recovery_file_names(self):
        index = self.open()
        about = self.write(f"{FOLDER}/About me.md", "- My cat is named Jet\n- I like pears\n- I grow mint\n")
        daily = self.write(f"{FOLDER}/2026-12-17.md", "- 14:32 I like pears\n")
        request = b'{"drop":["I like pears","2026-12-17 14:32 I like pears"],"from":"About me"}\n'
        # The editor wins the gap after the first replacement: during the second
        # note's fsync it substitutes its own file at the scratch pathname.
        fsync, drop = worker.os.fsync, index.drop
        order = []

        def tracked(title, texts, **options):
            order.append(title)
            return drop(title, texts, **options)

        def substitute(fd):
            fsync(fd)
            if index.removal_started:
                (scratch,) = [
                    p for p in about.parent.glob(".orbitpat-copy*") if os.path.samestat(p.stat(), os.fstat(fd))
                ]
                editor = about.parent / "editor.txt"
                editor.write_text("synthetic editor file")
                editor.replace(scratch)

        with (
            mock.patch.object(worker.os, "fsync", substitute),
            mock.patch.object(index, "drop", tracked),
            mock.patch.object(worker.select, "select", return_value=([0], [], [])),
            mock.patch.object(worker.os, "read", side_effect=[request, b""]),
            mock.patch.object(worker.os, "write") as send,
        ):
            worker.serve(index)
        # One removal committed, the other note stayed live with its pears line.
        self.assertEqual(set(order), {"About me", "2026-12-17"})
        self.assertEqual(
            ["I like pears" in path.read_text() for path in (about, daily)],
            [False, True] if order[0] == "About me" else [True, False],
        )
        # The substituted editor file survives as the recovery copy, and the
        # worker names it so the client can give recovery advice.
        self.assertEqual((about.parent / ".orbitpat-copy").read_text(), "synthetic editor file")
        result = json.loads(send.call_args.args[1])
        self.assertEqual(result.get("error"), "another note changed after a removal")
        self.assertEqual(result.get("recovery"), [".orbitpat-copy"])
        self.assertFalse(result.get("refused"))

    def test_retry_refuses_an_edit_before_the_exchange(self):
        index = self.open()
        original = "- I like tea\n"
        edited = original + "## Added elsewhere\n- I like coffee\n"
        for replace in (False, True):
            with self.subTest(replace=replace):
                path = self.write(f"{FOLDER}/About me.md", original)
                expected = worker.revision(path.stat())
                exchange = worker.exchange

                def edit(first, second, *args, path=path, replace=replace, exchange=exchange):
                    if path.read_text() == original:
                        if replace:
                            other = path.with_suffix(".new")
                            other.write_text(edited)
                            other.replace(path)
                        else:
                            with path.open("a") as out:
                                out.write(edited[len(original) :])
                    exchange(first, second, *args)

                with mock.patch.object(worker, "exchange", edit), self.assertRaises(worker.Changed):
                    index.drop("About me", ["I like tea"], expected, retry=True)
                self.assertEqual(path.read_text(), edited)
                self.assert_clean_removal(path)

    def assert_clean_removal(self, path):
        empty = path.with_name(".orbitpat-empty")
        self.assertCountEqual(path.parent.iterdir(), [path, empty])
        self.assertEqual(empty.read_bytes(), b"")
        self.assertEqual(empty.stat().st_mode & 0o777, 0o600)

    def test_retry_cleans_up_only_its_own_unfinished_copy(self):
        index = self.open()
        original = "- I like tea\n- I like coffee\n"
        path = self.write(f"{FOLDER}/About me.md", original)
        expected = worker.revision(path.stat())
        for operation in ("fsync", "permissions"):
            failure = mock.Mock(side_effect=OSError)
            fail = {"fsync": failure} if operation == "fsync" else {"chmod": failure, "fchmod": failure}
            with self.subTest(operation=operation), mock.patch.multiple(worker.os, **fail):
                with self.assertRaises(OSError):
                    index.drop("About me", ["I like tea"], expected, retry=True)
                self.assert_clean_removal(path)
                self.assertEqual(path.read_text(), original)
        backup = path.parent / (".orbitpat-copy-" + "00" * 12)
        backup.write_text("Earlier recovery file")
        with mock.patch.object(worker.os, "urandom", return_value=bytes(12)), self.assertRaises(FileExistsError):
            index.drop("About me", ["I like tea"], expected, retry=True)
        self.assertEqual(backup.read_text(), "Earlier recovery file")

    def test_failed_copy_does_not_unlink_a_replacement_at_the_scratch_path(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n")

        def replace(fd):
            (scratch,) = path.parent.glob(".orbitpat-copy-*")
            scratch.unlink()
            scratch.write_text("Another writer")
            raise OSError("flush failed")

        with mock.patch.object(worker.os, "fsync", replace), self.assertRaises((worker.Recovery, OSError)) as caught:
            index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
        (backup,) = path.parent.glob(".orbitpat-copy-*")
        self.assertEqual(backup.read_text(), "Another writer")
        self.assertEqual(path.read_text(), "- I like tea\n")
        self.assertIsInstance(caught.exception, worker.Recovery)

    def test_retry_compares_bytes_even_if_the_editor_restores_the_timestamp(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n")
        before, exchange = path.stat(), worker.exchange

        def edit(first, second, *args):
            if path.stat().st_ino == before.st_ino:
                path.write_bytes(b"- I like jam\n")
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            exchange(first, second, *args)

        with mock.patch.object(worker, "exchange", edit), self.assertRaises(worker.Changed):
            index.drop("About me", ["I like tea"], worker.revision(before), retry=True)
        self.assertEqual(path.read_bytes(), b"- I like jam\n")
        self.assert_clean_removal(path)

    def test_refused_retry_keeps_changed_or_recreated_scratch_files(self):
        index, exchange = self.open(), worker.exchange
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n- I like coffee\n")
        original = path.read_bytes()
        for change in ("edit", "recreate", "open writer"):
            with self.subTest(change=change):
                writers = []

                def interfere(first, second, *args, change=change, writers=writers):
                    copy = Path(first)
                    before = copy.stat()
                    if change == "recreate":
                        copy.unlink()
                        copy.write_bytes(b"- I like coffee\n")
                        self.assertNotEqual(before.st_ino, copy.stat().st_ino)
                    elif change == "edit":
                        copy.write_bytes(b"- I like toffee\n")
                        os.utime(copy, ns=(before.st_atime_ns, before.st_mtime_ns))
                    else:
                        writers.append(self.enterContext(copy.open("ab", buffering=0)))
                    exchange(first, second, *args)

                with (
                    path.open("ab"),
                    mock.patch.object(worker, "exchange", interfere),
                    self.assertRaises(worker.Recovery),
                ):
                    index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
                for writer in writers:
                    writer.write(b"Later edit\n")
                (copy,) = path.parent.glob(".orbitpat-copy-*")
                expected = b"- I like toffee\n" if change == "edit" else b"- I like coffee\n"
                self.assertEqual(copy.read_bytes(), expected + (b"Later edit\n" if writers else b""))
                self.assertEqual(path.read_bytes(), original)
                copy.unlink()

    def test_an_unavailable_lease_leaves_both_files_for_inspection(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n- I like coffee\n")
        original = path.read_bytes()
        with mock.patch.object(worker.fcntl, "fcntl", side_effect=OSError), self.assertRaises(worker.Recovery):
            index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
        self.assertEqual(path.read_bytes(), original)
        (copy,) = path.parent.glob(".orbitpat-copy-*")
        self.assertEqual(copy.read_bytes(), b"")  # Even the fresh work file must be leased before writing.

    def test_edits_before_the_work_file_lease_survive_first_and_retry_undo(self):
        index = self.open()
        original = "- I play cello\n- I grow mint\n"
        lease = worker.fcntl.fcntl
        for retry in (False, True):
            for reuse in (False, True):
                for kind in ("closed", "open", "renamed", "refused"):
                    with self.subTest(retry=retry, reuse=reuse, kind=kind), contextlib.ExitStack() as stack:
                        path = self.write(f"{FOLDER}/About me.md", original)
                        stack.callback(shutil.rmtree, path.parent)
                        if reuse:
                            path.with_name(".orbitpat-empty").touch(mode=0o600)
                        marker = b"New draft 8891\n"
                        writers = []

                        def intervene(note, *args, kind=kind, path=path, stack=stack, marker=marker, writers=writers):
                            (scratch,) = path.parent.glob(".orbitpat-copy*")
                            if kind == "refused":
                                raise OSError("no leases")
                            if kind == "renamed":
                                draft = path.with_suffix(".draft")
                                draft.write_bytes(marker)
                                draft.replace(scratch)
                            elif kind == "open":
                                writer = stack.enter_context(scratch.open("ab", buffering=0))
                                writers.append(writer)
                            else:
                                scratch.write_bytes(marker)
                            return lease(note, *args)

                        with mock.patch.object(worker.fcntl, "fcntl", intervene), self.assertRaises(worker.Recovery):
                            index.drop("About me", ["I grow mint"], worker.revision(path.stat()), retry=retry)
                        self.assertEqual(path.read_text(), original)
                        (scratch,) = path.parent.glob(".orbitpat-copy*")
                        for writer in writers:
                            writer.write(marker)
                        self.assertEqual(scratch.read_bytes(), b"" if kind == "refused" else marker)

    def test_retry_verifies_the_installed_copy_before_discarding_the_original(self):
        index, exchange = self.open(), worker.exchange
        original = "- I like tea\n- I like coffee\n"
        for change in ("other inode", "same inode"):
            with self.subTest(change=change):
                path = self.write(f"{FOLDER}/About me.md", original)

                def swap(first, second, *args, change=change):
                    scratch = Path(first)
                    before = scratch.stat()
                    if change == "other inode":
                        other = scratch.with_suffix(".new")
                        other.write_bytes(scratch.read_bytes())
                        other.replace(scratch)
                    else:
                        scratch.write_bytes(b"- I like toffee\n")
                    os.utime(scratch, ns=(before.st_atime_ns, before.st_mtime_ns))
                    exchange(first, second, *args)

                with mock.patch.object(worker, "exchange", swap), self.assertRaises(worker.Recovery):
                    index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
                (backup,) = path.parent.glob(".orbitpat-copy-*")
                self.assertEqual(backup.read_text(), original)
                self.assertEqual(
                    path.read_text(), "- I like coffee\n" if change == "other inode" else "- I like toffee\n"
                )
                backup.unlink()

    def test_retry_preserves_a_writer_that_has_not_written_yet(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n")
        with path.open("ab") as editor:
            with self.assertRaises(worker.Changed):
                index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
            editor.write(b"Later edit\n")
        self.assertEqual(path.read_bytes(), b"- I like tea\nLater edit\n")
        self.assert_clean_removal(path)

    def test_retry_keeps_both_edits_if_the_new_file_also_changed(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n")
        exchange = worker.exchange

        def edit(first, second, *args):
            exchange(first, second, *args)
            Path(first).write_bytes(b"- I like jam\n")
            path.write_bytes(b"Second edit\n")

        with mock.patch.object(worker, "exchange", edit), self.assertRaises(worker.Recovery):
            index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
        self.assertEqual(path.read_bytes(), b"Second edit\n")
        copies = [copy.read_bytes() for copy in path.parent.glob(".orbitpat-copy-*")]
        self.assertCountEqual(copies, [b"- I like jam\n", b"- I like tea\n"])

    def test_retry_keeps_the_original_when_the_displaced_path_is_replaced(self):
        index, exchange = self.open(), worker.exchange
        original = "- I like tea\n- I like coffee\n- I have a dog\n"
        path = self.write(f"{FOLDER}/About me.md", original)
        edited = "OTHER FILE FROM SYNC\n"

        def replace(first, second, *args):
            exchange(first, second, *args)
            other = path.with_suffix(".new")
            other.write_text(edited)
            other.replace(first)

        with mock.patch.object(worker, "exchange", replace), self.assertRaises(worker.Recovery):
            index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
        self.assertEqual(path.read_text(), "- I like coffee\n- I have a dog\n")
        copies = [copy.read_text() for copy in path.parent.glob(".orbitpat-copy-*")]
        self.assertCountEqual(copies, [original, edited])

    def test_a_clean_retry_removes_only_the_requested_entry_and_its_scratch_file(self):
        path = self.write(f"{FOLDER}/About me.md", "- I like tea\n- I have a dog\n")
        before = worker.revision(path.stat())
        result = self.open().drop("About me", ["I like tea"], before, retry=True)
        self.assertEqual(path.read_text(), "- I have a dog\n")
        self.assertEqual(result, (before, worker.revision(path.stat())))
        self.assert_clean_removal(path)

    def test_an_edit_at_the_exchange_survives_alongside_the_original(self):
        index = self.open()
        original = "- I like tea\n- I have a dog\n"
        path = self.write(f"{FOLDER}/About me.md", original)
        edited = "A concurrent editor saved this version\n"
        rename = worker.ctypes.CDLL(None).renameat2

        def replace(*args):
            # The editor wins the gap after the last check and before the syscall.
            other = path.with_suffix(".new")
            other.write_text(edited)
            other.replace(path)
            return rename(*args)

        libc = mock.Mock(renameat2=replace)
        with mock.patch.object(worker.ctypes, "CDLL", return_value=libc), self.assertRaises(worker.Recovery):
            index.drop("About me", ["I like tea"], worker.revision(path.stat()), retry=True)
        self.assertEqual(path.read_text(), "- I have a dog\n")
        self.assertCountEqual([copy.read_text() for copy in path.parent.glob(".orbitpat-copy-*")], [original, edited])

    def test_first_and_retry_undo_preserve_edits_inside_the_exchange(self):
        index = self.open()
        original = b"- I like tea\n- I keep bees\n"
        kept = b"- I keep bees\n"
        rename = worker.ctypes.CDLL(None).renameat2
        for retry in (False, True):
            for change in ("append", "replace", "same stamp", "later", "scratch"):
                with self.subTest(retry=retry, change=change):
                    path = self.write(f"{FOLDER}/About me.md", original.decode())
                    before = path.stat()
                    edited = original + b"Manual edit\n" if change != "same stamp" else original.replace(b"tea", b"jam")
                    writers = []

                    def intervene(*args, change=change, edited=edited, before=before, writers=writers, path=path):
                        scratch = Path(os.fsdecode(args[1]))
                        if change == "later":
                            writers.append(self.enterContext(path.open("ab", buffering=0)))
                        elif change in ("replace", "scratch"):
                            other = path.with_suffix(".new")
                            other.write_bytes(edited)
                            other.replace(scratch if change == "scratch" else path)
                        elif change == "same stamp":
                            path.write_bytes(edited)
                            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                        else:
                            with path.open("ab") as out:
                                out.write(b"Manual edit\n")
                        return rename(*args)

                    with (
                        mock.patch.object(worker.ctypes, "CDLL", return_value=mock.Mock(renameat2=intervene)),
                        self.assertRaises(worker.Recovery),
                    ):
                        index.drop("About me", ["I like tea"], worker.revision(before), retry=retry)
                    for writer in writers:
                        writer.write(b"Manual edit\n")
                        os.fsync(writer.fileno())
                        writer.close()
                    self.assertEqual(path.read_bytes(), edited if change == "scratch" else kept)
                    copies = {p: p.read_bytes() for p in path.parent.glob(".orbitpat-copy*")}
                    if change == "scratch":
                        self.assertEqual(list(copies.values()), [original])
                    else:
                        self.assertIn(edited, copies.values())
                    # A second deletion and a new scan cannot reuse the recovery paths.
                    if change != "scratch":
                        index.drop("About me", ["I keep bees"], worker.revision(path.stat()))
                        self.assertEqual(path.read_bytes(), b"")
                    list(index.scan())
                    if change != "scratch":
                        self.assertFalse(index.find("Manual"))
                    self.assertEqual({p: p.read_bytes() for p in copies}, copies)
                    for copy in copies:
                        copy.unlink()

    def test_private_cleanup_preserves_a_replacement_at_the_last_exposed_name(self):
        index, retire = self.open(), worker.retire
        for retry in (False, True):
            for point in ("published", "refused", "flush"):
                with self.subTest(retry=retry, point=point):
                    path = self.write(f"{FOLDER}/About me.md", "- Tea\n- Bees\n")
                    path.chmod(0o640)
                    original = path.read_bytes()
                    older = path.parent / ".orbitpat-copy-older"
                    older.write_bytes(b"Earlier recovery 99876\n")
                    calls = []

                    def replace(copy, note, stage, older=older, calls=calls):
                        calls.append(copy)
                        older.replace(copy)
                        return retire(copy, note, stage)

                    with contextlib.ExitStack() as stack:
                        stack.enter_context(mock.patch.object(worker, "retire", replace))
                        if point == "refused":
                            stack.enter_context(mock.patch.object(worker, "exchange", side_effect=worker.Changed))
                        if point == "flush":
                            stack.enter_context(mock.patch.object(worker.os, "fsync", side_effect=OSError))
                        with self.assertRaises(worker.Recovery):
                            index.drop("About me", ["Tea"], worker.revision(path.stat()), retry=retry)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(path.read_bytes(), b"- Bees\n" if point == "published" else original)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o640)
                    (folder,) = path.parent.glob(".orbitpat-copy-private-*")
                    self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
                    (saved,) = folder.iterdir()
                    self.assertEqual(saved.read_bytes(), b"Earlier recovery 99876\n")
                    if point == "published":
                        self.assertIn(original, [p.read_bytes() for p in path.parent.iterdir() if p.is_file()])
                    saved.rename(folder / "Earlier.md")
                    list(index.scan())
                    self.assertFalse(index.find("99876"))
                    shutil.rmtree(path.parent)

    def test_private_cleanup_never_unlinks_a_substituted_child_or_folder(self):
        index, truncate = self.open(), os.ftruncate
        for retry in (False, True):
            for target in ("child", "folder"):
                with self.subTest(retry=retry, target=target):
                    path = self.write(f"{FOLDER}/About me.md", "- Tea\n- Bees\n")
                    incoming = []

                    def swap(fd, size, path=path, incoming=incoming, target=target):
                        (folder,) = path.parent.glob(".orbitpat-copy-private-*")
                        (child,) = folder.iterdir()
                        self.assertTrue(os.path.samestat(child.stat(), os.fstat(fd)))
                        if target == "folder":
                            folder.rename(path.parent / ".orbitpat-copy-moved")
                            folder.mkdir()
                        draft = path.with_suffix(".draft")
                        draft.write_bytes(b"Editor version 12345")
                        draft.replace(child)
                        incoming.append(child)
                        truncate(fd, size)

                    with mock.patch.object(worker.os, "ftruncate", swap), self.assertRaises(worker.Recovery):
                        index.drop("About me", ["Tea"], worker.revision(path.stat()), retry=retry)
                    self.assertEqual(incoming[0].read_bytes(), b"Editor version 12345")
                    self.assertEqual(path.read_bytes(), b"- Bees\n")
                    self.assertFalse(self.titles(index, "12345"))
                    shutil.rmtree(path.parent)

    def test_no_routine_backup_and_refusal_if_the_empty_work_file_is_occupied(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- Tea\n- Bees\n- Soup\n")
        for text in ("Tea", "Bees"):
            index.drop("About me", [text], worker.revision(path.stat()))
            self.assert_clean_removal(path)
        slot = path.with_name(".orbitpat-empty")
        slot.write_bytes(b"Editorial draft 9817")
        with self.assertRaises(worker.Recovery):
            index.drop("About me", ["Soup"], worker.revision(path.stat()))
        self.assertEqual(path.read_bytes(), b"- Soup\n")
        self.assertEqual(slot.read_bytes(), b"Editorial draft 9817")
        self.assertFalse(self.titles(index, "9817"))

    def test_no_private_stage_means_no_publication(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- Tea\n- Bees\n")
        original = path.read_bytes()
        with mock.patch.object(worker.os, "mkdir", side_effect=OSError), self.assertRaises(worker.Recovery):
            index.drop("About me", ["Tea"], worker.revision(path.stat()))
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(path.with_name(".orbitpat-copy").read_bytes(), b"- Bees\n")

    def test_a_damaged_index_is_removed(self):
        database = self.home / "index.db"
        database.write_bytes(b"not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            worker.main(str(self.vault), FOLDER, str(database))
        self.assertFalse(database.exists())


class NotesTest(VaultFixture):
    def setUp(self):
        super().setUp()
        self.notes = Notes(Config(data_dir=self.home / "data", vault=self.vault))
        self.addCleanup(self.notes.stop)

    def test_a_first_search_error_can_retry_only_with_its_original_authority(self):
        notes = self.notes
        complete = {"complete": True, "found": []}
        with mock.patch.object(notes, "_request", side_effect=[OSError(), complete]) as read:
            found = notes.find("telescope")
            self.assertTrue(found.complete)
            self.assertFalse(found)
            self.assertEqual(read.call_count, 2)
            self.assertLessEqual(read.call_args.args[1], read.call_args_list[0].args[1])
        with mock.patch.object(notes, "_request", side_effect=OSError()) as read:
            self.assertFalse(notes.find("telescope").complete)
            self.assertEqual(read.call_count, 2)

        def rotate(*args):
            self.vault.rename(self.home / "Old")
            self.vault.mkdir()
            raise OSError

        with mock.patch.object(notes, "_request", side_effect=rotate) as read, self.assertRaises(NoteChanged):
            notes.find("telescope")
        self.assertEqual(read.call_count, 1)

    def test_a_busy_index_can_check_a_small_vault_without_reusing_old_text(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap is required")
            self.skipTest("bubblewrap cannot create namespaces here")
        notes = self.notes
        path = self.write("Equipment.md", "My telescope is in the old attic.")
        self.assertIn("old attic", notes.find("telescope")[0].text)
        with contextlib.closing(sqlite3.connect(notes.index / "index.db")) as db:
            db.execute("BEGIN IMMEDIATE")
            path.write_text("My telescope is in the new studio.")
            result = notes.find("telescope")
            self.assertTrue(result.complete)
            self.assertEqual([x.text for x in result], ["My telescope is in the new studio."])
            path.unlink()
            result = notes.find("telescope")
            self.assertTrue(result.complete)
            self.assertFalse(result)
            for i in range(24):
                self.write(f"Note{i}.md", "New")
            self.assertFalse(notes.find("telescope").complete)
            db.rollback()
        self.assertTrue(notes.find("telescope").complete)

    def test_permission_cycle_does_not_restore_receipts_or_pending_jobs(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap is required")
            self.skipTest("bubblewrap cannot create namespaces here")
        notes, receipt = self.notes, []
        lines = notes.learn(["I play the harp"])
        notes.save("My marker is mauve", receipt=receipt)
        self.assertTrue(notes.confirms(receipt))
        jobs = [
            notes.bound(job)
            for job in (
                notes.facts,
                lambda: notes.unlearn(lines, owned=True),
                lambda: notes.learn(["I ski"]),
                lambda: notes.save("My marker is green"),
            )
        ]
        before = {p: p.read_bytes() for p in self.vault.rglob("*.md")}
        notes.switch(False)
        notes.switch(True)
        self.assertFalse(notes.confirms(receipt))
        for job in jobs:
            with self.assertRaises(NoteChanged):
                job()
        with self.assertRaises(NoteChanged):
            notes.unlearn(receipt, receipt=receipt)
        self.assertEqual({p: p.read_bytes() for p in self.vault.rglob("*.md")}, before)
        self.assertIn("harp", repr(notes.facts()))
        fresh = []
        notes.save("My marker is plum", receipt=fresh)
        self.assertTrue(notes.confirms(fresh))

    def test_a_replacement_folder_cannot_inherit_a_receipt_or_queued_job(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap is required")
            self.skipTest("bubblewrap cannot create namespaces here")
        notes, receipt = self.notes, []
        lines = notes.learn(["I keep bees"])
        notes.save("My coat is blue", receipt=receipt)
        queued = notes.bound(lambda: notes.learn(["I own a bicycle"]))
        old = self.vault.with_name("former")
        self.vault.rename(old)
        shutil.copytree(old, self.vault)

        def snapshot(folder):
            return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*.md")}

        original = snapshot(old)
        with self.assertRaises(NoteChanged):
            notes.unlearn(lines, owned=True)
        self.assertIsNone(notes.saved_in)
        self.assertFalse(notes.learned)
        with self.assertRaises(NoteChanged):
            notes.unlearn(receipt, receipt=receipt)
        with self.assertRaises(NoteChanged):
            queued()
        self.assertEqual(snapshot(old), original)
        self.assertEqual(snapshot(self.vault), original)
        notes.save("My scarf is green")
        self.assertIn(b"scarf", b"".join(snapshot(self.vault).values()))
        self.assertEqual(snapshot(old), original)

    def test_only_the_orbitpat_folder_is_writable(self):
        def writable():
            cmd = self.notes.command()
            return [cmd[i + 1] for i, part in enumerate(cmd) if part == "--bind"]

        index, folder = str(self.home / "data/notes"), self.vault / FOLDER
        self.assertEqual(writable(), [index])
        folder.symlink_to(self.home)
        self.assertEqual(writable(), [index], "a link must not open another folder")
        folder.unlink()
        folder.mkdir()
        self.assertEqual(sorted(writable()), sorted([str(folder), index]))

    def test_off_or_missing_vault_starts_nothing(self):
        with mock.patch.object(processes, "start", side_effect=AssertionError):
            self.notes.on = False
            self.assertEqual(self.notes.find("car"), [])
            with self.assertRaises(RuntimeError):
                self.notes.save("the gate code is 7")
            self.assertFalse((self.vault / FOLDER).exists())
            self.notes.on = True
            self.notes.vault = self.home / "gone/vault"
            self.notes.prepare()
            self.assertEqual(self.notes.find("car"), [])
            self.assertRaises(OSError, self.notes.save, "text")
        self.assertFalse((self.home / "gone").exists(), "a vault on a missing disk must not be made anew")

    def test_notes_off_during_worker_start_prevents_dispatch(self):
        def disable():
            self.notes.on = False
            return mock.Mock()

        with mock.patch.object(self.notes, "_start", disable), mock.patch.object(self.notes, "_exchange") as send:
            with self.assertRaises(RuntimeError):
                self.notes.learn(["I like tea"])
            send.assert_not_called()
        self.assertFalse(self.notes.learned)

    def test_only_a_complete_receipt_can_replace_the_last_confirmed_save(self):
        notes, previous = self.notes, []
        revision = [1, 2, 3, 4, 5]
        day = "2026-12-17"
        with (
            mock.patch.object(notes, "_start"),
            mock.patch.object(notes, "_exchange") as exchange,
            mock.patch("orbitpat.notes.time.strftime", return_value=f"{day} 14:32"),
        ):
            previous_reply = {}

            def matching_reply(_, request, seconds):
                previous_reply.update(saved=day, revision=revision, save_id=json.loads(request)["save_id"])
                return json.dumps(previous_reply)

            exchange.side_effect = matching_reply
            self.assertEqual(notes.save("first", receipt=previous), day)
            for reply in (
                {"saved": day},
                {"revision": revision},
                {"saved": "another day", "revision": revision},
                {"saved": day, "revision": None},
                {"saved": day, "revision": [1]},
                {"saved": day, "revision": ["a"] * 5},
                previous_reply,
            ):
                with self.subTest(reply=reply):
                    receipt = []
                    exchange.side_effect = lambda _, request, seconds, reply=reply: json.dumps(
                        {"save_id": json.loads(request)["save_id"], **reply}
                    )
                    with self.assertRaises(Unconfirmed):
                        notes.save("second", receipt=receipt)
                    with self.assertRaises(Unconfirmed):
                        notes.saved_for(receipt)
                    self.assertFalse(receipt)
                    self.assertEqual(notes.saved_for(previous), f"{day} 14:32 first")
                    self.assertEqual(notes.saved_revision, revision)

    def test_invalid_write_revisions_cannot_change_ownership(self):
        notes = self.notes
        original, after = [1, 2, 3, 4, 5], [1, 3, 4, 5, 6]
        line = "2026-12-17: I grow mint"
        with mock.patch.object(notes, "_start"), mock.patch.object(notes, "_exchange") as exchange:
            for revisions in (None, [], [original], [original, None], [original, [True] * 5], [[], after]):
                for remove in (True, False):
                    with self.subTest(revisions=revisions, remove=remove):
                        notes.revision, notes.learned = original, {line: line}
                        exchange.return_value = json.dumps({"lines": [], "revisions": revisions, "removed": [line]})
                        with self.assertRaises(Unconfirmed):
                            if remove:
                                notes.unlearn([line], owned=True)
                            else:
                                notes.learn(["I like pears"])
                        self.assertEqual(notes.revision, original)
                        self.assertEqual(notes.learned, {line: line})

    def test_a_null_revision_pair_is_only_for_an_unguarded_daily_only_removal(self):
        notes = self.notes
        mint, daily = "2026-12-17: I grow mint", "2026-12-17 14:32 I like pears"
        original, other = [1, 2, 3, 4, 5], [1, 3, 4, 5, 6]
        notes.revision, notes.learned = original, {mint: mint}
        with mock.patch.object(notes, "_start"), mock.patch.object(notes, "_exchange") as exchange:
            exchange.return_value = b'{"lines": []}\n'
            with self.assertRaises(Unconfirmed):
                notes.unlearn([daily])
            exchange.return_value = json.dumps({"lines": [], "revisions": None, "removed": [daily]})
            self.assertEqual(notes.unlearn([daily]), [daily])
            with self.assertRaises(Unconfirmed):
                notes.unlearn([daily, mint])
            exchange.return_value = json.dumps({"lines": [], "revisions": [other, original], "removed": [mint]})
            with self.assertRaises(Unconfirmed):
                notes.unlearn([mint], owned=True)
            self.assertEqual(notes.revision, original)
            self.assertIs(notes.learned[mint], mint)

    def test_a_drop_error_with_recovery_files_marks_the_deletion_uncertain(self):
        notes = self.notes
        with mock.patch.object(notes, "_start"), mock.patch.object(notes, "_exchange") as exchange:
            for reply in (
                {"error": "another note changed after a removal", "recovery": [".orbitpat-copy"]},
                {"error": "another note changed after a removal"},
            ):
                with self.subTest(reply=reply):
                    exchange.return_value = json.dumps(reply)
                    with self.assertRaises(Unconfirmed) as caught:
                        notes.unlearn(["I like pears"])
                    self.assertEqual(caught.exception.recovery, bool(reply.get("recovery")))

    def test_a_complete_revision_does_not_authorize_another_deletion_receipt(self):
        notes = self.notes
        before, after = [1, 2, 3, 4, 5], [1, 3, 4, 5, 6]
        line = "2026-12-17: I grow mint"
        notes.revision, notes.learned = before, {line: line}
        with mock.patch.object(notes, "_start"), mock.patch.object(notes, "_exchange") as exchange:
            for removed in (None, [], ["other"], [line, line], [True]):
                with self.subTest(removed=removed):
                    exchange.return_value = json.dumps({"lines": [], "revisions": [before, after], "removed": removed})
                    with self.assertRaises(Unconfirmed):
                        notes.unlearn([line], owned=True)
                    self.assertIs(notes.learned[line], line)
                    self.assertEqual(notes.revision, before)
            exchange.return_value = json.dumps({"lines": [line], "revisions": [before, after], "removed": [line]})
            with self.assertRaises(Unconfirmed):
                notes.unlearn([line], owned=True)
            self.assertIs(notes.learned[line], line)
            self.assertEqual(notes.revision, before)

    def test_each_committed_daily_revision_is_required_even_without_an_about_me_change(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap is required")
            self.skipTest("bubblewrap cannot create namespaces here")
        first = self.write(f"{FOLDER}/2025-01-02.md", "- 12:34 I like tea\n")
        second = self.write(f"{FOLDER}/2025-01-03.md", "- 11:22 I like tea\n")
        notes, confirmation = self.notes, []
        lines = notes.facts()
        notes.unlearn(lines, selection=lines, confirm=confirmation)
        self.assertEqual((first.read_bytes(), second.read_bytes()), (b"", b""))
        ((proof, remaining),) = confirmation
        self.assertFalse(remaining)
        self.assertTrue(notes.still_current(proof))
        for path in (first, second):
            with self.subTest(path=path.name):
                self.assertIn(path.name, proof[-1])
        draft = first.with_suffix(".draft")
        draft.write_text("- 12:34 I like tea\n")
        draft.replace(first)
        self.assertFalse(notes.still_current(proof))
        notes.stop()
        self.assertEqual(notes.facts(), lines[:1])

    def test_empty_lines_are_distinct_from_an_invalid_lookup(self):
        self.write(f"{FOLDER}/About me.md", "")
        with mock.patch.object(self.notes, "_start"), mock.patch.object(self.notes, "_exchange") as exchange:
            for reply in ({}, {"lines": None}, {"lines": "tea"}, {"lines": [None]}):
                with self.subTest(reply=reply):
                    exchange.return_value = json.dumps(reply)
                    with self.assertRaises(Unconfirmed):
                        self.notes.facts()
            exchange.return_value = b'{"lines": []}\n'
            self.assertEqual(self.notes.facts(), [])

    def test_in_the_sandbox(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap does not work here, but REQUIRE_SANDBOX is set")
            self.skipTest("bubblewrap cannot create namespaces here")
        mine = self.write("Boat.md", "The mooring is number twelve.")
        outside = self.home / "outside.md"
        outside.write_text("The mooring is secret.")
        (self.vault / "Link.md").symlink_to(outside)
        self.notes.prepare()
        self.assertEqual([s.title for s in self.notes.find("Which mooring is it?")], ["Boat"])
        title = self.notes.save("the gate code is 7")
        (snippet,) = self.notes.find("What is the gate code?")
        self.assertEqual((snippet.source, snippet.title), ("Note", title))
        self.assertEqual(mine.read_text(), "The mooring is number twelve.")
        self.notes.process.kill()  # As when Auto is stopped: the next question starts it again.
        self.notes.process.wait()
        self.assertEqual(len(self.notes.find("What is the gate code?")), 1)
        shutil.rmtree(self.vault / FOLDER)
        self.notes.save("the gate code is 8")
        self.assertIn("is 8", self.notes.find("What is the gate code?")[0].text)

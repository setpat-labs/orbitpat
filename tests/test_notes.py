"""The notes vault: what counts as a note, the index, and the sandboxed program that owns it."""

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
from orbitpat.notes import FOLDER, Notes, Unconfirmed, note_in, worker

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

    def test_a_post_write_index_failure_is_not_a_refusal(self):
        index = self.open()
        path = self.write(f"{FOLDER}/About me.md", "- tea\n- coffee\n")
        request = b'{"drop":["tea"],"from":"About me"}\n'
        with (
            mock.patch.object(worker.select, "select", return_value=([0], [], [])),
            mock.patch.object(worker.os, "read", side_effect=[request, request, b""]),
            mock.patch.object(worker.os, "write") as send,
            mock.patch.object(index, "update", side_effect=sqlite3.OperationalError("locked")),
            mock.patch.object(index, "entries", side_effect=[{"tea": ("About me", "tea")}, OSError("no access")]),
        ):
            worker.serve(index)
        self.assertEqual(path.read_text(), "- coffee\n")
        self.assertEqual([json.loads(call.args[1])["refused"] for call in send.call_args_list], [False, True])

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
                self.assertEqual(list(path.parent.iterdir()), [path])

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
                self.assertEqual(list(path.parent.iterdir()), [path])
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
        self.assertEqual(list(path.parent.iterdir()), [path])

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
        self.assertEqual(copy.read_bytes(), b"- I like coffee\n")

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
        self.assertEqual(list(path.parent.iterdir()), [path])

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
        self.assertEqual(list(path.parent.iterdir()), [path])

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
            exchange.return_value = json.dumps({"saved": day, "revision": revision})
            self.assertEqual(notes.save("first", receipt=previous), day)
            for reply in (
                {"saved": day},
                {"revision": revision},
                {"saved": "another day", "revision": revision},
                {"saved": day, "revision": None},
                {"saved": day, "revision": [1]},
                {"saved": day, "revision": ["a"] * 5},
            ):
                with self.subTest(reply=reply):
                    receipt = []
                    exchange.return_value = json.dumps(reply)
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
                        exchange.return_value = json.dumps({"lines": [], "revisions": revisions})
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
            exchange.return_value = b'{"lines": [], "revisions": null}\n'
            self.assertEqual(notes.unlearn([daily]), [daily])
            with self.assertRaises(Unconfirmed):
                notes.unlearn([daily, mint])
            exchange.return_value = json.dumps({"lines": [], "revisions": [other, original]})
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

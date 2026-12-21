"""Runs in the sandbox. Indexes a folder of Markdown notes, searches it and saves new notes.

Reads one JSON object per line and answers each with one line:
  {"find": "a question"}                                   {"found": [{"title": ..., "text": ...}]}
  {"save": "a text", "day": "2026-12-17", "time": "14:32"}  {"saved": "2026-12-17", "revision": [...]}
  {"lines": "About me"}        {"lines": ["2026-12-17: My name is Ana", "2026-12-17 14:32 a text"]}
  {"add": ["2026-12-17: ..."], "to": "About me", "day": "2026-12-17"}   {"lines": [...]}
  {"drop": ["2026-12-17: ..."], "from": "About me"}                     {"lines": [...]}

Indexing happens between requests, one file at a time, so a request never waits for all of it.
"""

import contextlib
import ctypes
import fcntl
import json
import math
import os
import re
import select
import sqlite3
import stat
import sys
import textwrap
import time

VERSION = 1  # Raise it when the tables or the way notes are split change.
PIECE = 300  # Characters in a snippet. Every one costs the model reading time.
PIECES = 1000  # Most pieces kept per note. A piece's row number is note * PIECES + position.
MOST_BYTES = 262144
MOST_FOUND = 3
MOST_TERMS = 12
COVERAGE = 0.35  # Share of the question's words, rare ones counting more, that a piece must have.
CATCH_UP = 0.02  # Seconds a search may spend on noticing changed files first.
COMMON = frozenset(
    "a about all am an and any anything are as at be been but by can could did do does for from get give had has "
    "have he her hers him his how i if in is it its just know ll long many me mine much my near no not note notes "
    "of on or our ours please re remember remind said say she should so some tell that the their them then there "
    "these they this those to told us ve was we were what when where which who whose why will with would you "
    "your yours".split()
)
# What somebody calls a note or wants with it: "Read me my pancake recipe". These count only where a note has them.
CALLED = frozenset("read show open look check find list recipe recipes file page entry written wrote".split())
FRONT = re.compile(r"﻿?---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def keywords(front):
    """Tags and aliases from the YAML block at the top of a note, as plain words."""
    found, key = [], ""
    for line in front.splitlines():
        name = re.match(r"([\w-]+):", line)
        if name:
            key, line = name[1].lower(), line[name.end() :]
        if key in ("tag", "tags", "alias", "aliases"):
            found += re.findall(r"[^\s\[\],\"'#-][^\s\[\],\"'#]*", line)
    return " ".join(found)


def split_note(text):
    """(tags, [(heading, text), ...]) with texts of about PIECE characters."""
    front = FRONT.match(text)
    tags = keywords(front[1]) if front else ""
    pieces, heading, piece = [], "", []

    def finish():
        if "".join(piece).strip():
            pieces.append((heading, "\n".join(piece).strip()))
        piece.clear()

    for line in text[front.end() if front else 0 :].splitlines():
        title = re.match(r"#{1,6}\s+(.+)", line)
        if title:
            finish()
            heading = title[1].strip()
            continue
        for part in textwrap.wrap(line, PIECE) if len(line) > PIECE else [line]:
            if sum(map(len, piece)) + len(part) > PIECE:
                finish()
            piece.append(part)
    finish()
    return tags, pieces[:PIECES]


def question_terms(words):
    found = dict.fromkeys(re.findall(r"\w+", words.lower()))
    return [w for w in found if w not in COMMON and (len(w) > 1 or w.isdigit())][:MOST_TERMS]


class Changed(Exception):
    """The note no longer matches the revision that Undo was offered for."""


class Recovery(Changed):
    """Two versions may have to be reconciled by hand."""


def revision(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def exchange(first, second, before, original):
    """Linux RENAME_EXCHANGE keeps the displaced file available for verification."""
    rename = getattr(ctypes.CDLL(None), "renameat2", None)
    # Refuse a busy or changed note before moving it. A writer can still
    # arrive during the exchange, so check again before discarding anything.
    if not verified(second, before, original, lease=True):
        raise Changed
    if not rename or rename(-100, os.fsencode(first), -100, os.fsencode(second), 2):
        raise Changed  # No safe retry on this filesystem.


def verified(path, expected, contents, *, lease=False, installed=None, scratch=False):
    """Renaming changes ctime. Check the actual bytes and protect any open writer before unlinking."""

    def matches(info):
        actual = revision(info)
        return actual == expected if scratch else actual[:-1] == expected[:-1]

    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as note:
            if not matches(os.fstat(note.fileno())):
                return False
            if lease or installed or scratch:
                # The displaced inode can still have an editor's writable descriptor.
                # A Linux read lease fails in that case and blocks new writers until close.
                fcntl.fcntl(note, fcntl.F_SETLEASE, fcntl.F_RDLCK)
            if note.read(len(contents) + 1) != contents:
                return False
            # The exchange might have installed a substituted or edited scratch
            # file. Keep the original under lease until the live copy checks out.
            if installed and not verified(*installed):
                return False
            if not matches(os.stat(path, follow_symlinks=False)):
                return False
            if installed or scratch:
                os.remove(path)
            return True
    except (OSError, AttributeError):
        return False


def discard_scratch(path, written, contents):
    """Keep the copy for recovery unless it is still exactly what we prepared."""
    if not verified(path, revision(written), contents, scratch=True):
        raise Recovery


def recovery_files(folder):
    """The hidden copies left in a note's folder for a human to reconcile."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(name for name in names if name == ".orbitpat-copy" or name.startswith(".orbitpat-copy-"))


def retry_drop(backup, full, before, written, original, replacement):
    """Exchange once. Neither path can be trusted as a source for rollback."""
    try:
        exchange(backup, full, before, original)
    except Changed:
        discard_scratch(backup, written, replacement)
        raise
    written = revision(written)
    if verified(backup, before, original, installed=(full, written, replacement)):
        with contextlib.suppress(OSError):
            after = revision(os.stat(full, follow_symlinks=False))
            if written[:-1] == after[:-1]:
                return before, after

    # Keep both paths in place. If the displaced version is missing or
    # changed, save the original bytes under a fresh, exclusive name.
    if not verified(backup, before, original):
        try:
            path = backup + "-" + os.urandom(12).hex()
            with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as saved:
                saved.write(original)
                saved.flush()
                os.fsync(saved.fileno())
        except OSError as error:
            raise Recovery from error
    raise Recovery


class Index:
    def __init__(self, vault, folder, db):
        self.vault, self.folder, self.db = vault, folder, db
        self.changes = 0
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS about (version, vault)")
        if self.db.execute("SELECT version, vault FROM about").fetchall() != [(VERSION, vault)]:
            self.db.executescript(
                "DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS pieces; DELETE FROM about;"
                "CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT UNIQUE, stamp TEXT);"
                "CREATE VIRTUAL TABLE pieces USING fts5(title, heading, body, "
                "tokenize='porter unicode61 remove_diacritics 2');"
            )
            self.db.execute("INSERT INTO about VALUES (?, ?)", (VERSION, vault))
            self.db.commit()

    def scan(self):
        """Brings the index up to date. A generator: every step handles at most one note."""
        known = dict(self.db.execute("SELECT path, stamp FROM files"))
        for folder, folders, names in os.walk(self.vault):
            folders[:] = [name for name in folders if not name.startswith(".")]
            yield
            for name in names:
                if name.startswith(".") or not name.lower().endswith(".md"):
                    continue
                path = os.path.relpath(os.path.join(folder, name), self.vault)
                try:
                    self.update(path, known)
                except (OSError, UnicodeError):
                    pass  # Unreadable, or a link that leads out of the vault.
                yield
        for path in known:
            self.forget(path)
        self.db.commit()

    def update(self, path, known):
        full = os.path.join(self.vault, path)
        info = os.stat(full)
        if not stat.S_ISREG(info.st_mode):
            return
        stamp = f"{info.st_mtime_ns} {info.st_size}"
        if known.pop(path, None) == stamp:
            return
        with open(full, "rb") as handle:
            text = handle.read(MOST_BYTES).decode("utf-8", "replace")
        self.forget(path)
        title = os.path.splitext(os.path.basename(path))[0]
        tags, pieces = split_note(text)
        note = self.db.execute("INSERT INTO files (path, stamp) VALUES (?, ?)", (path, stamp)).lastrowid
        self.db.executemany(
            "INSERT INTO pieces (rowid, title, heading, body) VALUES (?, ?, ?, ?)",
            [(note * PIECES + i, f"{title} {tags}", heading, body) for i, (heading, body) in enumerate(pieces)],
        )
        self.changes += 1
        if self.changes % 200 == 0:
            self.db.commit()

    def forget(self, path):
        row = self.db.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
        if row:
            first = row[0] * PIECES
            self.db.execute("DELETE FROM pieces WHERE rowid BETWEEN ? AND ?", (first, first + PIECES - 1))
            self.db.execute("DELETE FROM files WHERE id = ?", row)

    def find(self, words):
        terms = question_terms(words)
        total = self.db.execute("SELECT count(*) FROM pieces_docsize").fetchone()[0]
        if not terms or not total:
            return []
        # Words found almost everywhere are slow to rank and say little, so rarer ones pick the candidates.
        count = "SELECT count(*) FROM pieces WHERE pieces MATCH ?"
        counts = {term: self.db.execute(count, (f'"{term}"',)).fetchone()[0] for term in terms}
        terms = [term for term in terms if counts[term] or term not in CALLED]
        known = sorted(filter(counts.get, terms), key=counts.get)
        chosen = [term for term in known if counts[term] <= max(500, total / 20)] or known[:1]
        if not chosen:
            return []
        best = self.db.execute(
            "SELECT rowid, heading, body FROM pieces WHERE pieces MATCH ? ORDER BY bm25(pieces, 3, 2, 1) LIMIT 40",
            (" OR ".join(f'"{term}"' for term in chosen),),
        ).fetchall()
        marks = ", ".join("?" * len(best))
        among = f"SELECT rowid FROM pieces WHERE pieces MATCH ? AND rowid IN ({marks})"  # noqa: S608
        rows = [row for row, _, _ in best]
        hits = [{row for (row,) in self.db.execute(among, (f'"{term}"', *rows))} for term in terms]
        # A word that is in no note at all counts most: the notes are then probably about something else.
        weights = [math.log(1 + total / (counts[term] + 0.5)) for term in terms]
        found = {}
        for row, heading, body in best:
            covered = sum(weight for weight, having in zip(weights, hits, strict=True) if row in having)
            if row // PIECES not in found and covered >= COVERAGE * sum(weights):
                found[row // PIECES] = f"{heading}\n{body}" if heading else body
                if len(found) == MOST_FOUND:
                    break
        path = "SELECT path FROM files WHERE id = ?"
        paths = [self.db.execute(path, (note,)).fetchone()[0] for note in found]
        titles = [os.path.splitext(os.path.basename(path))[0] for path in paths]
        return [{"title": title, "text": text} for title, text in zip(titles, found.values(), strict=True)]

    def save(self, text, day, clock):
        _, after = self.append(day, day, f"- {clock} {' '.join(text.split())}\n")
        return {"saved": day, "revision": after}

    def append(self, title, day, lines):
        path = os.path.join(self.folder, title + ".md")
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
        with open(os.open(os.path.join(self.vault, path), flags, 0o600), "r+b", buffering=0) as note:
            before = revision(os.fstat(note.fileno()))
            size = note.seek(0, os.SEEK_END)
            start = f"---\ncreated: {day}\ntags: [orbitpat]\n---\n\n" if not size else ""
            if size:
                note.seek(-1, os.SEEK_END)
                start = "" if note.read(1) == b"\n" else "\n"
            note.write((start + lines).encode())
            os.fsync(note.fileno())
            info = os.fstat(note.fileno())
            after = revision(info)
            if info.st_size != size + len((start + lines).encode()):
                after = None  # Another writer was active. Do not claim this revision for Undo.
        self.update(path, {})
        self.db.commit()
        return before, after

    def read(self, title):
        """The lines of one of our own notes as bytes, and which of them are list entries: {number: text}."""
        try:
            path = os.path.join(self.vault, self.folder, title + ".md")
            with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as note:
                data = note.read()
        except FileNotFoundError:
            return [], {}
        front = FRONT.match(data.decode("utf-8", "replace"))  # Obsidian may write the tags there as a list.
        lines, entries = data.splitlines(keepends=True), {}
        for number, line in enumerate(lines):
            entry = re.match(r"\s*[-*+]\s+(\S.*)", line.decode("utf-8", "replace"))
            if entry and number >= (len(front[0].splitlines()) if front else 0):
                entries[number] = entry[1].strip()
        return lines, entries

    def drop(self, title, texts, expected=None, retry=False, *, require_all=False):
        """Remove matching entries. A request promising confirmation needs every target."""
        path = os.path.join(self.folder, title + ".md")
        full = os.path.join(self.vault, path)
        require_all = require_all or expected is not None
        if not os.path.exists(full):
            if require_all:
                raise Changed
            return
        for _ in range(5):
            if revisions := self._drop(full, title, texts, expected, retry, require_all):
                self.update(path, {})
                self.db.commit()
                return revisions
        raise OSError("the note keeps changing")

    def _drop(self, full, title, texts, expected, retry, require_all):
        """False when somebody else, such as Obsidian, saved the note in the meantime."""

        before = revision(os.stat(full))
        if expected is not None and before != expected:
            raise Changed
        lines, entries = self.read(title)
        original = b"".join(lines) if retry else None
        for text in texts:
            number = next((n for n in reversed(entries) if entries[n] == text), None)
            if number is None:
                if require_all:
                    raise Changed
                continue
            lines[number] = b""
            del entries[number]
        # A finished copy takes the place of the note, so a crash cannot leave half of it.
        with contextlib.ExitStack() as held:
            copy, written, current = prepare_copy(full, lines, retry, held)
            if current != before:
                discard_scratch(copy, written, b"".join(lines))
                return False
            if retry:
                self.removal_started = True
                return retry_drop(copy, full, before, written, original, b"".join(lines))
        os.replace(copy, full)
        self.removal_started = True
        after = revision(os.stat(full))
        # Rename can change ctime. A different inode, size or mtime is not our copy.
        return before, after if revision(written)[:-1] == after[:-1] else None

    def entries(self, title):
        """The list entries of the note, and what was saved in the daily notes, as {line: (note, entry)}."""
        found = {text: (title, text) for text in self.read(title)[1].values()}
        for name in sorted(os.listdir(os.path.join(self.vault, self.folder))):
            if re.fullmatch(r"\d{4}-\d\d-\d\d\.md", name):
                with contextlib.suppress(OSError):  # A link, or not readable.
                    for text in self.read(name[:-3])[1].values():
                        if re.match(r"\d\d:\d\d ", text):
                            found.setdefault(f"{name[:-3]} {text}", (name[:-3], text))
        return found


def prepare_copy(full, lines, retry, held):
    """Reserve and check a new copy before it can ever hold a displaced note."""
    copy = os.path.join(os.path.dirname(full), ".orbitpat-copy")
    if retry or os.path.isfile(copy):
        # A previous operation may have left another writer's data here.
        # Even if the name changes under us, O_EXCL prevents truncation.
        copy += "-" + os.urandom(12).hex()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    written = None
    note = open(os.open(copy, flags, 0o600), "wb")
    try:
        with note:
            # Pin the inode before closing the writer. A replacement cannot reuse
            # its number during verification, even if the original was unlinked.
            pin = os.open(copy, os.O_PATH | os.O_NOFOLLOW)
            held.callback(os.close, pin)
            if not os.path.samestat(os.fstat(note.fileno()), os.fstat(pin)):
                raise Recovery
            note.writelines(lines)
            note.flush()
            written = os.fstat(note.fileno())
            os.fsync(note.fileno())
            os.fchmod(note.fileno(), stat.S_IMODE(os.stat(full).st_mode))
            written = os.fstat(note.fileno())
        if not os.path.samestat(written, os.stat(copy, follow_symlinks=False)):
            raise Recovery
        return copy, written, revision(os.stat(full))
    except OSError as error:
        if written is None:
            raise Recovery from error  # No complete copy to compare with.
        discard_scratch(copy, written, b"".join(lines))
        raise


def serve(index, requests=0, answers=1):
    waiting, scan = b"", index.scan()

    def step():
        nonlocal scan
        try:
            next(scan)
        except (StopIteration, sqlite3.OperationalError):  # Finished, or another window is indexing.
            scan = None

    def answer(request):
        nonlocal scan
        if "save" in request:
            return index.save(request["save"], request["day"], request["time"])
        revisions = None
        if "add" in request:
            revisions = index.append(request["to"], request["day"], "".join(f"- {line}\n" for line in request["add"]))
        title = request.get("lines") or request.get("to") or request.get("from")
        if title:
            if "drop" in request:
                if "revision" in request:
                    revisions = index.drop(title, request["drop"], request["revision"], request.get("retry", False))
                else:
                    known = index.entries(title)
                    if any(line not in known for line in request["drop"]):
                        raise Changed
                    places = [known[line] for line in request["drop"]]
                    for note in {note for note, _ in places}:
                        targets = [text for place, text in places if place == note]
                        changed = index.drop(note, targets, require_all=True)
                        if note == title:
                            revisions = changed
            return {"lines": list(index.entries(title)), "revisions": revisions}
        scan = scan or index.scan()
        deadline = time.monotonic() + CATCH_UP
        while scan and time.monotonic() < deadline:
            step()
        return {"found": index.find(request["find"])}

    while True:
        if not select.select([requests], [], [], 0 if scan else None)[0]:
            step()
            continue
        block = os.read(requests, 65536)
        if not block:
            return
        *lines, waiting = (waiting + block).split(b"\n")
        for line in lines:
            request = json.loads(line)
            # One request may remove entries from several files. A later
            # failure (including indexing) cannot undo an earlier replacement.
            index.removal_started = False
            try:
                result = answer(request)
            except Changed as error:
                if index.removal_started and "revision" not in request:
                    result = {"error": "another note changed after a removal"}
                    if isinstance(error, Recovery):
                        names = recovery_files(os.path.join(index.vault, index.folder))
                        if names:
                            result["recovery"] = names
                else:
                    result = {"changed": True, "recovery": isinstance(error, Recovery)}
            except (OSError, sqlite3.OperationalError) as error:
                result = {"error": str(error)}
                if "drop" in request:
                    result["refused"] = not index.removal_started
            os.write(answers, json.dumps(result).encode() + b"\n")


def main(vault, folder, database):
    try:
        with contextlib.closing(sqlite3.connect(database, timeout=0.5)) as db:
            serve(Index(vault, folder, db))
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        # A damaged index is only a copy. Without it, the next start builds a new one.
        for ending in ("", "-wal", "-shm"):
            if os.path.exists(database + ending):
                os.remove(database + ending)
        raise


if __name__ == "__main__":
    main(*sys.argv[1:4])

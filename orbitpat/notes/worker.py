"""Runs in the sandbox. Indexes a folder of Markdown notes, searches it and saves new notes.

Reads one JSON object per line and answers each with one line:
  {"find": "a question"}     {"found": [{"title": ..., "text": ..., "path": ..., "revision": [...]}], "complete": true}
  {"save": "a text", "day": "2026-12-17", "time": "14:32", "save_id": "id"}
      {"saved": "2026-12-17", "revision": [...], "save_id": "id"}
  {"lines": "About me"}        {"lines": ["2026-12-17: My name is Ana", "2026-12-17 14:32 a text"]}
  {"add": ["2026-12-17: ..."], "to": "About me", "day": "2026-12-17"}   {"lines": [...]}
  {"drop": ["2026-12-17: ..."], "from": "About me"}                     {"lines": [...]}

Indexing happens between requests, one file at a time, so a request never waits for all of it.
"""

import contextlib
import ctypes
import fcntl
import hashlib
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


class Published(Recovery):
    """The exchange happened, but the result could not be verified."""


def revision(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def exchange(first, second, before, original, *, guard=None):
    """Linux RENAME_EXCHANGE keeps the displaced file available for verification."""
    rename = getattr(ctypes.CDLL(None), "renameat2", None)
    # Refuse a busy or changed note before moving it. A writer can still
    # arrive during the exchange, so check again before discarding anything.
    if not verified(second, before, original, lease=True):
        raise Changed
    # The inventory concerns independent paths. This check and the exchange
    # cannot be atomic with their editors, so verify the resulting snapshot too.
    if guard is not None and not guard():
        raise Changed
    if not rename or rename(-100, os.fsencode(first), -100, os.fsencode(second), 2):
        raise Changed  # No safe retry on this filesystem.


@contextlib.contextmanager
def private_stage(path):
    """Reserve a private directory on the same filesystem. Never reuse a recovery directory."""
    folder = os.path.join(os.path.dirname(path), ".orbitpat-copy-private-" + os.urandom(16).hex())
    try:
        os.mkdir(folder, 0o700)
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise Recovery from error
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700 or not same_path(folder, info):
            raise Recovery
        yield folder, fd
    finally:
        with contextlib.suppress(OSError):
            if same_path(folder, os.fstat(fd)):
                os.rmdir(folder)  # Only an empty directory. Leave interrupted work for inspection.
        os.close(fd)


def same_path(path, info):
    return os.path.samestat(info, os.stat(path, follow_symlinks=False))


EMPTY = ".orbitpat-empty"
MOVE = getattr(ctypes.CDLL(None), "renameat2", None)


def scratch_file(copy, *, reuse=True):
    """Lease both fresh and reused files before trusting their emptiness or writing any bytes."""
    empty = os.path.join(os.path.dirname(copy), EMPTY)
    flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_APPEND
    try:
        info = os.lstat(empty) if reuse else None
    except FileNotFoundError:
        info = None
    if info is None:
        fd = os.open(copy, flags | os.O_CREAT | os.O_EXCL, 0o600)
    else:
        if not stat.S_ISREG(info.st_mode) or info.st_size or info.st_nlink != 1 or info.st_uid != os.geteuid():
            raise Recovery
        if not MOVE or MOVE(-100, os.fsencode(empty), -100, os.fsencode(copy), 1):
            if os.path.lexists(copy):
                raise FileExistsError(copy)
            raise Recovery
        try:
            fd = os.open(copy, flags)
        except OSError as error:
            raise Recovery from error
    note = open(fd, "ab")
    try:
        # O_EXCL only reserves a name. An editor may already have written and closed it.
        fcntl.fcntl(note, fcntl.F_SETLEASE, fcntl.F_WRLCK)
        current = os.fstat(fd)
        if (
            (info is not None and not os.path.samestat(info, current))
            or current.st_size
            or current.st_nlink != 1
            or not same_path(copy, current)
            or os.listxattr(fd)
        ):
            raise Recovery
        return note
    except (OSError, AttributeError, Recovery) as error:
        note.close()
        raise Recovery from error


def retire(path, note, stage):
    """Move the exposed name intact, then check what actually moved under the held directory."""
    folder, fd = stage
    move = getattr(ctypes.CDLL(None), "renameat2", None)
    name = os.urandom(16).hex()
    if not move or not same_path(folder, os.fstat(fd)):
        return False
    if move(-100, os.fsencode(path), fd, os.fsencode(name), 1):  # RENAME_NOREPLACE
        return False
    moved = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not os.path.samestat(moved, os.fstat(note.fileno())) or moved.st_nlink != 1:
        return False  # Someone replaced the exposed name. Preserve their file in the directory.
    if not same_path(folder, os.fstat(fd)):
        return False
    # A name can be replaced even inside a 0700 directory. Clear only the
    # already verified, exclusively leased descriptor. Never unlink by name.
    os.ftruncate(note.fileno(), 0)
    if stat.S_IMODE(moved.st_mode) != 0o600:
        os.fchmod(note.fileno(), 0o600)
    os.fdatasync(note.fileno())
    if not os.path.samestat(moved, os.stat(name, dir_fd=fd, follow_symlinks=False)):
        return False
    empty = os.path.join(os.path.dirname(path), EMPTY)
    if move(fd, os.fsencode(name), -100, os.fsencode(empty), 1):
        return False
    return (
        same_path(folder, os.fstat(fd))
        and not os.path.lexists(path)
        and same_path(empty, moved)
        and os.fstat(note.fileno()).st_nlink == 1
    )


def verified(path, expected, contents, *, lease=False, installed=None, scratch=False, stage=None):
    """Renaming changes ctime. Check the actual bytes and protect any open writer before cleanup."""

    def matches(info):
        actual = revision(info)
        return actual == expected if scratch else actual[:-1] == expected[:-1]

    try:
        flags = os.O_RDWR if stage or lease else os.O_RDONLY
        with open(os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as note:
            info = os.fstat(note.fileno())
            if not matches(info) or not stat.S_ISREG(info.st_mode):
                return False
            if stage or lease:
                # Refuse before publication if we cannot later retire this file.
                # Reacquire on the displaced inode to catch a writer at exchange.
                if info.st_nlink != 1 or info.st_uid != os.geteuid() or os.listxattr(note.fileno()):
                    return False
                fcntl.fcntl(note, fcntl.F_SETLEASE, fcntl.F_WRLCK)
            if note.read(len(contents) + 1) != contents:
                return False
            # The exchange might have installed a substituted or edited scratch
            # file. Keep the original under lease until the live copy checks out.
            if installed and not verified(*installed, lease=True):
                return False
            if not matches(os.stat(path, follow_symlinks=False)):
                return False
            if stage:
                return retire(path, note, stage)
            return True
    except (OSError, AttributeError):
        return False


def discard_scratch(path, written, contents):
    """Keep the copy for recovery unless it is still exactly what we prepared."""
    with private_stage(path) as stage:
        if not verified(path, revision(written), contents, scratch=True, stage=stage):
            raise Recovery


def recovery_files(folder):
    """The hidden copies left in a note's folder for a human to reconcile."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    copies = [name for name in names if name == ".orbitpat-copy" or name.startswith(".orbitpat-copy-")]
    if EMPTY in names:
        try:
            if os.lstat(os.path.join(folder, EMPTY)).st_size:
                copies.append(EMPTY)
        except OSError:
            copies.append(EMPTY)
    return sorted(copies)


def publish_drop(backup, full, before, written, original, replacement, stage, *, guard=None):
    """Exchange once. Neither path can be trusted as a source for rollback."""
    try:
        if guard is None:
            exchange(backup, full, before, original)
        else:
            exchange(backup, full, before, original, guard=guard)
    except Changed:
        discard_scratch(backup, written, replacement)
        raise
    written = revision(written)
    if verified(backup, before, original, installed=(full, written, replacement), stage=stage):
        with contextlib.suppress(OSError):
            after = revision(os.stat(full, follow_symlinks=False))
            if written[:-1] == after[:-1] and verified(full, after, replacement, lease=True):
                return before, after

    # Keep both paths in place. If the displaced version is missing or
    # changed, save the original bytes under a fresh, exclusive name.
    if not verified(backup, before, original):
        try:
            path = backup + "-" + os.urandom(12).hex()
            with scratch_file(path, reuse=False) as saved:
                saved.write(original)
                saved.flush()
                os.fsync(saved.fileno())
        except (OSError, Recovery) as error:
            raise Published from error
    raise Published


class Index:
    def __init__(self, vault, folder, db):
        self.vault, self.folder, self.db = vault, folder, db
        self.changes = 0
        self.index_pending = False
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
        complete = True

        def failed(error):
            nonlocal complete
            complete = False

        known = dict(self.db.execute("SELECT path, stamp FROM files"))
        for folder, folders, names in os.walk(self.vault, onerror=failed):
            folders[:] = [name for name in folders if not name.startswith(".")]
            yield
            for name in names:
                if name.startswith(".") or not name.lower().endswith(".md"):
                    continue
                path = os.path.relpath(os.path.join(folder, name), self.vault)
                try:
                    if self.update(path, known) is False:
                        complete = False
                except (OSError, UnicodeError):
                    complete = False  # Unreadable, or a link that leads out of the vault.
                yield
        for path in known:
            self.forget(path)
        self.db.commit()
        # A note at the piece limit might have been truncated on an earlier run.
        capped = self.db.execute("SELECT 1 FROM pieces_docsize WHERE id % ? = ? LIMIT 1", (PIECES, PIECES - 1))
        return complete and capped.fetchone() is None

    def update(self, path, known):
        full = os.path.join(self.vault, path)
        info = os.stat(full)
        if not stat.S_ISREG(info.st_mode):
            return
        stamp = str(revision(info))
        if known.pop(path, None) == stamp:
            return info.st_size <= MOST_BYTES
        with open(full, "rb") as handle:
            text = handle.read(MOST_BYTES).decode("utf-8", "replace")
            if str(revision(os.fstat(handle.fileno()))) != stamp:
                return False  # The next scan will see the new version.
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
        return info.st_size <= MOST_BYTES

    def forget(self, path):
        row = self.db.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
        if row:
            first = row[0] * PIECES
            self.db.execute("DELETE FROM pieces WHERE rowid BETWEEN ? AND ?", (first, first + PIECES - 1))
            self.db.execute("DELETE FROM files WHERE id = ?", row)

    def boiler_contacts(self):
        """Read the live labels, never a possibly stale or incomplete search index."""

        def failed(error):
            raise error

        # A missing file could contain a second number. Refuse on incomplete coverage,
        # including a linked directory, or when the vault changes during this read.
        deadline = time.monotonic() + 0.5

        def inventory():
            files, snapshot = {}, {}
            size = 0
            for folder, dirs, names in os.walk(self.vault, onerror=failed):
                snapshot[os.path.relpath(folder, self.vault)] = revision(os.stat(folder, follow_symlinks=False))
                dirs[:] = [name for name in dirs if not name.startswith(".")]
                if any(os.path.islink(os.path.join(folder, name)) for name in dirs):
                    raise Changed
                if time.monotonic() > deadline:
                    raise Changed
                for name in names:
                    if name.startswith(".") or not name.lower().endswith(".md"):
                        continue
                    path = os.path.join(folder, name)
                    info = os.stat(path, follow_symlinks=False)
                    size += info.st_size
                    if not stat.S_ISREG(info.st_mode) or info.st_size > MOST_BYTES or size > 8 * 1024 * 1024:
                        raise Changed
                    files[path] = snapshot[os.path.relpath(path, self.vault)] = revision(info)
                if len(snapshot) > 512:
                    raise Changed
            return files, snapshot

        try:
            files, snapshot = inventory()
            found = []
            for path, stamp in files.items():
                with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as note:
                    if time.monotonic() > deadline or revision(os.fstat(note.fileno())) != stamp:
                        return {}
                    raw = note.read(MOST_BYTES + 1)
                    if len(raw) != stamp[2] or revision(os.fstat(note.fileno())) != stamp:
                        return {}
                text = FRONT.sub("", raw.decode("utf-8-sig"))
                for line in text.splitlines():
                    if re.match(r"^(?:the )?boiler\b.*\bnumber\b", line.strip(), re.I):
                        if len(found) >= 40 or len(line) > PIECE:
                            return {}
                        found.append({"title": os.path.splitext(os.path.basename(path))[0], "text": line.strip()})
            if (files, snapshot) == inventory():
                return {"contacts": found, "snapshot": snapshot}
            return {}
        except (Changed, OSError, UnicodeError):
            return {}

    def find(self, words):
        self.stale = False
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
            # A second worker may recycle a file ID as soon as this statement finishes.
            "SELECT pieces.rowid, heading, body, files.path, files.stamp FROM pieces "
            "JOIN files ON files.id = pieces.rowid / ? WHERE pieces MATCH ? ORDER BY bm25(pieces, 3, 2, 1) LIMIT 40",
            (PIECES, " OR ".join(f'"{term}"' for term in chosen)),
        ).fetchall()
        marks = ", ".join("?" * len(best))
        among = f"SELECT rowid FROM pieces WHERE pieces MATCH ? AND rowid IN ({marks})"  # noqa: S608
        rows = [item[0] for item in best]
        hits = [{row for (row,) in self.db.execute(among, (f'"{term}"', *rows))} for term in terms]
        # A word that is in no note at all counts most: the notes are then probably about something else.
        weights = [math.log(1 + total / (counts[term] + 0.5)) for term in terms]
        found = {}
        for row, heading, body, path, stamp in best:
            covered = sum(weight for weight, having in zip(weights, hits, strict=True) if row in having)
            if (path, stamp) not in found and covered >= COVERAGE * sum(weights):
                found[path, stamp] = f"{heading}\n{body}" if heading else body
                if len(found) == MOST_FOUND:
                    break
        # A scan can be incomplete or blocked, even across a worker restart.
        # Never pass a stale snippet from a deleted or superseded note to a model.
        results = []
        for note, text in found.items():
            path, stamp = note
            with contextlib.suppress(OSError):
                current = revision(os.stat(os.path.join(self.vault, path), follow_symlinks=False))
                if str(current) == stamp:
                    results.append(
                        {
                            "title": os.path.splitext(os.path.basename(path))[0],
                            "text": text,
                            "path": path,
                            "revision": current,
                        }
                    )
                    continue
            self.stale = True
        return results

    def refresh(self, path):
        """The Markdown mutation already succeeded. Only the search cache can be retried."""
        try:
            self.update(path, {})
            self.db.commit()
        except (sqlite3.Error, OSError):
            self.index_pending = True
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()

    def save(self, text, day, clock, original=None):
        before, after = self.append(day, day, f"- {clock} {' '.join(text.split())}\n", original=original)
        return {"saved": day, "revision": after, "before": before}

    def append(self, title, day, lines, *, original=None):
        path = os.path.join(self.folder, title + ".md")
        flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW
        if original is None:
            flags |= os.O_CREAT
        with open(os.open(os.path.join(self.vault, path), flags, 0o600), "r+b", buffering=0) as note:
            before = revision(os.fstat(note.fileno()))
            size = before[2]
            if original is not None:
                if before != original:
                    raise Changed("the source note changed")
                prefix = self.prefix_digest(note, size)
                if revision(os.fstat(note.fileno())) != before:
                    raise Changed("the source note changed")
            start = f"---\ncreated: {day}\ntags: [orbitpat]\n---\n\n" if not size else ""
            if size:
                note.seek(-1, os.SEEK_END)
                start = "" if note.read(1) == b"\n" else "\n"
            payload = (start + lines).encode()
            self.append_started = True
            if note.write(payload) != len(payload):
                raise OSError("incomplete note write")
            os.fsync(note.fileno())
            after = revision(os.fstat(note.fileno()))
            note.seek(size)
            if note.read(len(payload) + 1) != payload or (
                original is not None and self.prefix_digest(note, size) != prefix
            ):
                raise OSError("the saved entry changed")
            self.refresh(path)
            # A successful flush on a displaced descriptor says nothing about the live note.
            if revision(os.stat(os.path.join(self.vault, path), follow_symlinks=False)) != after:
                raise OSError("the saved note changed")
        return before, after

    @staticmethod
    def prefix_digest(note, size):
        note.seek(0)
        digest = hashlib.sha256()
        while size:
            block = note.read(min(size, MOST_BYTES))
            if not block:
                raise OSError("the source note was truncated")
            size -= len(block)
            digest.update(block)
        return digest.digest()

    def read(self, title, *, required=False):
        """The lines of one of our own notes as bytes, and which of them are list entries: {number: text}."""
        try:
            path = os.path.join(self.vault, self.folder, title + ".md")
            with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as note:
                info = os.fstat(note.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise OSError("the note is not a regular file")
                data = note.read()
                if revision(info) != revision(os.stat(path, follow_symlinks=False)):
                    raise OSError("the note changed during the read")
                try:
                    data.decode("utf-8")
                except UnicodeDecodeError as error:
                    raise OSError("could not read the note as UTF-8") from error
        except FileNotFoundError:
            if required:
                raise
            return [], {}
        front = FRONT.match(data.decode("utf-8", "replace"))  # Obsidian may write the tags there as a list.
        lines, entries = data.splitlines(keepends=True), {}
        for number, line in enumerate(lines):
            entry = re.match(r"\s*[-*+]\s+(\S.*)", line.decode("utf-8", "replace"))
            if entry and number >= (len(front[0].splitlines()) if front else 0):
                entries[number] = entry[1].strip()
        return lines, entries

    def drop(self, title, texts, expected=None, retry=False, *, require_all=False, guard=None):
        """Remove matching entries. A request promising confirmation needs every target."""
        path = os.path.join(self.folder, title + ".md")
        full = os.path.join(self.vault, path)
        require_all = require_all or expected is not None
        if not os.path.exists(full):
            if require_all:
                raise Changed
            return
        for _ in range(5):
            if revisions := self._drop(full, title, texts, expected, retry, require_all, guard):
                self.refresh(path)
                return revisions
        raise OSError("the note keeps changing")

    def _drop(self, full, title, texts, expected, retry, require_all, guard):
        """False when somebody else, such as Obsidian, saved the note in the meantime."""

        before = revision(os.stat(full))
        if expected is not None and before != expected:
            raise Changed
        lines, entries = self.read(title)
        original = b"".join(lines)
        for text in texts:
            number = next((n for n in reversed(entries) if entries[n] == text), None)
            if number is None:
                if require_all:
                    raise Changed
                continue
            lines[number] = b""
            del entries[number]
            if expected is None and text in entries.values():
                raise Changed  # A duplicate appeared since the lookup.
        # A finished copy takes the place of the note, so a crash cannot leave half of it.
        with contextlib.ExitStack() as held:
            copy, written, current = prepare_copy(full, lines, retry, held)
            # A different file can introduce an alternative while this one is being prepared.
            if guard and not guard():
                discard_scratch(copy, written, b"".join(lines))
                raise Changed
            if current != before:
                discard_scratch(copy, written, b"".join(lines))
                return False
            # Even the first Undo must preserve a save between the final check
            # and publication. Keep the prepared inode pinned through verification.
            stage = held.enter_context(private_stage(copy))
            try:
                result = publish_drop(copy, full, before, written, original, b"".join(lines), stage, guard=guard)
            except Published:
                self.removal_started = True
                raise
            self.removal_started = True
            return result

    def inventory(self, title):
        folder = os.path.join(self.vault, self.folder)
        return {
            name: revision(os.stat(os.path.join(folder, name), follow_symlinks=False))
            for name in os.listdir(folder)
            if name == title + ".md" or re.fullmatch(r"\d{4}-\d\d-\d\d\.md", name)
        }

    def entries(self, title, *, snapshot=None):
        """The list entries of the note, and what was saved in the daily notes, as {line: (note, entry)}."""
        # A repeated key has no unique address for a named removal.
        found = {}

        def add(key, note, text):
            found[key] = None if key in found else (note, text)

        # A partial scan cannot establish that the target is unique or gone.
        names = self.inventory(title)
        for text in self.read(title, required=title + ".md" in names)[1].values():
            add(text, title, text)
        for name in sorted(names):
            if name != title + ".md":
                for text in self.read(name[:-3], required=True)[1].values():
                    if re.match(r"\d\d:\d\d ", text):
                        add(f"{name[:-3]} {text}", name[:-3], text)
        if names != self.inventory(title):
            raise OSError("the notes changed during the lookup")
        if snapshot is not None:
            snapshot.update(names)
        return found


def prepare_copy(full, lines, retry, held):
    """Reserve and check a new copy before it can ever hold a displaced note."""
    copy = os.path.join(os.path.dirname(full), ".orbitpat-copy")
    if retry or os.path.isfile(copy):
        # A previous operation may have left another writer's data here.
        # Even if the name changes under us, O_EXCL prevents truncation.
        copy += "-" + os.urandom(12).hex()
    written = None
    note = scratch_file(copy)
    try:
        with note:
            # Pin the inode before closing the writer. A replacement cannot reuse
            # its number during verification, even if the original was unlinked.
            pin = os.open(copy, os.O_PATH | os.O_NOFOLLOW)
            held.callback(os.close, pin)
            if not os.path.samestat(os.fstat(note.fileno()), os.fstat(pin)):
                raise Recovery
            if stat.S_IMODE(os.fstat(note.fileno()).st_mode) != 0o600:
                os.fchmod(note.fileno(), 0o600)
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


def search_while_locked(index, words):
    """For a small vault, check the Markdown directly using the same ranking in memory only."""
    deadline = time.monotonic() + 0.1
    with contextlib.closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        live = Index(index.vault, index.folder, db)
        scan = live.scan()
        # Bound both time and space. Never substitute a partial list for a negative result.
        for _ in range(16):
            if time.monotonic() >= deadline:
                break
            try:
                next(scan)
            except StopIteration as done:
                if done.value:
                    return {"found": live.find(words), "complete": not live.stale}
                break
    return {"found": [], "complete": False}


def serve(index, requests=0, answers=1):
    waiting, scan = b"", index.scan()

    def step():
        nonlocal scan
        try:
            next(scan)
        except StopIteration as done:
            scan = None
            return done.value
        except sqlite3.OperationalError as error:  # Another window may be indexing.
            index.db.rollback()
            scan = None
            if getattr(error, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return "locked"
            return False

    def answer(request):
        nonlocal scan
        if "save" in request:
            return index.save(request["save"], request["day"], request["time"], request.get("original"))
        revisions = None
        if "add" in request:
            revisions = index.append(request["to"], request["day"], "".join(f"- {line}\n" for line in request["add"]))
        title = request.get("lines") or request.get("to") or request.get("from")
        if title:
            changed_files = {}
            selection = None
            if "drop" in request:
                if "revision" in request:
                    if "report" in request or request.get("confirm"):
                        # An offer or receipt can have a matching copy in another daily note.
                        index.entries(request.get("report", title))
                    revisions = index.drop(title, request["drop"], request["revision"], request.get("retry", False))
                    changed_files[title + ".md"] = revisions[1]
                    removed.extend(request["drop"])
                else:
                    # Only the inventory against which the user’s selection was resolved is authorized.
                    selection = request.get("selection")
                    # The legacy exact-line operation does not carry a user selection.
                    if request.get("confirm") and not selection:
                        raise Changed

                    def guard():
                        try:
                            return selection == index.inventory(title)
                        except OSError:
                            return False

                    known = index.entries(title)
                    if selection is not None and not guard():
                        raise Changed
                    if any(line not in known for line in request["drop"]):
                        raise Changed
                    if any(known[line] is None for line in request["drop"]):
                        return {"ambiguous": True}
                    places = [known[line] for line in request["drop"]]
                    for note in dict.fromkeys(note for note, _ in places):
                        targets = [text for place, text in places if place == note]
                        options = {}
                        if selection is not None:
                            options = {"expected": selection[note + ".md"], "guard": guard}
                        changed = index.drop(note, targets, require_all=True, **options)
                        changed_files[note + ".md"] = changed[1]
                        if selection is not None:
                            selection[note + ".md"] = changed[1]
                        removed.extend(line for line in request["drop"] if known[line][0] == note)
                        if note == title:
                            revisions = changed
            report = request.get("report", title)
            if "lines" in request or request.get("confirm"):
                snapshot = {}
                lines = list(index.entries(report, snapshot=snapshot))
                if (selection is not None and selection != snapshot) or any(
                    snapshot.get(name) != stamp for name, stamp in changed_files.items()
                ):
                    raise Changed
                return {"lines": lines, "revisions": revisions, "snapshot": snapshot, "committed": changed_files}
            return {"lines": list(index.entries(report)), "revisions": revisions}
        if request.get("boiler"):
            return index.boiler_contacts() or {"contacts": []}
        # A background walk may have enumerated a directory before the question arrived.
        # Finish that walk, then require a fresh pass before calling a miss conclusive.
        words = request["find"]
        deadline = time.monotonic() + (0.25 if request.get("retry") else CATCH_UP)
        fresh = scan is None
        scan = scan or index.scan()
        while time.monotonic() < deadline:
            result = step()
            if result == "locked":
                return search_while_locked(index, words)
            if scan is None:
                if fresh:
                    return {"found": index.find(words), "complete": result is True and not index.stale}
                scan, fresh = index.scan(), True
        return {"found": index.find(words), "complete": False}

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
            # failure cannot undo an earlier replacement.
            removed = []
            index.removal_started = index.append_started = index.index_pending = False
            try:
                result = answer(request)
            except Changed as error:
                if index.removal_started and "revision" not in request:
                    reason = (
                        "another note changed after a removal" if removed else "could not verify the exchanged note"
                    )
                    result = {"error": reason}
                    if isinstance(error, Recovery):
                        names = recovery_files(os.path.join(index.vault, index.folder))
                        if names:
                            result["recovery"] = names
                else:
                    result = {"changed": True, "recovery": isinstance(error, Recovery)}
                    if index.removal_started:
                        result["published"] = True
            except (OSError, sqlite3.OperationalError) as error:
                result = {"error": str(error)}
                if index.append_started:
                    result["unconfirmed"] = True
                if "drop" in request:
                    result["refused"] = not index.removal_started
            if "drop" in request:
                result["removed"] = removed
            if "save" in request and "save_id" in request:
                result["save_id"] = request["save_id"]
            if index.index_pending:
                result["index_pending"] = True
                scan = None  # The next search starts with a fresh view of the index.
            os.write(answers, json.dumps(result).encode() + b"\n")


def main(vault, folder, database, expected="null"):
    # The host can rename either directory between constructing the command
    # and entering the sandbox. Never accept requests on a different mount.
    if mount := json.loads(expected):
        for path, identity, follow in ((vault, mount[0], True), (os.path.join(vault, folder), mount[1], False)):
            try:
                info = os.stat(path, follow_symlinks=follow)
                actual = [info.st_dev, info.st_ino]
            except FileNotFoundError:
                actual = None
            if actual != identity:
                return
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
    main(*sys.argv[1:5])

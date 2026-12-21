"""Notes in a folder of Markdown files that Obsidian can open too.

The search index and all reading and writing of notes live in worker.py, in a sandbox of its own.
That sandbox shows the vault read-only, except for the one folder that belongs to Orbitpat. The
models never see the vault, only the snippets that end up in a question.
"""

import json
import os
import select
import subprocess as sp
import threading
import time
from pathlib import Path

from .. import processes, safety, sandbox
from ..asking import for_a_note
from ..config import default_vault
from ..context import Snippet
from . import facts

FOLDER = "Orbitpat"
WORKER = Path(__file__).resolve().with_name("worker.py")


def note_in(words):
    """The text to save when the words ask for a note, otherwise an empty string."""
    return "" if safety.urgent(words) else for_a_note(words)  # "Remember that I took thirty pills" needs help.


class NoteChanged(RuntimeError):
    """The original entry can no longer be identified safely."""

    def __init__(self, recovery=False):
        super().__init__()
        self.recovery = recovery


class Unconfirmed(RuntimeError):
    """A complete request reached the pipe, but the worker did not report its outcome."""

    def __init__(self, message="", recovery=False):
        super().__init__(message)
        self.recovery = recovery


class NotSent(RuntimeError):
    """The worker never got a complete request."""


class RemovalRefused(RuntimeError):
    """The worker stopped before changing any of the requested notes."""


def valid_revision(value):
    """The device, inode, size, mtime and ctime returned by worker.revision."""
    return isinstance(value, list) and len(value) == 5 and all(type(part) is int for part in value)


class Notes:
    def __init__(self, config):
        self.vault = config.vault
        self.index = config.data_dir / "notes"
        self.threads = config.threads
        self.on = config.notes
        self.lock = threading.Lock()
        self.process = None
        self.can_save = False
        self.saved = ""  # the last line that save() wrote, as facts() gives it
        self.saved_in = self.saved_revision = None
        self.interrupted = None  # The exchange whose write could not be confirmed.
        self.learned = {}  # The original lines, so Undo cannot remove a later, equal fact.
        self.revision = None  # Last confirmed revision of the note about the user.

    def command(self):
        self.index.mkdir(parents=True, exist_ok=True)
        folder = self.vault / FOLDER
        # A link could lead anywhere, so it never becomes writable.
        self.can_save = folder.is_dir() and not folder.is_symlink()
        writable = [self.index, folder] if self.can_save else [self.index]
        cmd = sandbox.command([self.vault, WORKER], writable=writable, threads=self.threads)
        cmd += ["/usr/bin/python3", "-I", str(WORKER)]
        cmd += [str(self.vault.resolve()), FOLDER, str(self.index.resolve() / "index.db")]
        return processes.low_priority(cmd)

    def _start(self):
        if processes.closing.is_set():
            raise RuntimeError("closing")
        if self.process is None or self.process.poll() is not None:
            self._discard()
            self.process = processes.start(self.command(), stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)
        return self.process

    def _discard(self):
        process, self.process = self.process, None
        if process is None:
            return
        processes.children.discard(process)
        process.kill()
        process.wait()
        process.stdin.close()
        process.stdout.close()

    def _request(self, message, seconds, wanted=lambda: True, *, eligible=None):
        processes.check_request()
        if not self.on:
            raise RuntimeError("notes are off")
        try:
            process = self._start()
        except (OSError, RuntimeError) as error:
            raise NotSent(str(error)) from error
        # A statement can gain another owner even while the worker is starting.
        if eligible is not None:
            message["drop"] = [line for line in message["drop"] if eligible(line)]
            if not message["drop"]:
                return
        request = json.dumps(message).encode() + b"\n"
        # Keep the worker lock until we give up ownership. A queued request cannot interrupt
        # an independent Undo, nor can a late Stop reach the worker's next caller.
        with processes.using(process):
            if not wanted() or not self.on:
                raise processes.Cancelled("the note request was stopped")
            answer = self._exchange(process, request, seconds)
        try:
            answer = json.loads(answer)
        except ValueError as error:
            raise Unconfirmed("invalid reply from the notes program") from error
        if not isinstance(answer, dict):
            raise Unconfirmed("invalid reply from the notes program")
        if answer.get("changed"):
            raise NoteChanged(answer.get("recovery", False))
        if "error" in answer:
            if "drop" in message:
                if answer.get("refused"):
                    raise RemovalRefused(answer["error"])
                raise Unconfirmed(answer["error"], recovery=bool(answer.get("recovery")))
            raise RuntimeError(answer["error"])
        # Validate before publishing a receipt or changing ownership. An
        # incomplete reply to a read cannot have dispatched a deletion.
        if "save" in message:
            if answer.get("saved") != message["day"] or not valid_revision(answer.get("revision")):
                raise Unconfirmed("incomplete save receipt")
            return answer
        if "lines" in message or "add" in message or "drop" in message:
            lines = answer.get("lines")
            if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                raise Unconfirmed("invalid note entries")
        if "add" not in message and "drop" not in message:
            return answer  # Only writes can change the revision associated with Undo.
        # A lookup by text can select only timestamped daily entries. The
        # worker then explicitly reports no change to About me. An omitted
        # field is never that acknowledgement, even for a daily deletion.
        if (
            "revisions" in answer
            and answer["revisions"] is None
            and "revision" not in message
            and "drop" in message
            and all(facts.CLOCK.match(line) for line in message["drop"])
        ):
            return answer
        revisions = answer.get("revisions")
        if not isinstance(revisions, list) or len(revisions) != 2 or not all(map(valid_revision, revisions)):
            raise Unconfirmed("incomplete note revisions")
        before, after = revisions
        if "revision" in message and before != message["revision"]:
            raise Unconfirmed("unexpected original revision")
        if message.get("from", facts.NOTE) == facts.NOTE:
            if before != self.revision:
                self.learned.clear()  # An intervening edit was not ours.
            self.revision = after
        return answer

    def _exchange(self, process, request, seconds):
        sent = False
        try:
            sent = process.stdin.write(request) == len(request)
            if not sent:
                raise RuntimeError("incomplete note request")
            answer, deadline = b"", time.monotonic() + seconds
            while not answer.endswith(b"\n"):
                if not select.select([process.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                    raise RuntimeError("the notes did not answer in time")
                block = os.read(process.stdout.fileno(), 65536)
                if not block:
                    raise RuntimeError("the notes program stopped")
                answer += block
        except Exception as error:
            self._discard()  # A late answer must not be taken for the next one.
            if sent:
                raise Unconfirmed(str(error)) from error
            # Only the final newline dispatches the JSON. Discarding the
            # worker also discards any prefix from a short write.
            raise NotSent(str(error)) from error
        return answer

    def prepare(self):
        """Starts indexing in the background, so that the first question need not wait for it."""
        with self.lock:
            if self.on and self.vault.is_dir():
                try:
                    self._start()
                except (OSError, RuntimeError) as error:
                    processes.note(f"notes unavailable: {error}")

    def find(self, words):
        with self.lock:
            if not self.on or not self.vault.is_dir():
                return []
            found = self._request({"find": words}, 2)["found"]
        return [Snippet("Note", item["title"], item["text"]) for item in found]

    def save(self, text, *, wanted=lambda: True, receipt=None):
        """Adds the text to today's note and returns the title of that note."""
        with self.lock:
            processes.check_request()
            if not self.on or not wanted():
                raise RuntimeError("the note request was stopped")
            self._open_folder()
            # The sandbox does not know the time zone.
            day, clock = time.strftime("%Y-%m-%d %H:%M").split()
            entry = f"{clock} {' '.join(text.split())}"
            self.interrupted = None
            try:
                result = self._request({"save": text, "day": day, "time": clock}, 10, wanted)
            except (OSError, RuntimeError):
                self.interrupted = receipt
                raise
            self.saved = f"{day} {entry}"
            self.saved_in, self.saved_revision = receipt, result["revision"]
            if receipt is not None:
                receipt.append(self.saved)
            return result["saved"]

    def saved_for(self, receipt):
        """Wait for a stopped save to relinquish the worker before interpreting 'that'."""
        with self.lock:
            if self.interrupted is receipt or (receipt and self.saved_in is not receipt):
                raise Unconfirmed
            return self.saved if self.saved_in is receipt else None

    def _open_folder(self):
        if not self.vault.is_dir():
            # Only the default vault is made from nothing: another one may be on a missing disk.
            self.vault.mkdir(parents=self.vault == default_vault())
        folder = self.vault / FOLDER
        if not self.can_save or not folder.is_dir():
            folder.mkdir(exist_ok=True)
            self._discard()  # The folder is new, so the sandbox has to be set up again.

    def facts(self):
        """The lines of the note about the user and of the daily notes, oldest first."""
        with self.lock:
            return self._facts()

    def unknown(self, statements):
        """Those that the note does not say yet."""
        with self.lock:
            return facts.new(statements, facts.about_user(self._facts())) if self.on else []

    def learn(self, found):
        """Adds facts that are not in the note yet. Returns the new lines."""
        with self.lock:
            found = facts.new(found, facts.about_user(self._facts())) if self.on and found else []
            if not self.on or not found:
                return []
            self._open_folder()
            day = time.strftime("%Y-%m-%d")
            lines = [f"{day}: {fact}" for fact in found]
            self._request({"add": lines, "to": facts.NOTE, "day": day}, 10)
            self.learned.update((line, line) for line in lines)
            return lines

    def _facts(self):
        if not (self.vault / FOLDER).is_dir():
            return []
        return sorted(self._request({"lines": facts.NOTE}, 5)["lines"], key=facts.day)

    def unlearn(self, lines, *, wanted=lambda: True, owned=False, retry=False, receipt=None, eligible=None):
        with self.lock:
            processes.check_request()
            if not self.on or not wanted():
                raise processes.Cancelled("the note request was stopped")
            message = {"from": facts.NOTE}
            if receipt is not None:
                if self.saved_in is not receipt or self.saved_revision is None:
                    raise NoteChanged
                day, entry = self.saved.split(" ", 1)
                self._request({"from": day, "drop": [entry], "revision": self.saved_revision}, 10, wanted)
                return
            if owned:
                if eligible is not None:
                    lines = [line for line in lines if eligible(line)]
                    if not lines:
                        return []
                if self.revision is None or any(line not in self.learned for line in lines):
                    raise NoteChanged
                if not retry and any(self.learned.get(line) is not line for line in lines):
                    raise NoteChanged
                lines = [line for line in lines if self.learned.get(line) is line]
                if not lines:
                    return []
                message["revision"] = self.revision
                if retry:
                    message["retry"] = True
            try:
                self._open_folder()
            except OSError as error:
                raise NotSent(str(error)) from error
            message["drop"] = lines
            self._request(message, 10, wanted, eligible=eligible)
            for line in message["drop"]:
                self.learned.pop(line, None)
            return message["drop"]

    def stop(self):
        process = self.process
        if process is not None:
            process.kill()  # Ends a request that is still waiting, which then lets go of the lock.
        with self.lock:
            self._discard()
            self.interrupted = None

    def switch(self, on):
        self.on = on
        if on:
            self.prepare()
        else:
            self.stop()

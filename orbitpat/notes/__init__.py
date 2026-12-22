"""Notes in a folder of Markdown files that Obsidian can open too.

The search index and all reading and writing of notes live in worker.py, in a sandbox of its own.
That sandbox shows the vault read-only, except for the one folder that belongs to Orbitpat. The
models never see the vault, only the snippets that end up in a question.
"""

import json
import os
import re
import secrets
import select
import subprocess as sp
import threading
import time
from pathlib import Path
from typing import NamedTuple

from .. import processes, safety, sandbox
from ..asking import for_a_note
from ..config import default_vault
from ..context import BOILER, REQUEST, Snippet, service_number
from . import facts

FOLDER = "Orbitpat"
WORKER = Path(__file__).resolve().with_name("worker.py")
DAILY_FILE = re.compile(r"\d{4}-\d\d-\d\d\.md")


def note_in(words, history=()):
    """The text to save when the words ask for a note, otherwise an empty string."""
    return "" if safety.urgent(words, history) else for_a_note(words)  # "Remember that I took thirty pills" needs help.


class NoteChanged(RuntimeError):
    """The original entry can no longer be identified safely."""

    def __init__(self, recovery=False, published=False):
        super().__init__()
        self.recovery = recovery
        self.published = published


class Unconfirmed(RuntimeError):
    """A complete request reached the pipe, but the worker did not report its outcome."""

    def __init__(self, message="", recovery=False, removed=()):
        super().__init__(message)
        self.recovery = recovery
        self.removed = removed


class NotSent(RuntimeError):
    """The worker never got a complete request."""


class RemovalRefused(RuntimeError):
    """The worker stopped before changing any of the requested notes."""

    def __init__(self, message="", *, ambiguous=False):
        super().__init__(message)
        self.ambiguous = ambiguous


def valid_revision(value):
    """The device, inode, size, mtime and ctime returned by worker.revision."""
    return isinstance(value, list) and len(value) == 5 and all(type(part) is int for part in value)


def unchanged(path, stamp):
    """Check a worker revision without opening note contents in the window process."""
    try:
        info = path.stat(follow_symlinks=False)
        return stamp == [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns] and os.access(
            path, os.R_OK
        )
    except OSError:
        return False


class Entries(list):
    """Keep the particular read or write with its lines, even when delivery waits."""

    def __init__(self, lines, snapshot):
        super().__init__(lines)
        self.snapshot = snapshot


class Proof(NamedTuple):
    access: object
    generation: int
    mount: tuple
    inventory: bool
    files: dict


def filename(line):
    return (facts.day(line) if facts.CLOCK.match(line) else facts.NOTE) + ".md"


def valid_snapshot(snapshot):
    return isinstance(snapshot, dict) and all(
        (name == facts.NOTE + ".md" or DAILY_FILE.fullmatch(name)) and valid_revision(stamp)
        for name, stamp in snapshot.items()
    )


class Search(list):
    """Distinguish a search with no hits from one that could not check all the notes."""

    def __init__(self, snippets=(), *, complete=False):
        super().__init__(snippets)
        self.complete = complete


def incomplete_answer(words, snippets):
    """The window and answer runner must agree when a missing note could change the answer."""
    if not isinstance(snippets, Search) or snippets.complete:
        return ""
    # Ask for another search on explicit or mixed requests, personal recall and unresolved
    # references to a particular item. General instructions ("How do I ...?") can stand alone.
    text = facts.plain(words).casefold().replace("’", "'")
    text = re.sub(r"\b(where|when|what|how)'d (i|we)\b", r"\1 did \2", text)
    text = text.replace("where's ", "where is ")
    if (
        re.search(
            r"\b(?:my|our|your) (?:saved )?(?:notes?|notebooks?|vault|diary|journal)\b"
            r"|\b(?:check|search|read|look (?:in|through)) (?:the |these |those )?(?:saved )?"
            r"(?:notes|notebooks?|vault|diary|journal)\b"
            r"|\b(?:from|according to|based on) (?:the |these |those )?(?:saved )?notes\b"
            r"|\b(?:remembered|saved|mine|ours)\b",
            text,
        )
        or (re.search(r"\b(?:my|our)\b", text) and (facts.ASKING.match(text) or "?" in words))
        or re.search(r"\bremind me (?:where|when|what|which|who|how|why)\b.*\b(?:i|we)\b", text)
        # A question about the conversation itself uses chat history. Explicit references to
        # notes or a personal possession above still take precedence in a mixed question.
        or re.search(
            r"\b(?:did|have|had|was|were|am|are|(?<!how )do) (?:i|we)\b"
            r"(?! (?:talk(?:ing)?|discuss(?:ing)?|chat(?:ting)?|cover(?:ing)?)\b)",
            text,
        )
        or (not snippets and re.search(r"\bwhere (?:is|are|was|were) (?:the|that|those|this|these)\b", text))
    ):
        return "I couldn’t finish checking your notes. Please try again."
    return ""


class Contacts(list):
    """Short-lived lookup result. Never include the inventory in a snippet, a prompt or a transcript."""

    def __init__(self, snippets, generation, snapshot):
        super().__init__(snippets)
        self.generation, self.snapshot = generation, snapshot


class Notes:
    def __init__(self, config):
        self.vault = config.vault
        self.index = config.data_dir / "notes"
        self.threads = config.threads
        self._on, self._access = config.notes, object()
        self.lock = threading.Lock()
        self.process = None
        self._mount = None
        self.generation = 0
        self._job = threading.local()
        self.can_save = False
        self.saved = ""  # the last line that save() wrote, as facts() gives it
        self.saved_in = self.saved_revision = self._saved_access = self._saved_source = None
        self.interrupted = None  # The exchange whose write could not be confirmed.
        self.learned = {}  # The original lines, so Undo cannot remove a later, equal fact.
        self.revision = None  # Last confirmed revision of the note about the user.

    @property
    def on(self):
        return self._on

    @on.setter
    def on(self, value):
        if value != self._on:
            self._on, self._access = value, object()

    def permit(self):
        """Pin the directories at submission, including a cold start or a fresh request after a move."""
        try:
            return (self._access, self._identity()) if self.on else None
        except OSError:
            return None

    def authorized(self, permit):
        return permit is not None and permit == self.permit()

    def collect(self, permit, source, *args, current=lambda: True):
        """A failed notes source must not look like a completed search after gathering."""
        self._job.read, self._job.current, self._job.incomplete = permit, current, False
        try:
            result = source(*args)
            if self._job.incomplete:
                # A failed notes lookup must not discard an independent map or encyclopedia.
                return Search(item for item in result if item.source != "Note")
            return result
        finally:
            del self._job.read, self._job.current, self._job.incomplete

    def checked_read(self, permit, snippets):
        """Never attribute collected text to the worker that happens to be current after gathering."""
        generation = self.generation
        if not self.authorized(permit) or not self.current(generation):
            raise NoteChanged
        for item in snippets:
            if item.binding is not None and item.binding != (self._access, generation):
                raise NoteChanged
        if not self.files_current(item.file for item in snippets if item.binding is not None):
            raise NoteChanged
        return generation

    def files_current(self, files):
        """Use the very file ranked by the worker, never a later lookup of the same title."""
        for file in files:
            if not file:
                return False
            path, stamp = file
            if not isinstance(path, str) or Path(path).is_absolute() or ".." in Path(path).parts:
                return False
            if not valid_revision(stamp) or not unchanged(self.vault / path, stamp):
                return False
        return True

    def _identity(self):
        """Both bind mounts can outlive a rename of the host path."""

        def identify(path, follow):
            try:
                info = path.stat(follow_symlinks=follow)
            except FileNotFoundError:
                return None
            return info.st_dev, info.st_ino

        return identify(self.vault, True), identify(self.vault / FOLDER, False)

    def current(self, generation):
        """For queued events. Never wait for the worker lock on the UI thread."""
        try:
            return generation == self.generation and (self._mount is None or self._mount == self._identity())
        except OSError:
            return False

    def bound(self, job):
        """A job queued for one vault may not acquire authority over its replacement."""
        access, generation = self._access, self.generation
        # The first queued request can predate worker startup. Bind that one to the configured path too.
        try:
            initial = self._identity() if self._mount is None else None
        except OSError:
            initial = ()  # No directory authority could be established.

        def run():
            self._job.access = access
            self._job.initial = initial
            self._job.generation = generation
            try:
                return job()
            finally:
                del self._job.access, self._job.generation, self._job.initial

        return run

    def _check_vault(self, *, refresh=False):
        """Called under the client lock, including immediately before dispatch."""
        # A permission cycle must not renew an already queued job.
        if getattr(self._job, "access", self._access) is not self._access:
            raise NoteChanged
        mount = self._identity()
        initial = getattr(self._job, "initial", None)
        if initial is not None:
            if initial != mount:
                raise NoteChanged
            self._job.initial = None
        if self._mount is not None and mount != self._mount:
            self._discard()
            self.can_save = False
            self.saved = ""
            self.saved_in = self.saved_revision = self._saved_source = self.interrupted = self.revision = None
            self.learned.clear()
            self.generation += 1
            self._mount = mount
            if not refresh:
                raise NoteChanged
        self._mount = mount
        if getattr(self._job, "generation", self.generation) != self.generation:
            raise NoteChanged

    def refresh(self):
        with self.lock:
            self._check_vault(refresh=True)

    def command(self):
        self.index.mkdir(parents=True, exist_ok=True)
        folder = self.vault / FOLDER
        # A link could lead anywhere, so it never becomes writable.
        self.can_save = folder.is_dir() and not folder.is_symlink()
        writable = [self.index, folder] if self.can_save else [self.index]
        cmd = sandbox.command([self.vault, WORKER], writable=writable, threads=self.threads)
        cmd += ["/usr/bin/python3", "-I", str(WORKER)]
        cmd += [str(self.vault.resolve()), FOLDER, str(self.index.resolve() / "index.db"), json.dumps(self._mount)]
        return processes.low_priority(cmd)

    def _start(self):
        if processes.closing.is_set():
            raise RuntimeError("closing")
        if self.process is None or self.process.poll() is not None:
            self._discard()
            processes.start(
                self.command(),
                stdin=sp.PIPE,
                stdout=sp.PIPE,
                bufsize=0,
                _adopt=lambda process: setattr(self, "process", process),
            )
        return self.process

    def _discard(self):
        process, self.process = self.process, None
        if process is None:
            return
        process.kill()
        process.wait()
        processes.children.discard(process)
        process.stdin.close()
        process.stdout.close()

    def _request(self, message, seconds, wanted=lambda: True, *, eligible=None):
        processes.check_request()
        if not self.on:
            raise RuntimeError("notes are off")
        self._check_vault()
        try:
            process = self._start()
        except (OSError, RuntimeError) as error:
            raise NotSent(str(error)) from error
        # A statement can gain another owner even while the worker is starting.
        if eligible is not None:
            message["drop"] = [line for line in message["drop"] if eligible(line)]
            if not message["drop"]:
                return
        save_id = secrets.token_hex(16) if "save" in message else None
        if save_id is not None:
            message = message | {"save_id": save_id}
        request = json.dumps(message).encode() + b"\n"
        # Keep the worker lock until we give up ownership. A queued request cannot interrupt
        # an independent Undo, nor can a late Stop reach the worker's next caller.
        with processes.using(process):
            if not wanted() or not self.on:
                raise processes.Cancelled("the note request was stopped")
            answer = self._exchange(process, request, seconds)
            try:
                self._check_vault()
            except (OSError, NoteChanged) as error:
                # A dispatched mutation may already have committed. Never retry it here.
                raise Unconfirmed("notes folder changed") from error
        try:
            answer = json.loads(answer)
        except ValueError as error:
            raise Unconfirmed("invalid reply from the notes program") from error
        if not isinstance(answer, dict):
            raise Unconfirmed("invalid reply from the notes program")
        if save_id is not None and answer.get("save_id") != save_id:
            raise Unconfirmed("reply does not match the save request")
        if answer.get("index_pending"):
            processes.note("note written, search index update deferred")
        if answer.get("changed"):
            raise NoteChanged(answer.get("recovery", False), answer.get("published", False))
        if answer.get("ambiguous") and "drop" in message and answer.get("removed") == []:
            raise RemovalRefused(ambiguous=True)
        if "error" in answer:
            if answer.get("unconfirmed"):
                raise Unconfirmed(answer["error"])
            if "drop" in message:
                if answer.get("refused"):
                    raise RemovalRefused(answer["error"])
                removed = answer.get("removed", [])
                if not isinstance(removed, list) or not all(line in message["drop"] for line in removed):
                    removed = []
                raise Unconfirmed(answer["error"], recovery=bool(answer.get("recovery")), removed=removed)
            raise RuntimeError(answer["error"])
        # Validate before publishing a receipt or changing ownership. An
        # incomplete reply to a read cannot have dispatched a deletion.
        if "save" in message:
            if answer.get("saved") != message["day"] or not valid_revision(answer.get("revision")):
                raise Unconfirmed("incomplete save receipt")
            if "original" in message and answer.get("before") != message["original"]:
                raise Unconfirmed("unexpected original revision")
            return answer
        if "lines" in message or "add" in message or "drop" in message:
            lines = answer.get("lines")
            if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                raise Unconfirmed("invalid note entries")
        if "add" not in message and "drop" not in message:
            return answer  # Only writes can change the revision associated with Undo.
        if "drop" in message:
            removed = answer.get("removed")
            if not isinstance(removed, list) or not all(isinstance(line, str) for line in removed):
                raise Unconfirmed("missing deletion receipt")
            if sorted(removed) != sorted(message["drop"]):
                raise Unconfirmed("unexpected deletion receipt")
            if message.get("confirm"):
                files = answer.get("committed")
                expected = {filename(line) for line in removed}
                if "revision" in message:
                    expected = {message["from"] + ".md"}
                if not valid_snapshot(files) or files.keys() != expected or not valid_snapshot(answer.get("snapshot")):
                    raise Unconfirmed("missing file receipt")
                if any(answer["snapshot"].get(name) != stamp for name, stamp in files.items()):
                    raise Unconfirmed("inconsistent file receipt")
            if "report" not in message and not message.get("scoped"):
                keys = set(map(facts.statement_key, removed))
                if keys.intersection(map(facts.statement_key, lines)):
                    raise Unconfirmed("another copy is still present")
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
        if message.get("confirm") and answer["committed"].get(message["from"] + ".md") != after:
            raise Unconfirmed("inconsistent file revision")
        if "revision" in message and before != message["revision"]:
            raise Unconfirmed("unexpected original revision")
        if message.get("from", facts.NOTE) == facts.NOTE:
            if before != self.revision:
                self.learned.clear()  # An intervening edit was not ours.
            self.revision = after
        return answer

    def _exchange(self, process, request, seconds):
        self._check_vault()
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
                    self._check_vault(refresh=True)
                    self._start()
                except (OSError, RuntimeError) as error:
                    processes.note(f"notes unavailable: {error}")

    def find(self, words):
        with self.lock:
            if not self.on:
                return []
            generic = not BOILER.search(words)
            try:
                if not self.vault.is_dir():
                    if generic and hasattr(self._job, "read"):
                        self._job.incomplete = True
                    return Search() if generic else []
                self._check_vault(refresh=True)
            except OSError:
                if generic and hasattr(self._job, "read"):
                    self._job.incomplete = True
                raise
            if hasattr(self._job, "read") and not self.authorized(self._job.read):
                if generic and self._job.read is not None:
                    self._job.incomplete = True
                return []
            binding = self._access, self.generation
            if not generic:
                if safety.urgent(words) or not REQUEST.fullmatch(words):
                    return []
                try:
                    response = self._request({"boiler": True}, 2)
                    found = response["contacts"]
                    if not isinstance(found, list) or not found or not self.on:
                        return []
                    contacts = []
                    for item in found:
                        match = service_number(item["text"])
                        if not match or not isinstance(item["title"], str):
                            return []
                        title = item["title"]
                        contacts.append(
                            Snippet("Note", "" if any(c.isdigit() for c in title) else title, match[0], binding=binding)
                        )
                    return Contacts(contacts, self.generation, response["snapshot"])
                except (KeyError, TypeError, RuntimeError, OSError):
                    return []
            result = Search()
            try:
                result = self._search(words, binding)
                if hasattr(self._job, "read") and not result.complete:
                    return Search()  # A nested source must not derive an answer from a partial result.
                return result
            finally:
                if hasattr(self._job, "read") and not result.complete:
                    self._job.incomplete = True

    def _search(self, words, binding):
        # Only generic searches may retry. Never renew the permit or spend a second timeout.
        permit = self._job.read if hasattr(self._job, "read") else self.permit()
        current = getattr(self._job, "current", lambda: True)
        deadline = time.monotonic() + 2
        result = Search()
        for attempt in range(2):
            processes.check_request()
            if (
                not current()
                or not self.authorized(permit)
                or not self.current(binding[1])
                or binding[0] is not self._access
            ):
                raise NoteChanged
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                answer = self._request({"find": words, "retry": True} if attempt else {"find": words}, remaining)
                processes.check_request()
                if not current() or not self.authorized(permit) or not self.current(binding[1]):
                    raise NoteChanged
                result = Search(
                    (
                        Snippet(
                            "Note", item["title"], item["text"], binding=binding, file=(item["path"], item["revision"])
                        )
                        for item in answer["found"]
                    ),
                    complete=answer.get("complete") is True,
                )
                if result.complete:
                    break
            except (processes.Cancelled, NoteChanged):
                raise
            except (OSError, RuntimeError, KeyError, TypeError, ValueError):
                if attempt:
                    return Search()
        return result

    def verified_contacts(self, items):
        """Check registration separately in the UI. Recheck all covered paths, including directories
        where a new competing source could appear, after the last worker response has been queued.
        """
        if not self.on or not isinstance(items, Contacts) or not self.current(items.generation):
            return False
        if any(s.binding != (self._access, items.generation) for s in items):
            return False
        snapshot = items.snapshot
        if not isinstance(snapshot, dict) or "." not in snapshot or len(snapshot) > 512:
            return False
        deadline = time.monotonic() + 0.05
        for name, stamp in snapshot.items():
            if not isinstance(name, str) or Path(name).is_absolute() or ".." in Path(name).parts:
                return False
            if not unchanged(self.vault / name, stamp) or time.monotonic() > deadline:
                return False
        return self.on and self.current(items.generation)

    def save(self, text, *, wanted=lambda: True, receipt=None, source=None):
        """Adds the text to today's note and returns the title of that note."""
        with self.lock:
            processes.check_request()
            if not self.on or not wanted():
                raise RuntimeError("the note request was stopped")
            access = self._access
            permit, files, generation = source if source is not None else (None, (), None)
            if permit is not None and not self.authorized(permit):
                raise processes.Cancelled("the answer source changed")
            # A new direct save may recreate our missing subfolder on the same root.
            # Queued operations still have to match the generation they started in.
            restore = self._mount is not None and self._identity() == (self._mount[0], None)
            self._check_vault(refresh=restore)
            self._open_folder(original=permit[1] if permit is not None else None)
            destination = (access, self._mount) if permit is not None else None

            def allowed():
                return (
                    wanted()
                    and (permit is None or self.authorized(destination))
                    and (generation is None or self.current(generation))
                    and self.files_current(files)
                )

            # The sandbox does not know the time zone.
            day, clock = time.strftime("%Y-%m-%d %H:%M").split()
            entry = f"{clock} {' '.join(text.split())}"
            self.interrupted = None
            path = f"{FOLDER}/{day}.md"
            original = next((stamp for name, stamp in files if name == path), None)
            message = {"save": text, "day": day, "time": clock}
            if original is not None:
                message["original"] = original
            try:
                result = self._request(message, 10, allowed)
            except (OSError, RuntimeError):
                self.interrupted = receipt
                raise
            self.saved = f"{day} {entry}"
            self._saved_access = access
            self.saved_in, self.saved_revision = receipt, result["revision"]
            self._saved_source = (permit, destination, path, original) if source is not None else None
            if receipt is not None:
                receipt.append(self.saved)
            return result["saved"]

    def confirms(self, receipt):
        """Check the actual receipt and its daily file again at delivery, without waiting on the worker."""
        if (
            self._saved_access is not self._access
            or not receipt
            or not self.on
            or self.saved_in is not receipt
            or receipt != [self.saved]
        ):
            return False
        day = self.saved.partition(" ")[0]
        return unchanged(self.vault / FOLDER / f"{day}.md", self.saved_revision) and self.current(self.generation)

    def saved_source_current(self, receipt, permit, files):
        """Check the original grant and source revisions across this receipt's own mutation."""
        proof = self._saved_source
        if proof is None or not self.confirms(receipt):
            return False
        start, destination, path, original = proof
        if start != permit or (start is not None and not self.authorized(destination)):
            return False
        return self.files_current(file for file in files if original is None or file != (path, original))

    def saved_for(self, receipt):
        """Wait for a stopped save to relinquish the worker before interpreting 'that'."""
        with self.lock:
            try:
                self._check_vault()
            except (OSError, NoteChanged) as error:
                raise Unconfirmed from error
            if self.interrupted is receipt or (
                receipt and (self.saved_in is not receipt or self._saved_access is not self._access)
            ):
                raise Unconfirmed
            return self.saved if self.saved_in is receipt else None

    def _open_folder(self, *, original=None):
        self._check_vault()
        if original is not None and self._mount != original:
            raise NoteChanged
        root = self._mount[0]
        if (original is not None and original[0] is None) or not self.vault.is_dir():
            # Only the default vault is made from nothing: another one may be on a missing disk.
            self.vault.mkdir(parents=self.vault == default_vault())
            root = self._identity()[0]
        folder = self.vault / FOLDER
        if (original is not None and original[1] is None) or not self.can_save or not folder.is_dir():
            folder.mkdir(exist_ok=original is None or original[1] is not None)
            self._discard()  # The folder is new, so the sandbox has to be set up again.
            mount = self._identity()
            if root != mount[0] or (original is not None and original[1] is not None and original[1] != mount[1]):
                raise NoteChanged
            if original is not None and folder.is_symlink():
                raise NoteChanged
            self._mount = mount

    def facts(self, *, require_storage=False):
        """The lines of the note about the user and of the daily notes, oldest first."""
        with self.lock:
            self._check_vault(refresh=True)
            return self._facts(require_storage=require_storage)

    def unknown(self, statements):
        """Those that the note does not say yet."""
        with self.lock:
            self._check_vault()
            return facts.new(statements, facts.about_user(self._facts())) if self.on else []

    def learn(self, found):
        """Adds facts that are not in the note yet. Returns the new lines."""
        with self.lock:
            self._check_vault()
            found = facts.new(found, facts.about_user(self._facts())) if self.on and found else []
            if not self.on or not found:
                return []
            self._open_folder()
            day = time.strftime("%Y-%m-%d")
            lines = [f"{day}: {fact}" for fact in found]
            self._request({"add": lines, "to": facts.NOTE, "day": day}, 10)
            self.learned.update((line, line) for line in lines)
            return Entries(lines, self.proof({facts.NOTE + ".md": self.revision}))

    def proof(self, files, *, inventory=False):
        """Keep write authority distinct from an independently permitted lookup."""
        return Proof(getattr(self._job, "access", self._access), self.generation, self._mount, inventory, files)

    def owns_current(self):
        """A delayed offer may retain lines through our own verified edits only."""
        return self.revision is None or unchanged(self.vault / FOLDER / (facts.NOTE + ".md"), self.revision)

    def still_current(self, proof):
        """Check the affected stamps and any inventory claim without waiting for the worker."""
        if proof is None:
            return True
        access, generation, mount, inventory, files = proof

        def authorized():
            return self.on and self._access is access and self.current(generation) and mount == self._mount

        if not authorized():
            return False
        deadline = time.monotonic() + 0.05
        folder = self.vault / FOLDER
        if inventory and mount[1] is not None:
            seen = set()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if time.monotonic() > deadline:
                            return False
                        name = entry.name
                        if name == facts.NOTE + ".md" or DAILY_FILE.fullmatch(name):
                            if name not in files or not unchanged(folder / name, files[name]):
                                return False
                            seen.add(name)
            except OSError:
                return False
            return seen == files.keys() and authorized()
        for name, stamp in files.items():
            if not unchanged(folder / name, stamp) or time.monotonic() > deadline:
                return False
        return authorized()

    def _facts(self, *, require_storage=False):
        if require_storage and not self.vault.is_dir():
            raise OSError("the notes vault is unavailable")
        if not (self.vault / FOLDER).is_dir():
            if self._mount[1] is not None:
                raise OSError("the notes folder is unavailable")
            return Entries([], self.proof({}, inventory=True))
        result = self._request({"lines": facts.NOTE}, 5)
        snapshot = result.get("snapshot")
        if not valid_snapshot(snapshot) and (require_storage or snapshot is not None or result["lines"]):
            raise Unconfirmed("missing note inventory")
        return Entries(sorted(result["lines"], key=facts.day), self.proof(snapshot or {}, inventory=True))

    def unlearn(
        self,
        lines,
        *,
        wanted=lambda: True,
        owned=False,
        retry=False,
        receipt=None,
        eligible=None,
        selection=None,
        confirm=None,
        scoped=(),
    ):
        with self.lock:
            processes.check_request()
            if not self.on or not wanted():
                raise processes.Cancelled("the note request was stopped")
            self._check_vault()

            def record(answer):
                if confirm is not None:
                    keys = set(map(facts.statement_key, [*lines, *scoped]))
                    for line in answer["lines"]:
                        if facts.statement_key(line) in keys and filename(line) not in answer["snapshot"]:
                            raise Unconfirmed("missing copy revision")
                    confirm.append((self.proof(answer["snapshot"], inventory=True), answer["lines"]))

            message = {"from": facts.NOTE}
            if confirm is not None:
                message["confirm"] = True
            if scoped:
                message["scoped"] = True
            if selection is not None:
                if not isinstance(selection, Entries):
                    raise NoteChanged
                access, generation, mount, _, files = selection.snapshot
                if (access, generation, mount) != (self._access, self.generation, self._mount) or not files:
                    raise NoteChanged
                message["selection"] = files
            if receipt is not None:
                if (
                    self.saved_in is not receipt
                    or self.saved_revision is None
                    or self._saved_access is not self._access
                ):
                    raise NoteChanged
                day, entry = self.saved.split(" ", 1)
                packet = {"from": day, "drop": [entry], "revision": self.saved_revision, "report": facts.NOTE}
                if confirm is not None:
                    packet["confirm"] = True
                answer = self._request(packet, 10, wanted)
                record(answer)
                # The receipt identifies only the last append. Other copies have their own owners.
                return any(facts.statement_key(line) == facts.statement_key(self.saved) for line in answer["lines"])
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
            try:
                answer = self._request(message, 10, wanted, eligible=eligible)
                if confirm is not None:
                    record(answer)
            except Unconfirmed as error:
                for line in error.removed:
                    self.learned.pop(line, None)
                raise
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

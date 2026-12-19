"""Notes in a folder of Markdown files that Obsidian can open too.

The search index and all reading and writing of notes live in worker.py, in a sandbox of its own.
That sandbox shows the vault read-only, except for the one folder that belongs to Orbitpat. The
models never see the vault, only the snippets that end up in a question.
"""

import json
import os
import re
import select
import subprocess as sp
import threading
import time
from pathlib import Path

from .. import processes, safety, sandbox
from ..config import default_vault
from ..context import Snippet
from . import facts

FOLDER = "Orbitpat"
WORKER = Path(__file__).resolve().with_name("worker.py")
SAVE = re.compile(
    r"(?:(?:please|hey|okay|ok|can you|could you)[, ]+)*"
    r"(?:remember|note(?: down)?|write down|(?:make|take|add|save|write)(?: me)? a note)\b"
    r"(?P<that>[:,]? that\b)?(?: to\b)?[:,.]?\s+(?P<text>.+)",
    re.IGNORECASE | re.DOTALL,
)
QUESTION = re.compile(r"(?:what|when|where|who|whose|why|how|which|if|whether|me)\b", re.IGNORECASE)


def note_in(words):
    """The text to save when the words ask for a note, otherwise an empty string."""
    match = SAVE.fullmatch(" ".join(words.split()))
    if not match or safety.urgent(words):  # "Remember that I took thirty pills" needs help and no note.
        return ""
    text = match["text"]
    # "Remember my name?" asks something. "Can you remember that I am Ana?" does not.
    if not match["that"] and (text.endswith("?") or QUESTION.match(text)):
        return ""
    return text.rstrip("?") if match["that"] else text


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

    def _request(self, message, seconds):
        try:
            process = self._start()
            process.stdin.write(json.dumps(message).encode() + b"\n")
            answer, deadline = b"", time.monotonic() + seconds
            while not answer.endswith(b"\n"):
                if not select.select([process.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                    raise RuntimeError("the notes did not answer in time")
                block = os.read(process.stdout.fileno(), 65536)
                if not block:
                    raise RuntimeError("the notes program stopped")
                answer += block
        except Exception:
            self._discard()  # A late answer must not be taken for the next one.
            raise
        answer = json.loads(answer)
        if "error" in answer:
            raise RuntimeError(answer["error"])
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

    def save(self, text):
        """Adds the text to today's note and returns the title of that note."""
        with self.lock:
            self._open_folder()
            # The sandbox does not know the time zone.
            day, clock = time.strftime("%Y-%m-%d %H:%M").split()
            title = self._request({"save": text, "day": day, "time": clock}, 10)["saved"]
            self.saved = f"{day} {clock} {' '.join(text.split())}"
            return title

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
            if not found:
                return []
            self._open_folder()
            day = time.strftime("%Y-%m-%d")
            lines = [f"{day}: {fact}" for fact in found]
            self._request({"add": lines, "to": facts.NOTE, "day": day}, 10)
            return lines

    def _facts(self):
        if not (self.vault / FOLDER).is_dir():
            return []
        return sorted(self._request({"lines": facts.NOTE}, 5)["lines"], key=facts.day)

    def unlearn(self, lines):
        with self.lock:
            self._open_folder()
            self._request({"drop": lines, "from": facts.NOTE}, 10)

    def stop(self):
        process = self.process
        if process is not None:
            process.kill()  # Ends a request that is still waiting, which then lets go of the lock.
        with self.lock:
            self._discard()

    def switch(self, on):
        self.on = on
        if on:
            self.prepare()
        else:
            self.stop()

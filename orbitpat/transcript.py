"""The conversation with Hermes, saved on this device so that it survives a restart.

Hermes gets the last exchanges word for word. Older ones become a sentence each in a short summary,
which a small model writes while nobody is waiting for an answer. That happens to several at a time:
as long as the beginning stays the same, llama.cpp only has to read what is new.
"""

import json
import os
import re
import textwrap
import threading
from dataclasses import asdict, dataclass, replace

from . import processes
from .models import LlamaBackend, tidy

RECENT = 4  # Exchanges that stay word for word when older ones are summed up.
FULL = 8  # With more than this, it is time to do so.
WINDOW = 12  # The most that Hermes gets, for when there is no quiet moment or no model to do so.
KEPT = 40  # The most in the file.
SENTENCE, SUMMARY = 160, 600  # The longest summary of one exchange, and of all of them, in characters.
REQUEST = (
    "Summarize this in one sentence of at most 15 words. Keep names and numbers. "
    'Start with "The user". Write only the summary.'
)
# An answer such as "I cannot plan trips" says nothing about the talk, and reading it makes a model repeat it.
REFUSAL = re.compile(r"\bI(?:['’]m| am)? (?:cannot|can['’]t|don['’]t|do not|unable|not able)\b", re.IGNORECASE)
RECALL = re.compile(
    r"\b(?:remember|remind|yesterday|last (?:time|night|week|chat|conversation)|earlier|before|previous(?:ly)?|"
    r"(?:talk|chat|speak)(?:ed|ing)?|spoke|discuss(?:ed|ing)?|told|tell|said|say|mention(?:ed)?)\b",
    re.IGNORECASE,
)


@dataclass
class Turn:
    words: str
    speaker: str
    sample: bool = False
    answer: str = ""
    found: str = ""


def pair(question, answer):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]


class Transcript:
    def __init__(self, path):
        self.path = path
        self.summary, self.turns = [], []
        self.skipped = 0  # Exchanges at the beginning that Hermes no longer gets.
        self.restored = self.failed = False
        try:
            self._load()
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            processes.note(f"saved chat ignored: {type(error).__name__}")

    def _load(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        turns, summary = [Turn(**turn) for turn in data["turns"]], list(data.get("summary", []))
        texts = summary + [text for turn in turns for text in (turn.words, turn.speaker, turn.answer, turn.found)]
        if not all(isinstance(text, str) for text in texts):
            raise TypeError("not text")
        self.summary, self.turns = summary, turns
        self.restored = bool(turns)
        self.skipped = max(0, len(turns) - WINDOW)

    def save(self):
        """Replaces the file in one step, so that a crash leaves the old one or the new one."""
        data = {"summary": self.summary, "turns": [asdict(turn) for turn in self.turns]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = os.open(self._temporary(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=1)
                file.flush()
                os.fsync(file.fileno())
            os.replace(self._temporary(), self.path)
            self.failed = False
        except OSError as error:
            processes.note(f"chat not saved: {error}")
            self.failed = True

    def _temporary(self):
        return self.path.with_suffix(".tmp")

    def clear(self):
        """Forgets everything, also on disk. Raises OSError when the file cannot be deleted."""
        self.summary, self.turns, self.skipped = [], [], 0
        self.restored = self.failed = False
        for path in (self._temporary(), self.path):
            path.unlink(missing_ok=True)

    def add(self, turn):
        self.turns.append(turn)
        if len(self.turns) - self.skipped > WINDOW:
            self.skipped = len(self.turns) - RECENT  # Many at once, so that the next answers are fast.
        if len(self.turns) > KEPT:
            self._drop()

    def _drop(self):
        del self.turns[0]
        self.skipped = max(0, self.skipped - 1)

    def history(self):
        """The last exchanges, as messages."""
        return tuple(message for turn in self.turns[self.skipped :] for message in pair(turn.words, turn.answer))

    def messages(self, words):
        """What Hermes gets along with a question: the summary and the last exchanges.

        Asked about earlier conversations, models say that they cannot remember any. So there they are
        reminded that they can. It costs a little time, so other questions go without.
        """
        messages = [*self.history()]
        if self.summary:
            before = "Yes, I remember it. " + " ".join(self.summary)
            messages = pair("Do you remember our last conversation?", before) + messages
        if (self.summary or self.restored) and RECALL.search(words):
            said = " ".join(turn.words for turn in self.turns[-RECENT:])
            before = f"Yes, I remember our conversations, also on another day. You said: {said}"
            messages += pair("Do you remember all of this, also tomorrow?", before)
        return messages

    def fold(self, turn, sentence):
        """Replaces the oldest exchange with a sentence about it."""
        if not self.turns or self.turns[0] is not turn:
            return
        self._drop()
        self.summary.append(textwrap.shorten(sentence, width=SENTENCE, placeholder="…"))
        while len(" ".join(self.summary)) > SUMMARY:
            del self.summary[0]
        self.save()


class Summariser:
    """Runs the Quick model on the processor, in a process of its own that ends after one exchange.

    That way Hermes' model stays loaded, so the next answer is as fast as ever.
    """

    def __init__(self, config):
        self.llama = LlamaBackend(replace(config, gpu_layers=0))
        self.stopped = threading.Event()
        self.process = None

    def ready(self):
        return self.llama.ready() and self.llama.config.model_path("quick").is_file()

    def ask(self, turn, stopped):
        """One sentence about the exchange. Setting `stopped` before the process runs ends it at once."""

        def started(process):
            self.process = process
            if stopped.is_set():
                process.kill()

        answer = "" if REFUSAL.search(turn.answer) else f"\nAssistant: {turn.answer}"
        question = f"User: {turn.words}{answer}\n\n{REQUEST}"
        message = json.dumps({"question": question, "temperature": 0.0}) + "\n"
        output = processes.run(self.llama.command("quick"), message.encode(), 60, started)
        return tidy(json.loads(output.splitlines()[-1])["answer"])

    def start(self):
        self.stopped = threading.Event()
        return self.stopped

    def stop(self):
        self.stopped.set()
        if self.process is not None and self.process.poll() is None:
            self.process.kill()

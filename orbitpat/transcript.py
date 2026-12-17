"""The conversation with Hermes, saved on this device so that it survives a restart."""

import json
import os
import re
from dataclasses import asdict, dataclass

from . import processes

RECENT = 4  # Exchanges that Hermes gets.
KEPT = 40  # The most in the file.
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
        self.turns = []
        self.restored = self.failed = False
        try:
            self._load()
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            processes.note(f"saved chat ignored: {type(error).__name__}")

    def _load(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        turns = [Turn(**turn) for turn in data["turns"]]
        texts = [text for turn in turns for text in (turn.words, turn.speaker, turn.answer, turn.found)]
        if not all(isinstance(text, str) for text in texts):
            raise TypeError("not text")
        self.turns = turns
        self.restored = bool(turns)

    def save(self):
        """Replaces the file in one step, so that a crash leaves the old one or the new one."""
        data = {"turns": [asdict(turn) for turn in self.turns]}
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
        self.turns = []
        self.restored = self.failed = False
        for path in (self._temporary(), self.path):
            path.unlink(missing_ok=True)

    def add(self, turn):
        self.turns.append(turn)
        del self.turns[:-KEPT]

    def history(self):
        """The last exchanges, as messages."""
        return tuple(message for turn in self.turns[-RECENT:] for message in pair(turn.words, turn.answer))

    def messages(self, words):
        """What Hermes gets along with a question: the last exchanges.

        Asked about earlier conversations, models say that they cannot remember any. So there they are
        reminded that they can. It costs a little time, so other questions go without.
        """
        messages = [*self.history()]
        if self.restored and RECALL.search(words):
            said = " ".join(turn.words for turn in self.turns[-RECENT:])
            before = f"Yes, I remember our conversations, also on another day. You said: {said}"
            messages += pair("Do you remember all of this, also tomorrow?", before)
        return messages

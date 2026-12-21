"""The conversation with Hermes, saved on this device so that it survives a restart.

Hermes gets the last exchanges word for word. Older ones become a sentence each in a short summary,
which a small model writes while nobody is waiting for an answer. That happens to several at a time:
as long as the beginning stays the same, llama.cpp only has to read what is new.
"""

import json
import os
import re
import textwrap
from dataclasses import asdict, dataclass

from . import follow, processes, safety
from .models import SideModel, tidy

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

    # Session only, deliberately outside the dataclass fields saved by asdict().
    # Each turn carries the last displays up to that point and how far a follow-up
    # may look back, including this turn. Taking a turn back restores both.
    mapped_places = ()
    last_map = ()  # All markers from one successful display, even if they appeared on earlier maps too.
    lookup = None  # The resolved question, even when the picture failed.
    map_depth = 1
    interrupted = False  # Only the gap is saved, never the abandoned question.

    @property
    def map_credit(self):
        return self.found.startswith("map (")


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
        for index in data.get("interruptions", []):
            if not isinstance(index, int) or not 0 <= index < len(turns):
                raise ValueError("invalid interruption")
            turns[index].interrupted = True
        # A source credit restores lookup context, never a display. Status questions
        # consume a turn of history but keep the same subject as in a live conversation.
        for i, turn in enumerate(turns[1:], 1):
            previous = turns[i - 1]
            if previous.interrupted or safety.given(previous.answer):
                continue
            if follow.continues(turn):
                turn.map_depth = previous.map_depth + 1
                if (
                    i >= 2
                    and turn.map_credit
                    and follow.clipped(previous.words)
                    and follow.retry_request(turn.words)
                    and not turns[i - 2].interrupted
                ):
                    turn.map_depth = turns[i - 2].map_depth + 2
        self.summary, self.turns = summary, turns
        self.restored = bool(turns)
        self.skipped = max(0, len(turns) - WINDOW)

    def interrupt(self):
        """A cancelled or failed question must still break references after a restart."""
        if self.turns and not self.turns[-1].interrupted:
            self.turns[-1].interrupted = True
            self.save()

    def save(self):
        """Replaces the file in one step, so that a crash leaves the old one or the new one."""
        data = {"summary": self.summary, "turns": [asdict(turn) for turn in self.turns]}
        if gaps := [i for i, turn in enumerate(self.turns) if turn.interrupted]:
            data["interruptions"] = gaps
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

    def remove(self, turn):
        """Takes an exchange back, as if it had never been said. Returns whether it was there."""
        for i, kept in enumerate(self.turns):
            if kept is turn:
                del self.turns[i]
                self.skipped -= i < self.skipped
                return True
        return False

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


class Summariser(SideModel):
    def __init__(self, config):
        super().__init__(config, "quick")

    def ask(self, turn, stopped):
        """One sentence about the exchange."""
        answer = "" if REFUSAL.search(turn.answer) else f"\nAssistant: {turn.answer}"
        question = f"User: {turn.words}{answer}\n\n{REQUEST}"
        output = self.run([{"question": question, "temperature": 0.0}], 60, stopped)
        return tidy(json.loads(output.splitlines()[-1])["answer"])

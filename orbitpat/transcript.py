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

from . import follow, processes, safety, smalltalk
from .lines import OWN
from .models import SideModel, tidy
from .places import MAP_HISTORY_UNAVAILABLE, question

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
    map_owners = ()
    last_map_owner = None
    lookup = None  # The resolved question, even when the picture failed.
    note_generation = None  # Do not replay answers from a displaced notes folder.
    note_files = ()
    recall_sources = None
    delivered = False
    local_answer = False
    note_permit = None
    note_sources = ()
    contact_snapshot = None
    storable = False  # Only a completed live answer can be explicitly stored.
    store_source = None  # The source of a last-answer save must stay authorized through delivery.
    save_receipt = None
    topic_ended = False  # A substantive private turn broke the safety context here.
    contact = False  # A live contact is for this display only, never a saved exchange or model context.
    map_depth = 1
    map_source = None  # Optional indexed metadata, kept outside the legacy turn schema.
    map_answer_scope = None  # Indexed separately so older readers can still load the turns.
    public_map_answer = False  # Set by the live lookup or recap path.
    uncertain_map_source = False  # A saved reply that may have supplied an uncredited lookup.
    interrupted = False  # Only the gap is saved, never the abandoned question.
    note_changes = None  # Transient file revisions for a scoped removal.
    by_orbit = False  # No model was asked, see safety.last_turns(). Saved as an index too.

    @property
    def has_note_credit(self):
        return bool(re.search(r"(?:^|, )Note(?: “|,|$)", self.found))

    @property
    def withheld(self):
        return bool(self.local_answer or self.note_files or self.note_changes or self.recall_sources is not None)

    @property
    def model_answer(self):
        # A completed answer belongs in the local chat. Never turn its contents into a
        # new source after restart, when the transient file proof is no longer available.
        if self.withheld:
            return ""
        return self.answer

    @property
    def map_credit(self):
        return self.found.startswith("map (")


def pair(question, answer):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]


def _indexed(items, size, *, keep_local=False):
    """Reject duplicate authority while preserving an explicit local scope."""
    result = {}
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, list) or not item:
            continue
        index, *value = item
        if type(index) is int and 0 <= index < size:
            if keep_local and (value == ["local"] or result.get(index) == ["local"]):
                result[index] = ["local"]
            else:
                result[index] = [] if index in result else value
    return result


def _recap_answer(topic, answer):
    prefixes = {
        "last": ("The last map showed ", "The map showed "),
        "history": ("Maps in this conversation showed ", "Maps showed "),
    }
    return any(
        answer.startswith(prefix) and len(answer) > len(prefix) + 1 and answer.endswith(".")
        for prefix in prefixes.get(topic, ())
    )


def _restore_model_answers(data, turns):
    from .notes import facts

    scopes = _indexed(data.get("map_answer_scopes"), len(turns), keep_local=True)
    public = _indexed(data.get("public_map_answers"), len(turns))
    saved_sources = data.get("uncertain_map_sources")
    sources = {i for i in saved_sources if type(i) is int} if isinstance(saved_sources, list) else set()
    previous = None
    for index, turn in enumerate(turns):
        topic = follow.map_topic(turn.words)
        recap = topic in ("last", "history")
        inherits = follow.inherits_place(turn.words)
        direct = not inherits and bool(question(turn.words)[0])
        scope = scopes.get(index)
        private = turn.has_note_credit or facts.request(turn.words)
        turn.uncertain_map_source = index in sources
        # Scope metadata describes the live path. Neither a lookup credit nor an
        # index/flag alone proves that a display was made from public places.
        turn.public_map_answer = (
            not (private or turn.uncertain_map_source or scope == ["local"])
            and public.get(index) == [turn.words, turn.answer]
            and (
                recap
                and scope == ["public"]
                and not turn.found
                and _recap_answer(topic, turn.answer)
                or not recap
                and scope is None
                and turn.map_credit
                and bool(turn.answer)
            )
        )
        dependent = not direct and (
            turn.map_credit
            or turn.answer.startswith("In a straight line,")
            and turn.answer.endswith("Any real route is longer.")
        )
        uncertain = dependent and not turn.public_map_answer
        if uncertain and inherits and not private and previous is not None:
            # An old nested note hit could leave both the distance and its
            # possible source uncredited. Keep independently named lookups.
            source, source_direct = previous
            if not (source_direct and source.map_credit or source.public_map_answer):
                source.uncertain_map_source = source.local_answer = True
        # A relative lookup can still contain the prior private place even if
        # the saved credit is missing. Keep the decision if that source rolls out.
        inherited_private = inherits and not recap and turn.answer and previous is not None and previous[0].local_answer
        if inherited_private and turn.answer == follow.NAME_PLACE:
            inherited_private = False
        if inherited_private and (start := follow.split_start(turn.words)):
            inherited_private = turn.answer != follow.split_prompt(start)
        if scope == ["local"] or inherited_private and not turn.public_map_answer:
            turn.map_answer_scope = "local"
        elif recap and turn.public_map_answer:
            turn.map_answer_scope = "public"
        turn.local_answer = bool(
            private
            or turn.map_answer_scope == "local"
            or turn.uncertain_map_source
            or uncertain
            or recap
            and turn.answer != MAP_HISTORY_UNAVAILABLE
            and not turn.public_map_answer
        )
        if turn.interrupted or turn.topic_ended or safety.given(turn.answer):
            previous = None
        elif not follow.interjection(turn.words, turn.answer) and not follow.explained(turn.words, turn.answer):
            previous = turn, direct


class Transcript:
    def __init__(self, path):
        self.path = path
        self.summary, self.turns = [], []
        self._summary_local = 0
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
        for index in data.get("topic_breaks", []):
            if type(index) is not int or not 0 <= index < len(turns):
                raise ValueError("invalid topic break")
            turns[index].topic_ended = True
        for index, source, value in data.get("map_sources", []):
            valid = isinstance(index, int) and 0 <= index < len(turns) and isinstance(value, str)
            if not valid or not (
                source == "prompt"
                and value in ("0", "1")
                or source in ("model", "map")
                and re.fullmatch("[0-9a-f]{64}", value)
            ):
                raise ValueError("invalid map source")
            turns[index].map_source = (source, value)
        for index, turn in enumerate(turns):
            turn.by_orbit = index in data.get("by_orbit", ())
        _restore_model_answers(data, turns)
        follow.restore_depths(turns)
        self.summary, self.turns = summary, turns
        eligible = data.get("summary_eligible")
        self._summary_local = len(summary)
        if type(eligible) is int and 0 < eligible <= len(summary) and data.get("model_summary") == summary[-eligible:]:
            self._summary_local -= eligible
        self.restored = bool(turns)
        self.skipped = max(0, len(turns) - WINDOW)

    def interrupt(self):
        """A cancelled or failed question must still break references after a restart."""
        if self.turns and not self.turns[-1].interrupted:
            self.turns[-1].interrupted = True
            self.save()

    def break_topic(self, *, persist=True):
        """Keep only the boundary. No contact text, source, question or number is stored."""
        if self.turns and not self.turns[-1].topic_ended:
            self.turns[-1].topic_ended = True
            if persist:
                self.save()

    def save(self):
        """Replaces the file in one step, so that a crash leaves the old one or the new one."""
        data = {"summary": self.summary, "turns": [asdict(turn) for turn in self.turns]}
        if eligible := len(self.summary) - self._summary_local:
            data["summary_eligible"] = eligible
            data["model_summary"] = self.summary[-eligible:]
        if scopes := [[i, turn.map_answer_scope] for i, turn in enumerate(self.turns) if turn.map_answer_scope]:
            data["map_answer_scopes"] = scopes
        if public := [
            [i, turn.words, turn.answer]
            for i, turn in enumerate(self.turns)
            if turn.public_map_answer and turn.model_answer and not turn.has_note_credit
        ]:
            data["public_map_answers"] = public
        if uncertain := [i for i, turn in enumerate(self.turns) if turn.uncertain_map_source]:
            data["uncertain_map_sources"] = uncertain
        if sources := [[i, *turn.map_source] for i, turn in enumerate(self.turns) if turn.map_source]:
            data["map_sources"] = sources
        if ends := [i for i, turn in enumerate(self.turns) if turn.topic_ended]:
            data["topic_breaks"] = ends
        if gaps := [i for i, turn in enumerate(self.turns) if turn.interrupted]:
            data["interruptions"] = gaps
        if own := [i for i, turn in enumerate(self.turns) if turn.by_orbit]:
            data["by_orbit"] = own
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
        self._summary_local = 0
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

    def history(self, *, for_model=False, marked=False):
        """The last exchanges, as messages. With `marked`, those that are kept from the model leave safety.mark()s."""
        result = []
        for turn in self.turns[self.skipped :]:
            if marked and turn.withheld:
                marks = [safety.mark(text) for text in (turn.words, turn.answer)]
                result.extend(pair(*marks) if any(marks) else ())
                continue
            if for_model and turn.withheld:
                if turn.topic_ended:
                    question, answer = pair("", "")
                    result.extend((question, safety.TopicEnd(answer)))
                continue
            question, answer = pair(turn.words, turn.answer)
            question = safety.ByOrbit(question) if turn.by_orbit else question
            result.extend((question, safety.TopicEnd(answer) if turn.topic_ended else answer))
        return tuple(result)

    def messages(self, words):
        """What Hermes gets along with a question: the summary and the last exchanges.

        Asked about earlier conversations, models say that they cannot remember any. So there they are
        reminded that they can. It costs a little time, so other questions go without.
        """
        messages = [*self.history(for_model=True)]
        summary = self.summary[self._summary_local :]
        if summary:
            before = "Yes, I remember it. " + " ".join(summary)
            messages = pair("Do you remember our last conversation?", before) + messages
        # "Tell me another" is about the joke right before, which a reminder would push away.
        if (summary or self.restored) and RECALL.search(words) and not smalltalk.match(words, messages):
            said = " ".join(turn.words for turn in self.turns[-RECENT:] if not turn.withheld)
            before = f"Yes, I remember our conversations, also on another day. You said: {said}"
            messages += pair("Do you remember all of this, also tomorrow?", before)
        messages = safety.ForModel(messages)
        messages.checked = self.history(marked=True)
        return messages

    def fold(self, turn, sentence):
        """Replaces the oldest exchange with a sentence about it."""
        if not self.turns or self.turns[0] is not turn:
            return
        self._drop()
        if sentence:
            self.summary.append(textwrap.shorten(sentence, width=SENTENCE, placeholder="…"))
        while len(" ".join(self.summary[self._summary_local :])) > SUMMARY:
            del self.summary[self._summary_local]
        self.save()


class Summariser(SideModel):
    def __init__(self, config):
        super().__init__(config, "quick")

    def ask(self, turn, stopped):
        """One sentence about the exchange."""
        # A sentence about one of Orbit's own words makes a fact about the user, such as "The user skipped breakfast."
        if turn.withheld or turn.answer in OWN:
            return ""
        text = turn.answer
        answer = "" if not text or REFUSAL.search(text) else f"\nAssistant: {text}"
        question = f"User: {turn.words}{answer}\n\n{REQUEST}"
        output = self.run([{"question": question, "temperature": 0.0}], 60, stopped)
        return tidy(json.loads(output.splitlines()[-1])["answer"])

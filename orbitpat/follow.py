"""Right after a place was on the map, "it", "that" and "there" mean that place, and "And Bergen?" asks for a map too.

Nothing is remembered here. The place comes from the exchange before, and from no earlier one: from its question when
that brought a map, or from its answer when a note says so. So clearing the chat clears this as well. Whenever
it is not clear which place is meant, the words stay as they are and go to the notes, Wikipedia and a model.
"""

import re
from dataclasses import dataclass

from . import safety
from .context import about_a_person, own_people
from .places import fold, match, question

THANKS = re.compile(r"^(?:(?:thanks|thank you|great|nice|cool)[,.!]* )+", re.IGNORECASE)
MEANT = r"(?:it|that|this|they)"
RETRY = (r"(?:(?P<map>show me (?:a|the) map(?: again)?)|find out where it is)(?:,? please)?",)
# "And Bergen?", "What about Bergen?", "Now show me Bergen." Not "Thanks, Florence."
NEXT = re.compile(
    r"(?:(?:ok|okay|so|well|please),? )*(?=and|now|then|what|how|show|can|could)(?:(?:and|now|then),? )*"
    r"(?:(?:what|how) about |(?P<show>(?:(?:can|could) you (?:please )?)?show me ))?"
    r"(?P<a>.+?)(?:,? (?:please|now|then|too|as well))*",
    re.IGNORECASE,
)
OTHER_END = re.compile(r"(?:(?:and|what about|how about) )+(?P<way>from|to) (?P<a>.+)", re.IGNORECASE)
# About a disputed area. The second kind names a country: "Is it part of Ukraine?"
BELONGS = re.compile(
    r"(?:(?:so|and|but) )*(?:"
    rf"(?:which|what) country (?:(?:does|do) {MEANT} belong to|(?:is|are) {MEANT}(?: in| part of)?)|"
    rf"who (?:does|do) {MEANT} belong to|who owns {MEANT}|whose is {MEANT}|"
    rf"(?:(?:is|are) {MEANT}(?: in| (?:a )?part of)?|(?:does|do) {MEANT} belong to) (?P<a>.+))",
    re.IGNORECASE,
)
APART = re.compile(r"(?:(?:so|and) )*how far (?:apart )?are they(?: apart| (?:away )?from each other)?", re.IGNORECASE)
IN = re.compile(r"\bin ((?:[A-Z][\w'-]*)(?:(?:,? (?:(?:of|the|de|da|do|la) )?|-)[A-Z][\w'-]*)*)")


@dataclass(frozen=True)
class _History:
    """All recent messages for personal names, but only uninterrupted exchanges for references."""

    messages: tuple
    depth: int

    @property
    def words(self):
        return self.messages[-2]["content"]

    @property
    def answer(self):
        return self.messages[-1]["content"]

    def earlier(self):
        return _History(self.messages[:-2], self.depth - 1)


def look_up(words, history, right_after, atlas, notes, wiki, *, depth=None):
    """Snippets for the question that the words stand for, if they come `right_after` the end of `history`."""
    full = complete(words, history, atlas, notes, depth=depth) if right_after else words
    return atlas.look_up(full, lambda text: wiki(text, history))


def complete(words, history, atlas, notes, *, depth=None):
    """The whole question: "How far is Lisbon from Madrid" for "How far is it from Madrid?". Or just the words."""
    count = len(history) // 2
    return _complete(words, _History(history, count if depth is None else min(depth, count)), atlas, notes)


def _complete(words, history, atlas, notes):
    if not history.depth or safety.given(history.answer):
        return words
    text = " ".join(THANKS.sub("", words.replace("’", "'")).split()).rstrip(" ?!.")
    full = next(
        (full for rule in (_it, _next, _other_end, _apart, _belongs) if (full := rule(text, history, atlas, notes))), ""
    )
    found = atlas.find(full) if full else None
    return full if found and found.places else words


def _before(history, atlas, notes):
    """The kind and the parts of the question before, if it brought a map. And that question."""
    words = history.words
    asked = _complete(words, history.earlier(), atlas, notes)
    found = atlas.find(asked)
    if not found or not found.places or about_a_person(words, "\n".join(snippet.text for snippet in notes(words))):
        return None, None, ""  # About somebody in the notes there was no map either, see context.gather().
    return *question(asked), asked


def _place(history, atlas, notes, before):
    """The name of the one place that the exchange before was about, or an empty string."""
    kind, parts, _ = before
    if kind:
        return parts["a"] if kind != "far" and len(atlas.named(parts["a"])[0]) == 1 else ""
    asked, answer = history.words, history.answer
    names = {name for name in IN.findall(answer) if atlas.named(name)[0] and not atlas.named(name)[1]}
    if len(names) != 1:
        return ""
    (name,) = names
    town = f" {fold(name.partition(',')[0])} "  # The note says Lisbon, and the answer "Lisbon, Portugal".
    return name if any(town in f" {fold(snippet.text)} " for snippet in notes(asked)) else ""


def clipped(words):
    return words.lower().rstrip(" ?.") in ("can you", "could you")


def retry_request(words):
    return match(RETRY, THANKS.sub("", words))


def _it(text, history, atlas, notes):
    retry = retry_request(text)
    if retry:
        # A clipped start followed by the whole question is still one request.
        if clipped(history.words):
            history = history.earlier()
            if not history.depth or safety.given(history.answer):
                return ""
        text = "Show me a map of it"
    kind, parts = question(text)
    keys = [
        key for key in ("ab" if kind == "far" else "a") if kind and re.fullmatch(f"{MEANT}|there", parts[key], re.I)
    ]
    if len(keys) != 1:
        return ""
    before = _before(history, atlas, notes)
    earlier, said, asked = before
    if retry and retry["map"] and earlier:
        # A "where" question may have put two towns on the same map, too.
        return f"Show me a map of {said['a']}" if earlier == "where" else asked
    (key,), name = keys, _place(history, atlas, notes, before)
    if not name:
        if earlier == "far" and kind == "show" and not retry:
            return asked  # The same two places again.
        # "How far is Porto from Lisbon? And how far is it from Madrid?" is about Porto.
        if (
            earlier == "far"
            and key == "a"
            and parts["a"].lower() == "it"
            and _way(said, "b") in ("from", "to")
            and not _way(said, "a")
        ):
            name = said["a"]
    start, end = parts.span(key)
    return f"{parts.string[:start]}{name}{parts.string[end:]}" if name else ""


def _next(text, history, atlas, notes):
    said = NEXT.fullmatch(text)
    if not said or not said.start("a"):
        return ""
    own = own_people("\n".join(turn["content"] for turn in history.messages[::2]))
    if own & set(re.findall(r"\w+", said["a"])):
        return ""
    places, doubt = atlas.named(said["a"])
    if not places or doubt:
        return ""
    kind, parts, _ = _before(history, atlas, notes)
    if kind not in ("where", "show") or not atlas.named(parts["a"])[0]:
        return ""
    return f"Where is {said['a']}" if kind == "where" and not said["show"] else f"Show me {said['a']} on the map"


def _way(parts, key):
    """The word in front of a place: "from" or "to"."""
    way = re.search(r"\b(from|to|between|and) $", parts.string[: parts.start(key)], re.I)
    return way[1].lower() if way else ""


def _other_end(text, history, atlas, notes):
    said = OTHER_END.fullmatch(text)
    kind, parts, _ = _before(history, atlas, notes) if said else (None, None, "")
    keys = [key for key in "ab" if kind == "far" and _way(parts, key) == said["way"].lower()]
    if not keys:
        return ""
    start, end = parts.span(keys[0])
    return f"{parts.string[:start]}{said['a']}{parts.string[end:]}"


def _apart(text, history, atlas, notes):
    if not APART.fullmatch(text):
        return ""
    kind, parts, _ = _before(history, atlas, notes)
    if kind == "far":
        one, two = parts["a"], parts["b"]
        unit = f" in {parts['unit']}" if parts["unit"] else ""
    elif kind in ("show", "where") and not atlas.named(parts["a"])[0]:
        one, _, two = parts["a"].partition(" and ")
        unit = ""
    else:
        return ""
    # Neither town is the subject of a later "it".
    return f"How far apart are {one} and {two}{unit}"


def _belongs(text, history, atlas, notes):
    said = BELONGS.fullmatch(text)
    named = [atlas.named(name)[0] for name in said["a"].split(" or ")] if said and said["a"] else []
    if not said or not all(places and places[0].kind == "country" for places in named):
        return ""
    name = _place(history, atlas, notes, _before(history, atlas, notes))
    return f"Where is {name}" if name and not atlas.named(name)[0][0].country else ""

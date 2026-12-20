"""Right after a place was on the map, "it", "that" and "there" mean that place, and "And Bergen?" asks for a map too.

Nothing is remembered here. The place comes from the exchange before, and from no earlier one: from its question when
that brought a map, or from its answer when a note says so. So clearing the chat clears this as well. Whenever
it is not clear which place is meant, the words stay as they are and go to the notes, Wikipedia and a model.
"""

import re

from . import safety
from .context import about_a_person, own_people
from .places import fold, question

THANKS = re.compile(r"^(?:(?:thanks|thank you|great|nice|cool)[,.!]* )+", re.IGNORECASE)
MEANT = r"(?:it|that|this|they)"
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


def look_up(words, history, right_after, atlas, notes, wiki, *, depth=None):
    """Snippets for the question that the words stand for, if they come `right_after` the end of `history`."""
    # A stopped or failed turn is missing from history. Even a retry that skips
    # a clipped question must stay on this side of it. Wikipedia keeps its usual history.
    recent = history[-2 * depth :] if depth else history
    full = complete(words, recent, atlas, notes) if right_after else words
    return atlas.look_up(full, lambda text: wiki(text, history))


def complete(words, history, atlas, notes):
    """The whole question: "How far is Lisbon from Madrid" for "How far is it from Madrid?". Or just the words."""
    if len(history) < 2 or safety.given(history[-1]["content"]):
        return words
    text = " ".join(THANKS.sub("", words.replace("’", "'")).split()).rstrip(" ?!.")
    full = next(
        (full for rule in (_it, _next, _other_end, _apart, _belongs) if (full := rule(text, history, atlas, notes))), ""
    )
    found = atlas.find(full) if full else None
    return full if found and found.places else words


def _before(history, atlas, notes):
    """The kind and the parts of the question before, if it brought a map. And that question."""
    words = history[-2]["content"]
    asked = complete(words, history[:-2], atlas, notes)
    found = atlas.find(asked)
    if not found or not found.places or about_a_person(words, "\n".join(snippet.text for snippet in notes(words))):
        return None, None, ""  # About somebody in the notes there was no map either, see context.gather().
    return *question(asked), asked


def _place(history, atlas, notes, before):
    """The name of the one place that the exchange before was about, or an empty string."""
    kind, parts, _ = before
    if kind:
        return parts["a"] if kind != "far" and atlas.named(parts["a"])[0] else ""
    asked, answer = history[-2]["content"], history[-1]["content"]
    names = {name for name in IN.findall(answer) if atlas.named(name)[0] and not atlas.named(name)[1]}
    if len(names) != 1:
        return ""
    (name,) = names
    town = f" {fold(name.partition(',')[0])} "  # The note says Lisbon, and the answer "Lisbon, Portugal".
    return name if any(town in f" {fold(snippet.text)} " for snippet in notes(asked)) else ""


def _it(text, history, atlas, notes):
    retry = re.fullmatch(
        r"(?:(?:can|could) you )?(?:(show me (?:a|the) map(?: again)?)|find out where it is)", text, re.I
    )
    if retry:
        # A clipped start followed by the whole question is still one request.
        if len(history) >= 4 and history[-2]["content"].lower().rstrip(" ?.") in ("can you", "could you"):
            history = history[:-2]
            if safety.given(history[-1]["content"]):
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
    if retry and retry[1] and earlier in ("show", "far"):
        return asked  # The same map, even if it had two towns.
    (key,), name = keys, _place(history, atlas, notes, before)
    if not name:
        if earlier == "far" and kind == "show" and not retry:
            return asked  # The same two places again.
        # "How far is Porto from Lisbon? And how far is it from Madrid?" is about Porto.
        if earlier == "far" and key == "a" and parts["a"].lower() == "it" and not _way(said, "a"):
            name = said["a"]
    start, end = parts.span(key)
    return f"{parts.string[:start]}{name}{parts.string[end:]}" if name else ""


def _next(text, history, atlas, notes):
    said = NEXT.fullmatch(text)
    if not said or not said.start("a"):
        return ""
    places, doubt = atlas.named(said["a"])
    own = own_people("\n".join(turn["content"] for turn in history[::2]))
    if not places or doubt or own & set(re.findall(r"\w+", said["a"])):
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
    kind, parts, asked = _before(history, atlas, notes) if APART.fullmatch(text) else (None, None, "")
    if kind != "show" or atlas.named(parts["a"])[0]:
        return asked if kind == "far" else ""
    one, _, two = parts["a"].partition(" and ")
    return f"How far is {one} from {two}"


def _belongs(text, history, atlas, notes):
    said = BELONGS.fullmatch(text)
    named = [atlas.named(name)[0] for name in said["a"].split(" or ")] if said and said["a"] else []
    if not said or not all(places and places[0].kind == "country" for places in named):
        return ""
    name = _place(history, atlas, notes, _before(history, atlas, notes))
    return f"Where is {name}" if name and not atlas.named(name)[0][0].country else ""

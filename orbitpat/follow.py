"""Right after a place was on the map, "it", "that" and "there" mean that place, and "And Bergen?" asks for a map too.

Use the preceding lookup, or reconstruct it from saved questions on reopening. A note can supply a place too.
An unclear map reference calls for clarification. Other questions still go to the usual sources.
"""

import re
from dataclasses import dataclass, replace

from . import safety
from .context import about_a_person, own_people
from .places import LINE, MAP, Found, fold, looks_like_name, map_topic, match, question, ways
from .router import device_question

THANKS = re.compile(r"^(?:(?:thanks|thank you|great|nice|cool)[,.!]* )+", re.IGNORECASE)
MEANT = r"(?:it|that|this|they)"
REFERENCE = r"(?:the|that|this) (?:town|city|place)"
RETRY = (
    rf"(?:(?P<map>show me (?:(?:a|the) map(?: again)?|{MAP}))|find out where it is)(?:,? please)?",
    rf"(?P<map>show me (?:(?:a|the) map of (?:{REFERENCE}|them)|(?:{REFERENCE}|them) {MAP}))(?:,? please)?",
    rf"(?P<map>show them {MAP})(?:,? please)?",
)
ABOUT = (r"(?:tell me (?:a little |more )?about|what do you know about|(?:no,? )?i (?:meant?|said)) (?P<a>.+)",)
CLIP = (r"how far is it from (?P<a>.+?) to",)
CONTINUE = (rf"(?:or )?is it from (?P<a>.+?) to (?P<b>.+?){LINE}",)
DIRECTION = (
    r"(?:(?:is |(?P<map>show me a map of ))?(?P<a>.+?)(?P<comma>,)? )?(?:in the )?(north|south) of (?P<b>.+?)",
)
CITIES = (
    r"(?:(?:what|which) (?:bigger |large )?)?cities are (?:in the )?"
    r"(?P<side>north|south) of (?P<b>.+?)(?:, bigger cities)?",
    r"(?:yeah,? and )?they(?:'re| are) (?:in the )?(?:north|south) of (?P<b>.+?)[.,] "
    r"(?:so,? )?(?:in the )?(?P<side>north|south) of (?P=b),? what(?: cities)?",
)
CHALLENGE = (r"(?:they )?are all in the (?:north|south)",)
CLARIFY = "Which town do you mean? Please include the country or region."
# "And Bergen?", "What about Bergen?", "Now show me Bergen." Not "Thanks, Florence."
NEXT = re.compile(
    r"(?:(?:ok|okay|so|well|please),? )*(?=and|now|then|what|how|show|can|could)(?:(?:and|now|then),? )*"
    r"(?:(?:what|how) about |(?P<show>(?:(?:can|could) you (?:please )?)?show me ))?"
    r"(?P<a>.+?)(?:,? (?:please|now|then|too|as well))*",
    re.IGNORECASE,
)
OTHER_END = re.compile(rf"(?:(?:and|what about|how about) )+(?P<way>from|to) (?P<a>.+?){LINE}", re.IGNORECASE)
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
    turns: tuple = ()

    @property
    def words(self):
        return self.messages[-2]["content"]

    @property
    def answer(self):
        return self.messages[-1]["content"]

    def earlier(self):
        return _History(self.messages[:-2], self.depth - 1, self.turns[:-1])

    def relevant(self):
        recent = self
        while recent.depth and device_question(recent.words) and not safety.given(recent.answer):
            recent = recent.earlier()
        return recent

    @property
    def previous(self):
        return self.words if self.depth and not safety.given(self.answer) else ""


def previous(history, depth):
    """The same uninterrupted exchange for preloading, explanations and map references."""
    return _History(history, min(depth, len(history) // 2)).relevant().previous


def look_up(words, history, right_after, atlas, notes, wiki, *, depth=None, turns=()):
    """Use the resolved places for the map. Only a text source needs an expanded question."""
    count = len(history) // 2
    recent = _History(history, count if depth is None else min(depth, count), turns).relevant()
    full, found = words, _geography(words, recent.previous if right_after else "", atlas)
    if not found and right_after:
        full, found = _complete(words, recent, atlas, notes)
    return atlas.look_up(full, lambda text: wiki(text, history), found)


def complete(words, history, atlas, notes, *, depth=None):
    """Expand a clear reference for text-only callers. Never pick one of several possible pairs."""
    count = len(history) // 2
    full, found = _complete(words, _History(history, count if depth is None else min(depth, count)), atlas, notes)
    if found and found.kind == "far" and len(found.pairs) == 1 and not question(full)[0]:
        one, two = map(atlas.reference, found.places)
        unit = " in miles" if found.miles else ""
        if found.ways == ("", ""):
            return f"How far apart are {one} and {two}{unit}"
        if found.ways[0]:
            return f"How far is it from {one} to {two}{unit}"
        return f"How far is {one} {found.ways[1]} {two}{unit}"
    return full


def _complete(words, history, atlas, notes):
    if not history.depth or safety.given(history.answer):
        return words, None
    text = " ".join(THANKS.sub("", words.replace("’", "'")).split()).rstrip(" ?!.")
    for rule in (_it, _next, _other_end, _apart, _belongs):
        result = rule(text, history, atlas, notes)
        if result:
            full, found = result
            if found and found.places:
                return full, found
            break
    return words, None


def _before(history, atlas, notes):
    """Actual lookup, independent of whether the window managed to draw it."""
    turn = history.turns[-1] if history.turns else None
    if turn and turn.lookup:
        return turn.lookup
    words = history.words
    earlier = history.earlier().relevant()
    # A saved map credit can restore a geographic lookup, never evidence of a display.
    found = _geography(words, earlier.previous, atlas) if not turn or turn.map_credit else None
    if not found:
        _, found = _complete(words, earlier, atlas, notes)
    found = found or atlas.find(words)
    if found and found.places and not about_a_person(words, "\n".join(snippet.text for snippet in notes(words))):
        return found
    return None


def _place(history, atlas, notes, before):
    """The single place meant by the previous question, or supported by a note."""
    if before:
        return before.places[0] if len(before.places) == 1 else None
    asked, answer = history.words, history.answer
    names = {name for name in IN.findall(answer) if atlas.named(name)[0] and not atlas.named(name)[1]}
    if len(names) != 1:
        return None
    (name,) = names
    town = f" {fold(name.partition(',')[0])} "
    places, _ = atlas.named(name)
    if len(places) == 1 and any(
        town in f" {fold(snippet.text)} " and not about_a_person(name, snippet.text) for snippet in notes(asked)
    ):
        return places[0]
    return None


def clipped(words):
    return words.lower().rstrip(" ?.") in ("can you", "could you")


def retry_request(words):
    return match(RETRY, THANKS.sub("", words))


def context_map(words):
    """Map requests with a missing subject, distinct from other kinds of maps."""
    retry = retry_request(words)
    if retry and retry["map"]:
        return True
    kind, parts = question(words)
    return kind == "show" and parts["a"].lower() in ("it", "there", "that", "this", "they", "them")


def local(words, previous):
    """Avoid starting a model while a possible follow-up is being resolved."""
    return (
        context_map(words)
        or match((*CLIP, *CONTINUE, *CITIES, *DIRECTION, *CHALLENGE, "why not"), words)
        or APART.fullmatch(words.rstrip(" ?!."))
        or match(CLIP, previous)
        and looks_like_name(words.rstrip(" ?!."))
    )


def unresolved(previous, atlas, about):
    if not atlas.load():
        return "The offline map is unavailable on this device."
    if about and not (match(ABOUT, previous) or direction(previous, atlas)):
        return about
    return CLARIFY


def direction(words, atlas):
    """Compare towns. A comma fragment or an explicit map request may need help with a misheard name."""
    pair = match(DIRECTION, words)
    if not pair:
        return None
    anchor, unclear_anchor = atlas.named(pair["b"])
    if not anchor or anchor[0].kind != "town":
        return None
    if not pair["a"] or pair["a"].lower() == "in the":
        return Found((), answer=CLARIFY)
    subject, unclear_subject = atlas.named(pair["a"])
    if not subject:
        if (pair["map"] or pair["comma"]) and looks_like_name(pair["a"]):
            return Found((), answer=f"I can't identify {pair['a']} reliably on my offline map. {CLARIFY}")
        return None
    if subject[0].kind != "town":
        return None
    if unclear_subject or len(subject) != 1 or unclear_anchor or len(anchor) != 1:
        return Found((), answer=CLARIFY)
    one, two = subject[0], anchor[0]
    side = "north of" if one.lat > two.lat else "south of" if one.lat < two.lat else "at the same latitude as"
    return Found((one, two), answer=f"{one.name} is {side} {two.name}.", pairs=((one, two),))


def explain(words, previous, atlas):
    """Map replies which need no source credit. Never give these to an unrelated 'why not?'."""
    if (start := match(CLIP, words)) and looks_like_name(start["a"]):
        return f"What is the destination from {start['a']}?"
    if match(("why not",), words) and (
        context_map(previous) or map_topic(previous) in ("show", "capability") or direction(previous, atlas)
    ):
        if not atlas.load():
            return "The offline map is unavailable on this device."
        return "I can show offline maps of countries and larger towns. I need a matching name and sometimes a region."
    if match(CLIP, previous) and match(CONTINUE, words) and not atlas.load():
        return "The offline map is unavailable on this device."
    return ""


def _geography(words, previous, atlas):
    """Resolve a split question only across the immediately preceding matching start."""
    if start := match(CLIP, previous):
        if end := match(CONTINUE, words):
            if fold(start["a"]) != fold(end["a"]):
                return Found((), answer="The starting town changed. Which two towns should I measure between?")
            return atlas.between(end["a"], end["b"], end["unit"], ways(end)) or Found((), answer=CLARIFY)
        destination = words.rstrip(" ?!.")
        places, doubt = atlas.named(destination)
        if places and not doubt:
            if len(places) != 1:
                return Found((), answer=CLARIFY)
            return atlas.between(start["a"], places[0], ways=("from", "to")) or Found((), answer=CLARIFY)
    if match(CHALLENGE, words) and match(CITIES, previous):
        words = previous
    if cities := match(CITIES, words):
        return atlas.nearby_city(cities["b"], cities["side"].lower())
    return direction(words, atlas)


def _it(text, history, atlas, notes):
    retry = retry_request(text)
    if retry:
        # A clipped start followed by the whole question is still one request.
        if clipped(history.words):
            history = history.earlier()
            if not history.depth or safety.given(history.answer):
                return None
        text = "Show me a map of it"
    kind, parts = question(text)
    keys = [
        key for key in ("ab" if kind == "far" else "a") if kind and re.fullmatch(f"{MEANT}|there", parts[key], re.I)
    ]
    if len(keys) != 1:
        return None
    before = _before(history, atlas, notes)
    if kind == "show" and not before and (topic := match(ABOUT, history.words)):
        # A discussion is not a display. Resolve only the user's name, never a guess from a model.
        places, doubt = atlas.named(topic["a"])
        personal = own_people("\n".join(turn["content"] for turn in history.messages[::2]))
        if len(places) == 1 and not doubt and not personal & set(re.findall(r"\w+", topic["a"])):
            if not about_a_person(history.words, "\n".join(s.text for s in notes(history.words))):
                return history.words, atlas.describe(places)
        # A discussion about a person may still have a location verified by a note below.
    if retry and retry["map"] and before:
        # A whole-map replay includes all the original endpoints or namesakes.
        return history.words, atlas.describe(before.places) if before.kind == "where" else before
    (key,) = keys
    place = _place(history, atlas, notes, before)
    if before and before.kind == "far":
        if kind == "show" and not retry:
            return history.words, before
        # A directional question may have a subject. A symmetric one never does.
        if key == "a" and parts["a"].lower() == "it" and before.ways in (("", "from"), ("", "to")):
            place = before.endpoint(0)
    if not place:
        return None
    start, end = parts.span(key)
    full = f"{parts.string[:start]}{atlas.reference(place)}{parts.string[end:]}"
    if kind == "far":
        a, b = (place, parts["b"]) if key == "a" else (parts["a"], place)
        return full, atlas.between(a, b, parts["unit"], ways(parts))
    on_map = kind == "show" or re.search(rf"{MAP}|\bshow me\b", text, re.I)
    return full, atlas.describe([place], kind, on_map)


def _next(text, history, atlas, notes):
    said = NEXT.fullmatch(text)
    if not said or not said.start("a"):
        return None
    own = own_people("\n".join(turn["content"] for turn in history.messages[::2]))
    if own & set(re.findall(r"\w+", said["a"])):
        return None
    places, doubt = atlas.named(said["a"])
    if not places or doubt:
        return None
    before = _before(history, atlas, notes)
    if not before or before.kind == "far" or before.pairs:
        return None
    full = f"Where is {said['a']}" if before.kind == "where" and not said["show"] else f"Show me {said['a']} on the map"
    return full, atlas.find(full)


def _other_end(text, history, atlas, notes):
    said = OTHER_END.fullmatch(text)
    before = _before(history, atlas, notes) if said else None
    if not before or said["way"].lower() not in before.ways:
        return None
    index = before.ways.index(said["way"].lower())
    fixed = before.endpoint(1 - index)
    if not fixed:
        return None
    a, b = (fixed, said["a"]) if index else (said["a"], fixed)
    unit = said["unit"] or ("miles" if before.miles else None)
    return text, atlas.between(a, b, unit, before.ways)


def _apart(text, history, atlas, notes):
    before = _before(history, atlas, notes) if APART.fullmatch(text) else None
    if not before or not before.pairs:
        return None
    # Keep the endpoints and units, but neither town is the subject of a later "it".
    if before.kind == "far":
        return text, replace(before, ways=("", ""))
    return text, atlas.between(*before.places)


def _belongs(text, history, atlas, notes):
    said = BELONGS.fullmatch(text)
    named = [atlas.named(name)[0] for name in said["a"].split(" or ")] if said and said["a"] else []
    if not said or not all(places and places[0].kind == "country" for places in named):
        return None
    place = _place(history, atlas, notes, _before(history, atlas, notes))
    if place and not place.country:
        return f"Where is {place.name}", atlas.describe([place], "where")
    return None

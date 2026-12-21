"""Right after a place was on the map, "it", "that" and "there" mean that place, and "And Bergen?" asks for a map too.

Use the preceding lookup, or reconstruct it from saved questions on reopening. A note can supply a place too.
An unclear map reference calls for clarification. Other questions still go to the usual sources.
"""

import re
from dataclasses import dataclass, replace
from itertools import pairwise

from . import safety
from .context import about_a_person
from .places import (
    CLARIFY,
    LINE,
    MAP,
    Found,
    fold,
    looks_like_name,
    map_subject,
    map_topic,
    match,
    normalized,
    question,
    ways,
)
from .router import device_question

MEANT = r"(?:it|that|this|they)"
REFERENCE = r"(?:the|that|this) (?:town|city|place)"
PLURAL = r"(?:they|them|(?:the|those|these) (?:towns|cities|places))"
RETRY = (rf"(?:(?P<map>show me (?:(?:a|the) map(?: again)?|{MAP}))|find out where it is)(?:,? please)?",)
ABOUT = (r"(?:tell me (?:a little |more )?about|what do you know about|(?:no,? )?i (?:meant?|said)) (?P<a>.+)",)
CLIP = (r"how far is it from (?P<a>.+?) to",)
CONTINUE = (rf"(?:or )?is it from (?P<a>.+?) to (?P<b>.+?){LINE}",)
DESTINATION = re.compile(rf"(?P<b>.+?){LINE}", re.I)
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
CHANGED = "The starting town changed. Which two towns should I measure between?"
COMPLETE = "Please ask in one question, naming each town and its country or region."
UNAVAILABLE = "The offline map is unavailable on this device."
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
        while recent.depth and interjection(recent.words, recent.answer):
            recent = recent.earlier()
        return recent

    @property
    def previous(self):
        return normalized(self.words) if self.depth and not safety.given(self.answer) else ""

    @property
    def clarifying(self):
        return bool(self.previous and self.answer.endswith(CLARIFY))

    @property
    def awaiting_name(self):
        return bool(self.previous and (self.clarifying or self.answer == CHANGED or match(CLIP, self.previous)))

    def map_source(self):
        """A clipped start followed by the whole question is still one request."""
        return self.earlier().relevant() if clipped(self.previous) else self

    def pending(self):
        """The original request and all the short replies to its clarification prompts."""
        request, replies = self, []
        while request.clarifying:
            if end := match(CONTINUE, request.previous):
                replies.append(end)
                request = request.earlier().relevant()
                break
            town = destination(request.previous)
            if not town:
                break
            replies.append(town)
            request = request.earlier().relevant()
        return request, replies[::-1]

    def personal(self, name):
        return about_a_person(name, "\n".join(turn["content"] for turn in self.messages[::2]))


def interjection(words, answer):
    return device_question(words) and not safety.given(answer)


def restore_depths(turns):
    """Reconstruct lookup dependencies, never displays. A clip only counts for a confirmed retry."""
    before_clip = 0
    for previous, turn in pairwise(turns):
        if previous.interrupted or safety.given(previous.answer):
            before_clip = 0
            continue
        if interjection(turn.words, turn.answer):
            turn.map_depth = previous.map_depth + 1
            continue
        if turn.map_credit or turn.answer == CLARIFY and map_reference(turn.words):
            turn.map_depth = previous.map_depth + 1
            if before_clip and replay(turn.words):
                turn.map_depth += before_clip
        before_clip = previous.map_depth if clipped(turn.words) else 0


def recent(history, depth=None, turns=()):
    """The same uninterrupted exchange for preloading, explanations and map references."""
    count = len(history) // 2
    return _History(history, count if depth is None else min(depth, count), turns).relevant()


def look_up(words, history, right_after, atlas, notes, wiki, *, depth=None, turns=()):
    """Use the resolved places for the map. Only a text source needs an expanded question."""
    prior = recent(history, depth if right_after else 0, turns)
    full, found = words, _geography(words, prior, atlas, notes)
    if not found and right_after:
        full, found = _complete(words, prior, atlas, notes)
    return atlas.look_up(full, lambda text: wiki(text, history), found)


def complete(words, history, atlas, notes, *, depth=None):
    """Expand a clear reference for text-only callers. Never pick one of several possible pairs."""
    full, found = _complete(words, recent(history, depth), atlas, notes)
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
    text = normalized(words)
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
    found = _geography(words, earlier, atlas, notes) if not turn or turn.map_credit else None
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
    return normalized(words).lower() in ("can you", "could you")


def retry_request(words):
    return match(RETRY, words)


def replay(words):
    """Use the map parser's subject, whichever verb introduced it."""
    retry = retry_request(words)
    if retry:
        return "whole" if retry["map"] else "locate"
    kind, parts = question(words)
    if kind == "show" or kind == "where" and re.search(MAP, parts.string, re.I):
        name = parts["a"].lower()
        if re.fullmatch(PLURAL, name):
            return "whole"
        if re.fullmatch(REFERENCE, name):
            return "single"
        if name in ("it", "there", "that", "this"):
            return "pronoun"
    return ""


def map_reference(words):
    return replay(words) not in ("", "locate")


def local(words, prior):
    """Avoid starting a model while a possible follow-up is being resolved."""
    words = normalized(words)
    return (
        replay(words)
        or match((*CLIP, *CONTINUE, *CITIES, *DIRECTION, *CHALLENGE, "why not"), words)
        or APART.fullmatch(words)
        or (prior.awaiting_name and destination(words))
    )


def unresolved(prior, atlas, about, *, once):
    if not atlas.load():
        return UNAVAILABLE
    if about and not (match(ABOUT, prior.map_source().previous) or prior.clarifying):
        return about
    return COMPLETE if once else CLARIFY


def _qualified(name, reply, atlas):
    """The user can supply a region, repeat the town or correct the whole name."""
    town = name.partition(",")[0]
    if town and atlas.named(f"{town}, {reply}")[0]:
        return f"{town}, {reply}"
    return reply


def _choose_town(request, replies, atlas, notes):
    """Select a marker by name or region. Never substitute the country itself."""
    source = request.earlier().relevant().map_source()
    before = _before(source, atlas, notes) if source.previous else None
    topic = match(ABOUT, source.previous)
    names = {p.name for p in before.places} if before else {topic["a"] if topic else ""}
    for reply in replies:
        # A region might itself be a town name. Test it as a qualifier first.
        region = reply["b"]
        qualified = {_qualified(name, region, atlas) for name in names} - {region}
        choices = {}
        for candidate in qualified or {region}:
            places, doubt = atlas.named(candidate)
            if doubt:
                continue
            for place in places:
                if place.kind == "town" and (place.qualifier or not request.personal(candidate)):
                    choices[place.identity] = place
        if choices:
            names = {p.name for p in choices.values()}
    return atlas.describe(tuple(choices.values())) if len(choices) == 1 else Found((), answer=CLARIFY)


def _endpoints(names, replies, atlas):
    """Match each reply to a still unresolved name, in either order."""
    for reply in replies:
        unresolved = []
        for i, name in enumerate(names):
            options, doubt = atlas.named(name)
            if len(options) == 1 and not doubt:
                continue
            unresolved.append(i)
            candidate = _qualified(name, reply["b"], atlas)
            places, doubt = atlas.named(candidate)
            if not doubt and len(places) == 1 and places[0].identity in {p.identity for p in options}:
                names[i] = candidate
                break
        else:
            # One uncertain name can also be a transcription error.
            if len(unresolved) == 1:
                replacement, _ = atlas.named(reply["b"])
                if replacement and replacement[0].kind == "town":
                    names[unresolved[0]] = reply["b"]
    return names


def direction(words, prior, atlas, replies=()):
    """Compare towns. A comma fragment or an explicit map request may need help with a misheard name."""
    pair = match(DIRECTION, words)
    if not pair:
        return None
    name = pair["a"] if pair["a"] and pair["a"].lower() != "in the" else ""
    name, other = _endpoints([name, pair["b"]], replies, atlas)
    anchor, unclear_anchor = atlas.named(other)
    if not anchor or anchor[0].kind != "town":
        return None
    if not anchor[0].qualifier and prior.personal(other):
        return None
    if not name:
        return Found((), answer=CLARIFY)
    subject, unclear_subject = atlas.named(name)
    if not subject:
        if (pair["map"] or pair["comma"]) and looks_like_name(name):
            return Found((), answer=f"I can't identify {name} reliably on my offline map. {CLARIFY}")
        return None
    if subject[0].kind != "town" or not subject[0].qualifier and prior.personal(name):
        return None
    if unclear_subject or len(subject) != 1 or unclear_anchor or len(anchor) != 1:
        return Found((), answer=CLARIFY)
    one, two = subject[0], anchor[0]
    side = "north of" if one.lat > two.lat else "south of" if one.lat < two.lat else "at the same latitude as"
    answer = f"{atlas.spoken_name(one)} is {side} {atlas.spoken_name(two)}."
    return Found((one, two), answer=answer, pairs=((one, two),))


def named_distance(kind, parts):
    return kind == "far" and map_subject(parts["a"]) and map_subject(parts["b"])


def explain(words, prior, atlas, *, once):
    """Map replies which need no source credit. Never give these to an unrelated 'why not?'."""
    words, previous = normalized(words), prior.previous
    if (start := match(CLIP, words)) and looks_like_name(start["a"]):
        if not atlas.load():
            return UNAVAILABLE
        if once:
            return "Please give both the starting town and destination in one question."
        return f"What is the destination from {start['a']}?"
    if once and (APART.fullmatch(words) or retry_request(words) and re.search(r"\bagain\b", words, re.I)):
        return COMPLETE if atlas.load() else UNAVAILABLE
    if match(("why not",), words) and (
        map_reference(previous) or map_topic(previous) in ("show", "capability") or prior.clarifying
    ):
        if not atlas.load():
            return UNAVAILABLE
        return "I can show offline maps of countries and larger towns. I need a matching name and sometimes a region."
    if match(CLIP, previous) and (match(CONTINUE, words) or destination(words)) and not atlas.load():
        return UNAVAILABLE
    if named_distance(*question(words)) and not atlas.load():
        return UNAVAILABLE
    return ""


def destination(words):
    end = DESTINATION.fullmatch(words.rstrip(" ?!."))
    if not end or re.fullmatch(
        r"(?:yes|no|ok|okay|thanks|thank you|okay[,.]? um|why|what|when|where|how|who)", end["b"], re.I
    ):
        return None
    return end if looks_like_name(end["b"]) else None


def _same_origin(first, second, atlas):
    if fold(first) == fold(second):
        return True
    a, doubt = atlas.named(first)
    b, other = atlas.named(second)
    return not (doubt or other) and len(a) == len(b) == 1 and a[0].identity == b[0].identity


def _distance(start, replies, atlas):
    """A full continuation can itself need several corrections. Keep the agreed origin and units."""
    name, unit = "", None
    for end in replies:
        name = _qualified(name, end["b"], atlas)
        unit = end["unit"] or unit
    places, doubt = atlas.named(name)
    if doubt or len(places) != 1 or places[0].kind != "town":
        return Found((), answer=CLARIFY)
    return atlas.between(start["a"], places[0], unit, ("from", "to")) or Found((), answer=CLARIFY)


def _geography(words, prior, atlas, notes):
    """Resume only the most recent uninterrupted request. Status questions consume history too."""
    words, previous = normalized(words), prior.previous
    if (start := match(CLIP, previous)) and (end := match(CONTINUE, words)):
        if not _same_origin(start["a"], end["a"], atlas):
            return Found((), answer=CHANGED)
        return _distance(start, [end], atlas)
    if prior.awaiting_name and (reply := destination(words)):
        if prior.answer == CHANGED and (end := match(CONTINUE, previous)):
            unit = reply["unit"] or end["unit"]
            suffix = f" in {unit}" if unit else ""
            return atlas.find(f"How far apart are {reply['b']}{suffix}")
        request, replies = prior.pending()
        replies.append(reply)
        if start := match(CLIP, request.previous):
            return _distance(start, replies, atlas)
        if map_reference(request.previous):
            return _choose_town(request, replies, atlas, notes)
        if cities := match(CITIES, request.previous):
            name = _qualified(cities["b"], reply["b"], atlas)
            return atlas.nearby_city(name, cities["side"].lower())
        return direction(request.previous, prior, atlas, replies)
    if match(CHALLENGE, words) and match(CITIES, previous):
        words = previous
    if cities := match(CITIES, words):
        if prior.personal(cities["b"]) and not any(p.qualifier for p in atlas.named(cities["b"])[0]):
            return None
        return atlas.nearby_city(cities["b"], cities["side"].lower())
    return direction(words, prior, atlas)


def _it(text, history, atlas, notes):
    reference = replay(text)
    if reference:
        history = history.map_source()
        if not history.previous:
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
        if len(places) == 1 and not doubt and not history.personal(topic["a"]):
            if not about_a_person(history.words, "\n".join(s.text for s in notes(history.words))):
                return history.words, atlas.describe(places)
        # A discussion about a person may still have a location verified by a note below.
    if reference == "whole" and before:
        # A whole-map replay includes all the original endpoints or namesakes.
        return history.words, atlas.describe(before.places) if before.kind == "where" else before
    (key,) = keys
    place = _place(history, atlas, notes, before)
    if before and before.kind == "far":
        if kind == "show" and reference == "pronoun":
            return history.words, before
        # A directional question may have a subject. A symmetric one never does.
        if (
            reference != "single"
            and key == "a"
            and parts["a"].lower() == "it"
            and before.ways in (("", "from"), ("", "to"))
        ):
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
    if history.personal(said["a"]):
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

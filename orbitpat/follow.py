"""Right after a place was on the map, "it", "that" and "there" mean that place, and "And Bergen?" asks for a map too.

Use the preceding lookup, or reconstruct it from saved questions on reopening. A note can supply a place too.
An unclear map reference calls for clarification. Other questions still go to the usual sources.
"""

import re
from dataclasses import dataclass, replace
from itertools import pairwise

from . import misheard, reckon, safety
from .context import about_a_person
from .corrections import sound
from .places import (
    ACK,
    BARE,
    CLARIFY,
    LINE,
    MAP,
    PAUSED,
    UNAVAILABLE,
    Found,
    Place,
    fold,
    joined_names,
    looks_like_name,
    map_subject,
    map_topic,
    match,
    normalized,
    phrasings,
    question,
    ways,
)
from .router import COMMAND, GREETING, device_question

MEANT = r"(?:it|that|this|they)"
REFERENCE = r"(?:the|that|this) (?:(?P<town>town|city)|place)"
PLURAL = r"(?:they|them|(?:the|those|these) (?:(?P<towns>towns|cities)|places))"
SINGULAR = ("single", "town")
TOWNS = ("town", "towns")
RETRY = (rf"(?:(?P<map>show me (?:(?:a|the) map(?: again)?|{MAP}))|find out where it is)(?:,? please)?",)
ABOUT = (r"(?:tell me (?:a little |more )?about|what do you know about|(?:no,? )?i (?:meant?|said)) (?P<a>.+)",)
CLIP = (r"how far is it from (?P<a>.+?) to",)
CONTINUE = (rf"(?:or )?is it from (?P<a>.+?) to (?P<b>.+?){LINE}",)
CELESTIAL = re.compile(r"(?:the )?(?:sun|moon|mercury|venus|earth|mars|jupiter|saturn|uranus|neptune|pluto)", re.I)
CONVERSATION = re.compile(
    rf"(?:{GREETING}|hey|yes|no|ok|okay|(?:okay )?um|why|what|when|where|how|who|help|repeat|continue|stop|cancel)",
    re.I,
)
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
EXPLANATION = "I can show offline maps of countries and larger towns. I need a matching name and sometimes a region."
REJECTED = f"For a different place, please request a new map by name. {CLARIFY}"
NAME_PLACE = f"I need you to name the place. {CLARIFY}"
ORIGIN = f"I need the starting town. {CLARIFY}"
CHANGED = "The starting town changed. Which two towns should I measure between?"
COMPLETE = "Please ask in one question, naming each town and its country or region."
ONCE = "Please ask again in one sentence, with that place."
OTHER = "Then please ask again, with the place and its country."
ROUTE = re.compile(rf",? (?:by (?:road|rail|train|car|bus|bike|plane)|on foot|driving|walking|cycling){LINE}$", re.I)
ROUTE_LIMIT = "I can only measure a straight line. For that estimate, please ask again with both towns in one question."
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
ORDINAL = ("the first one", "the second one")
IN = re.compile(r"\bin ((?:[A-Z][\w'-]*)(?:(?:,? (?:(?:of|the|de|da|do|la) )?|-)[A-Z][\w'-]*)*)")


@dataclass(frozen=True)
class _History:
    """All recent messages for personal names, but only uninterrupted exchanges for references."""

    messages: tuple
    depth: int
    turns: tuple = ()
    use_turn: object = None
    use_note: object = None
    restoring: bool = False
    recaps: tuple = ()  # Must agree with the original markers before a selection can use them.

    @property
    def words(self):
        return self.messages[-2]["content"]

    @property
    def answer(self):
        return self.messages[-1]["content"]

    def earlier(self):
        return replace(self, messages=self.messages[:-2], depth=self.depth - 1, turns=self.turns[:-1])

    def before_recap(self):
        return replace(self.earlier(), recaps=(*self.recaps, (self.words, self.answer))).relevant()

    def relevant(self):
        recent = self
        while recent.depth and interjection(recent.words, recent.answer):
            recent = recent.earlier()
        # A local explanation is transparent only to the clarification it explains.
        if recent.depth and explained(recent.words, recent.answer):
            pending = recent.earlier().relevant()
            if pending.clarifying:
                return pending
        if (
            recent.clarifying
            and recent.answer != NAME_PLACE
            and (replay(recent.previous) or APART.fullmatch(recent.previous))
        ):
            pending = recent.earlier().relevant()
            if pending.clarifying:
                return pending
        # A nearby challenge that repeated the prompt supplied no new town.
        if recent.clarifying and match(CHALLENGE, recent.previous):
            pending = recent.earlier().relevant()
            if pending.clarifying and match(CITIES, pending.pending()[0].previous):
                return pending
        # A recap can interrupt a marker choice, never an unrelated split.
        if recent.depth and map_topic(recent.words) == "last":
            pending = recent.before_recap()
            if pending.clarifying and map_reference(pending.pending()[0].previous):
                return pending
        return recent

    @property
    def previous(self):
        return normalized(self.words) if self.depth and not safety.given(self.answer) else ""

    @property
    def clarifying(self):
        return bool(self.previous and self.answer.endswith(CLARIFY))

    @property
    def awaiting_name(self):
        return bool(self.previous and (self.clarifying or self.answer == CHANGED or split_start(self.previous)))

    def map_source(self):
        """A clipped start followed by the whole question is still one request."""
        return self.earlier().relevant() if clipped(self.previous) else self

    def marker_source(self, atlas):
        """Repeated requests for one marker still refer to the same uninterrupted lookup."""
        source, clues = self.map_source(), []
        while source.previous:
            if map_topic(source.words) == "last":
                source = source.before_recap().map_source()
                continue
            if not source.clarifying:
                break
            request, replies = source.pending(atlas)
            if not map_reference(request.previous):
                break
            clues = replies + clues
            source = request.earlier().relevant().map_source()
        return source, clues

    def pending(self, atlas=None):
        """The original request and all the short replies to its clarification prompts."""
        request, replies = self, []
        while request.previous and (request.clarifying or request.answer == CHANGED):
            earlier = request.earlier().relevant()
            # A rejected clue changed no markers, even if a newer parser
            # would treat those same words as a fresh request today.
            if request.answer == REJECTED and earlier.clarifying:
                request = earlier
                continue
            kind, reply = _intent(request.previous, earlier, atlas, tracing=True)
            if kind != "reply":
                break
            replies.append(reply)
            request = earlier
        return request, replies[::-1]

    def personal(self, name):
        return about_a_person(name, "\n".join(turn["content"] for turn in self.messages[::2]))


def interjection(words, answer):
    return device_question(words) == "model" and not safety.given(answer)


def explained(words, answer):
    return answer == EXPLANATION and match(("why not",), words)


def restore_depths(turns):
    """Reconstruct lookup dependencies, never displays. A clip only counts for a confirmed retry."""
    before_clip = 0
    last_lookup_depth = 0
    for previous, turn in pairwise(turns):
        if previous.interrupted or safety.given(previous.answer):
            before_clip = 0
            last_lookup_depth = 0
            continue
        if previous.map_credit and not previous.answer.endswith(CLARIFY):
            last_lookup_depth = previous.map_depth
        if last_lookup_depth:
            last_lookup_depth += 1
        if (
            interjection(turn.words, turn.answer)
            or explained(turn.words, turn.answer)
            or map_topic(turn.words) == "last"
        ):
            turn.map_depth = previous.map_depth + 1
            if map_topic(turn.words) == "last":
                turn.map_depth = max(turn.map_depth, last_lookup_depth)
            continue
        if turn.map_credit or turn.answer == NAME_PLACE or turn.answer == CLARIFY and map_reference(turn.words):
            turn.map_depth = previous.map_depth + 1
            if before_clip and replay(turn.words):
                turn.map_depth += before_clip
        before_clip = previous.map_depth if clipped(turn.words) else 0


def recent(history, depth=None, turns=(), *, use_turn=None, use_note=None):
    """The same uninterrupted exchange for preloading, explanations and map references."""
    count = len(history) // 2
    return _History(history, count if depth is None else min(depth, count), turns, use_turn, use_note).relevant()


def look_up(words, history, right_after, atlas, notes, wiki, *, depth=None, turns=(), use_turn=None, use_note=None):
    """Use the resolved places for the map. Only a text source needs an expanded question."""
    prior = recent(history, depth if right_after else 0, turns, use_turn=use_turn, use_note=use_note)
    intent = _intent(words, prior, atlas)
    if intent[0] == "ordinary":
        return wiki(words, history)
    if intent[0] == "show" and "map" not in words.lower() and prior.personal(intent[1]["a"]):
        return wiki(words, history)  # "Show me Florence", about a daughter.
    full, found = words, _geography(words, prior, atlas, notes, intent)
    if not found and right_after:
        full, found = _complete(words, prior, atlas, notes)
    return atlas.look_up(full, lambda text: wiki(text, history), found)


def complete(words, history, atlas, notes, *, depth=None):
    """Expand a clear reference for text-only callers. Never pick one of several possible pairs."""
    full, found = _complete(words, recent(history, depth), atlas, notes)
    kind, parts = question(full)
    if (
        found
        and found.kind == "far"
        and len(found.pairs) == 1
        and (not kind or kind == "far" and any(re.fullmatch(f"{MEANT}|there", parts[key], re.I) for key in ("a", "b")))
    ):
        one, two = map(atlas.reference, found.places)
        unit = " in miles" if found.miles else ""
        if found.ways == ("", ""):
            return f"How far apart are {one} and {two}{unit}"
        if found.ways[0]:
            return f"How far is it from {one} to {two}{unit}"
        return f"How far is {one} {found.ways[1]} {two}{unit}"
    return full


def repaired(turn, words, atlas):
    """The request that these words put right, right after somebody asked to see a place. Otherwise None.

    When there was no map, "No, I'm in Vigo, Spain" is "I mean" heard wrong. Anywhere else it is a statement.
    """
    request, shown = _repaired(turn, words, atlas), turn.lookup or turn.map_credit and atlas.find(turn.words)
    if request and shown and shown.places:
        # A map only gives way to another one: "No, I meant Porto", not "I meant the capital of Italy".
        found = atlas.find(request)
        return request if found and found.places and found.places != shown.places else None
    return request


def _repaired(turn, words, atlas):
    # After "No." to Orbit's question, a place is still asked for.
    request = "Show me a map of somewhere." if turn.answer == OTHER else turn.words
    kind, parts = question(request)
    parts, asked = parts or match(BARE, request), misheard.ASKED.fullmatch(turn.answer)
    if not parts or kind == "far" or kind == "where" and not asked or replay(request) or safety.given(turn.answer):
        return None
    # Without the turn that named the oil, nothing would stop a model's yes to ice or water in it.
    if safety.urgent(words) or any(map(safety.about_fat, (turn.words, turn.answer))) or not atlas.load():
        return None
    said = normalized(words)
    if asked and misheard.YES.search(said):
        rest = misheard.YES.sub("", said).strip(" ,")
        if misheard.only(misheard.YES, asked, said) or misheard.same(atlas, asked, rest):
            return f"Show me a map of {asked[1]}, {asked[2]}."
        # "Yes, Porto." But "Yes, I'm in Vigo" says where somebody is.
        return None if re.search(r"\bi'm ", rest, re.I) else _repaired(turn, rest, atlas)
    # "Nuh, India" is a town. Its name does not begin with "No".
    rest = said if atlas.named(said)[0] else misheard.without_no(said)
    before, wanted = parts["a"], atlas.wanted(request)
    meant = misheard.MEANT.fullmatch(rest)
    name = (meant["name"] if meant else rest).strip("\"' ")
    written = bool(meant and re.match("i (?:mean|said)", rest, re.I))
    if len(name) > misheard.LONGEST or turn.answer.endswith(CLARIFY) and not written:
        return None  # _complete() takes "Lüneburg" as the answer to that question.
    shown = turn.lookup or turn.map_credit and atlas.find(turn.words)
    shown = shown and shown.places
    # After a map, "No, Lisbon" asks for another one. "Oh, Lisbon!" and "No, I'm in Lisbon" do not.
    if shown and not written and (meant or not re.search(r"\bn", said.removesuffix(rest), re.I)):
        return None
    # "Show me V Eagle, Sping" is about a place. After "Show me a joke", only "I meant Split in Croatia" is.
    a_name = kind and looks_like_name(before)
    if not (asked or wanted or shown or a_name and "," in before):
        clear = written or a_name and rest != said
        return f"Show me a map of {name}." if clear and misheard.names_town(atlas, before, name) else None
    if meant and question(name)[0] == "show":
        return name[0].upper() + name[1:] + "."  # "No, I said show me Vigo."
    if _ordinary_reply(name) or not meant and re.fullmatch(ACK, name, re.I) or re.match(r"i(?:'\w+)? ", name, re.I):
        return None  # "I mean, I'm in Porto" says where somebody is.
    if not (asked or written or wanted or rest != said):
        return None  # "I'm in Berlin" after "Show me Hogwarts".
    key = fold(name).removeprefix("the ")
    other = asked and sound(key) != sound(fold(asked[2]).removeprefix("the "))
    said_again = asked and not other or f" {key}" in fold(before)
    a_town = key in atlas.towns and key not in atlas.country_names and not said_again  # Chennai sounds like China.
    if turn.answer != OTHER and not a_town and misheard.is_land(atlas, name):
        # "No, I said Spain" is about the end of "Vigo Spen". Without a town that fits, Orbit asks for the place.
        first, *more = re.split(r",? (?:in|and) |, ", before)
        for town in (first, atlas.town_name(before), before.rpartition(" ")[0]):
            place = f"{town}, {name}"
            exact = atlas.named(place)[0]
            if exact and shown and tuple(exact[:2]) == shown:
                continue  # "No, Italy" after a map of Rome.
            if town and (exact or not (other or shown) and misheard.guess(atlas, place, False)):
                return f"Show me a map of {place}."
        if other:
            return None  # explain() asks for the place.
        if (more or said_again) and not shown:
            return f"Show me a map of {before}."
    # On the map, nearly on it, or at least said to be the right name.
    _, land, _ = misheard.guess(atlas, name) or ("", "", False)
    # "Grass in Austria" is nearly Graz. But "food in Spain", "nice places in Italy" and "to say hello" are no places.
    nearly = land and f" {key}".endswith(f" {fold(land).removeprefix('the ')}")
    named = (asked or wanted) and (map_subject(name) or nearly)
    return f"Show me a map of {name}." if atlas.find(f"Show me {name}") or written and named else None


def _complete(words, history, atlas, notes):
    if not history.depth or safety.given(history.answer):
        return words, None
    for text in phrasings(words):
        for rule in (_it, _next, _other_end, _apart, _belongs):
            result = rule(text, history, atlas, notes)
            if result:
                full, found = result
                if found and (found.places or found.answer in (COMPLETE, CLARIFY)):
                    return full, found
                break
    return words, None


def _before(history, atlas, notes):
    """Actual lookup, independent of whether the window managed to draw it."""
    turn = history.turns[-1] if history.turns else None
    if turn and turn.map_credit and history.use_turn and not history.use_turn(turn):
        return Found((), answer=COMPLETE)
    if turn and turn.lookup:
        return turn.lookup
    # Old writers sometimes repeated a prompt after receiving a sequence
    # of explicit answers. Only that sequence can support legacy recovery.
    # A new prompt (or a split containing only its tentative destination)
    # cannot itself become a completed lookup.
    if history.clarifying and ((turn and turn.map_source) or len(history.pending(atlas)[1]) < 2):
        return Found((), answer=CLARIFY)
    if turn and (not turn.map_credit or turn.answer == REJECTED or not atlas.load()):
        return None
    words = history.words
    earlier = replace(history.earlier().relevant(), restoring=bool(turn) or history.restoring)
    intent = _intent(words, earlier, atlas)
    if intent[0] == "ordinary":
        return None
    # A saved map credit can restore a geographic lookup, never evidence of a display.
    saved = turn.answer if turn and not history.clarifying else ""
    found = _geography(words, earlier, atlas, notes, intent, saved=saved)
    if not found:
        _, found = _complete(words, earlier, atlas, notes)
    found = found or atlas.find(words)
    if saved and not _compatible(turn, found, atlas):
        return Found((), answer=COMPLETE)
    if found and found.places and not about_a_person(words, "\n".join(snippet.text for snippet in notes(words))):
        return found
    return None


def _compatible(turn, found, atlas):
    """Validate after every lookup path, including a direct map or a repeated reference."""
    saved = turn.answer
    expected = found.answer if found else ""
    if found and found.kind == "where" and (turn.map_source or not expected):
        return atlas.matches_location(found, saved, turn.map_source)
    if turn.map_source and (not found or found.map_source != turn.map_source):
        return False
    if replay(turn.words):
        return expected == saved
    if found and found.kind == "far":
        suffix = " Any real route is longer."
        return expected.removesuffix(suffix) == saved.removesuffix(suffix)
    return not expected or expected == saved


def _place(history, atlas, notes, before):
    """The single place meant by the previous question, or supported by a note."""
    if before:
        return before.places[0] if len(before.places) == 1 else None
    # A saved map can be recomputed from public names. A new search cannot
    # supply the note proof that a historical map depended on.
    if history.restoring:
        return None
    if history.turns:
        turn = history.turns[-1]
        if turn.withheld and not turn.note_files:
            return None
    asked, answer = history.words, history.answer
    names = {name for name in IN.findall(answer) if atlas.named(name)[0] and not atlas.named(name)[1]}
    if len(names) != 1:
        return None
    (name,) = names
    town = f" {fold(name.partition(',')[0])} "
    places, _ = atlas.named(name)
    if len(places) != 1:
        return None
    if history.turns and history.use_turn and not history.use_turn(history.turns[-1]):
        return None
    evidence = notes(asked)
    if not getattr(evidence, "complete", True):
        return None
    for snippet in evidence:
        if town in f" {fold(snippet.text)} " and not about_a_person(name, snippet.text):
            if history.use_note:
                history.use_note(snippet)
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
        if plural := re.fullmatch(PLURAL, name):
            return "towns" if plural["towns"] else "whole"
        if single := re.fullmatch(REFERENCE, name):
            return "town" if single["town"] else "single"
        if name in ("it", "there", "that", "this"):
            return "pronoun"
    return ""


def map_reference(words):
    return replay(words) not in ("", "locate")


def inherits_place(words):
    """Recognize saved map requests whose places can come from the preceding exchange."""
    for text in phrasings(words):
        if replay(text) or any(rule.fullmatch(text) for rule in (OTHER_END, APART, BELONGS)):
            return True
        kind, parts = question(text)
        if kind and any(re.fullmatch(f"{MEANT}|there", name, re.I) for name in parts.groups() if name):
            return True
    return False


def _relative_slots(kind, parts):
    return [
        key for key in ("ab" if kind == "far" else "a") if kind and re.fullmatch(f"{MEANT}|there", parts[key], re.I)
    ]


def missing_private_place(words, prior, atlas):
    """Only step in when the current request needs a place the lookup could not establish."""
    kind, parts = question(words)
    slots = _relative_slots(kind, parts)
    reference = replay(words)
    if not slots and not reference and not any(rule.fullmatch(normalized(words)) for rule in (OTHER_END, APART)):
        return ""
    if _intent(words, prior, atlas)[0] == "ordinary":
        return ""
    source = prior.marker_source(atlas)[0] if reference else prior
    if not (source.previous and source.turns and source.turns[-1].withheld):
        return ""
    if not atlas.load():
        return UNAVAILABLE
    if len(slots) == 1 or reference in (*SINGULAR, "pronoun", "locate"):
        return NAME_PLACE
    return COMPLETE


def resume_place(words, prior, atlas):
    """Use the place the user supplied, without searching notes or reading the preceding answer."""
    if not prior.clarifying or prior.answer != NAME_PLACE:
        return None
    kind, reply = _intent(words, prior, atlas)
    if kind == "reply":
        request, replies = prior.pending(atlas)
        return _named_place(request, [*replies, reply], atlas)
    return None


def _named_place(request, replies, atlas):
    if not atlas.load():
        return Found((), answer=UNAVAILABLE)
    kind, parts = question(request.words)
    if kind == "far":
        slots = _relative_slots(kind, parts)
        if len(slots) != 1:
            return Found((), answer=COMPLETE)
        (slot,) = slots
        role = ways(parts)["ab".index(slot)]
        clues = [
            reply
            for reply in replies
            if not reply.get("a")
            and (reply.get("endpoint") is None or role in ("from", "to") and reply["endpoint"] == int(role == "to"))
        ]
        town = _corrected("", clues, atlas).place
        if town:
            a, b = (town, parts["b"]) if slot == "a" else (parts["a"], town)
            if measured := atlas.between(a, b, parts["unit"], ways(parts)):
                return measured
    elif replay(request.words) or len(_relative_slots(kind, parts)) == 1:
        if replies and not replies[-1].get("a"):
            reference = replay(request.words)
            name = _clue(replies[-1]["b"], atlas)
            places, doubt = atlas.named(name, countries=reference not in TOWNS, separate_regions=True)
            if len(places) == 1 and not doubt:
                return atlas.describe(places, kind or "show")
            if town := _corrected("", [reply for reply in replies if not reply.get("a")], atlas).place:
                return atlas.describe([town], kind or "show")
    return Found((), answer=NAME_PLACE)


def local(words, prior, *, installed=True, atlas=None):
    """Use the same precedence as the lookup, without reading the gazetteer on the UI thread."""
    kind, parts = _intent(words, prior, atlas, cold_choice=installed and atlas is None)
    if kind == "ordinary":
        return False
    if (
        kind in ("choice", "reply", "start", "route", "explain")
        or kind == "far"
        and (installed or named_distance(kind, parts))
    ):
        return True
    if kind == "show" and installed and ("map" in words.lower() or looks_like_name(parts["a"])):
        return True
    for text in phrasings(words):
        if replay(text) or match((*CITIES, *DIRECTION, *CHALLENGE), text) or APART.fullmatch(text):
            return True
        if prior.previous:
            next_place = OTHER_END.fullmatch(text) or NEXT.fullmatch(text)
            if next_place and next_place.start("a") and map_subject(next_place["a"]):
                return True
    return False


def unresolved(prior, atlas, about, *, once, words=""):
    if not atlas.load():
        return UNAVAILABLE
    if about and not (match(ABOUT, prior.map_source().previous) or prior.clarifying):
        return about
    if once or replay(words) in SINGULAR and not prior.marker_source(atlas)[0].previous:
        return COMPLETE
    return CLARIFY


def _matching(options, reply, atlas):
    """Match within the offered set before global ranking can hide a doubtful name or a close namesake."""
    key = fold(reply)
    exact = {p.identity for p in options if fold(p.name) == key}
    if exact:
        return exact
    allowed = {p.identity for p in options}
    matches = set()
    for name in (reply, *(f"{p.name}, {reply}" for p in options)):
        places, doubt = atlas.named(name, countries=False, separate_regions=True)
        if not doubt:
            matches.update(place.identity for place in places if place.identity in allowed)
    return matches


def _marker_context(source, atlas, notes):
    """Resolve the lookup behind a reference. A recap can verify it, never supply new markers."""
    if not source.previous:
        return None, ""
    if source.recaps:
        # A recap refers to the last actual map, which can precede an
        # ordinary exchange. Never use that exchange as a personal lookup.
        recaps = source.recaps
        disconnected = False
        while source.previous and source.turns and not (source.turns[-1].map_credit or source.turns[-1].lookup):
            if source.turns[-1].interrupted:
                break
            disconnected |= not (interjection(source.words, source.answer) or map_topic(source.words) == "last")
            source = source.earlier()
        if not source.previous or source.turns and source.turns[-1].interrupted:
            return Found((), answer=COMPLETE), ""
        before = _before(replace(source, recaps=()), atlas, notes)
        if (
            before
            and before.places
            and (not disconnected or len(before.places) == 1)
            and all(atlas.about(words, before.places) == answer for words, answer in recaps)
        ):
            return before, ""
        return Found((), answer=COMPLETE), ""
    credited = not source.turns or source.turns[-1].map_credit or source.turns[-1].lookup
    before = _before(source, atlas, notes)
    if topic := match(ABOUT, source.previous):
        return before, topic["a"]
    # A failed named lookup still gives the user a name to correct.
    if credited and not before and map_topic(source.words) == "show" and not replay(source.words):
        return None, question(source.words)[1]["a"]
    return before, ""


def _eligible(places, reference):
    """A country or disputed area is a place, but never a town."""
    if reference in TOWNS:
        return tuple(p for p in places if p.kind == "town")
    return places


def _choose_town(request, replies, atlas, notes, saved):
    """A marker selection stays within the actual lookup, even for a town with namesakes."""
    source, earlier = request.earlier().relevant().marker_source(atlas)
    replies = earlier + replies
    before, topic = _marker_context(source, atlas, notes)
    reference = replay(request.previous)
    if before and not before.places:
        return before  # A conflicting saved credit is not an invitation to select a new town.
    if before and (options := _eligible(before.places, reference)):
        for reply in replies:
            matches = _matching(options, _clue(reply["b"], atlas), atlas)
            if matches:
                options = tuple(p for p in options if p.identity in matches)
        if len(options) == 1 and matches:
            return atlas.describe(options)
        if not matches:
            return Found((), answer=REJECTED)
        return Found((), answer=CLARIFY)

    town = _corrected(topic, replies, atlas)
    if not topic and not before and reference in SINGULAR:
        # Older versions asked for a town even without a source. Only restore
        # a fully qualified answer if the original map credit agrees exactly.
        if saved and not source.recaps and town.place and town.place.qualifier:
            found = atlas.describe([town.place])
            if found.answer == saved:
                return found
        return Found((), answer=COMPLETE)
    place = town.selected(atlas, historical=bool(saved))
    if place and (place.qualifier or not request.personal(town.name)):
        return atlas.describe([place])
    return Found((), answer=CLARIFY)


def _corrected(name, replies, atlas):
    # The original name already needed clarification, possibly because it
    # referred to a person in a note. A rejected clue cannot clear that doubt.
    town = replace(_Endpoint.resolve(name, atlas), place=None)
    for reply in replies:
        town = town.corrected(_clue(reply["b"], atlas), atlas)
    return town


@dataclass(frozen=True)
class _Endpoint:
    """Keep the original wording, its candidate towns and any unique identity together."""

    name: str
    options: tuple[Place, ...]
    place: Place | None = None
    rejected: bool = False  # Options from the stem alone cannot confirm the supplied qualifier.

    @classmethod
    def resolve(cls, name, atlas):
        towns, doubt = atlas.named(name, countries=False, separate_regions=True)
        place = towns[0] if not doubt and len(towns) == 1 else None
        if not towns and (stem := atlas.town_name(name)) != name:
            # Even one candidate is not a match for the qualifier given.
            towns, _ = atlas.named(stem, countries=False, separate_regions=True)
            return cls(name, tuple(towns), rejected=True)
        return cls(name, tuple(towns), place)

    def corrected(self, clue, atlas):
        """Qualify the current town or replace it, retaining an unresolved replacement."""
        stem = atlas.town_name(self.name)
        if fold(clue) == fold(stem):
            # Repeating the town can retract an unsupported qualifier. It
            # cannot remove doubt about the name itself or undo a selection.
            if not self.place and stem != self.name:
                repeated = self.resolve(stem, atlas)
                if repeated.place:
                    return repeated
            return self
        qualified = f"{stem}, {clue}"
        if stem and atlas.named(qualified, countries=False)[0]:
            refined = self.resolve(qualified, atlas)
            # A region alone must fit the country already supplied. A new
            # fully named town below may change that country explicitly.
            return refined if self.rejected or refined.refines(self) else self
        candidate = self.resolve(clue, atlas)
        # A rejected region may also have an unlikely namesake in the town index.
        if self.options and fold(clue) in atlas.regions and all(p.doubtful for p in candidate.options):
            return self
        return candidate if candidate.options else self

    def selected(self, atlas, *, historical):
        """Only a completed credit may corroborate an older nearby-town ranking."""
        if self.place or not historical or self.rejected or len(self.options) < 2:
            return self.place
        towns, doubt = atlas.named(self.name, countries=False)
        return towns[0] if not doubt and len(towns) == 1 else None

    @property
    def qualified(self):
        return any(p.qualifier for p in self.options)

    def refines(self, other):
        """Adding a country may narrow an origin without identifying a unique town."""
        return (
            not self.rejected
            and bool(self.options)
            and {p.identity for p in self.options} <= {p.identity for p in other.options}
        )

    def confirmed(self, proposed, atlas):
        """Keep a selected town on a bare echo. Prefer a named replacement over a matching region."""
        if self.place and fold(self.place.name) == fold(proposed.name):
            return self
        if not proposed.rejected and self.refines(proposed) and (self.place or self.qualified):
            return self
        if self.place and not proposed.options and _matching((self.place,), proposed.name, atlas):
            return self
        return proposed

    def names(self, town):
        return any(p.name == town.name for p in self.options)


def _prompt_slot(ends, clue, prompt, answered, atlas):
    """Use the recorded slot until answered. Explicit refinements can then name either town."""
    if prompt is not None and prompt not in answered:
        return prompt
    # Older direction prompts lack a slot. An explicit name or region can
    # address the anchor as well as the subject of the question.
    proposed = _Endpoint.resolve(clue, atlas)
    for i, end in enumerate(ends):
        if proposed.names(end.place) or _matching(end.options, clue, atlas):
            return i
    return 0 if prompt is None else prompt


def _endpoints(first, second, clues, atlas):
    """Apply a clue to exactly one open slot. Defer shared regions until a later clue decides."""
    ends = [first, second]
    same_name = fold(first.name) == fold(second.name)
    answered = set()
    retrying = False
    while clues:
        deferred = []
        for clue, prompt in clues:
            pending = [i for i, end in enumerate(ends) if not end.place]
            if prompt is not None and prompt not in answered and not ends[1 - prompt].place and prompt not in pending:
                # The answer was addressed to the other slot. Its known
                # partner may have disappeared from the current gazetteer.
                ends[prompt] = replace(ends[prompt], place=None)
                pending = [prompt]
            if not pending:
                if retrying:
                    return ends  # Deferred clues are not new answers to a prompt.
                # The recorded question asked for a reply. A newer parser or
                # gazetteer may now resolve both names before hearing it.
                # Reopen the requested slot, preserving its stem and options.
                prompt = _prompt_slot(ends, clue, prompt, answered, atlas)
                end = ends[prompt]
                if fold(clue) == fold(end.place.name):
                    answered.add(prompt)
                    continue
                ends[prompt] = replace(end, place=None)
                pending = [prompt]
            # A fully named correction can refer to the selected partner.
            # An unknown slot can instead be a second town with the same name.
            if len(pending) == 1 and ends[pending[0]].options and ends[1 - pending[0]].place:
                selected = 1 - pending[0]
                proposed = _Endpoint.resolve(clue, atlas)
                current = ends[selected].place
                if proposed.names(current) and not ends[pending[0]].names(current):
                    if not proposed.rejected:
                        ends[selected] = ends[selected].confirmed(proposed, atlas)
                    continue
            matches = [_matching(end.options, clue, atlas) for end in ends]
            slots = [i for i in pending if matches[i]]
            if len(slots) > 1 and not same_name:
                deferred.append((clue, prompt))
                continue
            if slots:
                i = slots[0]
                # Even a shared country can replace a bad qualifier without
                # selecting one of the remaining towns in that country.
                candidate = ends[i].corrected(clue, atlas)
            elif any(matches):
                continue  # Restating a known endpoint gives no information about its partner.
            else:
                # A missing or misheard town can be supplied before or after
                # a region for the other town. A correction can itself be ambiguous.
                missing = [i for i in pending if not ends[i].options]
                if not missing and len(pending) > 1:
                    deferred.append((clue, prompt))
                    continue
                # With two unknown names the distance prompt asks for the origin first.
                i = (missing or pending)[0]
                candidate = ends[i].corrected(clue, atlas)
                other = ends[1 - i].options
                if not candidate.options or any(p.identity == q.identity for p in candidate.options for q in other):
                    continue
                # A namesake can fill a misheard slot. It must not displace
                # a different town already awaiting its own region.
                if ends[i].options and any(p.name == q.name for p in candidate.options for q in other):
                    continue
            partner = ends[1 - i].place
            if not (partner and candidate.place and candidate.place.identity == partner.identity):
                ends[i] = candidate
                if candidate.place:
                    answered.add(i)
        if len(deferred) == len(clues):
            break
        clues, retrying = deferred, True
    return ends


def direction(words, prior, atlas, replies=(), *, saved=""):
    """Compare towns. A comma fragment or an explicit map request may need help with a misheard name."""
    pair = match(DIRECTION, words)
    if not pair:
        return None
    # The broad subject capture can swallow an acknowledgement and the verb.
    # Prefer the intact subject when it really names a town.
    if pair["a"]:
        name = _clue(pair["a"], atlas)
        if name != pair["a"]:
            pair = match(DIRECTION, name + pair.string[pair.end("a") :]) or pair
    name = pair["a"] if pair["a"] and pair["a"].lower() != "in the" else ""
    subject, anchor = _endpoints(
        _Endpoint.resolve(name, atlas),
        _Endpoint.resolve(pair["b"], atlas),
        [(_clue(reply["b"], atlas), reply["prompt"]) for reply in replies],
        atlas,
    )
    name, other = subject.name, anchor.name
    if (not subject.options or not anchor.options) and any(reply["prompt"] is not None for reply in replies):
        # A recorded choice can still identify one town after the known
        # partner disappears. Ask for the missing partner before comparing.
        pending = int(bool(subject.place)) if subject.place or anchor.place else None
        return Found((), answer=CLARIFY, pending=pending)
    if not anchor.options or not anchor.options[0].qualifier and prior.personal(other):
        return None
    if not name:
        return Found((), answer=CLARIFY)
    if not subject.options:
        if (pair["map"] or pair["comma"]) and map_subject(name):
            return Found((), answer=f"I can't identify {name} reliably on my offline map. {CLARIFY}")
        return None
    if not subject.options[0].qualifier and prior.personal(name):
        return None
    one, two = (end.selected(atlas, historical=bool(saved)) for end in (subject, anchor))
    if not one or not two:
        pending = int(bool(one)) if one or two else None
        return Found((), answer=CLARIFY, pending=pending)
    side = "north of" if one.lat > two.lat else "south of" if one.lat < two.lat else "at the same latitude as"
    answer = f"{atlas.spoken_name(one)} is {side} {atlas.spoken_name(two)}."
    return Found((one, two), answer=answer, kind="direction", pairs=((one, two),))


def _clue(name, atlas=None):
    """Prefer a whole town name over an acknowledgement or a spoken region prefix."""
    while pause := PAUSED.match(name):
        if atlas and atlas.named(name)[0]:
            break
        name = name[pause.end() :]
    if atlas and name.lower().startswith("in ") and not atlas.named(name)[0]:
        qualifier = fold(name[3:])
        if qualifier in atlas.regions or qualifier.removeprefix("the ") in atlas.country_names:
            return name[3:]
    return name


def _ordinary_reply(name):
    """Apply the same exclusions to a destination, a pair and a spoken clarification."""
    text = name.casefold()
    return (
        CONVERSATION.fullmatch(text)
        or text in reckon.DAYS
        or text in reckon.MONTHS
        or text in reckon.NAMED
        or text in ("today", "tomorrow", "yesterday", "easter")
        or text.isdigit()
        or re.fullmatch(reckon.DATE, text)
        or re.fullmatch(reckon.CLOCK, text)
    )


def _possible_town(name):
    """A distance can also compare dates, years or celestial bodies, with or without a map."""
    subject = _clue(name)
    return (
        not (_ordinary_reply(subject) or CELESTIAL.fullmatch(subject))
        and map_subject(subject)
        and any(c.isalpha() for c in subject)
    )


def _town_pair(parts):
    return all(_possible_town(parts[key]) for key in ("a", "b"))


def named_distance(kind, parts):
    """Without a gazetteer use the travel wording, never a list of supported cities."""
    return kind == "far" and ways(parts) == ("from", "to") and _town_pair(parts)


def split_start(words):
    start = match(CLIP, words)
    return start if start and _possible_town(start["a"]) else None


def split_prompt(parts):
    return f"What is the destination from {parts['a']}?"


def confirmed_pair(words, prior, atlas=None, *, tracing=False):
    """Recognize a short pair after an origin change or a split with an open endpoint."""
    if not re.search(r" (?:to|and) ", words, re.I):
        return None
    if prior.answer not in (CHANGED, ROUTE_LIMIT):
        # pending() is already walking this chain when it parses earlier
        # replies. Only check the root request once, at the incoming pair.
        if not split_start(prior.previous) and (
            not prior.clarifying or not tracing and not split_start(prior.pending(atlas)[0].previous)
        ):
            return None
        # A single reply can contain a conjunction within a place name.
        if atlas and (end := destination(words, atlas)) and atlas.named(end["b"], countries=False)[0]:
            return None
    names = re.sub(r"^from ", "", words, flags=re.I)
    kind, pair = question(f"How far is it from {names}")
    if kind != "far":
        return None
    names = pair.string[pair.start("a") : pair.end("b")]
    options = [
        dict(a=_clue(a, atlas), b=_clue(b, atlas), unit=pair["unit"])
        for a, b, _ in joined_names(names, allow_to=True)
        if _possible_town(a) and _possible_town(b)
    ]
    if atlas and (len(options) > 1 or prior.answer != CHANGED):
        options = [opt for opt in options if all(atlas.named(opt[k], countries=False)[0] for k in ("a", "b"))]
    return options[0] if options and (len(options) == 1 or not atlas) else None


def route_request(words, prior, atlas=None):
    """Do not treat a travel restriction as a misspelled town, even on a retry."""
    retry = prior.previous and prior.answer == ROUTE_LIMIT
    if not ROUTE.search(words):
        return bool(
            retry and not question(words)[0] and (destination(words, atlas) or confirmed_pair(words, prior, atlas))
        )
    bare = ROUTE.sub("", words)
    kind, parts = question(bare)
    if kind == "far" and _town_pair(parts):
        return True
    if not retry and not (
        prior.awaiting_name and (prior.answer == CHANGED or split_start(prior.pending()[0].previous))
    ):
        return False
    pair = match(CONTINUE, bare) or (parts if kind == "far" else None)
    if pair:
        return _town_pair(pair)
    return bool(destination(bare, atlas) or confirmed_pair(bare, prior, atlas))


def explain(words, prior, atlas, *, once):
    """Map replies which need no source credit. Never give these to an unrelated 'why not?'."""
    words = normalized(words)
    if prior.depth and (asked := misheard.ASKED.fullmatch(prior.answer)):
        said = misheard.YES.sub("", words)  # "No, that's not right", or "Yes, Germany".
        name = misheard.MEANT.sub(r"\g<name>", misheard.without_no(words)) if said == words else said
        no = sound(words) == sound("no") or misheard.only(misheard.NO, asked, said)
        if no or atlas.load() and misheard.is_land(atlas, name):
            return OTHER  # A plain "No", or another country: "Germany."
    kind, parts = _intent(words, prior, atlas)
    if kind == "ordinary":
        return ""
    if kind == "route":
        return ROUTE_LIMIT
    if kind == "start":
        if not atlas.load():
            return UNAVAILABLE
        if once:
            return "Please give both the starting town and destination in one question."
        return split_prompt(parts)
    if once and (
        any(APART.fullmatch(text) for text in phrasings(words))
        or retry_request(words)
        and re.search(r"\bagain\b", words, re.I)
    ):
        return COMPLETE if atlas.load() else UNAVAILABLE
    if kind == "explain":
        return EXPLANATION if atlas.load() else UNAVAILABLE
    if kind == "reply" and prior.answer == UNAVAILABLE:
        return UNAVAILABLE
    if named_distance(kind, parts) and not atlas.load():
        return UNAVAILABLE
    return ""


def destination(words, atlas=None):
    """Use the same fragment for a tentative town and a retry after a route warning."""
    end = DESTINATION.fullmatch(words.rstrip(" ?!."))
    if not end:
        return None
    name = _clue(end["b"], atlas)
    if role := re.match(r"(to|from) ", name, re.I):
        if not (atlas and atlas.named(name, countries=False)[0]):
            name = name[role.end() :]
    if COMMAND.fullmatch(name):
        # A town such as Plan can also be an instruction.
        return end if atlas and atlas.named(name, countries=False)[0] else None
    return end if _possible_town(name) else None


def _intent(words, prior, atlas=None, *, tracing=False, cold_choice=False):
    """Parse fresh requests before considering short answers to a pending clarification.

    A clipped distance also fits the longer "how far is it from X" grammar.
    Non-geographic continuations must bypass every map path, including a missing map.
    """
    words = normalized(words)
    if match(("why not",), words):
        if prior.clarifying or map_reference(prior.previous) or map_topic(prior.previous) in ("show", "capability"):
            return "explain", None
        return "ordinary", None
    if start := match(CLIP, words):
        return ("start", start) if _possible_town(start["a"]) else ("ordinary", None)
    kind, parts = question(words)
    if kind in ("show", "where"):
        return kind, parts
    if route_request(words, prior, atlas):
        return "route", None
    if kind == "far":
        names = _clue(parts["a"]), _clue(parts["b"])
        if any(map(_ordinary_reply, names)) or all(map(CELESTIAL.fullmatch, names)):
            return "ordinary", None
    if kind or match((*CITIES, *DIRECTION, *CHALLENGE), words) or replay(words):
        return kind, parts
    if prior.awaiting_name:
        if reply := match(CONTINUE, words):
            if not _town_pair(reply):
                return "ordinary", None
        elif pair := confirmed_pair(words, prior, atlas, tracing=tracing):
            return "reply", dict(pair, confirming=prior.answer == CHANGED)
        else:
            reply = destination(words, atlas) if prior.answer != CHANGED else None
        if reply:
            source = prior.turns[-1].map_source if prior.turns else None
            prompt = int(source[1]) if source and source[0] == "prompt" else None
            if prior.answer == ORIGIN:
                prompt = 0
            clue = _clue(reply["b"], atlas)
            role = re.match(r"(to|from) ", clue, re.I) if not reply.groupdict().get("a") else None
            if role and not (atlas and atlas.named(clue, countries=False)[0]):
                return "reply", dict(
                    reply.groupdict(),
                    b=clue[role.end() :],
                    confirming=False,
                    prompt=prompt,
                    endpoint=int(role[1].lower() == "to"),
                )
            return "reply", dict(reply.groupdict(), confirming=prior.answer == CHANGED, prompt=prompt)
    if not prior.awaiting_name and map_topic(prior.previous) == "show" and not replay(prior.previous):
        # A direct choice has the shape of an ordinal or a known geographic
        # qualifier. A sentence mentioning a region remains ordinary.
        qualifier = re.sub(r"^the one in ", "", words, flags=re.I)
        key = fold(qualifier)
        # On a cold start, let the lookup worker check the gazetteer before
        # committing to a model load, just as it does for other local candidates.
        if cold_choice:
            return "choice", qualifier
        if atlas and (
            words.lower() in ORDINAL
            or atlas.load()
            and (key in atlas.regions or key.removeprefix("the ") in atlas.country_names)
        ):
            return "choice", qualifier
    return None, None


def _distance(start, replies, atlas, saved):
    """Fold the uninterrupted replies into a pair, retaining units across complete restatements."""
    origin = _Endpoint.resolve(start["a"], atlas)
    target, unit, changed = None, None, False
    clues = []
    for end in replies:
        unit = end["unit"] or unit
        name = _clue(end["b"], atlas)
        if repeated := end.get("a"):
            repeated = _clue(repeated, atlas)
            if target:
                origin, target = _endpoints(origin, target, clues, atlas)
            proposed = origin.confirmed(_Endpoint.resolve(repeated, atlas), atlas)
            same = fold(origin.name) == fold(repeated) or proposed.refines(origin)
            # Use the prompt the user actually answered. An older reader
            # may have asked for both towns after a compatible refinement.
            changed = not end["confirming"] and not same
            origin = proposed
            destination = _Endpoint.resolve(name, atlas)
            target = target.confirmed(destination, atlas) if target else destination
            clues = []
        elif end.get("endpoint") is not None:
            if target:
                origin, target = _endpoints(origin, target, clues, atlas)
                clues = []
                if end["prompt"] == 0 and end["endpoint"] == 1:
                    origin = replace(origin, place=None)
            if end["endpoint"] == 0:
                origin = origin.corrected(name, atlas)
            else:
                target = target.corrected(name, atlas) if target else _Endpoint.resolve(name, atlas)
        elif not target:
            target = _Endpoint.resolve(name, atlas)
        else:
            clues.append((name, 1 if end["prompt"] is None else end["prompt"]))
    if changed:
        return Found((), answer=CHANGED)
    if not target:
        return Found((), answer=CLARIFY)
    # Echoing the starting town alone cannot fill the other slot.
    if origin.place and target.place and origin.place.identity == target.place.identity:
        target = _Endpoint.resolve("", atlas)
    first, second = _endpoints(origin, target, clues, atlas)
    ways = ("from", "to")
    if first.place and second.place:
        measured = atlas.between(first.place, second.place, unit, ways)
    elif saved and all(end.place or len(end.options) > 1 and not end.rejected for end in (first, second)):
        # Older versions ranked namesakes on a split distance. Only restore
        # that choice when today's gazetteer reproduces the credited answer.
        measured = atlas.between(first.place or first.name, second.place or second.name, unit, ways)
    else:
        return Found((), answer=CLARIFY if first.place else ORIGIN, pending=int(bool(first.place)))
    return measured or Found((), answer=CLARIFY)


def _geography(words, prior, atlas, notes, intent, *, saved=""):
    """Resume only the most recent uninterrupted request. Status questions consume history too."""
    words, previous = normalized(words), prior.previous
    kind, reply = intent
    if kind == "choice":
        before = _before(prior, atlas, notes)
        if before and len(before.places) == 2 and not before.pairs and all(p.kind == "town" for p in before.places):
            if reply.lower() in ORDINAL:
                return atlas.describe([before.places[ORDINAL.index(reply.lower())]], "where")
            matches = _matching(before.places, reply, atlas)
            if len(matches) == 1:
                return atlas.describe([p for p in before.places if p.identity in matches], "where")
        return None
    if kind == "reply":
        request, replies = prior.pending(atlas)
        replies.append(reply)
        if request.answer == NAME_PLACE:
            return _named_place(request, replies, atlas)
        if start := split_start(request.previous):
            distance = saved if saved.startswith("In a straight line,") else ""
            return _distance(start, replies, atlas, distance) if atlas.load() else None
        if reply.get("a"):
            return None  # Two endpoints cannot be a short answer to a single-town prompt.
        if map_reference(request.previous):
            return _choose_town(request, replies, atlas, notes, saved)
        if cities := match(CITIES, request.previous):
            town = _corrected(cities["b"], replies, atlas)
            return _nearby(town, cities, prior, atlas, saved, clarifying=True)
        return direction(request.previous, prior, atlas, replies, saved=saved)
    if match(CHALLENGE, words):
        if prior.clarifying and match(CITIES, prior.pending(atlas)[0].previous):
            return Found((), answer=CLARIFY)
        if match(CITIES, previous):
            words = previous
    if cities := match(CITIES, words):
        return _nearby(_Endpoint.resolve(cities["b"], atlas), cities, prior, atlas, saved)
    return direction(words, prior, atlas, saved=saved)


def _nearby(town, cities, prior, atlas, saved, *, clarifying=False):
    if prior.personal(town.name) and not town.qualified:
        return None
    origin = town.selected(atlas, historical=bool(saved))
    if not origin:
        return Found((), answer=CLARIFY) if town.options or clarifying else None
    side = cities["side"].lower()
    found = atlas.nearby_city(origin, side)
    # Older nearby answers omit the state. Even a matching historical
    # ranking cannot distinguish two states with the same spoken result.
    if (
        saved
        and not town.place
        and any(p.identity != origin.identity and atlas.nearby_city(p, side).answer == saved for p in town.options)
    ):
        return Found((), answer=COMPLETE)
    return found


def _it(text, history, atlas, notes):
    reference = replay(text)
    if reference:
        pending = history.map_source().clarifying
        history, _ = history.marker_source(atlas)
        if not history.previous:
            return None
        text = "Show me a map of it"
    kind, parts = question(text)
    keys = _relative_slots(kind, parts)
    if len(keys) != 1:
        return None
    before, topic = _marker_context(history, atlas, notes) if reference else (_before(history, atlas, notes), "")
    if reference and pending and not before and topic:
        return None  # The repeated request supplies no new evidence for a pending town.
    if kind == "show" and not before and topic and match(ABOUT, history.words):
        # A discussion is not a display. Resolve only the user's name, never a guess from a model.
        places, doubt = atlas.named(topic, countries=reference not in TOWNS)
        if len(places) == 1 and not doubt and not history.personal(topic):
            if not about_a_person(history.words, "\n".join(s.text for s in notes(history.words))):
                return history.words, atlas.describe(places)
        # A discussion about a person may still have a location verified by a note below.
    if before and not before.places:
        return history.words, before
    if reference in TOWNS and before:
        towns = _eligible(before.places, reference)
        if not towns:
            return None
        if towns != before.places:
            return history.words, atlas.describe(towns)
    if reference in ("whole", "towns") and before:
        # A whole-map replay includes all the original endpoints or namesakes.
        return history.words, atlas.describe(before.places) if before.kind == "where" else before
    (key,) = keys
    place = _place(history, atlas, notes, before)
    if before and before.kind == "far":
        if kind == "show" and reference == "pronoun":
            return history.words, before
        # A directional question may have a subject. A symmetric one never does.
        if (
            reference not in SINGULAR
            and key == "a"
            and re.fullmatch(MEANT, parts["a"], re.I)
            and before.ways in (("", "from"), ("", "to"))
        ):
            place = before.endpoint(0)
    if not place or not _eligible((place,), reference):
        if reference in SINGULAR and not before and not topic and atlas.load():
            return history.words, Found((), answer=COMPLETE)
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
    if before and before.answer == CLARIFY:
        return text, before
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

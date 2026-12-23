"""Where places are: recognises questions about them, and looks the names up in the map file.

Every position, country and distance comes from that file and from the sums below, never from a model. It leans
towards None: a question that may be about something else goes to the model as before, without a map.
The file is made by tools/map/build.py. Without it, nothing is found.
"""

import hashlib
import json
import math
import re
import threading
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field, replace

from . import misheard, processes
from .chart import World
from .context import Snippet
from .sentences import LONGEST

EARTH = 6371.0088  # Its mean radius in kilometres.
MILE = 1.609344
TWICE = 50  # Kilometres. Two entries with one name that are closer than this are the same town.
GEONAMES, BOTH = "map (GeoNames CC BY 4.0)", "map (GeoNames CC BY 4.0, Natural Earth)"
# Which of several places with one name a distance is about, see Atlas._meant().
SIMILAR, CLOSER = 10, 5

THANKS = re.compile(r"^(?:(?:thanks|thank you)[,.!]* )+", re.IGNORECASE)
ACK = r"(?:great|nice|cool|okay|ok)"
ACKNOWLEDGEMENT = re.compile(rf"^(?:{ACK}[,.!]* )+", re.IGNORECASE)
PAUSED = re.compile(rf"^{ACK}[,.!]+ ", re.IGNORECASE)
START = r"(?:(?:ok|okay|so|and|now|well|hey|hi|please|orbit)[, ]+)*(?:(?:can|could|would) (?:you )?(?:please )?)?"
MAP = r"on (?:the|a|your|my) (?:world )?map"
CLARIFY = "Which town do you mean? Please include the country or region."
UNAVAILABLE = "The offline map is unavailable on this device."
NO_PLACE = "It has countries and larger towns. Which place do you mean?"
END = rf"(?:,? (?:exactly|located|situated|{MAP}|please|orbit))*"
WHERE = (
    rf"where(?:abouts)?(?: exactly| in the world| {MAP})?(?: is| are|'s) (?P<a>.+?){END}",
    rf"(?:show me|tell me|do you know) (?:exactly )?where (?P<a>.+?) (?:is|are|lies){END}",
)
SEE = r"(?:show|find|mark)(?: me)?|(?:(?:can|could|may) i|let me|i want to|(?:i'd|i would) (?:like|love) to) see"
HAVE = r"(?:give|get)(?: me)?|open|pull up|bring up|do you have|i want|(?:i'd|i would) like"
# Keep a request for context out of the name, without swallowing a second town.
CONTEXT = (
    r"(?:,? and (?:give me (?:some |a little )?context(?: about (?:the city|the town|it))?"
    r"|tell me (?:a little |more )?about (?:the city|the town|it)))?"
)
SHOW = (
    rf"(?:{SEE}) (?P<a>.+?)(?: to me)?(?:'s (?:place|position))? {MAP}{CONTEXT}(?:,? please)?",
    rf"(?:(?:{SEE}|{HAVE}) )?(?:(?:a|the|your) )?map of (?P<a>.+?){CONTEXT}(?:,? please)?",
)
# Orbit has nothing else of a place to show. The place itself decides, see Atlas.find().
BARE = (r"show me (?!the capital\b)(?P<a>.+?)(?:,? please)?",)
COUNT = (
    r"how many (?:towns|cities|places|towns and cities|cities and towns) "
    r"(?:do you have |are (?:there )?|can you show )?(?:(?:um|uh) )?(?:on|in) (?:your|the) (?:offline )?maps?",
    r"how many (?:towns|cities|places) does (?:the|your) map (?:have|cover|show)",
)
CAPABILITY = (
    r"you (?:can't|cannot|can not) show (?:offline )?maps",
    r"(?:do you )?(?:show|display|draw|open|have|support)(?: me)? "
    r"(?:(?:a|an|the|your|any) )?(?:offline )?maps?(?: again)?(?:,? please)?",
    r"can i see (?:a |the |your )?map",
)
# A single display can have two markers. "Which city" asks about that display.
LAST_MAP = (
    r"(?:what|which) (?:city|place|town) (?:did you (?:just )?show|have you (?:just )?shown)(?: me)?"
    rf"(?: {MAP}| on that map| a map of)?(?:,? please)?",
    r"what (?:was|is) (?:the name of )?(?:the|that) (?:city|place|town) (?:that )?you (?:just )?showed me",
    r"(?:what|which) (?:city|place|town) was (?:that )?on (?:that|the|your|the last) map",
    r"(?:what|which) map (?:did you just show|have you just shown)(?: me)?",
    rf"what did you just show me {MAP}",
)
# An initial can precede another name token. A dotted acronym can end a
# name or precede a qualifier, but cannot introduce another sentence.
NAMES = r"(?: of (?P<names>(?:\b(?:St|Ste|Mt|Ft|[A-Z])\.(?= \w)|\b(?:[A-Z]\.)+[A-Z]\.?(?=,|$)|[\w', -])+))?"
HISTORY = (
    r"(?:what|which) maps? (?:did|have) you (?:just )?(?:show|shown)(?: me)?(?: earlier)?",
    r"what did you (?:just )?show me on (?:the|your) map",
    rf"(?:did|have|didn't) you (?:just )?(?:show|shown)(?: me)? (?:a |any |the )?maps?{NAMES}",
    r"(?:(?:that's (?:strange|odd) because|but|earlier) )?you "
    rf"(?:just |already )?showed me (?:a |the )?maps?{NAMES}",
    r"he just showed me a map",  # A clipped challenge. Do not take other people's maps for ours.
)
UNIT = r"(?P<unit>miles|kilomet(?:re|er)s|km)"
LINE = rf"(?:,? (?:in {UNIT}|in a straight line|as the crow flies|please))*"
FAR = (
    rf"how far (?:away )?is it (?:from|between) (?P<a>.+?) (?:to|and) (?P<b>.+?){LINE}",
    rf"how far (?:away )?is (?P<a>.+?)(?: away)? (?:from|to) (?P<b>.+?){LINE}",
    rf"how far (?:apart|away from each other) are (?P<a>.+?) and (?P<b>.+?){LINE}",
    rf"(?:what is|what's|tell me) the distance (?:between|from) (?P<a>.+?) (?:and|to) (?P<b>.+?){LINE}",
    rf"how many {UNIT} (?:is it|are there) (?:from|between) (?P<a>.+?) (?:to|and) (?P<b>.+?)(?: please)?",
)
SMALL = set("of the and de del la le les di da do dos upon on am an der den by sur el al in au aux es ez i".split())
KIND = re.compile(r"^(?:the )?(city|town|country|capital) (?:of )?(?=[A-Z])")


def fold(name):
    """How names are compared: without accents, capitals and punctuation, and with "St." as "Saint"."""
    name = re.sub(r"\bst\b\.?", "saint", name.casefold()).replace("’", "").replace("'", "")
    name = name.translate(str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ı": "i", "æ": "ae", "œ": "oe", "ð": "d"}))
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return " ".join(re.sub(r"\W+", " ", name).split())


@dataclass(frozen=True)
class Place:
    kind: str  # "town", "country" or "area", which is a disputed one.
    name: str
    country: str = ""  # Its name, for a town. Empty in a disputed area.
    region: str = ""
    lat: float = 0.0
    lon: float = 0.0
    people: int = 0
    capital: bool = False
    number: int = -1  # Of a country or an area in the file.
    # Clues from the lookup, independent of the town's geographic identity.
    qualifier: str = field(default="", compare=False)
    doubtful: bool = field(default=False, compare=False)
    shared_region: bool = field(default=False, compare=False)

    @property
    def identity(self):
        """Alternate spellings of a town share the geographic fields used for coverage."""
        if self.kind == "town":
            return self.country, self.region, self.lat, self.lon, self.people
        return self.kind, self.number

    @property
    def coordinates(self):
        return f" ({self.lat:.2f}°, {self.lon:.2f}°)"

    @property
    def region_given(self):
        return bool(self.qualifier and self.qualifier == self.region and self.region != self.name)

    @property
    def where(self):
        """ "in the United States, region Texas", for the model."""
        if not self.country:
            return "in a disputed area"
        return f"in {self.country}" + (f", region {self.region}" if self.region not in ("", self.name) else "")

    def label(self, others=(), *, plain=False):
        """The name by a marker or in recall. Distinguish namesakes in each country separately."""
        if self.kind == "area" or self.kind == "town" and not self.country:
            return f"{self.name}, disputed area"
        if self.kind == "country" or plain and not self.region_given:
            return self.name
        more = self.country.removeprefix("the ")
        same_country = any(p.country == self.country for p in others)
        if not self.shared_region and (
            self.region_given
            or (others or self.doubtful)
            and self.region not in ("", self.name)
            and (more == "United States" or same_country)
        ):
            more = self.region
        label = f"{self.name}, {more}" if more and more != self.name else self.name
        if others and (label == self.name or any((p.country, p.region) == (self.country, self.region) for p in others)):
            return label + self.coordinates
        return label


@dataclass(frozen=True)
class Found:
    places: tuple  # What the question is about. Of several places with one name the two largest. None: no map.
    facts: str = ""  # What the model has to know, so that its words fit the map.
    answer: str = ""  # The whole answer, when code can give it.
    line: str = ""  # What stands at the line between two places: "500 km, straight line".
    # Context for another lookup, separate from the answer and the visible markers.
    kind: str = field(default="show", compare=False)
    pairs: tuple = ()  # All plausible endpoint pairs, even when only the first line is drawn.
    ways: tuple = field(default=("", ""), compare=False)
    miles: bool = False
    pending: int | None = None  # The open endpoint of an otherwise symmetric clarification prompt.

    @property
    def map_source(self):
        """Evidence for replay, independent of whether the window actually drew the lookup."""
        if self.pending is not None:
            return "prompt", str(self.pending)
        if self.kind in ("where", "direction") and self.places:
            # Fingerprint only ordered public gazetteer entries. Never include a note, the
            # question, the model's words, or the user's location or display history.
            rows = [(p.kind, p.name, p.country, p.region, p.lat, p.lon) for p in self.places]
            return "map" if self.answer else "model", hashlib.sha256(json.dumps(rows).encode()).hexdigest()
        return None

    def endpoint(self, index):
        """A follow-up can keep an endpoint only if every interpretation agrees."""
        choices = {pair[index] for pair in self.pairs}
        return choices.pop() if len(choices) == 1 else None


@dataclass(frozen=True)
class OnTheMap(Snippet):
    """Goes to the model like a note or an article, and brings the map along."""

    found: Found
    note_reads: tuple = ()
    note_turns: tuple = ()

    @property
    def label(self):
        return "Map"


def distance(a, b):
    """Kilometres on the shortest way over the surface of the Earth."""
    p, q = math.radians(a.lat), math.radians(b.lat)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b.lon - a.lon) / 2) ** 2
    return 2 * EARTH * math.asin(min(1, math.sqrt(h)))


def rounded(number):
    step = 1 if number < 100 else 10 if number < 1000 else 100
    return f"{round(number / step) * step:,}"


def normalized(words):
    return THANKS.sub("", " ".join(words.replace("’", "'").split())).rstrip(" ?!.")


def phrasings(words):
    """Try the full name first. Great Yarmouth and Nice, France are not acknowledgements."""
    words = normalized(words)
    yield words
    shorter = ACKNOWLEDGEMENT.sub("", words)
    if shorter != words:
        yield shorter


def match(patterns, words):
    """What a question asks about. A pattern has to fit all of it."""
    for text in phrasings(words):
        for pattern in patterns:
            if found := re.fullmatch(START + pattern, text, re.IGNORECASE):
                return found
    return None


def question(words):
    """The kind of question about places and its parts, or (None, None)."""
    # "Show me where it is on the map" has subject "it", not "where it is".
    kinds = ("far", FAR), ("where", WHERE), ("show", SHOW)
    for kind, patterns in kinds:
        if parts := match(patterns, words):
            return kind, parts
    parts = match(BARE, words)
    # "Show me Lisbon", but not "Show me a joke". A misheard town can be a common word: "Show me grass, Austria."
    return ("show", parts) if parts and looks_like_name(parts["a"].split()[-1]) else (None, None)


def joined_names(name, *, allow_to):
    """Offer every possible split. An 'and' may be part of a town or country."""
    for split in re.finditer(" (and|to) " if allow_to else " (and) ", name, re.I):
        yield name[: split.start()], name[split.end() :], split[1].lower()


def ways(parts):
    """Which endpoint follows 'from' or 'to'? Symmetric distances have no subject."""

    def before(key):
        word = re.search(r"\b(from|to|between|and) $", parts.string[: parts.start(key)], re.I)
        return word[1].lower() if word else ""

    return before("a"), before("b")


PLURAL = re.compile(r"(Heights|Islands|Lands|Territories)$")
# The regions of the United Nations, in words that are right for every country there: Mexico, Australia, Micronesia.
SAID = {
    "Northern America": "North America",
    "Central America": "North America",
    "Australia and New Zealand": "Oceania",
    "Micronesia": "Oceania",
}


def looks_like_name(words):
    """Names have capitals, and speech recognition writes them: "where is the bathroom" asks for no place."""
    words = [word for word in re.split(r"[\s,-]+", words) if word and word.lower() not in SMALL]
    return bool(words) and all(word[0].isupper() or word[0].isdigit() or word[0] == "'" for word in words)


def map_subject(name):
    """Some other kinds of maps routinely have capitalized titles too."""
    name = KIND.sub("", name)
    other = r"(?:the )?(?:solar system|milky way|universe|galaxy|middle[- ]earth|human (?:body|brain)|nervous system)"
    return looks_like_name(name) and not re.fullmatch(other, name, re.I)


MAP_HISTORY_UNAVAILABLE = "I can't confirm which maps appeared in this conversation."


def map_topic(words):
    """A question about the map itself, or an explicit request for a map of a place. No file access."""
    if match(LAST_MAP, words):
        return "last"
    if "map" not in words.lower():
        return ""
    if history := match(HISTORY, words):
        names = history.groupdict().get("names")
        return "history" if not names or map_subject(names) else ""
    if match(COUNT, words):
        return "count"
    if match(CAPABILITY, words):
        return "capability"
    kind, parts = question(words)
    if kind == "show" or kind == "where" and re.search(MAP, parts.string, re.I):
        return "show" if map_subject(parts["a"]) else ""
    return ""


class Atlas:
    def __init__(self, config):
        self.file, self.lock, self.loaded = config.map_file, threading.Lock(), False
        self.shapes, self.towns, self.shaped = {}, {}, None
        self.countries, self.areas, self.codes, self.regions = {}, {}, {}, defaultdict(set)
        self.country_names = {}

    def load(self):
        """Reads the file once. Returns whether there is a whole one."""
        with self.lock:
            if not self.loaded:
                self.loaded = True
                try:
                    self._read(self.file.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    pass
                except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
                    processes.note(f"map file ignored: {type(error).__name__}: {error}")
            return bool(self.shapes)

    def _read(self, text):
        lines = [line for line in text.split("\n") if not line.startswith("#")]
        if lines[-2:] != ["end", ""]:
            raise ValueError("the end is missing")
        shapes, towns, regions = json.loads(lines[0]), {}, defaultdict(set)
        for line in lines[1:-2]:
            towns.setdefault(line[: line.index("\t")], []).append(line)
            code, region = line.split("\t", 4)[2:4]
            regions[region].add(code)
        codes, countries = {"": "", **shapes["others"]}, {}
        for i, (code, (article, name, *others), part, _) in enumerate(shapes["countries"]):
            codes.setdefault(code, article + name)
            for known in (name, *others):
                countries.setdefault(fold(known), Place("country", name, article + name, part, number=i))
        if unknown := {code for found in regions.values() for code in found} - set(codes):
            raise ValueError(f"countries without a name: {unknown}")
        areas = {fold(name): Place("area", name, number=i) for i, (name, _) in enumerate(shapes["areas"]) if name}
        # Some countries (including small islands) only have a name in the towns table.
        self.country_names = {fold(name.removeprefix("the ")): name for name in codes.values() if name}
        self.country_names.update({key: place.country for key, place in countries.items()})
        self.towns, self.regions, self.codes = towns, {fold(r): c for r, c in regions.items() if r}, codes
        self.countries, self.areas, self.shapes = countries, areas, shapes

    def world(self):
        """The shapes, ready for drawing. This takes a moment, so it waits for the first map."""
        with self.lock:
            self.shaped = self.shaped or World(self.shapes)
            return self.shaped

    # Names

    def named(self, words, countries=True, *, separate_regions=False):
        """(places with this name, how much that is in doubt: "" not at all, "?" it is also a word, "!" very much)."""
        words = words.strip(" ,")
        kind = KIND.match(words)
        words = words[kind.end() :] if kind else words
        bare = re.sub(r"^the ", "", words, flags=re.IGNORECASE)
        # A follow-up to a restored exchange can ask for a name before find() runs.
        if not looks_like_name(words) or not self.load():
            return [], ""
        place = None if kind and kind[1] != "country" else self.countries.get(fold(bare)) or self.areas.get(fold(bare))
        if place and countries:
            return [place], ""
        if kind and kind[1] == "country":
            return [], ""
        rows = self.towns.get(fold(words))
        if place:
            # The spelling may be an alias registered for both the country and its capital.
            return self._capital(place, fold(words)), ""
        if rows:
            return self._towns(rows, separate_regions=separate_regions), "" if kind else rows[0].split("\t")[7].replace(
                "c", ""
            )
        # "in" may belong to either the town or its region. Prefer a comma,
        # then try the longest town name that leaves a matching qualifier.
        for split in [*re.finditer(", ", words), *reversed(list(re.finditer(" in ", words)))]:
            town, qualifier = words[: split.start()], words[split.end() :]
            towns = self._towns(
                self.towns.get(fold(town), ()),
                self._country(qualifier),
                fold(qualifier),
                separate_regions=separate_regions,
            )
            if towns:
                return towns, ""
        # Speech often omits the comma. Keep exact names first, then try a whole country
        # suffix. A matching town must actually be in that country.
        matches = []
        for town, country in self._spoken_countries(words):
            matches.extend(self._towns(self.towns[fold(town)], country, separate_regions=separate_regions))
        return list(dict.fromkeys(matches)), ""

    def _spoken_countries(self, words):
        for space in re.finditer(" ", words):
            country = self._country(words[space.end() :])
            town = words[: space.start()]
            if country and fold(town) in self.towns:
                yield town, country

    def town_name(self, words):
        """Keep a known town when a spoken or written qualifier needs correcting."""
        if not self.load() or fold(words) in self.towns:
            return words
        for separator in reversed(list(re.finditer(", | in ", words))):
            town = words[: separator.start()]
            if fold(town) in self.towns:
                return town
        return max((town for town, _ in self._spoken_countries(words)), key=len, default=words)

    def _capital(self, place, key=None):
        if place.kind != "country":
            return []
        key = key or fold(place.name)
        return [
            town
            for town in self._towns(self.towns.get(key, ()), place.country)
            if town.capital and fold(town.name) == key
        ]

    def _country(self, words):
        return self.country_names.get(fold(re.sub(r"^the ", "", words, flags=re.IGNORECASE)))

    def _towns(self, rows, country=None, area=None, *, separate_regions=False):
        places = []
        for row in rows:
            _, name, code, region, lat, lon, people, marks = row.split("\t")
            # Border towns can share a name and be much closer than TWICE.
            if (country or area) and self.codes[code] != country and fold(region) != area:
                continue
            qualifier = region if area and fold(region) == area else (country or "").removeprefix("the ")
            town = Place(
                "town",
                name,
                self.codes[code],
                region,
                float(lat),
                float(lon),
                int(people),
                "c" in marks,
                qualifier=qualifier,
                doubtful=bool(marks.replace("c", "")),
            )
            # A region can distinguish adjacent namesakes during clarification.
            # Still merge nearby districts in the same region, as on a fresh map.
            if all(
                separate_regions
                and (town.country, town.region) != (other.country, other.region)
                or distance(town, other) > TWICE
                for other in places
            ):
                places.append(town)
        # A region name can match in several countries. Keep that distinction
        # even when a distance or a follow-up shows just one of these towns.
        if area and len({p.country for p in places if p.region_given}) > 1:
            return [replace(p, shared_region=True) if p.region_given else p for p in places]
        return places

    # Questions

    def about(self, words, shown=()):
        """Answer about the installed map or previous displays without asking a language model."""
        topic = map_topic(words)
        if topic in ("last", "history"):
            if not shown:
                return MAP_HISTORY_UNAVAILABLE
            # Only drawn places can enter the answer. Other records merely
            # tell us when a bare name would leave the location unclear.
            asked = topic == "history" and match(HISTORY, words).groupdict().get("names")
            labels = []
            for place in shown:
                others = self._others(place, [p for p in shown if p.name == place.name])
                qualify = others or place.doubtful or place.region_given or asked and fold(place.name) in fold(asked)
                labels.append(place.label(others) if qualify else place.name)
            if topic == "last":
                answer = "The last map showed " + " and ".join(labels) + "."
            else:
                answer = "Maps in this conversation showed " + ", ".join(labels) + "."
            if len(answer) <= LONGEST:
                return answer
            # Keep all six entries, including the ends that distinguish namesakes.
            prefix = "Maps showed " if topic == "history" else "The map showed "
            width = (LONGEST - len(prefix) - 1 - 2 * (len(labels) - 1)) // len(labels)
            for i, place in enumerate(shown):
                if len(labels[i]) > width:
                    suffix = place.coordinates if place.kind == "town" else ""
                    room = width - len(suffix)
                    name = place.name if len(place.name) <= room else place.name[: room - 1] + "…"
                    labels[i] = name + suffix
            return prefix + ", ".join(labels) + "."
        if not topic:
            return ""
        if not self.load():
            return UNAVAILABLE
        if topic == "show":
            return ""
        if topic == "count":
            # Alternate names can change both text fields. Count distinct entries
            # by country, region, position and population, ignoring spelling and flags.
            towns = {tuple(row.split("\t")[2:7]) for rows in self.towns.values() for row in rows}
            return f"My offline map lists {len(towns):,} towns and cities."
        return 'I can show offline maps of countries and towns. Try asking "Show me a map of Lisbon."'

    def look_up(self, words, more, found=None):
        """Snippets for a question, together with those that `more` finds. Code answers some questions alone."""
        found = found or self.find(words)
        if found and found.answer:
            return [OnTheMap(BOTH, "", found.answer, found)]
        # An article is about one of several places with one name, and often not about the largest.
        others = more(words) if not found or len(found.places) == 1 else []
        if found and len(found.places) == 1:
            (place,) = found.places
            qualifiers = self._qualifiers(place)
            if qualifiers is not None:
                # Full-text search can still return the other town. Without a matching
                # article, give the location from the map alone.
                others = [s for s in others if self._matches(place, qualifiers, s)]
                if not others:
                    found = self.describe(found.places, found.kind)
                    return [OnTheMap(BOTH, "", found.answer, found)]
        # With Wikipedia there is only room for the credit that the licence asks for.
        return [*others, OnTheMap(GEONAMES if others else BOTH, "", found.facts, found)] if found else others

    def _qualifiers(self, place):
        """Country or region names that distinguish this town. None for an unambiguous name."""
        others = self._others(place, ()) if place.kind == "town" else []
        if not others and not place.doubtful and not place.region_given:
            return None
        country = place.country.removeprefix("the ")
        choices = (place.region, country) if country == "United States" else (country, place.region)
        shared = {fold(place.name)}
        for other in others:
            shared.update((fold(other.country.removeprefix("the ")), fold(other.region)))
        return [q for q in dict.fromkeys((place.qualifier, *choices)) if q and fold(q) not in shared]

    def reference(self, place):
        """Keep a resolved namesake distinct when expanding a question for Wikipedia."""
        qualifiers = self._qualifiers(place)
        qualifier = qualifiers[0] if qualifiers else place.qualifier
        return f"{place.name}, {qualifier}" if qualifier else place.name

    def _matches(self, place, qualifiers, article):
        title = fold(article.title)
        if title != fold(place.name):
            return any(title == fold(f"{place.name}, {q}") for q in qualifiers)
        if place.doubtful:
            # An article about a word's other meaning can mention the region
            # too. Require the geographic qualifier in the title in this case.
            return False

        # A capital's article often has just the town name as its title. Require
        # the location up front, and check the whole excerpt for other namesakes.
        def mentioned(qualifier, text):
            # A region inside the town name doesn't locate it. A country
            # containing the town name must still be matched in full.
            clue, subject = f" {fold(qualifier)} ", f" {title} "
            return clue in (text.replace(subject, " ") if clue in subject else text)

        lead = f" {fold(article.text.partition('. ')[0])} "
        if not any(mentioned(q, lead) for q in qualifiers):
            return False
        excerpt = f" {fold(article.text)} "
        return not any(
            mentioned(q, excerpt) for other in self._others(place, ()) for q in self._qualifiers(other) or ()
        )

    def find(self, words):
        """Found, or None when the question is not clearly about a place on the map."""
        kind, parts = question(words)
        if not kind or not self.load():
            return None
        if kind == "far":
            direction = ways(parts)
            if direction[1] == "and":
                names = parts.string[parts.start("a") : parts.end("b")]
                return self._joined(names, parts["unit"], direction)
            return self.between(parts["a"], parts["b"], parts["unit"], direction)
        name, on_map = parts["a"], re.search(r"\bmap\b", parts.string, re.IGNORECASE)
        places, doubt = self.named(name)
        if on_map and not places and " and " in name and (both := self._both(name)):
            return both
        if not places and (kind == "show" or on_map) and (meant := misheard.guess(self, name, bool(on_map))):
            town, land, sure = meant
            if not sure:
                return Found((), answer=misheard.QUESTION.format(town, land))
            places, doubt = self.named(f"{town}, {land}")
        if not places or doubt == "!" or doubt and not on_map:
            return self._missing(name, places) if (on_map or self.wanted(words)) and map_subject(name) else None
        return self.describe(places, kind, on_map or re.search(r"\bshow me\b", words, re.IGNORECASE))

    def wanted(self, words):
        """Whether somebody asks to see a place on the map, also one that is not on it: "Show me Lisbn, Portugal"."""
        kind, parts = question(words)
        if kind not in ("show", "where") or re.search(r"\bmap\b", parts.string, re.IGNORECASE):
            return kind in ("show", "where")
        if kind == "where":
            return False
        # "Lisbn Portugal", but not "Christmas in Germany" or "a song from Ireland".
        for name in re.finditer(r"(\S+?)(,?) ", parts["a"]):
            if name[2] or name[1].lower() not in SMALL and looks_like_name(parts["a"]):
                if self._country(parts["a"][name.end() :]):
                    return True
        return False

    def not_there(self, words, snippets=()):
        """What to say when somebody wants to see a place, and nothing was found. A model would say it has no maps."""
        if not self.wanted(words) or any(snippet.source == "Note" for snippet in snippets):
            return ""
        return f"I can't find that on my map. {NO_PLACE}" if self.load() else UNAVAILABLE

    def describe(self, places, kind="show", on_map=True):
        """Answer for the resolved places, without looking up their spellings again."""
        facts, shown = self._facts(places), tuple(places[:2])
        # Asked to show something, a model says that it can't, next to the map. And it would name a country for a
        # place in a disputed area.
        if on_map or not all(place.country for place in shown):
            return Found(shown, facts, self._spoken(facts, shown), kind=kind)
        return Found(shown, facts, kind=kind)

    def matches_location(self, found, saved, source):
        """Validate a map fallback or model-assisted location, never select towns from prose."""
        if source:
            author, signature = source
            if not (current := found.map_source) or signature != current[1]:
                return False
            if author == "model":
                return not found.answer
            return author == "map" and saved == self.describe(found.places).answer

        # Older files give both authors the same credit. An abbreviated answer may
        # omit a region, but it cannot contradict one or justify new namesakes.
        if len(found.places) != 1:
            return False
        place = found.places[0]
        if saved == self.describe(found.places).answer:
            return True
        if place.kind == "town" and not place.qualifier and self._others(place, ()):
            return False
        statement = re.match(rf"{re.escape(place.name)} (?:is|lies) in ([^.]+)\.", saved)
        if statement:
            regions = {fold(place.region)}
            if place.kind == "country":
                regions.add(fold(SAID.get(place.region, place.region)))
                continent = re.sub(r"^(?:northern|southern|eastern|western|central) ", "", fold(place.region))
                if continent in ("africa", "asia", "europe"):
                    regions.add(continent)
            clauses = re.findall(r"(?:^|\. )(?:It|" + re.escape(place.name) + r") (?:is|lies) in ([^.]+)(?=\.)", saved)
            qualifiers = (
                re.sub(r"^(?:in |region )", "", name.strip()) for clause in clauses for name in clause.split(",")
            )
            return all(fold(name) in regions or self._country(name) == place.country for name in qualifiers)
        # Ordinary model prose carries no usable identity. The request itself must resolve.
        return True

    @staticmethod
    def _missing(name, places):
        """Says why there is no map, when somebody asks for one."""
        if places:
            why = f"My map has a town called {name}, but I'm not sure that you mean it."
            return Found((), answer=f"{why} Please ask again with the country or the region.")
        return Found((), answer=f"I can't find {name} on my map. {NO_PLACE}")

    @staticmethod
    def _spoken(facts, shown):
        """The facts as a whole answer. Without a word about the map: a small model says it again when there is none."""
        region, are = shown[0].region, "are" if PLURAL.search(shown[0].name) else "is"
        said = facts.replace(f": on the map in {region}.", f" {are} in {SAID.get(region, region)}.")
        return said.replace(": on the map.", f" {are} on the map.").replace(", region ", ", in ")

    def _facts(self, places):
        first = places[0]
        if first.kind == "area":
            the, are = ("The ", "are") if PLURAL.search(first.name) else ("", "is")  # The Golan Heights
            return f"{the}{first.name} {are} a disputed area."
        if first.kind == "country":
            name, other = first.country[0].upper() + first.country[1:], self._namesake(first)
            facts = [f"{name}: on the map" + (f" in {first.region}." if first.region else ".")]
            facts += [f"This is the country, not the region {first.name} in {other}."] * bool(other)
            return " ".join(facts)
        if len(places) == 1:
            return f"{first.name} is {first.where}." if first.country != first.name else f"{first.name} is on the map."
        # Not "the largest is in Australia": a small model makes it the largest city there.
        other = "a smaller" if places[1].people < first.people else "another"
        return f"{first.name} is {first.where}. There is also {other} {places[1].name} {places[1].where}."

    def _namesake(self, country):
        """The country that has a region with this country's name, such as Georgia in the United States."""
        codes = self.regions.get(fold(country.name), ())
        return next((self.codes[c] for c in sorted(codes) if c and self.codes.get(c, "") != country.country), "")

    def _both(self, name):
        """Two towns on one map: "Lisbon and Madrid"."""
        found = self._joined(name)
        if not found or len(found.pairs) != 1:
            return found  # With two distances, or a question back, the answer says which places may be meant.
        facts = " ".join(self._facts((place,)) for place in found.places)
        return Found(found.places, answer=facts.replace(", region ", ", in "), pairs=found.pairs)

    def _joined(self, name, unit=None, ways=("", "")):
        """An 'and' inside a country or town is not necessarily the separator."""
        result = None
        for one, two, separator in joined_names(name, allow_to=ways[0] == "from"):
            found = self.between(one, two, unit, (ways[0], separator))
            if found:
                if result and result != found:
                    return None
                result = found
        return result

    def nearby_city(self, origin, side):
        """Search from a resolved town. Skip nearby districts and places mostly east or west."""
        if not origin.country:
            return Found((), answer="I need a town with a known country to search for nearby cities.")
        nearest, limit = None, 200
        for rows in self.towns.values():
            for row in rows:
                _, _, code, _, lat, _, people, _ = row.split("\t")
                if self.codes[code] != origin.country or int(people) < 100_000:
                    continue
                degrees = (float(lat) - origin.lat) * (1 if side == "north" else -1)
                if degrees <= 0:
                    continue
                town = self._towns([row])[0]
                km = distance(origin, town)
                # The north/south component must be at least as large as the east/west one.
                if 25 <= km < limit and math.radians(degrees) * EARTH >= km / math.sqrt(2):
                    nearest, limit = town, km
        if not nearest:
            area = f"25 to 200 km mainly {side} of {origin.name} in the same country"
            return Found((), answer=f"I found no city of 100,000 or more {area} on my offline map.")
        where = f"{nearest.name} is about {rounded(limit)} km {side} of {origin.name} in a straight line."
        pair = (origin, nearest)
        return Found(pair, answer=f"{where} My offline map lists at least 100,000 people there.", pairs=(pair,))

    def between(self, one, two, unit=None, ways=("", "")):
        """Either endpoint may already be resolved by a preceding exchange."""

        def choices(value):
            if isinstance(value, Place):
                return ([value] if value.kind == "town" else self._capital(value)), ""
            return self.named(value, countries=False)

        (a, doubt), (b, other) = choices(one), choices(two)
        if not a or not b or "!" in doubt + other or doubt and other:
            return None
        pairs = self._meant(a, b)
        if not pairs:
            return None
        miles = bool(unit) and unit.lower() == "miles"
        if len(pairs) > 2:
            firsts, seconds = (list(dict.fromkeys(places)) for places in zip(*pairs, strict=True))
            name, towns = (one, firsts) if len(firsts) > 1 else (two, seconds)
            one, two = (self.spoken_name(town, towns) for town in towns[:2])
            answer = f"There are several places called {name.strip(' ,')}, such as {one} and {two}."
            return Found(
                tuple(towns[:2]),
                answer=f"{answer} Please ask again with the country or the region.",
                kind="far",
                pairs=tuple(pairs),
                ways=ways,
                miles=miles,
            )
        sentences, lines = [], []
        for first, second in pairs:
            number = rounded(distance(first, second) / (MILE if miles else 1))
            unit = ("mile" if miles else "kilometre") + "s" * (number != "1")
            one, two = self.spoken_name(first, a), self.spoken_name(second, b)
            sentences.append(f"{one} is about {number} {unit} from {two}.")
            lines.append(f"{number} {unit if miles else 'km'}, straight line")
        answer = " ".join(["In a straight line,", *sentences, "Any real route is longer."])
        return Found(pairs[0], answer=answer, line=lines[0], kind="far", pairs=tuple(pairs), ways=ways, miles=miles)

    def _others(self, place, towns):
        # Proximity limits dots on an unqualified map. A different region can
        # still be selected explicitly, so it matters for labels and articles.
        rows = self.towns.get(fold(place.name), ())
        known = (self._towns([row])[0] for row in rows)
        selected = [t for t in towns if t.identity != place.identity]
        return selected + [
            t for t in known if (t.country, t.region) != (place.country, place.region) or distance(t, place) > TWICE
        ]

    def spoken_name(self, place, towns=()):
        """ "Paris in Texas" or "Paris in France" if there are several places with this name."""
        if place.region_given:
            return f"{place.name} in {place.country if place.shared_region else place.region}"
        others = self._others(place, towns)
        if not others or place.name == place.country:
            return place.name
        near = place.country == "the United States" or any(town.country == place.country for town in others)
        region = place.region if near and not place.capital and place.region != place.name else ""
        return f"{place.name} in {region or place.country or 'a disputed area'}"

    @staticmethod
    def _meant(ones, others):
        """The pairs of places that a question about a distance may mean, the most likely one first.

        People ask about large places, and about places that are close to each other. So each pair has a weight, as in
        the law of gravity. The first two are meant, which are the largest or best known ones. If another pair is so
        much CLOSER, both may be meant. And so may all pairs of similar size and weight.
        """

        def people(pair):
            return max(pair[0].people, 1) * max(pair[1].people, 1)

        def weight(pair):
            return people(pair) / distance(*pair) ** 2

        pairs = [(a, b) for a in ones for b in others if distance(a, b) >= 1]
        if ones == others or not pairs:
            return []
        first, best = pairs[0], max(pairs, key=weight)
        found = [first] if weight(best) < CLOSER * weight(first) else [first, best]
        for pair in pairs:
            if pair not in found and 5 * people(pair) >= people(first) and SIMILAR * weight(pair) >= weight(best):
                found.append(pair)
        return found if len(found) < 3 else sorted(found, key=weight, reverse=True)

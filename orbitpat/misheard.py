"""A place that was heard wrong, such as "Vigo Spen" or "Vico, Spain". Only the names in the map file count.

Orbit asks before it shows one: "Do you mean Vigo in Spain?" With one exception, when the town was heard right and what
follows it sounds like one country only, which has that town.
"""

import re
from functools import lru_cache

from .corrections import distance, sound

COUNTRY = 0.75  # How much it must sound like the name of a country or a region, from 0 to 1.
SAME = 0.95
TOWN = 0.65  # The same for a town, when the country is known.
WORDS = 0.85  # And for common words: "grass, Austria" is Graz, but "beaches in Portugal" is no town.
ONLY_TOWN = 0.8  # What it counts when the town was heard right, and the country is another one.
AGAIN = 0.7  # The same for a whole request and its correction.
QUESTION = "Do you mean {} in {}?"
ASKED = re.compile(r"Do you mean (.+) in (.+?)\?")
YES = re.compile(r"\b(?:yes|yeah|yep|yup|okay|ok|right|correct|exactly|sure|please|i do|that's it)\b[,.! ]*", re.I)
NO = re.compile(r"\b(?:no|nope|not)\b", re.IGNORECASE)
# What can stand next to them without saying anything new: "Yes, that's the one, thanks", "Oh, no, show me a map of it".
EMPTY = frozenset("orbit oh well i it is that thats the one thank thanks show me a map of on".split())
OPENING = re.compile(r"^(?:(?:no|nope|sorry|oh|well|wait|actually|orbit)\b[,.!]* )+", re.IGNORECASE)

# "I mean" becomes "I'm in", "I meant" becomes "I met", and "I said" becomes "I set".
MEANT = re.compile(r"^i(?:'m in| meant?| met| said| set)\b[,:]? (?P<name>.+)", re.IGNORECASE)
LONGEST = 80  # Letters of a name. The time to look for a misheard one grows with the square of this.


# The names of countries come back with every question. Never keep what the user said.
known_sound = lru_cache(maxsize=1024)(sound)


def near(one, other):
    """How much two names sound alike, from their sounds. So it does not matter where the recogniser put the spaces."""
    if not one or not other or distance(one[0], other[0]) == 1:
        return 0.0
    return 1 - distance(one, other) / max(len(one), len(other))


def guess(atlas, name, on_map=True):
    """(town, country or region, whether that is sure) for a name that is not on the map, or None.

    Without the word "map", the name of a town alone is not enough: "Show me Paris Hilton."
    """
    from .places import SMALL, fold, looks_like_name

    best, found = (0,), None
    if len(name) > LONGEST:
        return None

    def offer(rank, row, region="", sure=False):
        nonlocal best, found
        _, town, code, own, _, _, people, _ = row.split("\t")
        country = atlas.codes[code]
        if country and (*rank, int(people)) > best:
            land = region or country == "the United States" and own or country
            best, found = (*rank, int(people)), (town, land, sure)

    for split in re.finditer(r",? (?:in|and) |, | ", name):
        town, rest = name[: split.start()].strip("'\""), fold(name[split.end() :]).removeprefix("the ")
        if not town or not rest:
            continue
        country, is_region = atlas.country_names.get(rest), rest in atlas.regions
        heard, ending = sound(town), sound(rest)
        lands = {land: near(ending, known_sound(key)) for key, land in atlas.country_names.items()}
        lands = {land: score for land, score in lands.items() if score >= COUNTRY}
        fits, rows = [], atlas.towns.get(fold(town), ())
        for row in rows:
            _, _, code, region, *_ = row.split("\t")
            if atlas.codes[code] in lands:
                fits.append((row, ""))
            elif region and near(ending, sound(fold(region))) >= COUNTRY:
                fits.append((row, region))
            elif on_map or country:
                offer((ONLY_TOWN, len(town)), row)  # "Paris Metro", or "Vienna, Australia"
        places = {region or atlas.codes[row.split("\t")[2]] for row, region in fits}
        # The best known town of that name has to be there. "Carmen, Columbia" can be two mistakes.
        sure = len(places) == 1 and " and " not in split[0] and fits[0][0] == rows[0]
        for row, region in fits:
            offer((1, len(town)), row, region, sure and set(lands) <= {atlas.codes[row.split("\t")[2]]})
        if fits or not (country or is_region or lands):
            continue
        # The country is clear when it was heard right, or when it sounds the same.
        clear = country or is_region or max(lands.values()) > SAME
        if not (on_map or country or is_region or clear and "," in split[0]):
            continue  # "Show me Marie Curie", which sounds a bit like Kenya, or "Katy Perry", which sounds like Peru.
        a_name, joined = looks_like_name(town), " in " in split[0]
        if town.split()[-1].lower() in SMALL or not (on_map or a_name or "," in split[0]):
            continue  # "Show me a song from Spain" or "cars in Turkey", where there is a town called Kars.
        needed = TOWN if a_name and (on_map or clear and not joined) else WORDS
        codes = {code for code, land in atlas.codes.items() if (land == country if country else land in lands)}
        for row in (row for rows in atlas.towns.values() for row in rows):
            key, _, code, region, _ = row.split("\t", 4)
            by_region = is_region and not country and fold(region) == rest
            if (by_region or code in codes) and (score := near(heard, sound(key))) >= needed:
                offer((min(score, 0.99), 0), row, region if by_region else "")
    return found


def is_land(atlas, name):
    """Whether this sounds like a country, or is a region that shares its name with no town. It can follow a town."""
    from .places import fold

    key = fold(name).removeprefix("the ")
    heard, region = sound(key), key in atlas.regions and key not in atlas.towns
    if region or not 2 < len(heard) < LONGEST:
        return region
    return any(near(heard, known_sound(land)) > SAME for land in atlas.country_names)


def names_town(atlas, before, name):
    """Whether it names a town and its country, also without a capital: "split in Croatia".

    It can be misheard again if it sounds like what was asked before: "Bisson in Korea" after "peace in Korea".
    """
    if any(place.qualifier for place in atlas.named(name[:1].upper() + name[1:])[0]):
        return True
    return near(sound(before), sound(name)) >= AGAIN and guess(atlas, name) is not None


def only(answer, asked, said):
    """Whether this says YES or NO to Orbit's question, and besides that only what the question said: "Yes, Vigo"."""
    from .places import fold

    rest, count = answer.subn(" ", said)
    return bool(count) and EMPTY.union(fold(asked[0]).split()).issuperset(fold(rest).split())


def same(atlas, asked, rest):
    """Whether a place after "Yes" was only heard wrong again: "Yes, Vico". It would bring the same question."""
    from .places import fold, looks_like_name

    town, land = asked.groups()
    if " " not in rest or looks_like_name(rest):
        names = (rest, f"{rest}, {land}")
    else:
        names = (rest,) if rest.endswith(land) else ()  # "Grass in Austria", but not "Graz is too far".
    known = sound(fold(town + land))
    return near(sound(rest), sound(land)) > SAME or any(
        near(sound(fold(name)), known) >= AGAIN and (guess(atlas, name) or ())[:2] == (town, land) for name in names
    )


def without_no(said):
    """The rest of the words after "No," and the like. "No" is often written as "Now" or "Nay".

    Only before a comma or "I mean", because "New" sounds like that too: "New York."
    """
    said = OPENING.sub("", said)
    no = re.match(r"(n\w{1,2})(?:, | (?=i\b))", said, re.IGNORECASE)
    return said[no.end() :] if no and sound(no[1]) == sound("no") else said

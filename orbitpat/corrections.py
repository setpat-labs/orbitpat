"""Spoken corrections of a mishearing: "No, I said coffee."

Orbit sends what it hears without asking first, so this is how the user puts a wrong word right. The
previous sentence is repaired and asked again.

A correction that is missed costs the user one repeated sentence. One that is wrongly seen destroys
what they said. So everything here leans towards an ordinary turn: the right word must sound like the
wrong one, word for word, and it must be clear which word is meant. "I meant by train" is a follow-up.
"""

import re
from difflib import SequenceMatcher

OPENING = r"(?:(?:no|nope|sorry|oh|well|wait|actually|orbit|hermes)[,.!]? )*"
MEANT = r"i (?:actually |just )?(?:said|meant)[,:]? "
# "I said coffee", "No, I meant coffee", "No, I said how do I make coffee"
SAID = re.compile(OPENING + MEANT + r"(?P<right>.+)", re.IGNORECASE)
# "Not copy, coffee", "No, not copy but coffee", "I said coffee, not copy"
NOT = re.compile(
    OPENING + rf"(?:{MEANT})?not (?P<wrong>[^,.;:!?]+?)(?:[,.;:!]| but\b)+ (?:but )?(?:{MEANT})?(?P<right>.+)",
    re.IGNORECASE,
)
# The recogniser does not always write the comma: "not copy coffee"
NOT_PLAIN = re.compile(OPENING + r"not (?P<rest>[\w' ]+)", re.IGNORECASE)
SAID_NOT = re.compile(OPENING + MEANT + r"(?P<right>[^,.;:!?]+),? (?:and )?not (?P<wrong>.+)", re.IGNORECASE)
# Words that are heard wrong without anybody minding, and words that answer instead of correcting.
SMALL = frozenset(
    "a an the i it is am are was be do does did to of in on at by for from with and or but so if as we you he she "
    "they me my your our his her its this that these those there here what who how why when where which can could "
    "will would should shall may might must have has had not no yes".split()
)
POLITE = frozenset(
    "thanks thank please hello hi hey sorry okay ok maybe sure nothing something anything everything never always "
    "really exactly right wrong good fine great well now later today tomorrow yesterday again more less only also "
    "too just still yet".split()
)
# Everyday words that make a question more exact: "I meant cheap" after "a good chip shop". After "I meant"
# they must also be written nearly like the word they replace. "I said work" still corrects "walk".
COMMON = frozenset(
    "both big small little cheap live work fun red blue green black white new old hot cold warm fast slow easy "
    "hard free best better worse long short high low late early near far home out up down first last next same "
    "other real true full open close safe nice bad whole half each every all some any most many much few one two "
    "three four five six seven eight nine ten".split()
)
WRITTEN = 0.8  # How much of such a word must be written the same.
ALIKE = 0.7  # How much of two words must sound the same.
CLEARLY = 0.15  # How much more alike than any other word of the sentence.
MOST = 2  # Words that one correction may change.
NEAR = ("pbfv", "tdT", "kg", "szSCj", "mn", "wy")  # Sounds that are taken for each other.


def keys(text):
    """The words without capitals and punctuation, for comparing."""
    words = (re.sub(r"[^\w']", "", word) for word in text.lower().replace("’", "'").split())
    return [word for word in words if word]


def sound(word):
    """Roughly how a word sounds: its consonants in order, with one mark for each group of vowels."""
    word = re.sub("[^a-z]", "", word.lower())
    for written, said in (("sch", "S"), ("sh", "S"), ("ch", "C"), ("th", "T"), ("ph", "f"), ("ck", "k"), ("qu", "kw")):
        word = word.replace(written, said)
    word = re.sub("^kn", "n", re.sub("^wr", "r", word.replace("wh", "w").replace("gh", "")))
    word = re.sub("c(?=[eiy])", "s", word).replace("c", "k").replace("x", "ks").replace("z", "s").replace("q", "k")
    if len(word) > 2 and word.endswith("e") and re.search("[aeiouy]", word[:-1]):
        word = word[:-1]  # A silent one.
    word = word[:1] + re.sub("(?<=[aeiou])w|y|h", "a", word[1:])
    return re.sub(r"(.)\1+", r"\1", re.sub("[aeiou]+", "a", word))


def distance(one, other):
    """How many sounds must change to make one word of the other. A near sound counts half."""
    row = list(range(len(other) + 1))
    for i, a in enumerate(one, 1):
        last, row[0] = row[0], i
        for j, b in enumerate(other, 1):
            change = 0 if a == b else 0.5 if any(a in group and b in group for group in NEAR) else 1
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + change)
    return row[-1]


def alike(one, other):
    """How much two words sound alike, from 0 to 1. Short words must also be written alike: "why" is not "we"."""
    if one == other:
        return 1.0
    a, b = sound(one), sound(other)
    if not a or not b:
        return 0.0
    if min(len(a), len(b)) <= 3 and SequenceMatcher(None, one, other).ratio() < 0.5:
        return 0.0
    if distance(a[0], b[0]) == 1:
        return 0.0  # Words that only rhyme, such as "gold" and "sold", are different words more often than not.
    return 1 - distance(a, b) / max(len(a), len(b))


def fits(wrong, right):
    """Whether these words can be a mishearing of those: as many of them, each sounding like its partner."""
    if not 1 <= len(wrong) == len(right) <= MOST or wrong == right:
        return 0.0
    changed = [(a, b) for a, b in zip(wrong, right, strict=True) if a != b]
    if any(a in SMALL or b in SMALL or b in POLITE for a, b in changed):
        return 0.0
    score = min(alike(a, b) for a, b in changed)
    return score if score >= ALIKE else 0.0


def tokens(text):
    """The pieces between spaces that hold a word. A lone dash is none, and must not be counted as one."""
    return [token for token in text.split() if keys(token)]


def find(words, wanted):
    """Where `wanted` is in `words`, each time."""
    size = len(wanted)
    return [i for i in range(len(words) - size + 1) if words[i : i + size] == wanted] if size else []


def put(before, start, right):
    """The sentence with the words from `start` replaced, one for one. It keeps its punctuation and capitals."""
    said, words = tokens(before), tokens(right)
    for i, word in enumerate(words, start):
        word = re.sub(r"^[^\w']+|[^\w']+$", "", word).strip("'")
        if len(words) == 1 and said[i][:1].islower() and word[1:].islower():
            word = word.lower()  # "Not copy. Coffee." began a sentence of its own.
        said[i] = word + re.search(r"[^\w'’]*$", said[i])[0]
    text = " ".join(said)
    return text[:1].upper() + text[1:]


def swapped(before, wrong, right):
    """For "not copy, coffee": when "copy" was said once, "coffee" was not, and the two sound alike."""
    words, old, new = keys(before), keys(wrong), keys(right)
    places = find(words, old)
    if len(places) != 1 or find(words, new) or not fits(old, new):
        return None
    return put(before, places[0], right)


def repeated(before, said):
    """For "I said how do I make coffee": the same sentence again, but for a word or two that sound alike."""
    old, new = keys(before), keys(said)
    changed = [i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b]
    if len(old) != len(new) or len(old) < 3 or not 1 <= len(changed) <= MOST:
        return None
    if not all(fits([old[i]], [new[i]]) for i in changed):
        return None
    words = tokens(said)
    for i in changed:
        before = put(before, i, words[i])
    return before


def replaced(before, right, careful=False):
    """For "I said coffee": the one word, or the two, that it sounds like, if no other comes close.

    After "I meant", an everyday word is more likely to add something than to correct, see COMMON.
    """
    old, new = keys(before), keys(right)
    if find(old, new):
        return None
    scored = sorted(((fits(old[i : i + len(new)], new), i) for i in range(len(old) - len(new) + 1)), reverse=True)
    if not scored or not scored[0][0]:
        return None
    best, start = scored[0]
    for was, now in zip(old[start:], new, strict=False):
        if careful and now in COMMON and SequenceMatcher(None, was, now).ratio() < WRITTEN:
            return None
    others = [alike(word, part) for word in old[:start] + old[start + len(new) :] for part in new if word != part]
    if any(score > best - CLEARLY for score in others):
        return None  # Another word could be meant.
    return put(before, start, right)


def corrected(before, words):
    """The previous sentence put right, if `words` only say how it should have been heard. Otherwise None."""
    said = " ".join(words.replace("’", "'").split())
    plain = said.rstrip(" .!?")
    match = NOT.fullmatch(plain) or SAID_NOT.fullmatch(plain)
    if match:
        return swapped(before, match["wrong"], match["right"])
    match = NOT_PLAIN.fullmatch(plain)
    if match:
        rest = tokens(match["rest"])
        found = [swapped(before, " ".join(rest[:i]), " ".join(rest[i:])) for i in range(1, len(rest))]
        found = [sentence for sentence in found if sentence]
        return found[0] if len(found) == 1 else None
    match = SAID.fullmatch(plain)
    if match:
        # The previous sentence may itself begin with "I said".
        right, careful = match["right"], "meant" in plain[: match.start("right")].lower()
        return repeated(before, said) or repeated(before, right) or replaced(before, right, careful)
    return None

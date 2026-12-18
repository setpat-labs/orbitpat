"""Spoken corrections of a mishearing: "No, I said coffee."

Orbit sends what it heard without asking first, so this is how the user puts a wrong word right. The
previous sentence is repaired and asked again. Anything that is not clearly a correction stays an
ordinary turn: "No, I don't like it" is an answer.
"""

import re
from difflib import SequenceMatcher

OPENING = r"(?:(?:no|nope|sorry|oh|well|wait|actually|orbit|hermes)[,.!]? )*"
MEANT = r"i (?:actually |just )?(?:said|meant)[,:]? "
# "I said coffee", "No, I meant coffee"
SAID = re.compile(OPENING + MEANT + r"(?P<right>.+)", re.IGNORECASE)
# "Not copy, coffee", "No, not copy but coffee", "I said coffee, not copy"
NOT = re.compile(
    OPENING + rf"(?:{MEANT})?not (?P<wrong>[^,.;:!?]+?)(?:[,.;:!]| but\b)+ (?:but )?(?:{MEANT})?(?P<right>.+)",
    re.IGNORECASE,
)
# The recogniser does not always write the comma: "not copy coffee"
NOT_PLAIN = re.compile(OPENING + r"not (?P<rest>[\w' ]+)", re.IGNORECASE)
SAID_NOT = re.compile(OPENING + MEANT + r"(?P<right>[^,.;:!?]+),? (?:and )?not (?P<wrong>.+)", re.IGNORECASE)
SMALL = frozenset("a an the i it is no not yes so that this to of and or you me".split())
ALIKE, CLEARLY = 0.6, 0.1  # How alike a misheard word must sound, and how much more than any other.
SAME_SENTENCE = 0.6  # Of the words, when the whole sentence is said again.


def keys(text):
    """The words without capitals and punctuation, for comparing."""
    words = (re.sub(r"[^\w']", "", word) for word in text.lower().replace("’", "'").split())
    return [word for word in words if word]


def find(words, wanted):
    """Where `wanted` is in `words`, each time."""
    size = len(wanted)
    return [i for i in range(len(words) - size + 1) if words[i : i + size] == wanted] if size else []


def put(before, start, size, right):
    """The sentence with those words replaced. It keeps its punctuation and its capital."""
    tokens = [token for token in before.split() if keys(token)]
    end = re.search(r"[^\w'’]*$", tokens[start + size - 1])[0]
    tokens[start : start + size] = [right.strip(" .,;:!?") + end]
    text = " ".join(tokens)
    return text[:1].upper() + text[1:]


def alike(one, other):
    """How much two words sound alike, roughly: their letters, and above all how they begin."""
    return SequenceMatcher(None, one, other).ratio() + 0.25 * (one[:1] == other[:1])


def swapped(before, wrong, right):
    """For "not copy, coffee": only when "copy" was said once, and "coffee" was not."""
    words, places = keys(before), find(keys(before), keys(wrong))
    if len(places) != 1 or not keys(right) or find(words, keys(right)):
        return None
    was = [token for token in before.split() if keys(token)][places[0]]
    if was[:1].islower() and len(keys(right)) == 1:
        right = right[:1].lower() + right[1:]  # "Not copy. Coffee." began a sentence of its own.
    return put(before, places[0], len(keys(wrong)), right)


def repeated(before, right):
    """For "I said how do I make coffee": the sentence again, with most of its words the same."""
    old, new = keys(before), keys(right)
    if len(new) < 3 or old == new or SequenceMatcher(None, old, new).ratio() < SAME_SENTENCE:
        return None
    text = right.strip()
    if text[-1] not in ".!?":
        text = text.rstrip(",;:") + (before.strip()[-1:] if before.strip()[-1:] in ".!?" else "")
    return text[:1].upper() + text[1:]


def replaced(before, right):
    """For "I said coffee": the one word, or two, that sounds like it."""
    old, new = keys(before), keys(right)
    if not 1 <= len(new) <= 2 or set(new) <= SMALL or find(old, new):
        return None
    spans = [(i, size) for size in {1, len(new)} for i in range(len(old) - size + 1)]
    scored = sorted(((alike(" ".join(old[i : i + size]), " ".join(new)), i, size) for i, size in spans), reverse=True)
    if not scored or scored[0][0] < ALIKE:
        return None
    best, start, size = scored[0]
    apart = [score for score, i, n in scored[1:] if i + n <= start or i >= start + size]
    if apart and apart[0] > best - CLEARLY:
        return None  # Two words could be meant.
    return put(before, start, size, right)


def corrected(before, words):
    """The previous sentence put right, if `words` only say how it should have been heard. Otherwise None."""
    said = " ".join(words.replace("’", "'").split())
    plain = said.rstrip(" .!?")
    match = NOT.fullmatch(plain) or SAID_NOT.fullmatch(plain)
    if match:
        return swapped(before, match["wrong"], match["right"])
    match = NOT_PLAIN.fullmatch(plain)
    if match:
        rest = match["rest"].split()
        halves = [(" ".join(rest[:i]), " ".join(rest[i:])) for i in range(1, len(rest))]
        found = [
            swapped(before, wrong, right) for wrong, right in halves if alike(wrong.lower(), right.lower()) >= ALIKE
        ]
        return found[0] if len(found) == 1 else None
    match = SAID.fullmatch(plain)
    if match:
        return repeated(before, said[match.start("right") :]) or replaced(before, match["right"])
    return None

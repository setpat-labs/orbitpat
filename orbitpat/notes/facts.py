"""Facts about the user, in a note of their own: what "forget that" and similar requests mean, and the answers."""

import re
import textwrap

NOTE = "About me"
MOST_SPOKEN = 200  # Characters of facts in one spoken answer.

MINE = re.compile(r"\b(?:i|my|we|our)\b", re.IGNORECASE)
CLOCK = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d ")  # A line of a daily note.
OPENING = r"(?:(?:and|but|so|well|oh|okay|ok|hey|hi|hello|please|then|because|orbit)\b[, ]*)*"
# How questions, requests and things that are not so begin. Whisper does not always write the question mark.
ASKING = re.compile(
    OPENING + r"(?:what|when|where|who|whose|whom|why|how|which|is|are|am|was|were|do|does|did|can|could|will|would|"
    r"should|shall|have|has|if|imagine|suppose|pretend|let|tell|explain|describe|show|give|compare|write|read|say|"
    r"translate|spell|look|find|help|forget|remember)\b"
    r"|.*\b(?:want|need|like|love) (?:you )?to (?:know|ask|hear)\b",
    re.IGNORECASE,
)
POLITE = r"(?:(?:please|hey|okay|ok|orbit|can you|could you|now)[, ]+)*"
TELL = re.compile(
    POLITE + r"(?:tell me )?(?:what|everything|all)(?: do| have)? you(?:'ve)? "
    r"(?:know|remember|remembered|learned|learnt|saved)(?: so far)? about me\W*",
    re.IGNORECASE,
)
FORGET = re.compile(
    POLITE + r"forget (?:that(?: (?:again|fact|one|please))?|the last (?:fact|one|thing)|what i just said)\W*",
    re.IGNORECASE,
)
FORGET_THIS = re.compile(POLITE + r"forget (?:about |that |the fact that )*(?P<thing>(?!that,)\w.*)", re.IGNORECASE)
QUESTION = re.compile(r"(?:what|when|where|who|why|how|which|is|are|can|could|do|does)\b", re.IGNORECASE)

SMALL = frozenset(
    "a about an and am are at be been do does everything fact for have has i in is it its me my of on our s so "
    "that the thing to we with".split()
)
NEGATIONS = frozenset("not no never none without cannot".split())
YOU = {
    "i": "you", "me": "you", "we": "you", "us": "you", "my": "your", "our": "your", "mine": "yours", "ours": "yours",
    "myself": "yourself", "am": "are", "i'm": "you're", "we're": "you're", "i've": "you've", "we've": "you've",
    "i'll": "you'll", "we'll": "you'll", "i'd": "you'd", "we'd": "you'd",
}  # fmt: skip


def plain(words):
    return " ".join(words.replace("’", "'").split())


def terms(text):
    """The words that carry the meaning. Every kind of "no" counts as the same word."""
    found = set()
    for word in re.findall(r"[\w']+", plain(text).lower()):
        word, _, ending = word.strip("'").partition("'")
        if word in NEGATIONS or (ending == "t" and word.endswith("n")):
            found.add("not")
        elif word and word not in SMALL:
            found.add(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return found


def bare(line):
    """A line without its date and time."""
    return re.sub(r"^\d{4}-\d\d-\d\d(?::| \d\d:\d\d)?\s+", "", line)


def day(line):
    """The date, or nothing for a line that the user wrote."""
    return line[:10] if bare(line) != line else ""


def subject(text):
    """Who or what it is about: "i", or the word after "my", such as "sister". Otherwise nothing."""
    first, _, rest = plain(text).lower().partition(" ")
    if first.partition("'")[0] in ("i", "we"):
        return "i"
    return re.match(r"\w*", rest)[0].rstrip("s") if first in ("my", "our") else ""


def request(words):
    """("tell", "") or ("forget", what), where no what means the last fact. None for anything else."""
    words = plain(words)
    if TELL.fullmatch(words):
        return "tell", ""
    if FORGET.fullmatch(words):
        return "forget", ""
    match = FORGET_THIS.fullmatch(words)
    # "Forget Mars, tell me about Venus" is for the model.
    asks = any(map(ASKING.match, re.split(r"[,.;]\s+", words)[1:]))
    if match and not asks and not QUESTION.match(match["thing"]) and terms(match["thing"]):
        return "forget", match["thing"].rstrip(" .!?")
    return None


def choose(lines, thing):
    """(the lines that are clearly meant, those that may be meant). At least one of them is empty.

    Nobody else's fact and never the opposite: "I like tea" does not mean "I don't like tea".
    """
    wanted, whose = terms(thing), subject(thing)
    fits = [line for line in lines if wanted <= terms(bare(line)) and ("not" in wanted) == ("not" in terms(bare(line)))]
    same = [line for line in fits if subject(bare(line)) == whose]
    equal = [line for line in same if terms(bare(line)) == wanted]
    if equal:
        return equal, []
    if whose == "i":
        return [], fits  # A whole sentence, but not this one.
    likely = same if whose else fits
    return (likely, []) if len(likely) == 1 else ([], fits)


def spoken(line):
    """The fact as Orbit says it: "My name is Ana" becomes "your name is Ana"."""
    text = re.sub(r"\b(i|we) was\b", "you were", plain(bare(line)), flags=re.IGNORECASE)
    text = re.sub(r"[\w']+", lambda word: YOU.get(word[0].lower(), word[0]), text).rstrip(".")
    return text if text.split(" ")[0].isupper() else text[:1].lower() + text[1:]


def told(lines):
    """What Orbit answers to "What do you know about me?" The newest facts count most."""
    lines = [line for line in lines if CLOCK.match(line) is None or MINE.search(bare(line))]
    chosen = []
    for line in reversed(lines):
        if chosen and len("; ".join([*chosen, spoken(line)])) > MOST_SPOKEN:
            break
        chosen.insert(0, spoken(line))
    if not chosen:
        return "I do not know anything about you yet."
    more = len(lines) - len(chosen)
    return f"You told me: {'; '.join(chosen)}." + (f" Your vault has {more} more." if more else "")


def forgotten(lines):
    """What Orbit says after removing them."""
    if all(MINE.search(bare(line)) for line in lines):
        return f"I forgot that {'; '.join(dict.fromkeys(map(spoken, lines)))}."
    return f"I removed this from your notes: {'; '.join(dict.fromkeys(map(bare, lines)))}."


def which(lines):
    """Asks which of the lines is meant."""
    some = "; ".join(textwrap.shorten(spoken(line), 50, placeholder="…") for line in lines[-3:])
    return f"I have not forgotten anything yet. Do you mean: {some}? Say “forget that” and then the whole sentence."

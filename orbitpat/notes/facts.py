"""Lasting facts about the user: which words may hold one, and what "forget that" and similar requests mean.

A fact is always a piece of what the user said, word for word. The model only says whether to keep it,
so it cannot add anything of its own.
"""

import json
import re
import textwrap

from .. import processes, safety
from ..models import SideModel
from ..transcript import pair

NOTE = "About me"
MOST_SPOKEN = 200  # Characters of facts in one spoken answer.

SLOT = "everyday"  # Quick misses half of the facts.
SURE = 3  # How many times likelier KEEP must be than DROP.
TASK = """You sort sentences that a user said to an assistant.
Write KEEP if it is a personal detail such as a name, family member, pet, home, job, allergy, diet, hobby, \
taste, birthday or plan.
Write DROP if it is about the conversation, a mood, or what happens right now."""
EXAMPLES = (
    ("My name is Ana", "KEEP"),
    ("I am hungry", "DROP"),
    ("We are moving to Oslo in March", "KEEP"),
    ("I think so too", "DROP"),
    ("I don't eat meat", "KEEP"),
    ("I did not hear that", "DROP"),
    ("My brother is called Tom", "KEEP"),
    ("My tea is too hot", "DROP"),
    ("I work in a bank", "KEEP"),
    ("I like your answer", "DROP"),
    ("I love old films", "KEEP"),
    ("I just came home", "DROP"),
)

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
# The whole message is then about a text or a part to play, not about the user: "Translate this. My name is Tom."
ACTING = re.compile(
    OPENING + r"(?:(?:can|could|would|will) you (?:please )?|let's |i'd like to )?"
    r"(?:translate|correct|proofread|check|fix|improve|shorten|rephrase|reword|rewrite|paraphrase|"
    r"summari[sz]e|repeat|finish|complete|spell|say|read|write|play|act|pretend|imagine|role-?play)\b"
    r"|.*\b(?:want|need|like) you to\b|.*\byou(?:'re| are) (?:now |a |an |the )",
    re.IGNORECASE,
)
# About the conversation, hearsay, or only true right now.
PASSING = re.compile(
    r"\b(?:you|your|yours|that|it|this(?! (?:year|month|spring|summer|autumn|winter|christmas)\b)|question|answer|"
    r"just|now|today|tonight|already|think|thought|mean|meant|guess|"
    r"suppose|see|hear|heard|read|said|say|agree|hope|know|understand|understood|forgot|feel|asked|asking|told|tells|should|"
    r"wonder|wondering|sorry|joking)\b",
    re.IGNORECASE,
)
# Where one statement ends and the next one about the user begins.
BORDER = re.compile(
    r"(?:[,;:]\s*(?:and|but|so|because)?|\s(?:and|but|so|because))\s+(?=(?:i|my|we|our)\b)", re.IGNORECASE
)

POLITE = r"(?:(?:please|hey|okay|ok|orbit|can you|could you|now)[, ]+)*"
TELL = re.compile(
    POLITE + r"(?:tell me )?(?:what|everything|all)(?: do| have)? you(?:'ve)? "
    r"(?:know|remember|remembered|learned|learnt|saved)(?: so far)? about me\W*",
    re.IGNORECASE,
)
BULK = re.compile(POLITE + r"forget (?:everything|all) about me(?:[, ]+please)?\W*", re.IGNORECASE)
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


def statements(words):
    """The pieces in which the user says something about themselves that may last. Questions give none."""
    found, sentences = [], re.split(r"(?<=[.!?…:])\s+", plain(words))
    if any(map(ACTING.match, sentences)) or safety.urgent(words):  # An emergency is not what lasts about a person.
        return []
    for sentence in sentences:
        if sentence.endswith("?") or ASKING.match(sentence):
            continue
        for piece in BORDER.split(sentence):
            piece = re.sub("^" + OPENING, "", piece, flags=re.IGNORECASE).strip(" .,;:!…")
            if MINE.search(piece) and not ASKING.match(piece) and not PASSING.search(piece):
                found.append(piece[:1].upper() + piece[1:])
    return found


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
    return re.sub(r"^\d{4}-\d\d-\d\d(?::| \d\d:\d\d)\s+", "", line)


def day(line):
    """The date, or nothing for a line that the user wrote."""
    return line[:10] if bare(line) != line else ""


def subject(text):
    """Who or what it is about: "i", or the word after "my", such as "sister". Otherwise nothing."""
    first, _, rest = plain(text).lower().partition(" ")
    if first.partition("'")[0] in ("i", "we"):
        return "i"
    return re.match(r"\w*", rest)[0].rstrip("s") if first in ("my", "our") else ""


def new(facts, lines):
    """The facts that no line says already."""

    # A set of search terms loses direction, punctuation and qualifiers.
    # Preserve the familiar short introductions and shared "we"/"I" repeats
    # without using those looser learning hints as deletion authority.
    def repeated(key, old):
        if key == old or re.sub(r"^we ", "i ", key) == re.sub(r"^we ", "i ", old):
            return True
        name = re.fullmatch(r"i am ([^\W\d_]+)", key)
        return bool(name and (old + " ").startswith("my name is " + name[1] + " "))

    known, found = list(map(statement_key, lines)), []
    for fact in facts:
        key = statement_key(fact)
        if not any(repeated(key, old) for old in known):
            known.append(key)
            found.append(fact)
    return found


def request(words):
    """A read, a scoped removal, or an unsupported bulk request. None for anything else."""
    words = plain(words)
    if TELL.fullmatch(words):
        return "tell", ""
    if safety.urgent(words):
        return None
    if BULK.fullmatch(words):
        return "bulk", ""
    if FORGET.fullmatch(words):
        return "forget", ""
    match = FORGET_THIS.fullmatch(words)
    # "Forget Mars, tell me about Venus" is for the model.
    asks = any(map(ASKING.match, re.split(r"[,.;]\s+", words)[1:]))
    if match and not asks and not QUESTION.match(match["thing"]) and terms(match["thing"]):
        return "forget", match["thing"].rstrip(" .!?")
    return None


def statement_key(text):
    """A comparison key only. Keep the original line for addressing and receipts."""
    words = plain(bare(text)).lower()
    words = re.sub(r"[.!?]$", "", words)
    words = re.sub(r"^i'm ", "i am ", words)
    words = re.sub(r"\bdon't\b", "do not", words)
    # Keep articles even after "I am". A or An can start an identifier.
    # Only the familiar diet descriptions have an optional article here.
    return re.sub(r"^i am a (vegetarian|vegan)$", r"i am \1", words)


# A time qualifier may be omitted from a still-pending statement. A longer noun
# phrase ("tea tree oil") must not inherit permission from its first word.
MONTH = re.compile(r"in (?:january|february|march|april|may|june|july|august|september|october|november|december)")


# Only infer an intervening personal name in the familiar "lives in"
# construction. Age and birth predicates can also describe organizations.
RELATIONS = frozenset(
    "mother father mum mom dad sister brother daughter son wife husband partner friend aunt uncle cousin "
    "grandmother grandfather niece nephew".split()
)


def choose(lines, thing, *, waiting=()):
    """(the lines that are clearly meant, those that may be meant). At least one of them is empty.

    Nobody else's fact and never the opposite: "I like tea" does not mean "I don't like tea".
    """
    wanted, whose = terms(thing), subject(thing)
    fits = [line for line in lines if wanted <= terms(bare(line)) and ("not" in wanted) == ("not" in terms(bare(line)))]
    same = [line for line in fits if subject(bare(line)) == whose]
    key = statement_key(thing)
    equal = [line for line in lines if statement_key(line) == key]
    if equal:
        return equal, []
    # A keyword anywhere in a longer sentence is not permission to delete it.
    # Retain clear subject prefixes ("my sister") and named items ("the gate code").
    likely = same if whose else fits
    if len(likely) == 1:
        line = bare(likely[0])
        prefix = plain(thing).casefold() + " "
        if plain(line).casefold().startswith(prefix):
            suffix = plain(line).casefold()[len(prefix) :].rstrip(".!?")
            if (
                whose
                and whose != "i"
                and len(prefix.split()) == 2
                and (
                    suffix.startswith(("is ", "was ", "has ", "lives "))
                    or (
                        whose in RELATIONS
                        and re.match(r"[^\W\d_]+ lives in \S", suffix)
                    )
                )
            ):
                return likely, []
            if not whose and len(wanted) >= 2 and suffix.startswith(("is ", "was ")):
                return likely, []
            if len(fits) == 1 and likely[0] in waiting and len(wanted) >= 2 and MONTH.fullmatch(suffix):
                return likely, []
    return [], fits


def spoken(line):
    """The fact as Orbit says it: "My name is Ana" becomes "your name is Ana"."""
    text = re.sub(r"\b(i|we) was\b", "you were", plain(bare(line)), flags=re.IGNORECASE)
    text = re.sub(r"[\w']+", lambda word: YOU.get(word[0].lower(), word[0]), text).rstrip(".")
    return text if text.split(" ")[0].isupper() else text[:1].lower() + text[1:]


def about_user(lines):
    """Without what the daily notes have about other things."""
    return [line for line in lines if not CLOCK.match(line) or MINE.search(bare(line))]


def told(lines):
    """What Orbit answers to "What do you know about me?" The newest facts count most."""
    lines, chosen = about_user(lines), []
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
    unique = {}
    for line in lines:
        unique.setdefault(statement_key(line), line)
    lines = unique.values()
    if all(MINE.search(bare(line)) for line in lines):
        return f"I forgot that {'; '.join(dict.fromkeys(map(spoken, lines)))}."
    return f"I removed this from your notes: {'; '.join(dict.fromkeys(map(bare, lines)))}."


def which(lines):
    """Asks which of the lines is meant."""
    some = "; ".join(textwrap.shorten(spoken(line), 50, placeholder="…") for line in lines[-3:])
    return f"I have not forgotten anything yet. Do you mean: {some}? Say “forget that” and then the whole sentence."


class Picker(SideModel):
    """Asks a model which statements are worth keeping."""

    def __init__(self, config):
        super().__init__(config, SLOT)

    def pick(self, statements, stopped):
        """The lasting facts among the statements, and how many of them it looked at before it was stopped."""
        # As earlier turns, the examples are read only once. The model is also surer this way.
        before = [{"role": "system", "content": TASK}]
        for text, verdict in EXAMPLES:
            before += pair(text, verdict)
        options = {"before": before, "temperature": 0, "tokens": 1, "chances": True}
        try:
            output = self.run([{"question": text, **options} for text in statements], 120, stopped)
        except processes.Ended as ended:
            if not stopped.is_set():
                raise
            output = ended.output
        replies = map(json.loads, output.split(b"\n")[:-1])  # The last piece is empty, or half a line.
        chances = [reply.get("first", {}) for reply in replies if "answer" in reply]
        return [text for text, first in zip(statements, chances, strict=False) if sure(first)], len(chances)


def sure(first):
    """True when the model clearly wants to keep it. A token may be only the beginning of the word."""

    def chance(verdict):
        return sum(p for token, p in first.items() if token.strip() and verdict.startswith(token.strip().upper()))

    return chance("KEEP") > SURE * (chance("DROP") + 0.0001)

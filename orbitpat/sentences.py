"""Cuts an answer into sentences while it is still being written, so the first can be spoken early."""

import re
import textwrap

LONGEST = 250  # Characters of an answer that are shown and spoken.
OPENING = "\"'“‘([*"
BEFORE_NAMES = {"mr", "mrs", "ms", "dr", "prof", "st", "mt", "vs", "gen", "col", "capt", "sgt", "lt"}
MONTHS = {"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
# Models like to say that they noted something. They cannot: notes.note_in() saves, and only after "Remember that".
CLAIM = re.compile(
    r"\bI (?:noted|saved) that\b|\bI(?:['’]ve| have|(?P<later>['’]ll| will)) (?:\w+ly |now |just |also )?"
    r"(?:noted\b|made? a note\b|keep .*\bin mind\b|(?:written|write) (?:that|it|this) down\b|"
    r"(?:remembered|saved?|stored?|recorded|note) (?:that|it|this|your?)\b|"
    r"add(?:ed)? .*\bto (?:your|the|my) (?:notes|list|memory)\b|"
    r"remember (?:your|where)\b|remember (?:that|it|this)(?:[.,!]|$| (?:for|you|your|he|she|it|the)\b|"
    r" (?:\w+ ){1,2}(?:is|are|has|have|needs?|likes?)\b))|"
    r"\bI (?:won['’]t|will not) forget\b|^(?:okay, |ok, )?noted\b",
    re.IGNORECASE,
)
OFFER = re.compile(r"\b(?:if|when|once|start\w*|begin\w*|say)\b", re.IGNORECASE)
# "My car is on level three" only tells something. It asks for nothing, and is not about a text or the notes.
# "Don't forget that I need milk" belongs here too: it wants something kept.
STATEMENT = re.compile(
    r"(?:(?:and|but|so|well|oh|okay|ok|hey|hi|by the way|orbit)\b[, ]*)*"
    r"(?:(?:don['’]t forget|keep in mind)(?: that)? )?"
    r"(?!(?:what|who|whose|how|when|where|why|which)\b)"
    r"(?:(?:i|we|my|our|he|she|his|her|they|the|there|today|tomorrow|it['’]s)\b|"
    r"(?:[\w'’]+ ){1,4}(?:is|are|has|lives|likes)\b)"
    r"(?!.*(?:\?|\b(?:you|your|write|says?|said|tell|words?|sentence|message|text|letter|poem|translat\w*|means?|"
    r"not(?:e|es|ed)|saved?|please|want|wonder|would like)\b|['’]d like\b)).*",
    re.IGNORECASE | re.DOTALL,
)
HOW_TO_SAVE = 'If I should save that, start with "Remember that".'
BEFORE_NUMBERS = MONTHS | {"no", "nos", "fig", "approx", "vol", "ca"}  # "No." alone is a whole answer.


def clean(text):
    """An answer as it is shown: on one line, without marks for bold or italics, and not too long."""
    text = re.sub(r"(?<![\w*])\*(?=\w)|(?<=[\w.!?])\*(?![\w*])", "", text.replace("**", "")).replace("`", "")
    text = " ".join(text.split())
    if len(text) > LONGEST:
        kept = 0
        for sentence in cut(text):
            if kept + len(sentence) > LONGEST:
                break
            kept += len(sentence) + 1
        if kept:
            return text[: kept - 1]  # Whole sentences. Half a one is of no use to a listener.
    return textwrap.shorten(text, width=LONGEST, placeholder="…")


def honest(text):
    """The answer without a claim that something was noted. One sentence says how to do that instead.

    Only for an answer to a STATEMENT, which saves nothing, also after an earlier note was saved: see agent.py.
    """
    said = cut(text, finished=True)
    for i, sentence in enumerate(said):
        claim = CLAIM.search(sentence)
        # "I will save it if you start with ..." is true.
        if claim and not (claim["later"] and OFFER.search(sentence)):
            said[i] = HOW_TO_SAVE
    return " ".join(part for i, part in enumerate(said) if part != HOW_TO_SAVE or HOW_TO_SAVE not in said[:i])


def ends(word, following):
    """Whether `word` is the last of its sentence. `following` may still lack its end."""
    found = re.fullmatch(r"(.*?)([.!?…]+)[\"'”’)\]*]*", word.lstrip(OPENING))
    following = following.lstrip(OPENING)
    if not found or not following or following[0].islower():
        return False
    name, mark = found[1].lower(), found[2]
    if mark != "." or name in ("a.m", "p.m"):
        return True
    if name in BEFORE_NUMBERS:
        return not following[0].isdigit()
    # Initials and "U.S." are one letter before each full stop.
    return name not in BEFORE_NAMES and not re.fullmatch(r"([a-z]\.)*[a-z]|ph\.d", name)


def cut(text, finished=False):
    """The complete sentences of `text`. Unless it is finished, its last words are held back.

    More text only ever adds sentences: those already returned stay the same. Items of a numbered
    list count as sentences, and their numbers do not end one.
    """
    words, done, start, number = text.split(), [], 0, 1
    for i, word in enumerate(words[:-1]):
        listed = number > 1 or i == start or words[i - 1].endswith(":")
        if listed and word in (f"{number}.", f"{number})"):
            if i > start:
                done.append(" ".join(words[start:i]))
            start, number = i, number + 1
        elif ends(word, words[i + 1]):
            done.append(" ".join(words[start : i + 1]))
            start = i + 1
    if finished and words[start:]:
        done.append(" ".join(words[start:]))
    return done

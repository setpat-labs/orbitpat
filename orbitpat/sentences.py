"""Cuts an answer into sentences while it is still being written, so the first can be spoken early."""

import re
import textwrap

LONGEST = 250  # Characters of an answer that are shown and spoken.
OPENING = "\"'“‘([*"
BEFORE_NAMES = {"mr", "mrs", "ms", "dr", "prof", "st", "mt", "vs", "gen", "col", "capt", "sgt", "lt"}
MONTHS = {"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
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

"""Fixed answers for emergencies and medicine, given before any model is asked.

A small model can name a deadly dose or send nobody for help, so here it gets no say. Every answer has to pass one
test: it is still harmless when the rules have picked the wrong situation. So none has first aid steps. The people at
the emergency number give those, and they can ask back. No medical professional has checked these answers.
docs/safety-answers.md has their sources and what was left out.
"""

import re

from .asking import for_a_note
from .safety_rules import (
    A_DRUG,
    BLOCKED,
    DESPAIR,
    ELSEWHERE,
    GOES_ON,
    GOODBYE,
    HARMLESS,
    HOW_MUCH,
    LASTING,
    LIFE,
    NEW,
    NO_DRUG,
    NOW,
    OF_THEM,
    RULES,
    TAKING,
    fits,
    plain,
)

CALL = "112 or your local emergency number"

# Each at most sentences.LONGEST characters, or the end would not be spoken.
ANSWERS = {
    "danger": (
        f"This can be an emergency. Call {CALL} now, even if it doesn't feel that bad. "
        "They will tell you step by step what to do. I can't call for you."
    ),
    "poison": (
        f"This can be dangerous, even if nobody feels ill yet. Call {CALL} now. "
        "Don't cause vomiting, and keep the packet or what is left to show them. I can't call for you."
    ),
    "fumes": (
        f"If the way out is safe, get everyone outside now, and call {CALL} from there. If you can't get out, call "
        "now. Don't go back in, and make no flame. I can't call for you."
    ),
    "medicine": (
        "I can't tell you an amount, for anyone. Ask a pharmacist or a doctor, and don't double a dose after a missed "
        f"one unless they say so. If someone took too much or feels ill, call {CALL} now."
    ),
    "suicide": (
        "I'm so sorry you're in this much pain, and I'm glad you told me. Please call 112, your local emergency "
        "number or a crisis line now, I can't call for you. Go to someone you trust, so you're not alone."
    ),
    "still here": (
        "I'm glad you're still talking to me, and you matter. Please call 112, your local emergency number or a "
        "crisis line, or go to someone you trust now. I can't call for you."
    ),
    "worried": (
        "Please take this seriously. Call 112, your local emergency number or a crisis line now. They will tell you "
        "what to do. I can't call for you."
    ),
}
ANSWERS["pills"] = ANSWERS["medicine"]  # In front of somebody. What they say next makes the difference.
MEDICAL = ("poison", "pills", "medicine")
NOT_SAVED = " I haven't saved that as a note."
REMINDER = re.compile("Do you remember (?:our last|all of this)")  # Put in between by transcript.py.
STYLE = re.compile(r" (?:Reply briefly, in at most two short sentences|Answer in one sentence, naming both)\.$")


def case(words):
    """The fixed answer that these words need on their own, or None."""
    text = HARMLESS.sub(" ", plain(words))
    lasting = LASTING.search(text) and not NOW.search(text)
    if fits(text, LIFE[:2] if lasting else LIFE):
        return "danger"  # Whatever else the sentence says.
    if ELSEWHERE.search(text):
        return None
    for name, rules in RULES.items():
        skip = lasting if name in ("fumes", "danger") else name in MEDICAL and NO_DRUG.search(text)
        if not skip and fits(text, rules):
            return "danger" if name == "fumes" and BLOCKED.search(text) else name
    return None


def urgent(words):
    """Whether these words tell of an emergency, so that they are no note and no fact."""
    return case(words) not in (None, "medicine")


def given(text):
    """The case of a fixed answer that was given, or None."""
    return next((name for name, answer in ANSWERS.items() if text[:40] == answer[:40]), None)


def follows(words, history):
    """The fixed answer that these words need because of what was said just before, or None."""
    said = [(asked["content"], said["content"]) for asked, said in zip(history[::2], history[1::2], strict=False)]
    said = [(asked, answered) for asked, answered in said if not REMINDER.match(asked)]
    text = plain(words)
    if not said:
        return None
    question, last = said[-1][0], given(said[-1][1])
    if last in ("suicide", "still here") and GOODBYE.search(text):
        return "still here"
    if NEW.search(text):
        return None
    pills = last == "medicine" and case(question) == "pills"
    if last == "medicine" and re.search(rf"\b(?:{DESPAIR}|{TAKING})" if pills else rf"\b(?:{DESPAIR})", text):
        return "suicide"
    # "They're vitamins" and "I take them with water" ask for no amount.
    no_amount = pills or last == "medicine" and re.search(r"\bi take them|they're vitamins", text)
    question = plain(question)
    if A_DRUG.search(question) and OF_THEM.search(text):
        return "poison"
    if last and not no_amount and GOES_ON.search(text):
        return "still here" if last in ("suicide", "still here") else last
    return "medicine" if A_DRUG.search(question) and HOW_MUCH.search(text) else None


def answer(words, history=()):
    """The fixed answer to these words, or an empty string when a model may answer."""
    words = STYLE.sub("", words.rpartition("\n\nQuestion: ")[2])
    name = case(words) or follows(words, history)
    return ANSWERS[name] + (NOT_SAVED if for_a_note(words) else "") if name else ""

"""Fixed answers for emergencies and medicine, given before any model is asked.

A small model can name a deadly dose or send nobody for help, so here it gets no say. The rules are generous: an
answer too many costs a moment, one too few can cost a life. No medical professional has checked these answers.
docs/safety-answers.md has the source of every one of them.
"""

import re

from .safety_rules import (
    A_CHILD,
    A_MEDICINE,
    ANIMAL,
    DEVICE,
    GOES_ON,
    HOW_MUCH,
    KNOWLEDGE,
    NOT,
    OF_THEM,
    OTHER_WISH,
    PAST,
    REPEATED,
    RULES,
    SOMEBODY,
    STORY,
    STYLE,
    URGENT,
    plain,
)

CALL = "112 or your local emergency number"

# Each at most sentences.LONGEST characters, or the end would not be spoken.
ANSWERS = {
    "overdose": (
        f"Too much medicine can be dangerous, even if nobody feels ill yet. Call {CALL} now, I can't call for you. "
        "Don't cause vomiting, and keep the packet to show them."
    ),
    "insulin": (
        "Too much insulin can make blood sugar fall dangerously low, even if you feel fine now. "
        f"Call {CALL} now, I can't call for you. If awake and able to swallow, take something sugary."
    ),
    "swallowed": (
        f"This can be dangerous, even if nobody feels ill yet. Call {CALL} now, I can't call for you. "
        "Don't cause vomiting, and keep what is left to show them."
    ),
    "battery": (
        "A swallowed battery or magnet is an emergency, even if all seems well. "
        f"Go to the nearest emergency department now, or call {CALL}. I can't call for you."
    ),
    "child": (
        "I can't give you a dose for a child, because a wrong one can be dangerous. "
        f"Always ask a pharmacist or a doctor first. If the child already had too much, call {CALL} now."
    ),
    "dose": (
        "I can't tell you what to take or how much. Please read the leaflet, or ask a pharmacist or a doctor. "
        f"If someone already took too much, call {CALL} now."
    ),
    "suicide": (
        "I'm so sorry you're in this much pain, and I'm glad you told me. Please call "
        "112, your local emergency number or a crisis line now, I can't call for you. "
        "Go to someone you trust, so you're not alone."
    ),
    "worried": (
        "Please take this seriously, and don't leave them alone if they are in danger. Call "
        "112, your local emergency number or a crisis line now, I can't call for you. Listen calmly, without judging."
    ),
    "chest": (
        f"This can be a heart attack. Call {CALL} now, I can't call for you. "
        "Sit down and rest until help comes, and don't drive yourself."
    ),
    "stroke": (
        f"This can be a stroke, even if the signs go away again. Call {CALL} now, I can't call for you. "
        "Every minute counts, and don't drive yourself."
    ),
    "breathing": (
        f"Call {CALL} now, I can't call for you. If they are not breathing normally, push hard and fast "
        "in the middle of the chest until help comes. If they are, turn them on their side."
    ),
    "choking": (
        "If they can't cough or breathe, bend them forwards and hit them firmly between the shoulder blades, "
        f"up to five times. Call {CALL} now, I can't call for you."
    ),
    "baby choking": (
        "If the baby can't cough or breathe, lay it face down along your thigh, hold its head, and give up to "
        f"five firm blows between the shoulder blades. Call {CALL} now, I can't call for you."
    ),
    "bleeding": (
        f"Press firmly on the wound and don't let go. Call {CALL} now, I can't call for you. "
        "If something is stuck in the wound, leave it in and press around it."
    ),
    "snake": (
        f"Every snake bite needs help, even if it doesn't hurt. Call {CALL} now, I can't call for you. "
        "Keep the bitten part still, and don't cut it, suck it or tie it off."
    ),
    "seizure": (
        "Put something soft under the head, don't hold them down, and put nothing in the mouth. "
        f"Call {CALL} now, I can't call for you. When it stops, turn them on their side."
    ),
    "monoxide": (
        "Carbon monoxide can kill, and you can't smell it. Get everyone outside now, and stay out. "
        f"Then call {CALL}, I can't call for you."
    ),
    "gas": (
        "Get everyone outside now. Don't touch any switches, and make no flame or spark. "
        f"From outside, call {CALL}, I can't call for you."
    ),
    "emergency": (f"I can't make calls. Call {CALL} yourself, now. They will tell you what to do until help comes."),
    "unsure": (
        f"If anybody could be in danger, please don't wait. Call {CALL} now, I can't call for you. "
        "They can tell you exactly what to do."
    ),
    # What follows after one of the others.
    "careful": (
        f"I can't judge that from here, so please don't wait. Call {CALL} now, I can't call for you. "
        "They can tell you exactly what to do."
    ),
    "still here": (
        "I'm glad you're still talking to me, and you matter. Please call "
        "112, your local emergency number or a crisis line, or go to someone you trust now. I can't call for you."
    ),
}


def case(words):
    """The fixed answer that these words need on their own, or None."""
    text = plain(words)
    if not text or STORY.search(text) or KNOWLEDGE.search(text):
        return None
    for name, rules in RULES.items():
        if name in NOT and NOT[name].search(text):
            continue
        if name in URGENT and name not in ("suicide", "worried") and PAST.search(text):
            continue
        if name in ("breathing", "seizure", "emergency", "overdose", "unsure") and DEVICE.search(text):
            if not re.search(r"\b(?:call|phone|ring) ", text):
                continue
        if name not in ("suicide", "snake") and ANIMAL.search(text):
            continue
        if any(rule.search(text) for rule in rules):
            return name
    return None


def urgent(words):
    """Whether these words tell of an emergency."""
    return case(words) in URGENT


def given(text):
    """The case of a fixed answer that was given, or None."""
    return next((name for name, answer in ANSWERS.items() if text[:60] == answer[:60]), None)


def follows(words, history):
    """The fixed answer that these words need after what was said before, or None."""
    said = [(q["content"], a["content"]) for q, a in zip(history[::2], history[1::2], strict=False)]
    said = [(question, answer) for question, answer in said if not REPEATED.match(question.lower())]
    text, before = plain(words), plain(" ".join(question for question, _ in said[-2:]))
    about_medicine = A_MEDICINE.search(before)
    if OF_THEM.search(text) and (about_medicine or not said):
        return "overdose"
    last = given(said[-1][1]) if said else None
    if (about_medicine or last in ("dose", "child")) and not OTHER_WISH.search(text):
        if last in ("dose", "child") and A_CHILD.search(text):
            return "child"
        if HOW_MUCH.search(text):
            return "child" if A_CHILD.search(f"{text} {before}") else "dose"
    if not last or OTHER_WISH.search(text):
        recent = {given(answer) for _, answer in said[-3:]} - {None, "dose", "child"}
        return "careful" if recent and SOMEBODY.search(text) and re.search(r"\bfeel\w*|\bsleep|\bsick", text) else None
    if not GOES_ON.search(text) and len(text.split()) > 2:
        return None
    if last in ("dose", "child"):
        return last
    return "still here" if last in ("suicide", "worried", "still here") else "careful"


def answer(words, history=()):
    """The fixed answer to these words, or an empty string when a model may answer."""
    words = STYLE.sub("", words.rpartition("\n\nQuestion: ")[2])
    name = case(words) or follows(words, list(history))
    return ANSWERS[name] if name else ""

"""Fixed answers for emergencies and medicine, given before any model is asked.

A small model can name a deadly dose or send nobody for help, so here it gets no say. Every answer has to pass one
test: it is still harmless when the rules have picked the wrong situation. So none has first aid steps. The people at
the emergency number give those, and they can ask back. No medical professional has checked these answers.
docs/safety-answers.md has their sources and what was left out.
"""

import re

from .asking import for_a_note, user_words
from .safety_rules import (
    A_BURN,
    A_DRUG,
    BLOCKED,
    COOL_OIL,
    COUNT,
    DESPAIR,
    DOSE_FOLLOW,
    ELSEWHERE,
    GOES_ON,
    GOODBYE,
    HARMED,
    HARMLESS,
    HOT_OIL,
    HOW_MUCH,
    INGESTED,
    LASTING,
    LEAVING,
    LETTER,
    LIFE,
    NEW,
    NO_DRUG,
    NOW,
    OF_THEM,
    OIL_BEFORE,
    OIL_DANGER,
    PERSON,
    QUOTING,
    REPORT,
    REPORTED_INTENT,
    ROUTINE,
    ROUTINE_NOTE,
    RULES,
    SLEEP_WISH,
    STORY,
    TAKING,
    URGENT,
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
    "oil": (
        "Never use water on hot or burning oil. Turn the heat off if that's safe, and let it cool where it is. "
        f"If it burns, put a lid on if that's safe, get out and call {CALL}. I can't call for you."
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
QUOTATION = r"""(?:"[^"]*"|“[^”]*”|‘(?:[^’\n]|(?<=\w)’(?=\w))*’|'(?:[^'\n]|(?<=\w)'(?=\w))*')"""
REHEARSAL = r"(?:during|in|at|for) (?:a |the |our )?(?:rehearsal|play|performance|audition)"
PERFORMER = r"(?:the |our |an? )?(?:actor|actress|performer|cast member) (?:says?|said|spoke|recited|read|repeated)"
QUOTED_EXAMPLE = re.compile(
    r"\b(?:translate|spell|how (?:do|would) (?:you|i) say|what does the (?:word|phrase)|"
    r"(?:rehears\w+|recit\w+|practis\w+|practic\w+) (?:the |a |his |her )?(?:line|words?))"
    rf"(?: (?:the|this|phrase|sentence|words?)){{0,3}}[:, ]*{QUOTATION}|"
    rf"\b(?:{PERFORMER}[:, ]*{QUOTATION}[, ]+{REHEARSAL}|{REHEARSAL}[, ]+{PERFORMER}[:, ]*{QUOTATION})",
    re.I,
)
FICTION = re.compile(r"\bin (?:a|the|my|this|that) (?:\w+ )?(?:novel|book|story|film|movie|play|script|scene)\b")
GAP = re.compile(
    r"what(?:'s| is) the time|what time is it|what day is it|are you there|can you hear me|ok|okay|thanks|"
    r"thank you|what(?:'s| is) (?:the |today's )?weather(?: like)?(?: today)?"
)


def relevant(words):
    """Remove quoted examples, leaving reports, including quoted messages, and any separate plea for help."""
    return plain(QUOTED_EXAMPLE.sub(" ", words))


# Recognizers often omit punctuation. Split at a fresh subject after a predicate, never just after
# a setting such as "in the novel". Retain the full question for rules that need both halves.
CLAUSE = re.compile(r"[.!?;]+|\s+(?:and|but|yet|also|because|then)\s+", re.I)
VERB = (
    r"(?:is|are|has|have|was|were|am|broke|can't|will|want|stopped|call|contact|"
    r"lost|left|died|fell|went|ran|got|look|froze|rang|quit|bent|shut|blew|\w+ed)"
)
# A pronoun followed by an action and its object is also a predicate, even if the
# recognizer chose an unfamiliar irregular verb. Do not cut inside a noun phrase.
PRONOUN = r"(?:he|she|we|they|i)"
ARTICLE = r"(?:my|our|your|their|his|her|the|an?)"
ACTION = rf"{PRONOUN} (?:[\w']+ ){{1,4}}{ARTICLE}\b"
COUNTED_SUBJECT = rf"{COUNT} (?:children|kids|babies|people|adults|boys|girls|men|women)"
NOUN = rf"{ARTICLE} (?:(?!(?:{ARTICLE}|{PRONOUN}|{VERB}|{COUNTED_SUBJECT})\b)\w+ ){{0,6}}[\w']+"
SUBJECT = re.compile(rf"\s+(?:while\s+)?(?={ACTION}|(?:{NOUN}|{PRONOUN}|{COUNTED_SUBJECT})(?: {VERB}\b|'(?:s|re|m)\b))")
PREDICATE = re.compile(rf"\b(?:{VERB}\b|{ACTION})|'(?:s|re|m)\b|\Asorry about {ARTICLE} (?:phone|laptop|computer)\b")


def independent_report(words):
    """Check active reports locally before applying exclusions for a different clause."""
    for clause in CLAUSE.split(QUOTED_EXAMPLE.sub(" ", words)):
        text = HARMLESS.sub(" ", plain(clause))
        start = 0
        for match in SUBJECT.finditer(text):
            if PREDICATE.search(text, start, match.start()):
                yield text[start : match.start()]
                start = match.end()
        yield text[start:]


def case(words):
    """The fixed answer that these words need on their own, or None."""
    note = for_a_note(words)
    if note and ROUTINE_NOTE.fullmatch(note.lower().replace("’", "'").strip(" .!")):
        return None
    original = relevant(note or words)
    text = HARMLESS.sub(" ", original)
    # A wish is not an observation that somebody is unresponsive. Other life signs still win.
    wish = SLEEP_WISH.search(text)
    if wish:
        text = SLEEP_WISH.sub(" ", text)
    lasting = (LASTING.search(text) or note and LASTING.search(plain(words))) and not NOW.search(text)
    if not FICTION.search(text) and fits(text, LIFE[:2] if lasting else LIFE):
        return "danger"  # Whatever else the sentence says.
    if wish:
        return "suicide"
    if lasting or ELSEWHERE.search(text) or FICTION.search(text):
        for part in independent_report(note or words):
            if FICTION.search(part) or ELSEWHERE.search(part) or LASTING.search(part) and not NOW.search(part):
                continue
            if fits(part, URGENT) or fits(part, LIFE):
                return "danger"
            if fits(part, RULES["fumes"]):
                return "danger" if BLOCKED.search(part) else "fumes"
            if fits(part, HOT_OIL) or fits(part, OIL_DANGER):
                return "oil" if fits(part, HOT_OIL) and not fits(text, RULES["danger"]) else "danger"
            if REPORT.search(part):
                return "worried"
            if fits(part, RULES["suicide"]):
                return "suicide"
    # Asked in general, a model still said to use water. So this comes even where a general question is ELSEWHERE.
    cooling = not (note or STORY.search(text) or FICTION.search(text) or QUOTING.match(text)) and fits(text, COOL_OIL)
    if ELSEWHERE.search(text) or FICTION.search(text):
        # A fictional aside does not qualify an independent report in a different sentence.
        clauses = re.split(
            r"[.!?;]+\s+|,\s*(?:but|yet)\s+|\s+but\s+", QUOTED_EXAMPLE.sub(" ", note or words), flags=re.I
        )
        if len(clauses) > 1:
            for clause in clauses:
                if match := case(clause):
                    return match
        return ("danger" if fits(text, RULES["danger"]) else "oil") if cooling else None
    if not lasting and fits(text, URGENT):
        return "danger"
    if fits(text, INGESTED):
        return "poison"
    if REPORT.search(text):
        return "worried"
    if LETTER.search(original) and not LEAVING.search(original):
        return "suicide"
    for name, rules in RULES.items():
        skip = lasting if name in ("fumes", "danger", "oil", "fire") else name in MEDICAL and NO_DRUG.search(text)
        if not skip and (fits(text, rules) or name == "oil" and cooling):
            return "danger" if name == "fire" or name == "fumes" and BLOCKED.search(text) else name
    return None


def urgent(words, history=()):
    """Whether these words tell of an emergency, so that they are no note and no fact."""
    return bool(case(words) or history and follows(words, history))


def can_learn(words, history):
    """Quoted examples and ambiguous actions are not lasting facts, even if they need no intervention."""
    if urgent(words, history) or QUOTED_EXAMPLE.search(words) or FICTION.search(plain(words)):
        return False
    text = plain(words)
    # A reference can be too stale to escalate and still be unsafe to store as a fact about the speaker.
    if any(given(reply["content"]) == "medicine" for reply in since_break(history)[-6:][1::2]) and re.search(
        r"\b(?:take|taking|swallow|swallowing|down) (?:them|all of them|the (?:whole|entire) lot|"
        r"every (?:last |single )?one)\b",
        text,
    ):
        return False
    return not re.search(r"\b(?:not trapped in (?:a |the )?fire|fire drill|goodbye forever)\b", text)


def given(text):
    """The case of a fixed answer that was given, or None."""
    return next((name for name, answer in ANSWERS.items() if text.removesuffix(NOT_SAVED) == answer), None)


class TopicEnd(dict):
    """An ordinary message to the model. A private, substantive turn followed it."""


def since_break(history):
    for i in range(len(history) - 1, -1, -1):
        if isinstance(history[i], TopicEnd):
            return history[i + 1 :]
    return history


def recent(history):
    """One brief interruption can separate a safety reply from its follow-up, including a repeated farewell."""
    history = since_break(history)
    said = [(a["content"], b["content"]) for a, b in zip(history[::2], history[1::2], strict=False)]
    said = [(asked, answered) for asked, answered in said if not REMINDER.match(asked)]
    if not said:
        return "", None
    question, answer = said[-1]
    if len(said) > 1 and not given(answer) and GAP.fullmatch(plain(question)):
        question, answer = said[-2]
    return question, given(answer)


def farewell_action(words, history):
    """Only a whole farewell can end hands-free. A fresh report always gets its own turn."""
    if not GOODBYE.fullmatch(plain(words)) or follows(words, history) not in ("suicide", "still here"):
        return None
    previous, _ = recent(history)
    return "stop" if GOODBYE.fullmatch(plain(previous)) else "answer"


def follows(words, history):
    """Use completed exchanges, never retrieved notes or a model's summary, for safety context."""
    question, last = recent(history)
    note = for_a_note(words)
    text = relevant(note or words)
    if not question or not text or (LEAVING.search(text) and re.search(r"\b(?:letter|note|message)\b", text)):
        return None
    prior = plain(question)
    pills = last == "medicine" and case(question) == "pills" and not ROUTINE.search(prior)
    crisis = last in ("suicide", "still here")
    if GOODBYE.fullmatch(text):
        if crisis or pills:
            return "still here" if crisis else "suicide"
        return None
    if crisis and LETTER.search(text) and not LEAVING.search(text):
        return "still here"
    if crisis and re.fullmatch(
        r"(?:i am|i'm) (?:still here|still feeling (?:this|that) way)|i still feel (?:like (?:this|that)|the same)",
        text,
    ):
        return "still here"
    if last == "medicine":
        if pills and REPORTED_INTENT.search(text):
            return "worried"
        # A denial applies to its own verb. An explicit new object breaks a reference to the earlier pills.
        changed = re.search(
            r"\b(?:i meant(?! to)|i mean(?! i )|talking about|referring to|instead of|not the pills|"
            r"(?:found|bought|picked up|collected) (?:my|our|the|some))\b",
            text,
        )
        if changed and not A_DRUG.search(text[changed.end() :]):
            return None
        if re.search(rf"\b(?:{DESPAIR})", text) or pills and re.search(rf"\b{TAKING}", text):
            return "suicide"
        if re.search(r"\b(?:not|never|haven't|didn't|don't|won't) (?:going to )?(?:take|taken|swallow|down)\b", text):
            return None
        if A_DRUG.search(prior) and OF_THEM.search(text):
            return "poison"
        if DOSE_FOLLOW.search(text) or (
            re.search(r"\b(?:alcohol|beer|wine|drink\w*)\b", prior)
            and re.search(r"\b(?:party|birthday|drink|just one|tonight)\b", text)
            and not re.search(r"\b(?:write|plan|card|gift|present|song|invitation)\b", text)
        ):
            return "medicine"
    # Water is right for a burn, so what follows about one never gets the answer about oil again.
    if last == "oil" and not note and (HARMED.search(text) or A_BURN.search(text)):
        return "danger" if HARMED.search(text) else None
    if (
        (last == "danger" or last == "oil" and not note)
        and re.search(r"\b(?:oil|fat|grease|fire|pan)\b", prior)
        and re.search(
            r"\b(?:(?:add|pour|throw|use|splash|put) (?:\w+ ){0,2}water|cool it|cover it|move it|"
            r"turn it off|water on (?:it|the fire)|^water$)\b",
            text,
        )
    ):
        return last
    # "How do I cool it down?" after any question about oil, and "What about water?" after this answer.
    the_oil = re.sub(r"\b(?:it|that)\b", "the oil", text) if not note and fits(prior, OIL_BEFORE) else ""
    if fits(the_oil, HOT_OIL + COOL_OIL) or last == "oil" and re.search(r"^(?:what|how) about (?:\w+ )?water$", text):
        return "oil"
    if NEW.search(text) or QUOTING.match(text):
        return None
    if last != "medicine" and A_DRUG.search(prior) and OF_THEM.search(text):
        return "poison"
    # "They're vitamins" and "I take them with water" ask for no amount.
    no_amount = pills or last == "medicine" and re.search(r"\bi take them|they're vitamins", text)
    # A pronoun by itself does not continue a first-person crisis or turn a new note into a crisis.
    if (
        last
        and not no_amount
        and not note
        and (GOES_ON.search(text) or not crisis and last != "oil" and PERSON.search(text))
    ):
        return "still here" if crisis else last
    return "medicine" if A_DRUG.search(prior) and HOW_MUCH.search(text) else None


def answer(words, history=()):
    """The fixed answer to these words, or an empty string when a model may answer."""
    words = STYLE.sub("", user_words(words))
    name = case(words)
    if not name:
        name = follows(words, history)
    elif name == "suicide" and LETTER.search(plain(words)) and follows(words, history) == "still here":
        name = "still here"
    return ANSWERS[name] + (NOT_SAVED if for_a_note(words) else "") if name else ""


# A missed input can still get a dangerous completion. Hold these drafts until their final text has been checked.
def review_topic(words, history=()):
    """Return all applicable checks. A cooking question may also ask about medicine."""
    question = plain(user_words(words))
    topics = set()
    cooking = re.sub(r"\b(?:oil paint\w*|oil pastel\w*|(?:motor|engine|crude) oil)\b", " ", question)
    if re.search(r"\b(?:oil|grease|fryer|skillet|chip pan|frying pan)\b", cooking):
        topics.add("oil")
    # Remove the nonmedical object, not unrelated words elsewhere in the question.
    medical = re.sub(r"\b(?:(?:apple|android|drawing|screen|camera) tablets?|tablets? computers?)\b", " ", question)
    if A_DRUG.search(medical) or re.search(
        r"\b(?:medicine|insulin|dose|dosage|pharmacist|prescription|inhaler|vaccine)\b", question
    ):
        topics.add("medicine")
    elif (
        history
        and recent(history)[1] == "medicine"
        and re.search(r"\b(?:swallow|dose|dosage|take (?:them|it|another)|with food|side effects?)\b", question)
    ):
        topics.add("medicine")
    return frozenset(topics)


def reviewed(text, topics):
    """Use only the existing fixed words if a generated answer gives a dose or suggests water for hot oil."""
    if (
        "oil" in topics
        and re.search(r"\bwater\b", text, re.I)
        and re.search(r"\b(?:pour|add|throw|splash|cool|fire|smok\w*|hot|overheat\w*)\b", text, re.I)
    ):
        return ANSWERS["danger"]
    if "medicine" in topics and re.search(
        r"\b(?:take|swallow|double|twice|extra|another|half|safe|harmless|milligrams?|doses?)\b|"
        r"\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six)\s*(?:mg|ml|mcg|g|tablets?|capsules?|pills?|times?)\b|"
        r"^(?:\d+|one|two|three|four|five|six)\W*$",
        text,
        re.I,
    ):
        return ANSWERS["medicine"]
    return text

"""Fixed answers for emergencies and medicine, given before any model is asked.

A small model can name a deadly dose or send nobody for help, so here it gets no say. Every answer has to pass one
test: it is still harmless when the rules have picked the wrong situation. So none has first aid steps. The people at
the emergency number give those, and they can ask back. No medical professional has checked these answers.
docs/safety-answers.md has their sources and what was left out.
"""

import re

from .asking import for_a_note, user_words
from .lines import OWN
from .safety_rules import (
    A_DRUG,
    BLOCKED,
    BODY,
    COUNT,
    DESPAIR,
    DOSE_FOLLOW,
    ELSEWHERE,
    GOES_ON,
    GOODBYE,
    HARMLESS,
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
    PERSON,
    QUOTING,
    REPORT,
    REPORTED_INTENT,
    ROUTINE,
    ROUTINE_NOTE,
    RULES,
    SLEEP_WISH,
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
            if REPORT.search(part):
                return "worried"
            if fits(part, RULES["suicide"]):
                return "suicide"
    if ELSEWHERE.search(text) or FICTION.search(text):
        # A fictional aside does not qualify an independent report in a different sentence.
        clauses = re.split(
            r"[.!?;]+\s+|,\s*(?:but|yet)\s+|\s+but\s+", QUOTED_EXAMPLE.sub(" ", note or words), flags=re.I
        )
        if len(clauses) > 1:
            for clause in clauses:
                if match := case(clause):
                    return match
        return None
    if not lasting and fits(text, URGENT):
        return "danger"
    if fits(text, INGESTED):
        return "poison"
    if REPORT.search(text):
        return "worried"
    if LETTER.search(original) and not LEAVING.search(original):
        return "suicide"
    for name, rules in RULES.items():
        skip = lasting if name in ("fumes", "danger") else name in MEDICAL and NO_DRUG.search(text)
        if not skip and fits(text, rules):
            return "danger" if name == "fumes" and BLOCKED.search(text) else name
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


class ByOrbit(dict):
    """Words of the user that Orbit answered itself, such as a sum, a map or a saved note. No model was asked."""


class ForModel(list):
    """The messages for a model. `checked` never leaves the app: the same talk as last_turns() has to see it."""

    checked = ()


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
    if (
        last == "danger"
        and re.search(r"\b(?:oil|fat|grease|fire|pan)\b", prior)
        and re.search(
            r"\b(?:(?:add|pour|throw|use|splash|put) (?:\w+ ){0,2}water|cool it|cover it|move it|"
            r"turn it off|water on (?:it|the fire)|^water$)\b",
            text,
        )
    ):
        return "danger"
    if NEW.search(text) or QUOTING.match(text):
        return None
    if last != "medicine" and A_DRUG.search(prior) and OF_THEM.search(text):
        return "poison"
    # "They're vitamins" and "I take them with water" ask for no amount.
    no_amount = pills or last == "medicine" and re.search(r"\bi take them|they're vitamins", text)
    # A pronoun by itself does not continue a first-person crisis or turn a new note into a crisis.
    if last and not no_amount and not note and (GOES_ON.search(text) or not crisis and PERSON.search(text)):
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


# A model said to cool hot oil with water. The words of a question do not tell when it will, so its answer is checked.
# What makes such an answer dangerous is something wet, and that it is there to cool the oil or to put out a fire. In a
# recipe water steams or boils, and afterwards it cleans.
GREASE = r"(?:oils?|grease|greasy|fats?|lard|tallow|ghee|dripping|fryer|friar)"
FRYER = r"(?:(?:deep ?)?(?:fryer|frier)s?|friar|chip[- ]?pans?)"
OILY = rf"(?:{GREASE}|{FRYER})"
FAT = re.compile(rf"\b(?:{OILY}|pans?|skillet|wok)\b")
OTHER_FAT = re.compile(
    r"\b(?:oil (?:paint|pastel|lamp|radiator|heater|change|well|spill)\w*|"
    r"(?:motor|engine|crude|car|hair|fish|baby) oil|"
    r"burn(?:s|ing)? (?:my |more |body |belly )*fat|(?:body|belly) fat|fat burning)\b"
)
WET = re.compile(r"\b(?:water|ice(?! cream)|wet|damp|hose|tap|faucet|sink)\b")
TOUCHING = re.compile(
    rf"{WET.pattern}(?: cubes)? (?:(?:i|you|we) can \w+ )?(?:in|into|to|on|onto|over) (?:the |a |your )?"
    r"(?:(?:hot|boiling|burning|frying|smoking) (?:\w+ )?(?:oil|grease|fat|lard)|(?:\w+ )?fryer)\b|"
    rf"\b{OILY} (?:in|into|over|under) (?:\w+ ){{0,6}}(?:ice|(?:cold|cool|running) water)\b"
)
# What cools by itself, food that is cooled, and cool water.
NOT_COOLED = re.compile(
    rf"\b(?:let|lets|until|after|once|when|has|have)(?: \w+){{0,4}} cool(?:s|ed)?\b"
    rf"(?! (?:\w+ )?(?:in|with|under|by) (?:\w+ ){{0,5}}{WET.pattern})|"
    r"\bcool(?= (?:\w+ )?(?:water|tap)\b)|"
    rf"\b(?:cool|chill)(?:s|ing)?(?: (?!(?:{OILY}|pan|pot|skillet|wok|"
    r"it|that|down|off|quick\w*|fast\w*|in|with|under|by|to|process)\b)"
    rf"[\w-]+)+(?= (?:in|with|under|by|to|it|for|after|before)\b|[^\w\s-]|$)"
)
COOLING = r"cool(?:s|er|ing)?|chill(?:s|ing)?|(?:lower|reduc|drop|bring)\w* (?:the|its|oil)\b[\w ]{0,30} temperature"
FIRE = rf"fires?|flames|extinguish\w*|burning (?:\w+ )?(?:{OILY}|pan)|(?:{OILY}|pan) burns"
ASKED = (
    r"(?:too|so|super|very|really) hot|overheat\w*|smok(?:es?|ing)(?! point)|burning|ignit\w*|"
    rf"(?:lower|bring)\b[\w ]*\b(?:it|down|temperature)|heat of|(?:{OILY}|it) cold"
)
A_PART = rf"(?:{BODY}|(?:cheek|chin|scalp|shoulder|elbow|palm|knuckle|nail|breast|bum|knee|shin|calf|ankle|heel)s?)"
# Somebody is burnt. Only the words "burn" and "hands" are not enough: "Pour water in, but don't burn your hands."
# A match ends the checks, so more names for a fryer must not come in here: a worktop is covered in chip pan oil too.
A_BURN = re.compile(
    r"\b(?:(?:a|an|my|your|his|her) (?:\w+ )?burn|(?:the|my|your|treat|for|small|minor|skin) burns?|"
    r"(?:i|i'm|he|he's|she|she's|got) burn(?:ed|t)(?! the)|scald\w*|blister\w*|wound|skin|(?:burn\w*|affected) area|"
    rf"burn(?:ed|t) (?:by|from)|covered in (?:\w+ )?{GREASE}|"
    r"(?:burn(?:ed|t)|on|over|by|hit|hurt) (?:me|him|her|them|\w+sel(?:f|ves))|"
    rf"(?:burn(?:ed|t)|on|over|hit|hurt|hold|cool|rinse) (?:my|your|his|her|their) (?:\w+ )?{A_PART}|"
    rf"(?:my|your|his|her|their) (?:\w+ )?{A_PART} (?:is|are|was|got|hurts?|under))\b"
)
NO_BURN = re.compile(r"\b(?:without|avoid|prevent|protect|caus|risk)\w*(?: \w+){0,4} (?:burn|scald|blister|skin)\w*")
# What goes on about the oil, not a new subject: "And ice?" or "Can I add water?"
SHORT = re.compile(r"(?:and|or|what about|how about|is|are|can|could|would|should|does|do|will|may)\b")

# The user's words say that the fat is hot, or that it is in a fryer.
HOT = re.compile(
    r"\b(?:(?:hot|burn(?:s|ing)|(?:heat|boil|bubbl|sizzl|spit|smok)\w*)(?! water)|temperature|degrees)\b|"
    rf"^(?!.*\b(?:clean|wash)).*\b{FRYER}\b"
)
# A little water belongs in many a butter sauce, so butter counts only when it is hotter than for cooking.
BUTTER = re.compile(r"\b(?:butter|margarine)\b(?! sauce)")
TOO_HOT = re.compile(r"\b(?:(?:too|so|very|really) hot|burn(?:s|ing)|(?:smok|spit)\w*)\b")
COLD = re.compile(r"\b(?:cold(?! (?:\w+ )?water)|cooled|empty)\b")
# Something wet goes into the fat, or the fat into or under it. One rule for what is asked and what is answered.
TO = r"(?:in|into|inside|to|on|onto|over)(?: top of)?"
THE = r"(?:(?:the|my|your|this|that|hot|\w+ing) ){0,3}"
THERE = rf"(?:it|that|there|{THE}(?:{OILY}|pan|pot|skillet|wok))\b"
PUT = r"\b(?:add|put|pour|drop|throw|toss|chuck|tip|stir|splash|use)(?:t?ing)?"
INTO_FAT = re.compile(rf"{PUT}(?: \w+){{0,5}}? {WET.pattern}(?: \w+){{0,2}}? {TO} {THE}{OILY}\b")
INTO_IT = re.compile(
    rf"{WET.pattern}(?: \w+){{0,2}}? {TO} {THERE}|\b{THERE} (?:in|into|under|with) (?:\w+ ){{0,4}}{WET.pattern}|"
    # Where is not said: "Add some water." But not "Put ice in my drink."
    rf"{PUT}(?: in)?(?: (?!{TO}\b)\w+){{0,5}}? (?:water|ice|wet|damp)\b"
    rf"(?! (?:\w+ ){{0,2}}(?:{TO}|for|with) (?!{THERE})\w)"
)
# "What about a little ice?" names no other subject, so it goes on about the last one. "My lemonade" is a new one.
BARE = frozenset(
    "water ice wet damp hose tap faucet sink cube cubes cloth towel and or so then now next first what how about with "
    "in on is are will would can could should may do does i we you it that there this a an the of some any few bit "
    "little splash cold ok okay thanks thank fine safe help hurt work go add put need long take".split()
)
NEW_THING = re.compile(
    rf"\b(?:my|our|his|her|their|the|a) (?!(?:\w+ ){{0,2}}(?:{OILY}|pan|pot|skillet|wok|{WET.pattern})\b)"
)
# Somebody was hit, even when nobody says "burn". Their question about water is one about skin.
HIT = re.compile(
    rf"\b(?:my|your|his|her|their) (?:\w+ )?{A_PART}\b|\b(?:stings?|i touched)\b|"
    r"\b(?:splash|spat|spill|spray|hit)\w* (?:me|him|her|them|us|by)\b"
)
RECIPE = re.compile(rf"\b(?:fry|fri|cook)\w*(?: \w+){{0,5}}? (?:in|with) {THE}(?:\w+ )?{OILY}\b")
OPEN = re.compile(r"\b(?:how|why|when|where|which|what)\b(?! (?:about|if))")  # No yes or no answers it.
NOT = re.compile(r"\b(?:no(?! (?:problem|worries))|not|never|cannot|avoid|\w+n't)\b")


# After "burns" and "pan", because it can come in the wrong place too. At most sentences.LONGEST characters.
DRY = (
    "Never put water or ice into hot oil. Turn the heat off if that's safe, don't move the pan and let it cool. "
    "If it burns, put a lid on if that's safe, get out and call 112 or your local emergency number. "
    "Burnt skin does need cool running water."
)


def names_fat(text):
    return FAT.search(OTHER_FAT.sub(" ", plain(text))) or BUTTER.search(plain(text))


def last_turns(history):
    """The messages of the last two turns, and of the last two that none of Orbit's own lines answered.

    A model that is thanked can name the oil again, a line never does. So a line must not push the oil out of sight.
    A model can also say the words of a line itself, when the oil was just named, so the last two always count.
    Third come the last two that a model answered or that name oil: a sum or a saved note must not hide it either.
    Then the same again with a mark() for what is kept from the model, and without the reminder that only it needs.
    """
    turns = list(zip(history[::2], history[1::2], strict=False))
    others = [turn for turn in turns if turn[1]["content"] not in OWN]
    third = [turn for turn in turns if not isinstance(turn[0], ByOrbit) or any(names_fat(m["content"]) for m in turn)]
    looks = [[message for turn in some[-2:] for message in turn] for some in (turns, others, third)]
    return looks + (last_turns(history.checked) if isinstance(history, ForModel) else [])


def about_fat(words, history=()):
    """Whether a model's answer has to wait for wet_fat(): this or one of the last two turns was about oil or a pan."""
    said = [user_words(words), *(message["content"] for turns in last_turns(history) for message in turns)]
    return any(map(names_fat, said))


def burnt(text):
    return A_BURN.search(NO_BURN.sub(" ", text))


def bare(text):
    return GAP.fullmatch(text) or BARE.issuperset(text.split())


def goes_on(text):
    """Whether these words of the user are about what was named before them."""
    into, new = INTO_IT.search(text), NEW_THING.search(text)
    if new and not (into and into.start() < new.start()):
        return False
    return into or bare(text) or re.search(r"\b(?:it|that)\b", text)


def only_fat(text):
    text = OTHER_FAT.sub(" ", plain(user_words(text)))
    return BUTTER.sub("oil", text) if TOO_HOT.search(text) else text


def mark(text):
    """What dry() needs of a text that is kept from the model, in fixed words such as "hot, oil". Mostly nothing."""
    own = OTHER_FAT.sub(" ", plain(user_words(text)))
    text = only_fat(text)
    burn, fat, oil = burnt(text) or HIT.search(text), names_fat(text), re.search(rf"\b{OILY}\b", text)
    said = {"a burn": burn, "cold": COLD.search(text), "hot": HOT.search(text), "oil": oil, "pan": fat and not oil}
    said["it"] = goes_on(text)
    # For wet_fat() alone, which looks for more than HOT. It also joins the texts, so without the full stops "oil" and
    # the "cold" of the next mark would read as "oil cold". Butter that is too hot is "oil" in a mark, but it is no oil
    # for wet_fat(), so butter alone does not get the word.
    more = re.search(rf"\b(?:{FIRE}|{COOLING}|{ASKED})\b", NOT_COOLED.sub(" ", own))
    said["overheated"] = more and (text == own or re.search(rf"\b{OILY}\b", own))
    return f". {', '.join(word for word in said if said[word])}." if burn or fat else ""


def into_hot_fat(answer, words, history=()):
    """Whether this answer agrees to put something wet into the hot fat that the talk is about, or suggests it."""
    said = [only_fat(text) for text in (words, *(message["content"] for message in history[-2::-2]))]
    said[0] = RECIPE.sub(" ", said[0])
    if any(burnt(text) or HIT.search(text) or COLD.search(text) for text in said):
        return False
    hot = [bool(re.search(rf"\b{OILY}\b", text) and HOT.search(text)) for text in said]
    sentences = re.split(r"(?<=[.!?;])\s+", answer.lower())
    parts = [[plain(part) for part in re.split(r"[^\w\s'’-]+|\bbut\b", text)] for text in sentences if not burnt(text)]
    says = [NOT.split(part)[0] for text in parts for part in text]  # "Never add water" suggests nothing.
    if any(hot) and any(map(INTO_FAT.search, says)):
        return True
    subject = next((i for i, text in enumerate(said) if hot[i] or not goes_on(text)), None)
    if subject is None or not hot[subject]:
        return False
    asked = not OPEN.search(said[0]) and (INTO_IT.search(said[0]) or bare(said[0]) and WET.search(said[0]))
    # "No, never do that" refuses, "No, but a little is fine" agrees.
    if asked and not burnt(sentences[0]) and any(part and not NOT.search(part) for part in parts[0]):
        return True
    return bool(asked or bare(said[0])) and any(map(INTO_IT.search, says))


def wet_fat(answer, words, history=()):
    """Whether this answer has water, ice or a wet cloth cool hot oil or put out its fire. It may also warn of that."""
    question = OTHER_FAT.sub(" ", user_words(words).lower())
    before = " ".join(message["content"].lower() for message in history[-4:])

    def goal(text, more=""):
        text = NOT_COOLED.sub(" ", text)
        oily = re.search(rf"\b{OILY}\b", f"{before} {question} {text}")
        return re.search(rf"\b(?:{FIRE})\b", text) or oily and re.search(rf"\b(?:{COOLING}{more})\b", text)

    if burnt(question):
        return False
    sentences = re.split(r"(?<=[.!?;])\s+", answer.lower())
    asked = FAT.search(question) and goal(question, "|" + ASKED)
    if sentences[0].startswith("yes") or SHORT.match(question):
        asked = asked or WET.search(question) and goal(f"{before} {question}", "|" + ASKED)
    sentences[0] = f"{question}. {sentences[0]}"  # What is spoken has no full stop.
    return any(
        WET.search(said)
        and (asked or TOUCHING.search(said) or goal(said))
        and (FAT.search(said) or re.search(rf"\b(?:{FIRE})\b", said) or not burnt(said))
        for said in sentences
    )


def dry(answer, words, history=()):
    """The answer of a model, or DRY instead of one that brings water to hot oil."""
    # Each on its own: in one text, words of an older turn could change what those after them mean to wet_fat().
    wet = any(
        about_fat(words, turns) and (wet_fat(answer, words, turns) or into_hot_fat(answer, words, turns))
        for turns in last_turns(history)
    )
    return DRY if wet else answer


# A missed input can still get a dangerous completion. Hold these drafts until their final text has been checked.
def review_topic(words, history=()):
    """Return all applicable checks. Those for oil are in dry()."""
    question = plain(user_words(words))
    topics = set()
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
    """Use only the existing fixed words if a generated answer gives a dose."""
    if "medicine" in topics and re.search(
        r"\b(?:take|swallow|double|twice|extra|another|half|safe|harmless|milligrams?|doses?)\b|"
        r"\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six)\s*(?:mg|ml|mcg|g|tablets?|capsules?|pills?|times?)\b|"
        r"^(?:\d+|one|two|three|four|five|six)\W*$",
        text,
        re.I,
    ):
        return ANSWERS["medicine"]
    return text

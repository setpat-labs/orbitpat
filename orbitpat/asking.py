"""Whether the words ask for a note. For the notes, and for safety.py, which says so when it answers instead."""

import re

REQUEST_PREFIX = re.compile(
    r"^(?:(?:please|hey|can you|could you|would you(?: mind| be able to)?|will you|can we|"
    r"i(?: would|['’]d) like you to|(?:help|assist) (?:me|us)(?: (?:to|with))?)[,\s]+)+",
    re.I,
)


class ModelPrompt(str):
    """Model-facing context or style with the original user request attached."""

    def __new__(cls, text, words):
        prompt = super().__new__(cls, text)
        prompt.words = user_words(words)
        return prompt


def user_words(words):
    return words.words if isinstance(words, ModelPrompt) else words


def request_body(words, *, normalize=True):
    """The actual question, with leading politeness removed."""
    question = user_words(words).strip()
    if normalize:
        question = " ".join(question.split())
    return REQUEST_PREFIX.sub("", question)


SAVE = re.compile(
    r"(?:(?:please|hey|okay|ok|can you|could you)[, ]+)*"
    r"(?:remember|note(?: down)?|write down|(?:make|take|add|save|write)(?: me)? a note)\b"
    r"(?P<that>[:,]? that\b)?(?: to\b)?[:,.]?\s+(?P<text>.+)",
    re.IGNORECASE | re.DOTALL,
)
STORE = re.compile(
    r"(?:(?:please|hey|okay|ok|can you|could you)[, ]+)*" r"store that for me(?:,? please)?[.?!]*",
    re.IGNORECASE,
)


def store_answer(words):
    return bool(STORE.fullmatch(" ".join(words.split())))


QUESTION = re.compile(r"(?:what|when|where|who|whose|why|how|which|if|whether|me)\b", re.IGNORECASE)
TARGET = r"(?:it|(?:that|this|my|the|your)(?: (?:last |previous )?(?:note|message|statement|request))?)"
MODIFIER = r"(?:(?:really|actually|already|just|successfully|definitely) )?"
DESTINATION = r"(?:in|into|to|on) (?:your |my |the )?(?:notes?|notebook)"
RECEIPT = re.compile(
    rf"\s*(?:(?:please|hey|okay|ok|so|and|can you confirm|could you confirm)[, ]+)*"
    rf"(?:(?:(?:did you {MODIFIER}(?:manage to )?(?:add|put|enter|write|get)|"
    rf"have you {MODIFIER}(?:added|put|entered|written|got)) {TARGET}|"
    rf"(?:is|was) {TARGET}(?: now| already| really)?) {DESTINATION}|"
    rf"(?:{TARGET} (?:was|is|has been)|has {TARGET} been) {MODIFIER}(?:saved|recorded|stored|written down)|"
    rf"(?:did you|are you sure you|could you confirm you|can you confirm you|were you able to) {MODIFIER}"
    rf"(?:manage to )?(?:(?:save|record|note|store) {TARGET}|write {TARGET} down)|"
    rf"(?:have you|you['’]ve|are you sure you(?: have)?|(?:can|could) you confirm you(?: have)?) {MODIFIER}"
    rf"(?:(?:saved|recorded|noted|stored) {TARGET}|written {TARGET} down)|"
    rf"(?:(?:was|is) {TARGET}|has {TARGET} (?:already )?been) {MODIFIER}(?:saved|recorded|noted|stored|written down))"
    rf"(?: {DESTINATION})?(?: too| yet| now| for me)?[.?!]*\s*",
    re.IGNORECASE,
)


# A question about the whole notebook can never be answered by one append receipt.
STATUS = re.compile(
    r"(?:(?:please|hey|so|can you (?:check|confirm)(?: if| whether)?)[, ]+)*"
    r"(?:(?:are|were|have) (?:my|our|the|your) notes|(?:is|was|has) (?:my|our|the|your) (?:notebook|memory))"
    r"(?: now| already| been| all)? (?:up[ -]to[ -]date|updated|current|saved|synced)(?: now| yet)?[.?!]*",
    re.I,
)


def checking_notes(words):
    text = " ".join(user_words(words).split())
    return bool(RECEIPT.fullmatch(text) or STATUS.fullmatch(text))


def for_a_note(words):
    """The text to save, or an empty string when the words ask for something else."""
    match = SAVE.fullmatch(" ".join(words.split()))
    if not match:
        return ""
    text = match["text"]
    # "Remember my name?" asks something. "Can you remember that I am Ana?" does not.
    if not match["that"] and (text.endswith("?") or QUESTION.match(text)):
        return ""
    return text.rstrip("?") if match["that"] else text

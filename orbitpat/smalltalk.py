"""Which of Orbit's own lines answers a whole sentence. Anything more in the sentence is for the model."""

import re

from . import safety
from .asking import user_words
from .lines import JOKES, LINES, NOT_NOW, STEPS

ASK = r"(?:(?:can|could|would|will) you )?(?:please )?"
QUESTIONS = {
    "how are you": r"how(?: are|re) you(?: doing)?(?: today)?|how(?:s| is) it going|how have you been",
    "good morning": r"good morning",
    "thanks": r"(?:thanks|thank you)(?: (?:a lot|so much|very much))?",
    "goodbye": r"good ?bye|bye(?: bye)?|see you(?: later| soon| tomorrow)?|good ?night",
    "who are you": r"who(?: are|re) you|what(?:s| is) your name",
    "real person": r"are you (?:a )?(?:real(?: person| human)?|human|person)",
    "smarter than me": r"are you smarter than (?:me|i am)",
    "toaster": r"are you smarter than (?:my|a|the) toaster",
    "favourite game": r"what(?:s| is) your favou?rite game",
    "love": r"do you love me",
    "song": rf"{ASK}sing(?: me)? (?:a song|something)(?: for me)?",
    "stupid": r"(?:youre|you are|your) (?:(?:so|very|really) )?(?:stupid|dumb)",
    "joke": rf"{ASK}(?:tell(?: me)? (?:a|another)(?: funny)? joke|tell me something funny|say something funny|"
    r"make me laugh)|do you know (?:a|any)(?: good)? jokes?",
}
MORE = r"(?:tell me )?(?:another(?: one)?|one more)"  # Only right after a joke.
# What can stand around a question without adding to it.
AROUND = re.compile(r"^(?:(?:hey|hi|hello|ok|okay|so|oh|well|um|uh|orbit) )+|(?: (?:please|orbit))+$")


# Orbit sent them to help, in a model's words. About what Orbit said, never about what the user said.
HELP = re.compile(
    r"\bemergency (?:phone )?number\b|\bhelpline\b|"
    r"\b(?:crisis|suicide)(?: prevention| support)? (?:line|hot ?line|lifeline|text line)\b|"
    r"\b(?:call|dial|ring|phone|text|contact|go to|get to)\b[^.!?]{0,40}?"
    r"(?:\b(?:112|911|988|999)\b|\bemergency (?:services|room|department)\b|\bambulance\b|\bnearest hospital\b)|"
    r"\b(?:seek|get) (?:immediate|urgent|emergency)(?: medical| professional)? (?:help|attention|care|assistance)\b|"
    r"\b(?:seek|get) (?:medical|professional) (?:help|attention|care) (?:immediately|right away|now)\b",
    re.IGNORECASE,
)


def _plain(words):
    # Without apostrophes, which a recogniser writes or leaves out.
    text = re.sub(r"[^a-z0-9 ]", " ", re.sub("['’]", "", words.lower()))
    text = " ".join(AROUND.sub("", " ".join(text.split())).split())
    for group in (r"(\w+)", r"(\w+ \w+)"):  # A recogniser can write a word or two again.
        text = re.sub(rf"\b{group}(?: \1\b)+", r"\1", text)
    return text


def _said(history):
    return [message["content"] for message in history if message.get("role") == "assistant"]


def _fixed(text):
    return safety.given(text) or text == safety.DRY


def match(words, history=()):
    """The question that all of these words ask, or None."""
    text = _plain(user_words(words))
    said = _said(history)
    if said and said[-1] in JOKES and re.fullmatch(MORE, text):
        return "joke"
    return next((name for name, wording in QUESTIONS.items() if re.fullmatch(wording, text)), None)


def answer(words, history, step, joke, lately=()):
    """Orbit's own line for these words, or an empty string when a model has to answer.

    `joke` is the number of the joke that is next, if the conversation holds none to go on from. `lately` is
    what the window answered last, which a tab change takes out of `history`.
    safety.answer() comes before this, see agent.Hermes.known().
    """
    name = match(words, history)
    if not name:
        return ""
    said = _said(history)
    # NOT_NOW does not count, or asking for a joke often enough would bring one.
    recent = (*[text for text in said if text != NOT_NOW][-3:], *lately)
    # Right after a fixed emergency, medicine, crisis or hot-oil answer, nothing light. The same when a model, in its
    # own words, sent the user to help.
    fixed = any(_fixed(text) for text in recent)
    helped = any(HELP.search(text) and not _fixed(text) for text in recent)
    if name == "joke":
        if fixed or helped:
            return NOT_NOW
        told = next((JOKES.index(text) + 1 for text in reversed(said) if text in JOKES), joke)
        return JOKES[told % len(JOKES)]
    if helped:
        return ""  # The model goes on answering, as if Orbit had no lines.
    if fixed:
        step = "serious"
    return LINES[name][STEPS.index(step)]

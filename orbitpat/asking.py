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
QUESTION = re.compile(r"(?:what|when|where|who|whose|why|how|which|if|whether|me)\b", re.IGNORECASE)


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

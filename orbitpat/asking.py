"""Whether the words ask for a note. For the notes, and for safety.py, which says so when it answers instead."""

import re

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

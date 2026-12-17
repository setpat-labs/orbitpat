"""Decides when a question is looked up, and with which words. Local rules only."""

import re

ASKED = (
    r"(?:please )?(?:can you |could you )?(?:look (?:it|that|this) up|look up|search wikipedia(?: for)?|"
    r"(?:check|ask) wikipedia(?: for| about)?|(?:according to|on|in|from) wikipedia)(?: please)?"
)
FACT = (
    r"(?:who|whose|when|where|which) |what(?:'s| is| are| was| were| does| do| did) |"
    r"what (?:year|city|country|language|colou?r|kind|type) |"
    r"how (?:many|much|tall|far|old|long|big|high|deep|fast|heavy|large|hot|cold) |"
    r"(?:tell me about|define|capital of) "
)
# About the speaker, the chat or this moment, or a sum. An encyclopedia cannot help.
PERSONAL = (
    r"i|i'm|me|my|mine|we|our|you|your|yours|it|this|these|those|they|them|he|she|his|her|"
    r"(?:is|was|are|about|did|does) that|today|tonight|tomorrow|yesterday|weather|the time$|"
    r"plus|minus|times|divided by|percent of"
)


def plain(words):
    """Without punctuation. Capitals stay, because they show which words are names."""
    words = re.sub(r"\bU\.?S\.?(?:A\b\.?)?(?!\w)", "United States", words)
    return " ".join(re.sub(r"[^\w' -]", " ", words.replace("’", "'")).split())


def for_model(words):
    """Turns "Look up Mars" into a question. The search is done by then, and a model would say that it cannot search."""
    subject = re.sub(rf"^{ASKED} (?=\w)", "", words.strip(), flags=re.I)
    return words if subject == words.strip() else f"Tell me about {subject}"


def search_words(words, history=()):
    """What to search for, or None when Wikipedia is not needed.

    "Look it up" always searches. Said on its own, it means the question before it.
    """
    text = plain(words)
    rest = " ".join(re.sub(rf"\b{ASKED}(?!\w)", " ", text, flags=re.I).split())
    if rest != text:
        if rest:
            return rest
        earlier = [turn["content"] for turn in history if turn["role"] == "user"]
        return plain(earlier[-1]) if earlier else None
    if not re.match(FACT, text, re.I):
        return None
    subject = re.sub(r"^tell me about ", "", text, flags=re.I)
    if re.search(rf"\b(?:{PERSONAL})(?!\w)", subject, re.I) or re.search(r"\d\s*[-+*/×÷]\s*\d", words):
        return None
    return subject

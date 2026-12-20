"""Decides when a question is looked up, and with which words. Local rules only."""

import re

from ..context import own_people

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
    r"plus|minus|times|divided by|percent of|which one|the (?:first|second|last|other) one"
)
# Stands for what the exchange before was about: "And how tall is it?"
THEIRS = r"his|her|its|their"
MEANT = rf"it|he|she|him|they|them|there|{THEIRS}"
LINK = r"^(?:(?:and|but|so|okay|ok|then|um|uh) )+"
NAME = r"(?:[A-Z][\w'-]*\.?(?: (?:of|the|de|van|von|da) (?=[A-Z]))? ?)+"
SMALL = (
    "The|A|An|It|He|She|They|In|On|At|There|This|That|These|Those|Its|His|Her|Yes|No|I|You|We|"
    "What|Who|When|Where|How|Which|Why|Is|Are|Do|Does|Did|Tell|Most|About"
)


def plain(words):
    """Without punctuation. Capitals stay, because they show which words are names."""
    words = re.sub(r"\bU\.?S\.?(?:A\b\.?)?(?!\w)", "United States", words)
    return " ".join(re.sub(r"[^\w' -]", " ", words.replace("’", "'")).split())


def for_model(words):
    """Turns "Look up Mars" into a question. The search is done by then, and a model would say that it cannot search."""
    subject = re.sub(rf"^{ASKED} (?=\w)", "", words.strip(), flags=re.I)
    return words if subject == words.strip() else f"Tell me about {subject}"


def names(text):
    """Runs of words with capitals, such as "J. R. R. Tolkien".

    Every sentence begins with a capital. A lone word there is a name only if it does something: "Ottawa is".
    """
    found = []
    for match in re.finditer(NAME, text.replace("’", "'")):
        name = re.sub(rf"^(?:(?:{SMALL}) )+", "", match[0].strip() + " ").strip()
        first = not match.start() or text[: match.start()].rstrip()[-1:] in (".", "!", "?")
        if first and " " not in name and not re.match(r"(?:is|was|has|had|\w+ed)\b|\W*$", text[match.end() :]):
            continue
        if len(name) > 2 and not re.fullmatch(SMALL, name):
            found.append(name if re.search(r"\b[A-Z]\.$", name) else name.rstrip("."))
    return found


def subject_before(history, word):
    """What "it", "he" or "there" means after the last exchange, or None."""
    if len(history) < 2:
        return None
    question, answer = history[-2]["content"], history[-1]["content"]
    # "I'm meeting Paris tomorrow. Where does she live?" is about somebody the user knows.
    if word not in ("it", "its", "there") and re.search(r"\b(?:I|[Mm]y|[Ww]e|[Oo]ur)\b", question):
        if not question.endswith("?") and not re.match(FACT, question, re.I):
            return None
    asked = names(question)
    said = names(answer)
    # The one that the answer begins with, or else the one that it adds: "The capital of Canada is Ottawa."
    new = [name for name in said if answer.startswith(name) or name.lower() not in question.lower()]
    # "Who wrote The Hobbit?" makes a person of the new name, and "it" is still the book.
    if word in ("it", "its") and re.match(r"who", question, re.I):
        new = []
    return new[0] if new else asked[-1] if asked else None


def complete(text, history):
    """ "And how tall is it?" as a question that can be looked up: "how tall is Mount Everest"."""
    text = re.sub(LINK, "", text, flags=re.I)
    found = re.search(rf"\b({MEANT})\b", text, re.I)
    if not found or not re.match(FACT, text, re.I):
        return text
    subject = subject_before(history, found[1].lower())
    return f"{text[: found.start()]}{subject}{text[found.end() :]}" if subject else text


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
    text = complete(re.sub(r"\b(?:um|uh|erm)\b", "", text).strip(), history)
    if not re.match(FACT, text, re.I) or re.search(r"\b(?:a|an|the|of|in|is|did|does)$", text, re.I):
        return None  # The second kind broke off: "What is the".
    subject = re.sub(r"^tell me about ", "", text, flags=re.I)
    own = own_people("\n".join(turn["content"] for turn in history if turn["role"] == "user"))
    if own & set(re.findall(r"[A-Z]\w+", subject)):
        return None
    if re.search(rf"\b(?:{PERSONAL})(?!\w)", subject, re.I) or re.search(r"\d\s*[-+*/×÷]\s*\d", words):
        return None
    return subject

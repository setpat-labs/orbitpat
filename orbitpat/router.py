"""Picks a model size for each Hermes question. Local rules only: no text leaves the device."""

import re

# Tier -> model slot in the config.
TIERS = {"fast": "quick", "balanced": "everyday", "deep": "deep"}

HARD = (
    r"prove|proof|derive|derivation|debug|diagnose|troubleshoot|root cause|optimi[sz]e|"
    r"step[ -]by[ -]step|multi[ -]step|trade[ -]?offs?|pros and cons|critique|evaluate|analy[sz]e|"
    r"in depth|detailed plan|algorithm|time complexity|refactor|"
    r"write (?:a |the )?(?:python|sql|javascript|function|script)|solve|equation|compound interest|"
    r"counterexample|puzzle|risk assessment"
)
COMPARE = r"compare|contrast|weigh|versus|vs|difference between|which (?:one )?(?:is|would be) better"
CHAINS = (
    r"\b(?:and then|then|also|while|unless|provided that|assuming|given that|without|under|"
    r"constraints?|taking into account)\b"
)
SUMS = r"(?<=\d)\s*[-+*/×÷]|\b(?:plus|minus|times|divided by|multiplied by|percent of)\b"
RECALL = (
    r"(?:just|you|we|i) (?:just )?(?:name|named|say|said|mention|mentioned|call|called|tell|told|ask|"
    r"asked|discussed|agreed|choose|chose)|repeat (?:that|it)|previous (?:answer|question)|"
    r"last (?:answer|question)|remind me|what was (?:it|that|the name)"
)
# Bare instructions can also arrive while a map is waiting for a town.
CONTINUATION = r"again|continue|expand|elaborate|shorter|longer|simpler|more detail"
INSTRUCTION = r"explain|summari[sz]e|describe|outline|plan|brainstorm|recommend|suggest|help|rewrite|draft"
COMMAND = re.compile(rf"(?:{CONTINUATION}|{INSTRUCTION}|go on|repeat|resume|next|stop|cancel|please)", re.I)
DEPENDENT = (
    r"it|its|that|those|them|these|they|there|this|the other|the first|the second|same|"
    rf"the above|what about|how about|why so|{CONTINUATION}"
)
OPEN = (
    rf"{INSTRUCTION}|why|advice|how (?:can|could|does|do|should|would)|story|poem|medical|"
    r"legal|investment|security|password|medication|symptoms"
)
GREETING = r"hello|hi|good morning|thanks|thank you"
DIRECT = (
    r"capital of|spell|translate|define|synonym|antonym|opposite of|what is|what are|what's|who is|"
    r"who was|who wrote|when (?:is|was|did)|where (?:is|are|was)|how many|how much|how far|how old|"
    r"how tall|how long|what (?:city|country|color|colour|year|language|number)|convert|"
    rf"name (?:a|one|the)|say (?:hello|hi)|{GREETING}"
)


def device_question(words):
    """Only whole questions about Orbit itself. A comparison or task still needs routing."""
    text = " ".join(re.sub(r"[?.,!]", " ", words.lower()).split())
    current = r"(?:what|which) (?:language )?model (?:are you (?:using|running|on)|is (?:loaded|running))"
    highest = r"are you (?:using|on|running) (?:the |your )?(?:highest|biggest|largest|best) model"
    status = rf"{current}(?: (?:and )?{highest})?|{highest}|(?:what|which) model are you"
    if re.fullmatch(rf"(?:(?:thanks|thank you|please) )*(?:{status})(?: (?:please|thanks|thank you))?", text):
        return "model"
    if text in ("what can you do", "what are your capabilities", "what can you do offline"):
        return "capabilities"
    return ""


def pick_tier(text, history=(), previous=None, choice="auto"):
    """(tier, reason) for a question, given the recent turns and the last tier used."""
    if choice != "auto":
        if choice not in TIERS:
            raise ValueError("invalid model")
        return choice, "Manual choice"
    s = " ".join(text.lower().replace("’", "'").split())
    n = len(s.split())

    def match(expression):
        return bool(re.search(r"\b(?:" + expression + r")\b", s))

    # Prefer hard task signals to surface length. A short proof is still a proof.
    chains = len(re.findall(CHAINS, s))
    sums = len(re.findall(SUMS, s))
    if (
        match(HARD) or match(COMPARE) or sums >= 2 or chains >= 2
        or (n >= 20 and chains) or n >= 33 or s.count("?") >= 2
    ):  # fmt: skip
        return "deep", "Reasoning or multiple steps"
    recall = match(RECALL)
    dependent = match(DEPENDENT) or s.strip(" ?!.") in ("why", "how", "and", "go on", "tell me more")
    if history and (recall or dependent):
        more = r"why|how|expand|continue|elaborate|more detail|explain|what if|instead"
        if not recall and previous == "deep" and match(more):
            return "deep", "Continuing complex reasoning"
        if recall and previous == "fast" and n <= 12:
            return "fast", "Short follow-up"
        return "balanced", "Uses conversation context"
    if match(OPEN):
        return "balanced", "Explanation or open question"
    if (
        n <= 15
        and (match(DIRECT) or sums == 1 or re.fullmatch(r"[\d +*/%=?.-]+", s))
        and not match(r"and|because|if|except|assuming|versus")
    ):
        return "fast", "Quick fact or short request"
    return "balanced", "General conversation"

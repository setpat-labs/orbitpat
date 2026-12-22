"""Cuts an answer into sentences while it is still being written, so the first can be spoken early."""

import re
import textwrap

from . import alerts
from .asking import for_a_note, request_body, user_words

LONGEST = 250  # Characters of an answer that are shown and spoken.
OPENING = "\"'“‘([*"
BEFORE_NAMES = {"mr", "mrs", "ms", "dr", "prof", "st", "mt", "vs", "gen", "col", "capt", "sgt", "lt"}
MONTHS = {"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
# Models like to say that they noted something. They cannot: only the application can check its write receipt.
# Start at any sentence, including a later acknowledgement. Generated prose cannot certify a write.
# Action and object must belong together. Saving a seat or a file is not a note receipt.
ANSWER_OBJECT = r"(?:answers?|responses?|reply|replies)(?![- ](?:keys?|sheets?|forms?|cards?|booklets?)\b)\b"
NOTE_SCOPE = r"(?:(?:entire|whole|last|previous|latest) )?" r"(?:(?:[0-9]+|two|three|four|five|several|few) )?"
PLURAL_ANSWERS = r"(?:answers|responses|replies)(?![- ](?:keys?|sheets?|forms?|cards?|booklets?)\b)\b"
MULTIPLE_ANSWERS = rf"(?:both|all)(?: (?:of )?(?:my|your|our|the))? {PLURAL_ANSWERS}"
NOTE_OBJECT = (
    rf"(?:{MULTIPLE_ANSWERS}|(?:my|your|our|the|that|this) "
    rf"{NOTE_SCOPE}"
    rf"(?:{ANSWER_OBJECT}|messages?|notes?|requests?|statements?|details?|conversations?|chats?|entr(?:y|ies))\b)"
)
REFERENCE = rf"(?:it|that|this|{NOTE_OBJECT})"
STORED = (
    r"(?:saved|recorded|stored|noted(?: down)?|logged|filed|written down|jotted(?: down)?|memori[sz]ed|"
    r"committed to memory)"
)
NOT_APP = r"\b(?![ -]?(?:app|application|program|software|tool)s?\b)"
RECORD_NOUN = r"(?:notes?|notebook|journal|diary|log(?:book)?|memory|list|records?|entr(?:y|ies))"
IN_NOTES = rf"(?:in|into|to|on|onto) (?:your|my|our|the|today['’]s)(?: daily)? {RECORD_NOUN}{NOT_APP}"
# "The list" or "the records" is ordinary prose. Only the user's own records are Orbit's keeping.
KEPT_IN = rf"(?:(?:your|my|our|today['’]s)(?: daily)? {RECORD_NOUN}|the (?:notes?|notebook)){NOT_APP}"
SAVE_OBJECT = (
    r"(?:it|(?:that|this)(?=$|[,.!?…\"”')\]]| (?:for|in|into|on|to|down)\b)|"
    rf"what you (?:said|told me)|{NOTE_OBJECT})"
)
APP_NAME = (
    r"(?:Orbit(?: app(?:lication)?| assistant)?|"
    r"(?:the|this|your|our) (?:Orbit )?(?:app(?:lication)?|(?:AI )?assistant))"
)
APP_SUBJECT = rf"\b(?:I|we|{APP_NAME})"
APP_DONE = rf"{APP_SUBJECT}(?:['’](?:ve|s)| (?:have|has))?"
APP_WILL = rf"{APP_SUBJECT}(?:['’]ll| (?:will|can))"
APP_ACTOR = rf"(?:{APP_WILL}|{APP_DONE}) (?:just |already )?"
FUTURE = r"(?:['’]ll| (?:will|should|can))"
YOU_FUTURE = rf"you(?:{FUTURE}|(?:['’]re| are) going to)"
# Only the application knows what is in the notes. "You'll find it in your notes" says it was saved.
IN_NOTES_PROMISE = (
    rf"(?:\b{YOU_FUTURE} (?:(?:now|also|always) )?(?:be able to )?|(?:^|[.!?…]\s*)(?:just )?)"
    r"(?:find|see|read|retrieve|access|look up) "
    rf"(?:it|that|this|them) (?:(?:again|later|any ?time) )?{IN_NOTES}\b"
)
HELD = (
    rf"{APP_SUBJECT}(?:['’](?:ve|d)| have| had)?(?: (?:now|already|just))? (?:got|have|had|keep|kept) "
    rf"(?:{REFERENCE}|what you (?:said|told me)) (?:(?:all|safely|now) )?"
    r"(?:noted|saved|stored|recorded|logged|filed|written down|jotted down|noted down|on (?:file|record))\b"
)
CLAIM = re.compile(
    rf"\b{REFERENCE}(?:['’]s|['’]ve| (?:is|was|are|were|has|have)) (?:\w+ly |now |already |just )?"
    rf"(?:been )?(?:successfully |now |already |just )?(?:{STORED}|(?:added|entered|put|placed) {IN_NOTES})\b|"
    rf"{APP_DONE} (?:\w+ly |now |already |just )?(?:managed to )?{STORED} {SAVE_OBJECT}\b|"
    rf"\b{NOTE_OBJECT}(?:['’]s| (?:is|was)) (?:now |already )?on (?:file|record)\b|"
    r"\b(?:your|our|the) (?:notes|notebook|memory) (?:are|is|have been|has been) (?:now )?"
    r"(?:up[ -]to[ -]date|updated|saved|synced)\b|"
    r"(?:^|[.!?…]\s*)(?:(?:yes|sure|okay|ok|absolutely|certainly)[,! ]+)?"
    rf"(?:{STORED}|added)(?:[.!]|$| (?:{SAVE_OBJECT}|in|to|away)\b)|"
    rf"{APP_DONE} (?:just |already |now |successfully )?"
    r"(?:put|added|entered|written|wrote|logged|included|placed|saved|stored|recorded) "
    rf"(?:[\w'’]+ ){{0,8}}{IN_NOTES}\b|"
    r"\b(?:it|that|this|they|an? (?:copy|note|entry|record))(?:['’]s|['’]re| (?:is|are|was|were|has been|have been))"
    rf"(?: now| already| safely| all)? (?:in|inside|part of|added to|put in|down in|saved in|stored in|on) {KEPT_IN}|"
    rf"\b(?:your|my|our|today['’]s)(?: daily)? {RECORD_NOUN}{NOT_APP} (?:now |already )?"
    r"(?:includes?|contains?|has|have|holds?) (?:it|this|that|them)(?=$|[,.!?…])|"
    r"\b(?:it|that|this|they)(?:['’]s|['’]re| (?:is|are)) (?:safe|stored|kept|saved) with (?:me|us|Orbit)\b|"
    rf"{APP_DONE} (?:just |already |now )?(?:bookmarked|archived|copied) {SAVE_OBJECT}|"
    rf"{APP_DONE} (?:just |already |now )?committed {REFERENCE} to (?:my |your )?memory\b|"
    rf"{APP_WILL} (?:also )?(?:keep|make|save) an? (?:copy|record|note)\b|"
    rf"{IN_NOTES_PROMISE}|{HELD}|"
    rf"{APP_DONE} (?:just |already |now )?(?:jotted|noted|written|wrote|put|taken|copied|scribbled) "
    rf"(?:{REFERENCE}|what you (?:said|told me)) down\b|"
    rf"{APP_DONE} (?:kept|made) a record of {SAVE_OBJECT}\b|"
    r"\bconsider (?:it|that|this) (?:noted|saved|stored|recorded|logged|filed)\b|"
    r"\b(?:your note|the note|it|that|this)(?:['’]s| (?:was|is|has been)) (?:now |successfully )?"
    r"(?:saved|recorded|stored|written down)\b|"
    rf"\bI (?:just |already )?wrote {SAVE_OBJECT}\b|"
    rf"{APP_DONE} (?:kept|made) a copy of {SAVE_OBJECT}\b|"
    r"\bI (?:just |already )?noted that\b|\bI(?:['’]ve| have|(?P<later>['’]ll| will)) (?:\w+ly |now |just |also )?"
    r"(?:noted\b|made? a note\b|keep .*\bin mind\b|(?:written|write) (?:that|it|this) down\b|"
    rf"(?:save|store|record) {SAVE_OBJECT}\b|(?:remembered|note) (?:that|it|this|your?)\b|"
    r"add(?:ed)? .*\bto (?:your|the|my) (?:notes|list|memory)\b|"
    r"remember (?:your|where)\b|remember (?:that|it|this)(?:[.,!]|$| (?:for|you|your|he|she|it|the)\b|"
    r" (?:\w+ ){1,2}(?:is|are|has|have|needs?|likes?)\b))|"
    r"\bI (?:won['’]t|will not) forget\b|^(?:okay, |ok, )?noted\b",
    re.IGNORECASE,
)
ALERT_MODIFIER = r"(?:[\w-]+[ -](?:second|minute|hour)[ -])?"
ALERT_RESULT = (
    r"(?:set(?: up)?(?! (?:up|off)\b)|started|scheduled|created|running|ready|active|cancelled|canceled|cleared)"
)
# A deadline or an unfinished "by" phrase does not identify a third-party actor.
TIME_WORDS = "|".join(alerts.NUMBERS)
ATTRIBUTION = (
    rf"(?! by (?!(?:me|us|{APP_NAME}|now|then|today|tomorrow|tonight|noon|midnight|"
    rf"next|this (?:morning|afternoon|evening)|the time|someone|somebody|an? unknown|{TIME_WORDS})\b)"
    r"(?:the |an? |your |my |our )?(?!(?:the|an?|your|my|our)\b)[a-z]+\b)"
)
ALERT_REFERENCE = rf"{APP_ACTOR}(?:set(?: up)?|start(?:ed)?|schedul(?:e|ed)|cancel(?:led|ed)?) (?:it|that|this)\b"
PASSIVE_ALERT = (
    rf"(?:\b(?:your|the|a|an) |(?:^|[.!?…]\s*)){ALERT_MODIFIER}{alerts.ALERT}"
    rf"(?:['’]s| (?:is|was|has)\b)? (?:now |already |all |just )?(?:been )?{ALERT_RESULT}\b"
)
PENDING_ATTRIBUTION = re.compile(rf"{PASSIVE_ALERT} by\b", re.I)
ALERT_CLAIM = re.compile(
    rf"(?:{PASSIVE_ALERT}{ATTRIBUTION}"
    rf"|{APP_ACTOR}"
    rf"(?:set(?: up)?|start(?:ed)?|schedul(?:e|ed)|creat(?:e|ed)|add(?:ed)?|cancel(?:led|ed)?) "
    rf"(?:you )?(?:(?:a|an|the|your) )?{ALERT_MODIFIER}{alerts.ALERT}\b"
    rf"|(?:^|[.!?…]\s*)(?:scheduled|created|started|cancelled|canceled) "
    rf"(?:(?:a|an|the|your) )?{ALERT_MODIFIER}{alerts.ALERT}\b"
    rf"|{ALERT_REFERENCE} for {alerts.DURATION} from now\b"
    rf"|{APP_WILL} "
    r"(?:remind you\b|send you (?:a|the|your) reminder\b|wake (?:you|the (?:Deck|device))\b|"
    r"(?:let you know|notify you|alert you|ping you|give you a (?:nudge|ping)) "
    r"(?:in\b|at\b|after\b|when\b))"
    rf"|(?:the |your )?{alerts.ALERT} (?:will|can) wake\b)",
    re.I,
)
CONTEXTUAL_ALERT_CLAIM = re.compile(ALERT_REFERENCE, re.I)
HOW_TO_ALERT = "Use an Orbit countdown while the app is open and the device is awake."
# Orbit's alerts come only from its own countdown route, never from model text. A sentence about an alert is
# unbacked when it says that Orbit acted, or that a concrete alert is coming for the user. A general
# explanation ("The timer will ring when the time is up.") says neither.
# Orbit as the actor: it scheduled something, or will contact the user later.
SET_OBJECT = r"set (?:up )?(?:it|that|this|one|everything|things|you up)\b(?: up)?"
ORBIT_ALERT = re.compile(
    rf"{APP_WILL} (?:just |also )?(?:schedule|book|arrange|queue|program|{SET_OBJECT})\b|"
    rf"{APP_DONE} (?:just |already |now )?(?:scheduled|booked|arranged|queued|programmed|{SET_OBJECT})\b|"
    rf"{APP_WILL} (?:also |then |just )?(?:remind you|give you an? (?:shout|ping|nudge|buzz|call|ring|heads[- ]up|"
    r"reminder|alert|notification)|let you know|tell you when|"
    r"(?:ping|nudge|buzz|call|text|message|wake|alert|notify) you|"
    r"get back to you|check (?:back )?in with you|send you an? (?:reminder|alert|notification|message))\b|"
    rf"{APP_DONE} (?:(?:now|already|just) )?(?:got|have) (?:an?|the|your|one) {ALERT_MODIFIER}"
    r"(?:timer|reminder|alarm|countdown|alert)s?\b(?! (?:app|setting|feature|function)s?\b)",
    re.I,
)
# A specific time, so the sentence describes one alert rather than how alerts work.
CLOCK = (
    rf"(?:\d{{1,2}}(?:[:.]\d\d)? ?[ap]\.?m\b\.?|\d{{1,2}}[:.]\d\d|(?:{TIME_WORDS}|\d{{1,2}}) o['’]clock|"
    r"noon|midnight)"
)
DELAY = (
    r"(?:\d{1,5}|[a-z]+(?:[- ][a-z]+)?) (?:seconds?|minutes?|hours?)|an? (?:hour|minute|second)|half an hour|"
    r"an? (?:few|couple of) (?:seconds|minutes|hours)"
)
WHEN = re.compile(
    rf"\b(?:in (?:{DELAY})|(?:at|for|by|until) {CLOCK}|at (?:{TIME_WORDS}|\d{{1,2}})\b|{CLOCK}|tonight|"
    r"tomorrow (?:morning|at)\b)",
    re.I,
)
# A bare "it is set" or "all set" answers only in this turn's context.
DONE_FOR_TIME = re.compile(
    r"(?:^|[.!?…]\s*)(?:(?:okay|ok|yes|sure|great|right|done)[,!.]?\s+)?"
    r"(?:all set|you['’]re (?:all )?set|scheduled|booked|sorted|confirmed)\b",
    re.I,
)
ADVERB = r"(?: (?:then|now|just|automatically|still|also|definitely|only))?"
ALERT_WHEN = (
    rf"(?:{FUTURE}|(?:['’]s|['’]re| is| are) (?:going|set|due|scheduled|about) to){ADVERB} "
    r"(?:ring|go off|sound|chime|beep|buzz|vibrate|fire|trigger|notify|wake|alert|remind|ping)\b"
    rf"|{ADVERB} (?:rings|goes off|chimes|beeps|buzzes|vibrates)\b(?! (?:a bell|true|hollow)\b)"
    r"|(?:['’]s|['’]re| is| are) (?:ringing|going off|chiming|beeping|buzzing|vibrating) "
    r"(?:in|at|after|when|soon|shortly|later|tonight|tomorrow)\b"
)
ALERT_THING = r"(?:timer|reminder|alarm|alert|notification|countdown|phone|device|deck|watch|clock)s?"
YOU_EXPECT = r"you(?:['’]ll| will| should|(?:['’]re| are) going to)"
# The user's alert or device, or a signal the user will receive ("mine"), versus a named but unowned one.
ALERT_INSTANCE = re.compile(
    rf"\b(?:(?P<mine>(?:your|my|our) (?:[\w-]+ ){{0,2}}?{ALERT_THING}(?:{ALERT_WHEN}| sounds\b)|"
    rf"(?:{YOU_EXPECT}(?: (?:then|also))? (?:hear|get|receive|see|expect)|(?:^|[.!?…]\s*)expect|"
    r"there(?:['’]ll| will) be) (?:an?|the|your|one) (?:[\w-]+ )?"
    r"(?:alert|chime|notification|reminder|ping|buzz|beep|alarm|nudge|shout|sound|ring)\b|"
    rf"{YOU_EXPECT} be (?:reminded|notified|alerted|woken|pinged|buzzed)\b)|"
    rf"(?:the|this|that|an?) (?:[\w-]+ ){{0,2}}?{ALERT_THING}(?:{ALERT_WHEN}| sounds\b))",
    re.I,
)
# "It will go off", "it's scheduled for 7 pm": Orbit's state only if this turn makes Orbit the referent.
ALERT_FOLLOW_ON = re.compile(
    rf"\b(?:(?:it|that|this|they|(?:the|this|that) {ALERT_MODIFIER}{alerts.ALERT}s?)(?:{ALERT_WHEN})|"
    r"(?:it|that|this|they)(?:['’]s|['’]re| is| are| was| has been| will be)(?: (?:now|all|already))? "
    r"(?:scheduled|set|booked|queued|due|planned)\b(?! (?:up|off|out|in|to)\b)|"
    rf"(?:it|that|this|they|(?:the|an?|one|your|my) {ALERT_MODIFIER}(?:timer|reminder|alarm|countdown|alert)s?)"
    r"(?:['’]s|['’]re| is| are)(?: (?:now|still|already))? "
    r"(?:underway|running|ticking|counting down|pending|due|in progress|active|on its way)\b|"
    rf"{YOU_FUTURE}{ADVERB} hear (?:it|them)\b(?! from\b)|(?:please )?wait for (?:an?|your|the) "
    r"(?:alert|bell|chime|notification|reminder|timer|alarm|ping|beep|buzz)\b)",
    re.I,
)
# The user asked Orbit itself for a later alert, so "it" in the answer is that alert.
ALERT_REQUEST = re.compile(
    r"^(?:please )?remember to\b|\b(?:remind me\b(?! (?:where|who|whose|which|what|how|why|of|about)\b)|"
    r"(?:wake|ping|nudge|alert|notify|buzz) me\b|"
    r"(?:let|tell) me (?:know )?when\b|help me remember\b|make sure I (?:remember|don['’]t forget)\b|"
    r"don['’]t let me forget\b)",
    re.I,
)
SAVE_FOLLOW_ON = re.compile(
    rf"\b(?:{YOU_FUTURE} (?:(?:now|also|always) )?(?:be able to )?"
    r"(?:ask (?:me|Orbit) about (?:it|that|them)\b|"
    r"(?:find|see|read|retrieve|access|look up) (?:it|that|this|them)\b"
    r"(?=$|[,.!?…]| (?:again|later|tomorrow|any ?time|whenever)\b))|"
    rf"(?:please )?(?:look|check) (?:in )?(?:your|the|today['’]s) (?:daily )?notes?\b|"
    r"i(?:['’]ll| will) (?:read|retrieve|revisit|bring up) (?:it|that|them) (?:later|tomorrow)\b)",
    re.I,
)
# Someone other than the user or the application set the alert: "The referee started a timer. It'll ring soon."
THIRD_PARTY_ALERT = re.compile(
    rf"^(?!.*\b(?:I|we|me|us|you|your|yours)\b)(?!.*{APP_NAME})"
    rf"(?:.*\b(?:set|started|scheduled|programmed|created|has|have|had|uses|used|carries)(?: up)? "
    rf"(?:a|an|the|his|her|their|its|one) (?:[\w-]+ ){{0,2}}{alerts.ALERT}s?\b|.*{PASSIVE_ALERT} by \w)",
    re.I,
)
STATUS_STATE = re.compile(
    rf"\b(?:pending|due|running|scheduled|set|active|underway|ticking|(?:{DELAY}) (?:left|remaining|to go))\b", re.I
)
ALERT_STATUS = re.compile(rf"^(?:what|when|is|was|will|did|has|how)\b.*\b(?:my|our) {alerts.ALERT}\b", re.I)
OFFER = re.compile(r"\b(?:if|when|once) you (?:say|start with|begin with) [\"“'‘]?remember that\b", re.IGNORECASE)
# "My car is on level three" only tells something. It asks for nothing, and is not about a text or the notes.
# "Don't forget that I need milk" belongs here too: it wants something kept.
STATEMENT = re.compile(
    r"(?:(?:and|but|so|well|oh|okay|ok|hey|hi|by the way|orbit)\b[, ]*)*"
    r"(?:(?:don['’]t forget|keep in mind)(?: that)? )?"
    r"(?!(?:what|who|whose|how|when|where|why|which)\b)"
    r"(?:(?:i|we|my|our|he|she|his|her|they|the|there|today|tomorrow|it['’]s)\b|"
    r"(?:[\w'’]+ ){1,4}(?:is|are|has|lives|likes)\b)"
    r"(?!.*(?:\?|\b(?:you|your|write|says?|said|tell|words?|sentence|message|text|letter|poem|translat\w*|means?|"
    r"not(?:e|es|ed)|saved?|please|want|wonder|would like)\b|['’]d like\b)).*",
    re.IGNORECASE | re.DOTALL,
)
HOW_TO_SAVE = 'If I should save that, start with "Remember that".'
BEFORE_NUMBERS = MONTHS | {"no", "nos", "fig", "approx", "vol", "ca"}  # "No." alone is a whole answer.


def clean(text):
    """An answer as it is shown: on one line, without marks for bold or italics, and not too long."""
    text = re.sub(r"(?<![\w*])\*(?=\w)|(?<=[\w.!?])\*(?![\w*])", "", text.replace("**", "")).replace("`", "")
    text = " ".join(text.split())
    if len(text) > LONGEST:
        kept = 0
        for sentence in cut(text):
            if kept + len(sentence) > LONGEST:
                break
            kept += len(sentence) + 1
        if kept:
            return text[: kept - 1]  # Whole sentences. Half a one is of no use to a listener.
    return textwrap.shorten(text, width=LONGEST, placeholder="…")


DRAFT = re.compile(
    r"^(?:translat(?:e|ing)\b|how (?:do|would|can) (?:you|i) say|"
    r"(?:writ(?:e|ing)|draft(?:ing)?|compos(?:e|ing)|rewrit(?:e|ing)|rephras(?:e|ing)) "
    r"(?:\w+ ){0,5}(?:letter|reply|text|email|message|sentence|poem|story|dialogue|response)\b)",
    re.I,
)
DRAFT_CONTENT = re.compile(r"\b(?:(?:that )?(?:say(?:s|ing)?|reads)|that|with the words)\s+(?P<text>.+)", re.I)


QUOTE_REQUEST = re.compile(r"^(?:say|repeat|quote|output)(?:\s+(?:exactly|verbatim))?(?:\s*:\s*|\s+)", re.I)
LITERAL = (
    r"(?:“([^”]+)”|‘((?:[^’]|(?<=\w)’(?=\w)|(?<=s)’(?= \w))+)’|"
    r"\"([^\"]+)\"|'((?:[^']|(?<=\w)'(?=\w)|(?<=s)'(?= \w))+)')"
)
QUOTATION = re.compile(LITERAL + r"(?:,?\s+please)?[.!?…]*", re.I)
TRANSLATION = re.compile(
    r"^(?:translate|how (?:do|would|can) (?:you|i) say) +"
    r"(?P<source>.+?) +(?:into|to|in) (?:[\w-]+ ){0,2}[\w-]+[.?!]*$",
    re.I,
)


def requested_quote(words):
    """Return the literal from a request consisting of a quoted passage."""
    body = request_body(words, normalize=False)
    if command := QUOTE_REQUEST.match(body):
        if quote := QUOTATION.fullmatch(body[command.end() :]):
            return next(part for part in quote.groups() if part is not None)
    return ""


def quote_reply(words):
    quote = requested_quote(words)
    if len(quote) > LONGEST:
        return f"I can repeat up to {LONGEST} characters exactly. Please choose a shorter passage."
    # Daily notes use one line per entry and collapse whitespace.
    if quote != " ".join(quote.split()):
        return "I can’t keep that spacing in a stored quotation. Please use one line with single spaces between words."
    return quote


def check_claims(words):
    """Whether generated text can stream before the whole answer is available."""
    return not DRAFT.match(request_body(words))


ACKNOWLEDGEMENT = (
    r"(?:yes|yep|sure|certainly|absolutely|of course|done|all done|all set|okay|ok|confirmed|"
    r"got it|you got it|you(?:['’]re| are) all set|it(?:['’]s| is) done|consider it done|no problem|taken care of)"
)
AFFIRMATION = re.compile(rf"(?:{ACKNOWLEDGEMENT}\b[,.!… ]*)+", re.I)
ACKNOWLEDGEMENT_START = re.compile(rf"(?:^|[.!?…]\s*){ACKNOWLEDGEMENT}\b", re.I)
# Keep an acknowledgement or a first-person write pending until its context is known.
PENDING = re.compile(
    rf"(?:^|[.!?…]\s*){STORED}\b|"
    rf"\b{REFERENCE}(?:['’]s|['’]ve| (?:is|was|are|were|has|have)) (?:now |just |already )?"
    r"(?:been|sav\w*|record\w*|stor\w*|noted|logg\w*|writ\w*|added|put|entered|placed|on)\b|"
    r"\b(?:your|our|the) (?:notes|notebook|memory)\b|"
    rf"{APP_DONE} (?:\w+ly |now |already |just )?(?:put|add\w*|sav\w*|noted|wrote|record\w*|"
    r"writ\w*|stor\w*|logg\w*|fil\w*|enter\w*|placed|included|kept)\b",
    re.I,
)


def claim_intent(question):
    body = request_body(question)
    return requested_guidance(question), bool(ALERT_STATUS.match(body)), bool(ALERT_REQUEST.search(body))


def unsupported_claim(
    sentence, action=None, status=False, request=False, *, effects=(), draft_extra=False, third_party=False
):
    """The same decision gates streamed sentences and the completed answer.

    Only model text gets here. A real save or countdown is made without a model, so in this turn Orbit has
    saved and scheduled nothing, and a sentence that says Orbit did, or that holds Orbit's state, is unbacked.
    `effects` holds the guidance for claims anywhere in the answer, before or after this sentence.
    """
    if action == alerts.HOW_TO_ALERT and CONTEXTUAL_ALERT_CLAIM.search(sentence):
        return action
    if ALERT_CLAIM.search(sentence) or ORBIT_ALERT.search(sentence):
        return HOW_TO_ALERT
    if status and (WHEN.search(sentence) or STATUS_STATE.search(sentence)):
        return HOW_TO_ALERT
    if WHEN.search(sentence):
        instance = ALERT_INSTANCE.search(sentence)
        if instance and (instance["mine"] or not third_party) or DONE_FOR_TIME.match(sentence):
            return HOW_TO_ALERT
    if ALERT_FOLLOW_ON.search(sentence):
        if action == alerts.HOW_TO_ALERT:
            return action
        if status or draft_extra or HOW_TO_ALERT in effects:
            return HOW_TO_ALERT
        # The user asked Orbit for this alert. Unless someone else set one, "it" can only be Orbit's.
        if request and not third_party:
            return HOW_TO_ALERT
    if action and AFFIRMATION.fullmatch(sentence):
        return action
    claim = CLAIM.search(sentence)
    if claim and not (claim["later"] and OFFER.search(sentence)):
        return action if action in (HOW_TO_SAVE, HOW_TO_SAVE_ONE) else HOW_TO_SAVE
    if (
        (draft_extra or action in (HOW_TO_SAVE, HOW_TO_SAVE_ONE)
         or HOW_TO_SAVE in effects or HOW_TO_SAVE_ONE in effects)
        and SAVE_FOLLOW_ON.search(sentence)
    ):
        return HOW_TO_SAVE_ONE if action == HOW_TO_SAVE_ONE else HOW_TO_SAVE
    return None


def review(said, intent, *, draft_extra=False):
    """Guidance for each sentence, and whether it depends on context that may come later.

    Claims are found first, so a promise is judged by the whole answer: "It'll go off soon. I've set a
    reminder." is as unsupported as the reverse order.
    """
    effects = set()
    for sentence in said:
        if guidance := unsupported_claim(sentence, *intent, draft_extra=draft_extra, third_party=True):
            effects.add(guidance)
    verdicts, third_party = [], False
    for sentence in said:
        guidance = unsupported_claim(
            sentence, *intent, effects=effects, draft_extra=draft_extra, third_party=third_party
        )
        if guidance:
            effects.add(guidance)
        dependent = not guidance and (
            (not third_party and ALERT_FOLLOW_ON.search(sentence)) or SAVE_FOLLOW_ON.search(sentence)
        )
        verdicts.append((guidance, bool(dependent)))
        third_party = third_party or (not guidance and bool(THIRD_PARTY_ALERT.search(sentence)))
    return verdicts


def careful_parts(on_part, check, *, question=""):
    if not check:
        return None  # A draft needs its content boundary resolved before delivery.
    if not on_part:
        return on_part
    intent = claim_intent(question)
    draft = ""
    sent = 0

    def careful(text):
        nonlocal draft, sent
        draft += text
        visible = clean(draft)
        sentences = cut(visible, finished=True)
        # A dependent promise waits for the whole answer: a claim it relies on may still follow.
        if any(guidance or dependent for guidance, dependent in review(sentences, intent)) or any(
            ACKNOWLEDGEMENT_START.match(sentence) for sentence in sentences
        ):
            return
        # A partial claim or attribution needs its next words before it can be shown.
        tail = visible[len(" ".join(sentences[:-1])) :].lstrip()
        if not (PENDING.search(tail) or PENDING_ATTRIBUTION.search(tail)):
            on_part(draft[sent:])
            sent = len(draft)

    return careful


SAVE_REQUEST = re.compile(
    rf"^(?:sav(?:e|ing)|stor(?:e|ing)|keep(?:ing)?|record(?:ing)?|hold(?:ing)? on to) "
    rf"(?P<target>it|that|this|{MULTIPLE_ANSWERS}|(?:(?:my|your|our|the|that|this) )?{NOTE_SCOPE}"
    rf"(?:{ANSWER_OBJECT}|conversations?|chats?))"
    r"(?=$|[,.!?…]| (?:for|in|into|to|on|until|so|please)\b)",
    re.I,
)
SAVE_SCOPE = re.compile(r"\b(?:conversations?|chats?|answers|responses|replies)\b", re.I)
HOW_TO_SAVE_ONE = 'To save a single detail, start with "Remember that".'
ACTION_GUIDANCE = (HOW_TO_SAVE, HOW_TO_SAVE_ONE, HOW_TO_ALERT, alerts.HOW_TO_ALERT)


def save_guidance(words):
    if match := SAVE_REQUEST.match(request_body(words)):
        return HOW_TO_SAVE_ONE if SAVE_SCOPE.search(match["target"]) else HOW_TO_SAVE
    return None


def action_guidance(words):
    """What a backend can offer for an action that only the window can perform."""
    return alerts.HOW_TO_ALERT if alerts.command(words) else save_guidance(words)


def requested_guidance(words):
    """Guidance also applies when the note writer is unavailable."""
    return action_guidance(words) or (HOW_TO_SAVE if for_a_note(user_words(words)) else None)


def draft_boundary(question, said):
    """Find the leading sentences that belong to explicitly requested material."""
    body = request_body(question)
    if translation := TRANSLATION.fullmatch(body):
        source = translation["source"]
        if literal := QUOTATION.fullmatch(source):
            source = next(part for part in literal.groups() if part is not None)
            return len(cut(source, finished=True)), True, False
        if source[0] not in "\"'“‘" and source.casefold() not in ("this", "that", "it"):
            return len(cut(source, finished=True)), True, False
    draft = DRAFT.match(body)
    content = DRAFT_CONTENT.search(body, draft.end()) if draft else None
    if not content:
        return 0, False, False
    asked = content["text"]
    only = asked.lower().startswith("only ")
    if only:
        asked = asked[5:]
    if literal := QUOTATION.fullmatch(asked):
        asked = next(part for part in literal.groups() if part is not None)
    expected = cut(asked, finished=True)
    count = 0
    for wanted, actual in zip(expected, said, strict=False):
        if draft_sentence(wanted) != draft_sentence(actual):
            break
        count += 1
    return count, False, only and count == len(expected)


def draft_sentence(text):
    text = clean(text).strip('"“”').rstrip(".?!…").replace("’", "'").casefold()
    return re.sub(r"^i(?:'ve| have) (?=set\b)", "i ", text)


class UnstorableAnswer(str):
    """Keep rejected model content ineligible through the answer event."""


def honest(text, check=True, *, question=""):
    """Keep requested material and replace unsupported application receipts."""
    intent = claim_intent(question)
    said = cut(text, finished=True)
    bound, translation, only = (0, False, False) if check else draft_boundary(question, said)
    delivered = []
    effects = set()
    rest = [] if only else [clean(sentence) for sentence in said[bound:]]
    verdicts = iter(review(rest, intent, draft_extra=not check))
    for i, sentence in enumerate(said):
        visible = clean(sentence)
        if i < bound:
            # Label effect wording in model-translated text so it cannot pass as a live receipt.
            translated_effect = translation and unsupported_claim(visible, *intent, draft_extra=True)
            if translated_effect and (not delivered or not delivered[-1].startswith("Translation: ")):
                sentence = f"Translation: {sentence}"
            delivered.append(sentence)
            continue
        if only:
            break
        guidance, _ = next(verdicts)
        if guidance:
            if check and guidance not in delivered:
                delivered.append(guidance)
            effects.add(guidance)
        else:
            delivered.append(sentence)
    if delivered == said:
        return text
    if effects:
        delivered = delivered[:bound] + [
            sentence for sentence in delivered[bound:] if not AFFIRMATION.fullmatch(sentence)
        ]
    result = " ".join(delivered) or next(
        (hint for hint in ACTION_GUIDANCE if hint in effects),
        "Please specify the text you want me to draft or translate.",
    )
    # A bounded draft can still be saved when its delivered text contains only permitted content.
    return UnstorableAnswer(result) if effects and not bound else result


def ends(word, following):
    """Whether `word` is the last of its sentence. `following` may still lack its end."""
    found = re.fullmatch(r"(.*?)([.!?…]+)[\"'”’)\]*]*", word.lstrip(OPENING))
    following = following.lstrip(OPENING)
    if not found or not following or following[0].islower():
        return False
    name, mark = found[1].lower(), found[2]
    if mark != "." or name in ("a.m", "p.m"):
        return True
    if name in BEFORE_NUMBERS:
        return not following[0].isdigit()
    # Initials and "U.S." are one letter before each full stop.
    return name not in BEFORE_NAMES and not re.fullmatch(r"([a-z]\.)*[a-z]|ph\.d", name)


def cut(text, finished=False):
    """The complete sentences of `text`. Unless it is finished, its last words are held back.

    More text only ever adds sentences: those already returned stay the same. Items of a numbered
    list count as sentences, and their numbers do not end one.
    """
    words, done, start, number = text.split(), [], 0, 1
    for i, word in enumerate(words[:-1]):
        listed = number > 1 or i == start or words[i - 1].endswith(":")
        if listed and word in (f"{number}.", f"{number})"):
            if i > start:
                done.append(" ".join(words[start:i]))
            start, number = i, number + 1
        elif ends(word, words[i + 1]):
            done.append(" ".join(words[start : i + 1]))
            start = i + 1
    if finished and words[start:]:
        done.append(" ".join(words[start:]))
    return done

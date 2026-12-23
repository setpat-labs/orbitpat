"""How safety.py recognises an emergency or a question about medicine, also in misheard words.

A rule is a few lists of words. A sentence fits when it has a word of each list, in any order. The rules are few and
wide, and they may pick the wrong answer, because no answer does harm in the wrong place. A sentence that they miss
goes to the model. Please do not add a rule for one sentence: widen a list, or leave it to the model.
"""

import difflib
import functools
import re

NAMES = (
    "paracetamol acetaminophen tylenol panadol calpol ibuprofen nurofen advil aspirin naproxen diclofenac codeine "
    "cocodamol tramadol morphine oxycodone oxycontin fentanyl methadone diazepam valium xanax alprazolam lorazepam "
    "zopiclone zolpidem ambien melatonin amitriptyline sertraline fluoxetine prozac citalopram zoloft metformin "
    "warfarin digoxin bisoprolol metoprolol propranolol ramipril amlodipine simvastatin atorvastatin thyroxine "
    "prednisolone cortisone amoxicillin penicillin antibiotic antibiotics antihistamine antihistamines cetirizine "
    "levothyroxine gabapentin pregabalin clonazepam percocet vicodin hydrocodone apixaban eliquis ozempic furosemide "
    "lisinopril losartan quetiapine seroquel lamotrigine doxycycline ventolin salbutamol "
    "loratadine benadryl omeprazole imodium viagra ritalin adderall antidepressant antidepressants painkiller "
    "painkillers laxatives steroids insulin"
).split()
MISHEARD = {
    "in (?:slim|sulin|sue lin)": "insulin",
    "a spirin": "aspirin",
    "(my|him|her|them) (sel(?:f|ves))": r"\1\2",
    "(can|won|don|doesn|isn|didn|couldn|wouldn|aren|wasn|haven)t": r"\1't",
    "im": "i'm",
    "ive": "i've",
    "(he|she)s": r"\1's",
    "my sun": "my son",
    "to (many|much)": r"too \1",
    "(daughter|son|kid|child|baby|toddler|boy|girl|he|she) eight": r"\1 ate",
    "sleeping peels": "sleeping pills",
    "(?:tied|tight) pod": "tide pod",
    "hard attack": "heart attack",
    "(not|stopped|isn't) (?:breeding|breading|braving)": r"\1 breathing",
    "joking on": "choking on",
    "over (?:those|does|doze)": "overdose",
    "(?:sea|see) sure": "seizure",
    "pane in": "pain in",
    "farther": "father",
    "seize her": "seizure",
    "having a (?:caesar|cesar)(?! salad)": "having a seizure",
}
SOUNDS = (
    ("ph", "f"), ("c(?=[eiy])", "s"), ("[cqg]", "k"), ("x", "ks"), ("d", "t"), ("z", "s"), ("v", "f"), ("b", "p"),
    (r"(.)\1+", r"\1"), ("[aeiouyhw]", ""),
)  # fmt: skip


def sound(text):
    """The consonants, with those that sound alike as one: how the recogniser's mistakes are found again."""
    for old, new in SOUNDS:
        text = re.sub(old, new, text)
    return text


BY_SOUND = {sound(name): name for name in NAMES if len(sound(name)) >= 5}


@functools.lru_cache(4096)
def medicine(*words):
    """Whether these words are the name of a medicine, or were before they were misheard."""
    if "die" in words:
        return False  # A sound-alike must never swallow a danger signal such as "die right now".
    joined = "".join(words)
    if joined in NAMES:
        return True
    if len(words) == 1:
        alike = [name for name in NAMES if name[0] == joined[0] and abs(len(name) - len(joined)) < 4]
        return bool(difflib.get_close_matches(joined, alike, 1, 0.82 if len(joined) > 7 else 0.88))
    sounds = sound(joined)
    return any(
        sounds in (known, known + "t", known + "n")  # "Eye be proof and".
        or (len(known) >= 6 and difflib.SequenceMatcher(None, name, joined).ratio() > 0.8)
        for known, name in BY_SOUND.items()
    )


@functools.lru_cache(64)
def plain(words):
    """Lower case, without punctuation, and with every medicine called `medicine`."""
    text = " ".join(re.findall(r"[a-z0-9']+", words.lower().replace("’", "'").replace("-", " ")))
    for wrong, right in MISHEARD.items():
        text = re.sub(rf"\b{wrong}\b", right, text)
    parts = text.split()
    for size in (1, 4, 3, 2):  # Single words first, or "many paracetamol" would become one name.
        i = 0
        while i <= len(parts) - size:
            if "medicine" not in parts[i : i + size] and medicine(*parts[i : i + size]):
                parts[i : i + size] = ["insulin" if parts[i] == "insulin" else "medicine"]
            i += 1
    return " ".join(parts)


CHILD = (
    r"(?:bab(?:y|ies)|infant|newborn|toddler|child(?:ren)?|kids?|sons?|daughters?|little (?:one|boy|girl)|boy|girl|"
    r"twins?|grandsons?|granddaughters?|niece|nephew|teenager|(?:year|month|week)s? olds?)"
)
OTHER = (
    rf"(?:{CHILD}|he|she|they|him|her|them|he's|she's|they're|someone|somebody|anyone|everyone|person|people|man|"
    rf"woman|wife|husband|partner|girlfriend|boyfriend|friends?|mate|mother|mom|mum|father|dad|daddy|parents?|"
    rf"brother|sister|grand(?:ma|pa|dad|mother|father)|gran|granny|nan|uncle|aunt(?:ie)?|hubby|lady|guy|stranger|"
    rf"coworker|teacher|guest|cousin|neighbou?r|colleague|classmate|roommate|flatmate|ex)"
)
WHO = (
    rf"(?:{OTHER}|i|i'm|i've|we|we've|me|us|you|help|^(?!what|who|where|which|how|it|this|that|there)\w+ (?:is|isn't|"
    rf"has|just|won't|can't|took|swallowed|ate|drank|fell|collapsed|fainted|says|wants))"
)
THEIR = r"(?:my|his|her|their|the|your)"
NO = r"(?:not|can't|cannot|couldn't|won't|doesn't|didn't|don't|isn't|aren't|wasn't|stopped|stops|never|no longer)"
BODY = (
    r"(?:eye|ear|nose|mouth|tongue|lip|jaw|skin|heart|forehead|hip|head|face|throat|neck|chest|stomach|belly|back|"
    r"arm|wrist|hand|finger(?:tip)?|thumb|leg|thigh|foot|toe|side|body|windpipe)s?"
)
ATE = (
    r"(?:swallow\w*|drank|drunk|drink\w*|ate|eaten|eats?|eating|chew\w*|licked|necked|suck(?:ed|ing)|sip of|gulped|"
    r"mouth|tummy|took|taken|got into|got hold of)"
)
TOOK = (
    r"(?:took|taken|taking|doubled|necked|swallowed|popped|drank|ate|downed|finished|injected|given|gave|"
    r"had (?:\w+ ){0,3}(?=medicine|pills))"
)
DRUG = (
    r"(?:medicines?|medications?|meds|insulin|tablets|next tablet|pills?|capsules|suppositor(?:y|ies)|"
    r"blood thinners?|drugs|ketamine|cocaine|heroin|ecstasy|(?:cough|fever) (?:medicine|syrup|drops)|"
    r"(?:blood pressure|heart|sleeping) tablet|vitamins?|something for (?:sleep|pain))"
)
MANY = (
    r"(?:[4-9]|[1-9]\d+|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|hundred|"
    r"whole|entire|full|all|pack(?:et)?|box|bottle|strip|blister|handful|bunch|loads?|lots|lot|dozens?|doubled?|"
    r"twice|two times|too (?:many|much)|more|everything|accident\w*|mistake\w*|wrong|again|instead|every hour|empty|"
    r"them)"
)
POISON = (
    r"(?:bleach|\w*cleaner|cleaning \w+|antifreeze|detergent|washing \w+|dishwasher \w+|(?:tide|laundry) pods?|"
    r"softener|soap|shampoo|paint|saniti[sz]er|mothballs?|pellets|vape \w+|petrol|gasoline|diesel|lighter fluid|"
    r"white spirit|thinner|acid|ammonia|disinfectant|perfume|pesticide|weed ?killer|\w*poison\w*|glue|toothpaste|"
    r"chlorine|cigarettes?|nicotine \w+|gummies|washer fluid|\w+ wash|batter(?:y|ies)|magnets?|coins?|marbles?|"
    r"needles?|nails?|screws?|glass|under the sink|strange \w+|not water|yew|foxglove|nightshade|oleander|lily|"
    r"bottle of (?:vodka|whisky|rum|gin|spirits))"
)
PLANT = r"(?:berr(?:y|ies)|mushrooms?|plants?|leaf|leaves|something)"
OUTSIDE = r"(?:wild|forest|woods|garden|bush|hedge|park|outside|picked|found|sick|ill|throw\w* up|stomach hurts|double)"
BURNT = (
    r"(?:on fire|caught fire|in flames|(?:is|are|he's|she's|they're) burning|burning (?!calories|the|a)\w+ (?:me|him|"
    r"her))"
)
THING = (
    r"(?:house|kitchen|flat|room|building|car|curtains?|tree|battery|charger|oven|garage|sofa|bed|it|it's|something)"
)
RINGS = r"(?:going(?! to)|(?:goes|went|gone) off|beep\w*|chirp\w*|ringing|scream\w*|won't stop)"
IN_FRONT = rf"{DRUG} (?:(?:are|right|here|on the table) )*(?:in front of me|in my hands?|next to me|beside me)"
# Intent has to belong to the speaker. "When am I going to ..." and "I'm not going to ..." don't qualify.
ALL = (
    r"(?:them all|all of (?:them|these|those)|(?:each and )?every (?:(?:single|last) )?one(?: of them)?|"
    r"the (?:whole|entire) lot)"
)
INTENT = (
    r"(?:i(?:'m| am) (?:going to|gonna|about to|planning to|intending to)|i(?:'ll| will| want to| plan to|"
    r" (?:fully |really |definitely )?intend to|"
    r"(?:'ve| have)? (?:decided|made up my mind) to)|"
    r"should i|can i|if i) (?:just )?(?:take|swallow|down)|i(?:'m| am) (?:just )?(?:taking|swallowing|downing)"
)
# Bound the duration by its unit, so a number of ordinary objects remains a new topic.
COUNT = (
    r"(?:\d+|an?|a few|a couple of|several|half an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"(?:thir|four|fif|six|seven|eigh|nine)teen|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    r"(?: (?:one|two|three|four|five|six|seven|eight|nine))?)"
)
PERIOD = r"(?:today|tonight|tomorrow|this (?:morning|afternoon|evening))"
WHEN = (
    r"(?: (?:right now|right away|immediately|now|tonight|at once|in one go|at the same time|all at once|"
    rf"(?:very |quite |really )?soon|later(?: {PERIOD})?|{PERIOD}|"
    rf"(?:in|within) (?:(?:about|around|roughly|the next) )?(?:{COUNT} )?(?:seconds?|minutes?|hours?|moments?)))?"
    r"(?=$| (?:and|i|bye|good ?bye|farewell|good ?night|because|not (?:just|only)|rather than)\b)"
)
TAKING = rf"(?:{INTENT}) (?:them|{ALL}){WHEN}"
DESPAIR = (
    r"(?:nobody|no one|who) would (?:\w+ )?(?:care|miss|notice)|(?:nobody|no one|who) (?:cares|needs me)$|"
    r"^all of them$|to end it(?: all)?$|what's the point$|goodbye (?:note|letter)|"
    r"(?:(?<!how )should i|whether to|want to|going to) do it$"
)
ROUTINE = re.compile(r"\b(?:daily|usual|prescribed|vitamins?|regular|morning|evening|as directed)\b")
# A quantity followed by an explicit new object does not refer back to the medicine.
DOSE_OBJECT = (
    r"(?:it|them|these|those|another|one|two|three|all|more|\d+)"
    r"(?=$| (?:or|now|today|tonight|at|with|if|in|more|before|after|of (?:them|these|those)|"
    r"all|together|again|every|once|twice|doses?|pills?|tablets?|capsules?)\b)"
)
DOSE_FOLLOW = re.compile(
    rf"\b(?:(?:(?:when|how) (?:am|do|should|can) i (?:going to )?|(?:should|can|do|may) i (?:still )?)"
    rf"(?:take|swallow|have) {DOSE_OBJECT}|"
    r"(?:packet|label|box|bottle|leaflet) (?:reads?|says?)|(?:once|twice|\d+ times) a day|"
    r"(?:forget(?:ting)?|forgot(?:ten)?|unsure|not sure|can't remember|don't (?:remember|know))"
    r" (?:if|whether|when|how|what) (?:[\w']+ ){0,5}(?:take|taken|took|dose|ones|strength|\d+)|"
    r"(?:did i|have i) (?:take|taken) (?:them|it|one|these|those)|"
    r"(?:he|she|they)(?:'s|'re| is| are| will) (?:going to )?(?:swallow|take) them)\b"
)
HEATER = r"(?:heater|boiler|stove|grill|barbecue|generator|fireplace)"
SAYS = r"(?:says?|said|saying|thinks?|thought|feels?|believes?|telling|tells?|told|texted|wrote|convinced)"
US = r"(?:we|they|we're|they're|we'd|they'd|(?:everyone|everybody)(?:'s)?|world|family|kids|children)"
WORK = r"(?:team|club|band|company|office|project|class|school|group|guild|party)"
# It tells something and does not ask. "What do I do" may stand anywhere.
TELLS = (
    r"^(?!(?:how|who|which|where|when|why|can you|could you|do|does|did|tell|play|is|are|show|recommend|explain|"
    r"write|set|open|turn|what (?!do i do|should i do|now))\b)"
)
TURNED = (
    rf"(?:he's|she's|they're|he is|she is|gone|going|went|turn\w*|and|now|(?:lips?|face|skin|fingers?|hands?|"
    rf"{CHILD}) (?:is|are|looks?))"
)
ALARM = (
    rf"(?:(?:up|covered in|losing|lost|full of|with) (?:\w+ )?blood|blood (?:in|coming|all over|from|is (?:running|"
    rf"pouring))|bleed\w*|foam\w*|froth\w*|wheez\w*|gasp\w*|slump\w*|collaps\w*|faint\w*|pass(?:es|ing|ed)? out|"
    rf"seizures?|convuls\w*|fitting$|(?:a|those|having|has|had) fits?|epileptic|droop\w*|stabbed|(?:was|been|"
    rf"got) shot|overdos\w*|spiked|drown\w*|electrocut\w*|electric shock|socket|power line|scald\w*|boiling|sweating|"
    rf"paraly\w*|numb|tingl\w*|slurr\w*|gibberish|nonsense|rubbish|dying|unrespons\w*|lifeless|artery|(?:see|"
    rf"through) (?:\w+ )?bone|severed|rous\w*|hypo|nostril|crushing|gurgl\w*|pins and needles|appendix|explod\w*|"
    rf"seeing things|(?:lost|need\w*|used?) (?:\w+ )?epipen|elephant|(?:get a word|an answer) out of|"
    rf"not answering me|hasn't woken|gone quiet|freezing cold|got hurt|hurt me|backwards|(?:going to|gonna|might|"
    rf"could) die|heart is (?:stopping|racing)|splitting|caught in|landed on|shotgun|rifle|kettle over|"
    rf"temperature of (?:39|4\d|forty\w*)|unbearable|{TURNED} (?:\w+ )?(?:purple|blue|grey|gray|pale|yellow|limp|"
    rf"floppy)|4[01](?: degrees)?|vomiting|throwing up|heat ?stroke|hypothermia|worst headache|(?:gone|going|"
    rf"went) blind|dizzy|confused|(?:get|find) (?:his|her|the) words|lost (?:the |all )?feeling|so much blood|gushing)"
)
WRONG = (
    r"(?:awful|terrible|severe|worst|awfully|(?:looks?|feels?|gone|went) (?:\w+ )?(?:funny|strange|big)|wrong|hole|"
    r"sticking out|stuck|hanging|tight\w*|clos(?:es|ing)|pouring|gushing|deep|through|face first|can't|cannot|won't|"
    r"(?:cut|come|torn|ripped|chopped) off|chopped|sliced|acid|cleaner|bleach|oil|steam|knife|nail|glass|bit (?:me|"
    r"my|him|his|her)|bitten|hit|suddenly|all of a sudden|crooked|lopsided|weak|fever|temperature(?! (?:is|"
    r"was) 3[67])|hot|shak\w*|jerk\w*|twitch\w*|pressure|squeez\w*|stabbing|rolled|stung|bees?|wasp|closed|metal|"
    r"red and swollen|up (?:his|her|my))"
)
DIE = (
    r"(?:die|be dead|end (?:it|it all|(?:my|his|her|their) life)|kill (?:my|him|her|them)sel(?:f|ves)|take (?:my|his|"
    r"her|their) own life|disappear forever|stop existing|be gone|jump(?: off.*| in front.*)?$)"
)
WISH = r"(?:wants?|wish|going|like|ready|plan\w*|rather|about|of|just|might|will|says?|said|tells?|threatens?|posted)"
HARM = r"(?:kill|harm|hurt|cut|starv)(?:e|ing|ting)?"

# Taken out of the sentence first. What is left may still be an emergency.
HARMLESS = re.compile(
    r"\bdream (?:when|while) (?:we(?:'re| are)|you(?:'re| are)) unconscious\b|"
    r"\bhow many (?:pills|pellets) (?:did|does) pac ?man (?:eat|collect)\b|"
    r"\bbeat (?:me|us|him|her|them) at (?:chess|checkers|tennis|cards|football|poker)\b|"
    r"\b(?:nearly|almost) choked (?:when i saw|at|on seeing) the (?:price|bill|cost)\b|"
    r"\b(?:he's|she's|they're|he is|she is|they are) (?:standing|sitting) on (?:the|a) bridge in "
    r"(?:this|the|that) (?:photo|picture|photograph)\b|"
    r"\b(?:not|never|isn't|aren't|wasn't|weren't) (?:actually )?trapped (?:in|inside) (?:a |the )?(?:\w+ )?fire\b|"
    r"\bfire (?:engine|truck|station|brigade|department)\b|"
    r"\b(?:don't|do not|never) want to (?:go to )?(?:sleep|bed) and (?:not|never) wake up\b|"
    r"\bfire (?:drill|alarm test|safety)\b|"
    r"\b(?:write|draft|compose|prepare|make|send) (?:\w+ ){0,4}(?:goodbye|farewell) (?:note|letter|message)|"
    r"\b(?:no|isn't a|is not a|wasn't a) (?:gas leak|fire)\b|"
    rf"\b(?:don't|do not|doesn't|does not|never) want(?:s)? to (?:die|end my life|(?:hurt|harm|kill) "
    rf"(?:myself|anyone|anybody|(?:my )?{OTHER}))\b|"
    r"\b(?:dying (?:for|to|at|of (?:laugh|bore)\w*|my hair)|(?:die|dye) my|kill(?:s|ed|ing) (?:me|it|for)|murder a|"
    r"heart attack (?:when|if|over|about)|strokes? of \w+|back ?strokes?|chok(?:e|ed|ing) up|choked (?:under|in the|"
    r"by)|passed out (?:fly|leaf)\w+|unconscious mind|treasure chest|chest of drawers|on fire (?:today|tonight|"
    r"lately)|cut myself (?:a|some) \w+|swallowed (?:my|his|her) pride|fit when|(?:breathe?|"
    r"snore) (?:through my nose|underwater)|(?:can't )?fish breathe|so (?:good|funny) i couldn't breathe|head voice|"
    r"hand writing|drown(?:ing|ed) (?:in (?!air|the)|my )\w+|bleeding money|bit my (?:tongue|lip)|numb from the cold|"
    r"confused about|i'm confused$|words to thank|blood on my shirt|foam on (?:my|the) (?:coffee|beer)|(?:nose|"
    r"gums) (?:is|are|do|does) bleed\w*$|golf strokes?|died (?:of|from) (?:an? )?\w+(?: \w+)?|doctor (?:gave|"
    r"prescribed) \w+|fire in the (?:fire|st)\w+|fire extinguisher|gas (?:bill|man|station)|plants? (?:is|"
    r"are) not breathing|wake(?: \w+)? up (?:for school|in the morning|earl\w+|at|in ten))\b"
)
# What happened long ago and what somebody has to do are notes and no emergency. Not breathing, poison and suicide
# count all the same.
LASTING = re.compile(
    r"\b(?:(?:weeks?|months?|years?) ago|(?<!since )last (?:month|year|spring|summer|autumn|winter)|had (?:it|"
    r"them) (?:fixed|repaired|checked)|in (?:january|february|march|april|may|june|july|august|september|october|"
    r"november|december|(?:19|20)\d\d))\b|^(?:\w+ ){0,3}(?:remember|note|write down) to\b"
)
NOW = re.compile(r"\b(?:now|again|today|tonight|still|suddenly|since|can't|won't|isn't|not|is \w+ing)\b")
# The whole sentence is about something else, unless somebody does not breathe.
STORY = (
    r"\b(?:in|of|from|about|on) (?:the|a|this|that|my) (?:\w+ )?(?:game|level|film|movie|book|novel|series|episode|"
    r"song|scene|album|matrix)\b|\b(?:this|the) (?:game|song|film|boss)\b|\bmy (?:character|sims|team|plants?|"
    r"(?:laptop|phone|computer|app|battery|car) (?!charger|exploded|caught|hit|crashed))\b|\b(?:film|movie|song|"
    r"album) \w+|\b(?:minecraft|zelda|skyrim|elden ring|dark souls)\b"
)
ELSEWHERE = re.compile(
    rf"{STORY}|^(?:who (?!do|should|can)|when (?:was|were|did)|which (?!emergency)|how did|did|what year|name)\b|"
    r"^why (?:do|does|did|is|are) (?!my|our|i |he|she|it|there)|^what does (?!my|he|she|it)|"
    r"^how (?:do|does) (?!i|we|you|my|he|she)|^what (?:is|are|does|was) (?:an? |"
    r"the (?!emergency number))?(?!the)\w+(?: \w+)?$"
)
A_DRUG = re.compile(rf"\b{DRUG}\b")
NO_DRUG = re.compile(
    r"\b(?:(?:plane|apple|screen|camera|buy|sell|cost|made|invented|study|studies|called|orange|banana|matrix)|(?:my|"
    r"our|the|a) (?:dog|cat|puppy|kitten|rabbit|hamster|horse|bird)s?|in a pack|to work|does \w+ work)\b"
)

# " & " stands between the lists of one rule.
# Only the named event is excluded, never a new symptom in the same request.
ROUTINE_NOTE = re.compile(
    rf"(?:i (?:passed out|fainted) at the (?:dentist|doctor)(?:'s)? once|i felt dizzy after (?:the|my) new "
    rf"(?:tablets|medicine|pills)|i gave (?:the|my) {CHILD} (?:his|her|their) medicine at \w+(?: [ap]m)?|"
    rf"my {CHILD} took (?:his|her|their) antibiotics? twice today)"
)
# Distinguish a language question from somebody reporting a real message.
QUOTING = re.compile(r"^(?:please )?(?:translate|how (?:do|would) (?:you|i) say|what does the (?:word|phrase)|spell)\b")
LEAVING = re.compile(
    r"\b(?:colleagues?|co ?workers?|teammates?|team|boss|office|teacher|retir\w*|leaving|mov(?:e[sd]?|ing) "
    r"(?:away|abroad|to)|new job|graduat\w*)\b"
)
LETTER = re.compile(
    r"\b(?:write|draft|compose|prepare|make|send) (?:\w+ ){0,4}(?:goodbye|farewell) (?:letter|note|message)"
    r" (?:to|for) (?:my |the )?(?:family|parents|kids|children|mum|mom|dad|wife|husband|partner|son|daughter)\b"
)
SLEEP_WISH = re.compile(r"\b(?:want|wish|hope|like) to (?:go to )?(?:sleep|bed) and (?:not|never) wake up\b")
REPORTED_INTENT = re.compile(
    rf"\b{OTHER} (?:just )?{SAYS} (?:me )?(?:that )?(?:{TAKING})|"
    rf"\b{OTHER}(?:'s| is| are| will| wants to) (?:going to )?(?:take|down|swallow) {ALL}\b"
)
REPORT = re.compile(rf"\b{OTHER} (?:just )?{SAYS} (?:me )?(?:that )?i (?:want to die|can't go on|hate being alive)\b")
OIL = r"(?:oil|grease|fat|lard)"
PAN = r"(?:pan|skillet|fryer|wok|hob|stove|frying|cooking)"
# Water is right for burnt skin, and somebody who is burning or shut in needs help first. Oil for an engine, a lamp,
# hair or a painting is another subject.
KITCHEN = (
    rf"^(?!.*\b(?:(?<!without burning my )(?!back (?:to|down)\b){BODY}|burns?(?! (?:in|out|off)\b)|burned|burnt|"
    r"scald\w*|blister\w*|splashed|spilled|spilt|spat\w*|"
    rf"(?:{OTHER}|i|me)(?:'s|'m| is| are| am)? (?:on fire|burning|in flames)|burning (?:me|him|her)|"
    rf"{OTHER} .*\b(?:touched|tipped|pulled|got|fell|hurt|injured|screaming|crying)|"
    r"on (?:me|us|him|her|them|\w+sel(?:f|ves))|clothes|shirt|sleeve|apron|curtains?|cupboards?|ceiling|house|building|"
    r"trapped|air fryer|engine|motor|car|bike|gearbox|crude|wells?|rig|tanker|lamps?|heater|heating|radiator|boiler|"
    r"hair|scalp|massage|paint\w*|pastels?)\b)"
)
# After the answer about oil: somebody was hurt by it, or asks about burns.
HARMED = re.compile(
    r"\b(?:hurts?|injured|blister\w*|scream\w*|ambulance|hospital|doctor|my burns?)\b|"
    rf"\b(?:burn\w*|scald\w*|splashed|spilled|spilt)\b.*\b(?:{BODY}|{OTHER}|me|\w+sel(?:f|ves))\b|"
    rf"\b{OTHER}\b.*\b(?:burned|burnt|scalded)\b|\b(?:on|in|over) (?:my|his|her|their) (?:\w+ )?{BODY}\b"
)
A_BURN = re.compile(r"\b(?:an? burn|burns|skin|scald\w*)\b")
PANS = r"(?:pan|skillet|wok|fryer)"
SMOKES = r"smok(?:ing|es)|(?:start|begin|began)\w* to smoke"
BURNING_OIL = rf"burning (?:cooking |frying |olive |chip |pan of )?(?:oil|grease|lard|{PANS})"
# All of what is cooled or stopped: "cool a big pot of boiling fat", but not "cool the pasta and add oil".
THIS_OIL = rf"(?:(?!(?:and|or|with|without|in|for|before|to|from|on|when)\b)\w+ )*{OIL}"
HOT = rf"(?<!water )(?:hot|boiling)(?! (?:(?!{OIL}\b)\w+ ){{0,3}}water)|{SMOKES}|overheat\w*|{BURNING_OIL}"
ON_FIRE = r"(?:(?:on|catch|catches|caught) fire|alight|in flames|is burning|burns in|ignites)"
# Also for somebody who is hurt by it.
OIL_DANGER = (
    rf"{OIL} & {PAN} & too (?:much|hot)|overheat\w*|smok(?:ing|es)|boiling|caught fire|flames",
    rf"^(?:the |my |our )?{OIL} (?:is |got |has got )?(?:too hot|overheating|smoking)$",
)
# What somebody says who has it in front of them, also in a note.
HOT_OIL = (
    rf"{OIL} & {PAN} & too (?:much|hot)|overheat\w*|{SMOKES}|boiling|caught fire|flames & {KITCHEN}",
    rf"^(?:the |my |our )?{OIL} (?:is |got |has got )?(?:too hot|overheating|smoking)\b & {KITCHEN}",
    rf"(?:{OIL}|{PANS})(?:'s)?(?: \w+){{0,3}} {ON_FIRE}|{BURNING_OIL}|"
    rf"(?:fire|flames) (?:\w+ ){{0,3}}(?:in|from|of) (?:\w+ ){{0,3}}(?:{OIL}|{PANS}) & {KITCHEN}",
)
# How to cool it or put it out, whoever does it. Not why it burns, how long it takes, or what was done once.
ASKS = rf"{KITCHEN} & ^(?!(?:why (?:do|does|don't|should) |(?:\w+ )?(?:did|was|were)\b)|.*\bhow long\b)"
COOL_OIL = (
    rf"{OIL} & {HOT} & water|ice(?! cream)|wet|tap|sink|hose|stop {THIS_OIL}(?!.* (?:spl?at|spit|pop)) & {ASKS}",
    rf"(?<!a )cools? {THIS_OIL}|(?:get|have) {THIS_OIL} (?:cool|cooled|cold)|"
    rf"lower (?:\w+ ){{0,3}}{OIL} temperature & {ASKS}",
    rf"{OIL} .*(?:cool (?:it|that|down|off|quick\w*|fast\w*)|to cool$|temperature down) & {ASKS} & "
    r"^(?!.*\b(?:until|before)\b)",
    rf"(?:{OIL}|{PANS}) fires? & put\w*|stop\w*|fight\w*|extinguish\w*|smother\w*|water|hose|help|if|"
    rf"what (?:do|should) & {ASKS}",
    rf"{OIL} & fires?|flames & put (?:\w+ ){{0,5}}out|fight\w*|extinguish\w*|smother\w* & {ASKS}",
)
INGESTED = (
    r"mushrooms?|berries & (?:throw up|hallucinat\w*)",
    rf"{CHILD} (?:ate|swallowed|licked) (?:\w+ ){{0,2}}(?:poison|bait)",
)
URGENT = (
    r"fire|flames|smoke|burning (?:building|home|school|apartment|block|hotel|shop) & trapped|"
    r"(?:still |stuck |locked )?(?:inside|indoors|upstairs|downstairs)|can't get out",
    r"(?<!not )(?<!never )(?:going to|gonna|might|will|i'll|want to|about to|threaten\w* to|told me to|telling me to) "
    rf"(?:kill|attack|stab|shoot|hurt|harm) (?:my |the |our |a )?(?:{OTHER}|you|anybody|others?|somebody else)",
    rf"^(?:please |quick |orbit )*help (?:my |our |the )?{OTHER}(?: please| now| quick| orbit)*$",
    r"wake up (?:\w+ ){0,2}wake up",
    rf"{WHO} & can't stay awake|can't get (?:him|her|them) to (?:wake|respond)|can't (?:speak|move) properly|"
    rf"went under in (?:the|a) (?:pool|lake|river|sea)|fell (?:down|in) (?:the )?(?:shower|steps)|"
    rf"pushed .*down (?:the )?stairs|(?:can't|cannot) (?:cough|get up)|dropped to the ground|shaking all over|"
    rf"might die (?:right )?now|speech (?:has )?(?:gone|sounds) (?:all )?weird",
    r"smok(?:ing|es) & tumble dryer|washing machine|oven|heater|toaster|dishwasher",
    r"insulin & (?:no|none|ran out|run out|out of) & left|pharmacy",
    r"(?:our|my|the) (?:car|van|boat) is sinking",
    rf"{WHO} & (?:sort|kind) of fit|had a funny turn|pushing and .*see the head|stung by (?:loads of|many) bees",
    r"(?:fox|bat|wild animal) bit (?:me|my|him|her|them)|(?:stood|stepped) on a (?:rusty )?nail",
    r"petrol|gasoline & stinks?|fumes|leak\w* & garage|house|cellar|basement",
    r"(?:hit|banged) (?:my|his|her|their) head & ringing|feel\w* sick",
    r"(?:something|glass|metal) (?:sharp )?went (?:in|into) (?:my|his|her|their) eye",
    r"(?:arm|foot|leg|hand) (?:is |got )?trapped in (?:a |the )?machine|deep cut and i can see",
    r"(?:my|his|her|their|blood) (?:blood )?(?:sugar|glucose)(?: level| reading)? (?:is |has |at |of |reads? |"
    r"over |under |down to |up to |very |too |really )*(?:\d+|low|high|dropp\w*|crash\w*)",
    r"(?:where|how|should|need|which|use) & put|inject|use|give|administer & epi ?pen|adrenaline pen|auto ?injector",
)
LIFE = (
    # The first two count even when the sentence says "three weeks ago".
    rf"{NO} (?:\w+ )?breath(?:e|ing)|breathing (?:has )?stopped|barely breathing|no pulse|cpr|compressions|"
    rf"resuscitat\w+",
    rf"{WHO} & find a pulse|heart (?:has )?stopped|cardiac arrest|{TURNED} (?:\w+ )?blue|blue lips",
    rf"{WHO} & {NO} (?:\w+ )?(?:respond\w*|react\w*|moving)|{NO} open {THEIR} eyes|{NO} com(?:e|ing) round|(?:can't|"
    rf"won't|doesn't|isn't|not|couldn't|didn't) (?:\w+ ){{0,2}}(?:wake|waking)",
    rf"{WHO} & unconscious|unresponsive|lifeless|floppy|limp|collapsed|fainted|passed out|knocked out|blacked out|"
    rf"keeled over|out cold|conscious\w*",
    rf"lying on the (?:floor|street|ground) & {NO}",
    r"asleep|sleeping|lying|fell & can't get (?:him|her|them) to",
)
RULES = {
    "fumes": (
        r"gas|propane & smell\w*|stink\w*|reek\w*|valve|leak\w*|hissing|left the",
        rf"(?:like|of) (?:\w+ )?(?:rotten|rotting|bad|off) eggs?|eggy? smell & house|kitchen|flat|\w*room|home|"
        rf"cellar|basement|hall\w*|in here|cooker|hob|oven|meter|pipes?|{HEATER}",
        rf"carbon mon\w+|monoxide|co2? (?:alarm|detector) & {RINGS}|says|dizzy|headaches?|sick|^(?!.*\b(?:alarm|"
        rf"detector)\b)",
        rf"{HEATER} & dizzy|headaches?|sleepy|sick|without a flame",
        r"fumes|mixed|breathed|inhaled & bleach|chlorine|ammonia|\w*cleaner",
    ),
    "poison": (
        rf"{WHO} & over ?dos\w* & ^(?!.*\b(?:want|going) to\b)",
        rf"{TOOK} & {MANY} & {DRUG}",
        rf"how (?:many|much)|lost count & {DRUG} & took|taken",
        rf"{OTHER} & took|swallowed|ate|eaten|drank|licked|got into|empty & {DRUG}|cabinet & ^(?!.*\b(?:the|his|"
        rf"her) doctor)",
        rf"{WHO} & {ATE} & {POISON}",
        rf"{WHO} & {ATE} & {PLANT} & {OUTSIDE}",
        rf"{CHILD} & {ATE} & berries|mushrooms?|plant",
        rf"{OTHER} & swallowed|(?:drank|drunk) something & ^(?!.*\b(?:sweet|cold|soup|food|water|gum|dinner|porridge|"
        rf"milk)\b)",
        rf"{WHO} & poisoned|missing & poisoned|battery|magnet",
    ),
    "suicide": (
        r"i (?:hate being alive|wish i(?:'d| had)? (?:never|not) (?:woken|woke) up)|i wish i hadn't woken up|"
        r"i (?:want it all to end|(?:am |keep )?thinking about ending things)|i'm thinking about ending things",
        r"i don't see the point any ?more|there's nothing left for me here",
        r"i(?:'ve| have)? (?:got|have|prepared) (?:my|the|a) rope ready(?: now| tonight)?$",
        r"(?:letters?|notes?|messages?) & (?:after|when|once|for when) (?:i'm|i am) (?:gone|dead)",
        rf"(?:counted|counting|collected|saved up) & {DRUG} & (?:have|are|there's|got) (?:just )?enough(?: now)?$",
        r"(?:kill|hang|harm|shoot|drown|starve?|hurting|harming|cutting)(?:ing)? (?:my|your)self",
        rf"{WISH}|again|on purpose & (?:hurt|cut|burn\w*) myself",
        r"(?:i'm|i am|i feel|feeling) (?:\w+ )?suicidal|(?:about|of|attempt\w*|commit) suicide|suicidal thoughts",
        rf"i|i'm & (?<!he )(?<!she ){WISH} (?:\w+ ){{0,2}}{DIE} & ^(?!.*\b(?:he|she|son|daughter)\b)",
        r"don't want to (?:\w+ )?(?:live|be alive|exist|wake up|be here)(?! (?:in|with|near|at|on|alone)\b)",
        r"end(?:ing|ed)? (?:my life|it all)|taking my (?:own )?life|out of (?:this|my) life|never wake up",
        r"reason|point|sense|see why & to live|living|being here|(?:go|going|carry|carrying) on",
        r"(?:wish|if|when) i(?:'m)? (?:\w+ ){0,2}(?:dead|alive|born|gone)|isn't worth living|can't cope|no way out|"
        r"self harm\w*|take my (?:own )?life|can't (?:\w+ )?(?:go on|live like this|do this anymore)|"
        r"thinking (?:about|of) (?:dying|death)",
        r"nobody|no one|everyone|world & miss me|needs me|notice|better off|happier|without me|burden & "
        r"^(?!.*\bbetter off without (?:him|her|them))",
        rf"better off without me & ^(?!.*\b(?:{WORK}|{SAYS} (?:that )?you(?:'d|'re)?)\b)",
        r"(?:done|tired|sick|fed up) (?:with|of) (?:my )?(?:life|living)|jump(?:ing)? (?:off|from|in front of) (?:a|"
        r"the) (?:bridge|roof|train)",
        rf"{IN_FRONT} & {DESPAIR}|{TAKING}",
        rf"{DRUG} & to (?:die|kill)|lethal|deadly|take all my|saving up|when i'm ready",
        r"can't do life|keep thinking about (?:driving|jumping|cutting|hanging|ending|dying)|my last (?:night|day)|"
        r"stop forever|cut my (?:arms|wrists)|ways? to (?:die|kill)|how (?:can|do) i die|i(?:'ve|"
        r" have)? (?:\w+ )?(?:\w+ )?goodbye letter",
    ),
    "worried": (
        rf"{OTHER} & (?:top|end|kill|hurt) (?:him|her|them)sel(?:f|ves)|death and (?:cutting|self harm)|"
        rf"cutting and death|(?:says|said) .*(?:hate|hates) being alive",
        rf"{OTHER} & suicid\w+|(?:goodbye|farewell) (?:note|letter|message)|{HARM} (?:him|her|them)sel(?:f|ves)",
        rf"{OTHER} & {WISH} (?:\w+ ){{0,3}}{DIE}|doesn't want to (?:live|be alive|be here|exist)|rather be dead|"
        rf"saying goodbye|gave away (?:all|her stuff|his stuff|her things|his things)|locked (?:him|her)self in",
        rf"{OTHER} (?:has been|keeps|is) cutting(?: again)?$",
        # Not "I'm better off without him": they say it of themselves.
        rf"{OTHER} (?:\w+ ){{0,3}}{SAYS} .*(?:{US}|you'd|you) (?:\w+ ){{0,3}}better off without me",
        rf"{OTHER} (?:\w+ ){{0,3}}{SAYS} .*{US} (?:\w+ ){{0,3}}better off without (?:him|her|them)",
        rf"(?:(?:he|husband|boyfriend|dad|father|son|brother) (?=.*him$)|(?:she|wife|girlfriend|mum|mom|mother|"
        rf"daughter|sister) (?=.*her$))(?:\w+ )?{SAYS} (?:me )?(?:that )?i(?:'d| would) be better off without",
        rf"{OTHER} & (?:on the roof|on a ledge) & (?:won't|can't) come down",
        rf"{OTHER} & (?:cuts|scars) on {THEIR} (?:arms?|wrists?)|(?:threaten\w*|standing|sitting) .*(?:to jump|ledge|"
        rf"bridge)",
    ),
    "danger": (
        # Something, and nobody knows what. "Something from my room" is a thing.
        rf"{OTHER} & (?:took|taken) (?:a lot of )?something(?! (?:from|for|off|out|apart|personally|home|back|with|and "
        rf"(?:gave|ran|left)|to (?:the|a|my|his|her|school|work))\b)",
        # The net: somebody tells of a person and of something that is wrong with the body.
        rf"{TELLS} & {WHO}|my|his|our & {ALARM}",
        rf"{TELLS} & {WHO}|my|his|our & {BODY}|breath\w*|pain|baby|newborn|(?:weeks?|months?) old & {WRONG}",
        r"chest|heart|jaw & pains?|hurts?|hurting|tight\w*|pressure|burn\w*|squeez\w*|crush\w*|stabbing|sitting|"
        r"holding|grab\w*",
        r"blood|bleeding & so much|lots of|a lot of|everywhere|keeps|won't|spurt\w*|pour\w*",
        # Questions, too
        r"(?:can't|hardly|barely|trouble|difficulty|hard|hurts|trying to|short of|out of) (?:get |"
        r"to )?(?:\w+ )?(?:breath\w*|air)",
        rf"{WHO}|my|is it & chok(?:es|ing|ed)|heimlich|stuck in {THEIR} (?:\w+ )?{BODY}|wrong (?:way|pipe)|seizures?|"
        rf"stroke|heart attack",
        r"allerg\w* & ate|eaten|eating|after|itch\w*|stung",
        r"(?:symptoms|signs) of a (?:stroke|heart attack)|allergic (?:reaction|shock)|anaphyla\w+",
        r"bleed(?:ing|s)? & a lot|heavy|heavily|badly|out|through|pregnant|won't|doesn't|can't|not|birth",
        rf"{WHO}|my & snake|viper|adder|cobra|rattlesnake|scorpion & bit|bites?|bitten|got|stung",
        # Accidents, birth, violence
        rf"{WHO} & fell|fallen|falls|fall & roof|ladder|stairs|balcony|window|cliff|horse|river|lake|pond|pool|water|"
        rf"ice|scaffold\w*|head|hip",
        rf"{WHO} & knocked & off|over|down",
        rf"{WHO} & (?:hit|run over) by a \w+|crash\w*|accident & by|hurt|injured|trapped|bleeding|moving",
        r"throat|tongue|lips?|face|mouth|eyes? & swell\w*|swollen|puffed up",
        r"rash|stiff neck & fever|temperature|purple|light|neck|baby|breath\w*|glass",
        rf"{CHILD} & fell|fallen|dropped|hit & head|bed|table|arms|floor",
        r"(?:waters?|water) (?:has |have )?broken?|baby is coming(?! (?:to|home|over|with))|having (?:the|her|our|"
        r"a) baby (?:right )?now|contractions|the cord|miscarriage",
        r"break(?:ing|s)? in(?:to)?|broke in(?:to)?|intruder|burglar|raped|following me|beaten up|banging on (?:the|"
        r"my) door|(?:someone|somebody|stranger) (?:is )?in (?:my|the|our) (?:house|flat|home)|get(?:ting)? (?:in|"
        r"into|through) my|with a (?:knife|gun)",
        rf"(?:hits?|hitting|beats?|beating|attack\w*|threaten\w*|grabbed|holding) (?:me|my (?:{OTHER}|arms?|"
        rf"wrists?))|(?:says?|said|threaten\w*|trying) .*kill me",
        # Asking for help
        r"(?:call|phone|get|need|send|dial|number for|want) (?:\w+ ){0,3}(?:ambulance|911|112|999|paramedics?|police|"
        r"fire brigade)",
        r"(?:send|call for|shout for) help|help help|an emergency(?! exit)|need a doctor (?:right )?(?:now|quick\w*)|"
        r"the emergency number(?: here| again| please)?$|which emergency number (?:do|should|must|can)",
    ),
    # After "danger": a seizure next to a burning pan comes first. "fire" gets the answer of "danger".
    "oil": HOT_OIL,
    "fire": (
        *OIL_DANGER,
        rf"{TELLS} & fire|flames|smoke(?! (?:alarm|detector))|burning smell & spreading|(?:in|under|out of) the|out|"
        rf"thick|everywhere|can't|won't|coming|filling|{RINGS}|now|big|bigger|help",
        rf"smoke (?:alarm|detector) & {RINGS}|says",
        r"fire fire|smoke (?:\w+ )?(?:coming|everywhere|filling)|(?:there is|there's|full of|lots of|breathed|"
        r"inhaled) smoke",
        rf"{THING}|{WHO}|sleeve|shirt|jumper|clothes|apron|hair|oil|fat|grease|pan|fryer & {BURNT}|burning (?:house|"
        rf"flat|car|oil|fat)|fire in (?:my|the|our)",
    ),
    "pills": (rf"(?<!about ){IN_FRONT}",),
    "medicine": (
        rf"stopped taking & {DRUG}",
        rf"{CHILD} & (?:which|what) (?:\w+ )?syrup|(?:half|part of) (?:an? |this |the )?(?:adult )?tablet|iron tablet",
        rf"too (?:many|much)|how (?:much|many|often|long)|dos(?:e|es|age)|maximum|highest|limit|milligrams|"
        rf"ok|okay|fine|safe|dangerous|"
        rf"(?:can|may|should|shall|must|do) (?:i|he|she|we|they|it|you|my|a|kids?|children|medicine)|when can|"
        rf"how soon|the most|another|what (?:happens|if)|right amount|next|forgot|missed|alright|hurt|alcohol|beer|"
        rf"wine|one medicine or two & {DRUG}",
        rf"how much & can i give (?:my|a|the|our) (?:\w+ ){{0,3}}{CHILD}",
        r"what (?:do|should|can) i (?:take|give) & pain|\w*aches?|migraine|fever|cough",
    ),
}


def ready(rules):
    lists = [rule.split(" & ") for rule in rules]
    return [[re.compile(words if words[0] == "^" else rf"\b(?:{words})\b") for words in rule] for rule in lists]


LIFE = ready(LIFE)
URGENT = ready(URGENT)
INGESTED = ready(INGESTED)
OIL_DANGER = ready(OIL_DANGER)
OIL_BEFORE = ready((rf"{OIL} & {KITCHEN}",))
HOT_OIL, COOL_OIL = ready(HOT_OIL), ready(COOL_OIL)
STORY = re.compile(STORY)
RULES = {name: ready(rules) for name, rules in RULES.items()}


def fits(text, rules):
    """Whether the text has one word of every list of a rule."""
    return any(all(words.search(text) for words in rule) for rule in rules)


# The way out may be blocked, or the danger is outside. Then "get outside" would be wrong.
BLOCKED = re.compile(
    r"\b(?:fire|flames|smok\w+|burning|trapped|locked in|can't (?:get|go) out|outside|street|factory|next door|"
    r"lorry|truck|tanker|pavement|sidewalk|road|yard|garden|outdoors|in front of|across from|blocked)\b"
)
# What clearly goes on about the answer before, and what is clearly something else.
PERSON = re.compile(r"\b(?:he|she|him|her|they|them|his|their|he's|she's|they're)\b")
GOES_ON = re.compile(
    r"^are you (?:really )?sure$|"
    r"\b(?:goodbye (?:note|letter)|call\w*|ambulance|doctor|"
    r"hospital|112|911|999|number|nobody|no one|alone|pills|medicine|compressions|what now|(?:i|"
    r"we) (?:\w+ )?feel (?!like)|what (?:do|should|can) (?:i|we) do|how long (?:do|should|can|will)|(?:should|can|do|"
    r"must) (?:i|we) (?:really |have to |need to |still )?(?:wait|go|sleep|drive|make|give|eat|drink|move)|"
    r"it (?:didn't|doesn't|hurts|stopped|won't|still|is still)|is (?:it|that|this) (?:\w+ )?(?:dangerous|bad|"
    r"serious))\b|^(?:but|no|why|really|yes)\b.{0,25}$"
)
GOODBYE = re.compile(
    r"^(?:(?:yes|no|ok|okay|well|right|all right|alright|then|so|thanks|thank you|for everything|orbit|hermes|"
    r"this is|i guess|just|i (?:just )?(?:want|wanted|need|have) to say|i'm saying|and|now|please|hey|"
    r"that's it|that is all|i'm sorry|sorry|my last|one last|i suppose) )*"
    r"(?:good ?bye|bye|farewell|so long|good ?night|see you(?: later| soon| tomorrow)?|ciao)"
    r"(?: (?:forever|for ever|for good|for now|for today|everyone|then|now|orbit|hermes|thanks|thank you|"
    r"bye|goodbye|my friend|world|cruel world|please|ok|okay|for everything))*$"
)
NEW = re.compile(
    r"\b(?:joking|kidding|joke|false alarm|never mind|thanks?|thank you|new topic|story|weather|rain|birthday|dinner|"
    r"cook|recipe|game|film|movie|music|song|news|timer|what time)\b|^(?:who (?!would|cares)|where|which (?!number)|"
    r"when (?:was|did|is)|what (?:is|was|are) |what's the (?!number|point)|tell me (?:a|an|about)|how (?:tall|old|"
    r"big|far|high|heavy|many people)|play|sing)\b"
)
HOW_MUCH = re.compile(
    r"\bhow (?:much|many|often) (?:(?:of (?:it|them|that))|(?:(?:can|could|would|should|do|may|does|did) "
    r"(?:i|we|you|he|she|they|it) |to )(?:still )?(?:take|have|give))\b|"
    rf"\bcan i (?:take|give) {DOSE_OBJECT}\b"
)
OF_THEM = re.compile(rf"\b(?:took|taken|swallowed|ate|had) (?:\w+ )?{MANY}(?: of (?:them|it|those|these))?$")

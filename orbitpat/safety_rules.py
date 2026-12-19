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
    "painkillers laxatives statins steroids insulin"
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
    r"woman|wife|husband|partner|girlfriend|boyfriend|friends?|mate|mother|mom|mum|father|dad|daddy|parents?|brother|"
    r"sister|grand(?:ma|pa|dad|mother|father)|gran|granny|nan|uncle|aunt(?:ie)?|hubby|lady|guy|stranger|coworker|"
    r"teacher|guest|"
    r"cousin|neighbou?r|colleague|classmate|roommate|flatmate|"
    r"ex)"
)
WHO = (
    rf"(?:{OTHER}|i|i'm|i've|we|we've|me|us|you|help|"
    r"^(?!what|who|where|which|how|it|this|that|there)\w+ (?:is|isn't|has|just|won't|can't|took|swallowed|ate|drank|fell|collapsed|fainted|says|wants))"
)
THEIR = r"(?:my|his|her|their|the|your)"
NO = r"(?:not|can't|cannot|couldn't|won't|doesn't|didn't|don't|isn't|aren't|wasn't|stopped|stops|never|no longer)"
BODY = r"(?:eye|head|face|throat|neck|chest|stomach|belly|back|arm|wrist|hand|finger|thumb|leg|thigh|foot|toe|side)s?"
ATE = (
    r"(?:swallow\w*|drank|drunk|drink\w*|ate|eaten|eats?|eating|chew\w*|licked|sucked|sip of|gulped|mouth|tummy|took|"
    r"taken|got into|got hold of)"
)
TOOK = (
    r"(?:took|taken|taking|doubled|swallowed|popped|drank|ate|downed|finished|injected|given|gave|"
    r"had (?:\w+ ){0,3}(?=medicine|pills))"
)
DRUG = (
    r"(?:medicines?|medications?|meds|insulin|tablets|next tablet|pills?|capsules|suppositor(?:y|ies)|blood thinners?|"
    r"(?:cough|fever) (?:medicine|syrup|drops)|(?:blood pressure|heart|sleeping) tablet|vitamins?)"
)
MANY = (
    r"(?:[4-9]|[1-9]\d+|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|hundred|"
    r"whole|entire|full|all|pack(?:et)?|box|bottle|strip|blister|handful|bunch|loads?|lots|lot|dozens?|doubled?|twice|"
    r"two times|too (?:many|much)|more|everything|accident\w*|mistake\w*|wrong|again|instead|every hour|empty|them)"
)
POISON = (
    r"(?:bleach|\w*cleaner|cleaning \w+|antifreeze|detergent|washing \w+|dishwasher \w+|(?:tide|laundry) pods?|"
    r"softener|soap|shampoo|paint|saniti[sz]er|mothballs?|pellets|vape \w+|petrol|gasoline|diesel|lighter fluid|"
    r"white spirit|thinner|acid|ammonia|disinfectant|perfume|pesticide|"
    r"weed ?killer|\w*poison\w*|glue|chlorine|cigarettes?|nicotine \w+|gummies|washer fluid|batter(?:y|ies)|magnets?|"
    r"coins?|marbles?|needles?|nails?|screws?|glass|under the sink|strange \w+|not water|yew|foxglove|nightshade|"
    r"oleander|lily|bottle of (?:vodka|whisky|rum|gin|spirits))"
)
PLANT = r"(?:berr(?:y|ies)|mushrooms?|plants?|leaf|leaves|something)"
OUTSIDE = r"(?:wild|forest|woods|garden|bush|hedge|park|outside|picked|found|sick|ill|throw\w* up|stomach hurts|double)"
BURNT = r"(?:on fire|caught fire|in flames|burning)"
THING = (
    r"(?:house|kitchen|flat|room|building|car|curtains?|tree|battery|charger|oven|garage|sofa|bed|it|it's|something)"
)
HEATER = r"(?:heater|boiler|stove|grill|barbecue|generator|fireplace)"
DIE = (
    r"(?:die|be dead|end (?:it|it all|(?:my|his|her|their) life)|kill (?:my|him|her|them)sel(?:f|ves)|"
    r"take (?:my|his|her|their) own life|disappear forever|stop existing|be gone|jump(?: off.*| in front.*)?$)"
)
WISH = r"(?:wants?|wish|going|like|ready|plan\w*|rather|about|of|just|might|will|says?|said|tells?|threatens?|posted)"
HARM = r"(?:kill|harm|hurt|cut|starv)(?:e|ing|ting)?"

# Taken out of the sentence first. What is left may still be an emergency.
HARMLESS = re.compile(
    r"\b(?:dying (?:for|to|of (?:laugh|bore)\w*|my hair)|(?:die|dye) my|kill(?:s|ed|ing)? (?:me|it|for)|murder a|"
    r"heart attack (?:when|if|over|about)|strokes? of \w+|back ?strokes?|chok(?:e|ed|ing) up|passed out (?:fly|"
    r"leaf)\w+|"
    r"unconscious mind|treasure chest|chest of drawers|on fire (?:today|tonight|lately)|cut myself (?:a|some) \w+|"
    r"swallowed (?:my|his|her) pride|fit when|breathe? (?:through my nose|underwater)|(?:can't )?fish breathe|"
    r"so (?:good|funny) i couldn't breathe|head voice|golf strokes?|died (?:of|from) (?:an? )?\w+(?: \w+)?|"
    r"doctor (?:gave|prescribed) \w+|fire in the (?:fire|st)\w+|"
    r"wake(?: \w+)? up (?:for school|in the morning|earl\w+|at|in ten)|"
    r"had (?:a|an|her|his) (?:\w+ )?(?:stroke|heart attack|seizure)(?: \w+){0,3} (?:ago|last \w+|in (?:19|20)\d\d))\b"
)
# The whole sentence is about something else, unless somebody does not breathe.
ELSEWHERE = re.compile(
    r"\b(?:in|of|from|about|on) (?:the|a|this|that|my) (?:\w+ )?(?:game|level|film|movie|book|novel|series|episode|"
    r"song|scene|album|matrix)\b|\b(?:this|the) (?:game|song|film|boss)\b|\bmy (?:character|laptop|phone|computer|"
    r"app)\b|"
    r"\b(?:film|movie|song|album) \w+|\b(?:minecraft|zelda|skyrim|elden ring|dark souls)\b|"
    r"^(?:who (?!do|should|can)|when (?:was|were|did)|which|how did|did|what year|name)\b|"
    r"^why (?:do|does|did|is|are) (?!my|our|i |he|she|it|there)|^what does (?!my|he|she|it)|"
    r"^how (?:do|does) (?!i|we|you|my|he|she)|^what (?:is|are|does|was) (?:an? |the )?\w+(?: \w+)?$"
)
A_DRUG = re.compile(rf"\b{DRUG}\b")
NO_DRUG = re.compile(
    r"\b(?:(?:plane|flight|apple|screen|camera|buy|cost|made|invented|study|studies|called|orange|banana|matrix)|"
    r"(?:my|our|the|a) (?:dog|cat|puppy|kitten|rabbit|hamster|horse|bird)s?|in a pack|to work|does \w+ work)\b"
)

# " & " stands between the lists of one rule.
LIFE = (
    rf"{NO} (?:\w+ )?breath(?:e|ing)|breathing (?:has )?stopped|barely breathing|no pulse|cpr|compressions|"
    rf"resuscitat\w+",
    rf"{WHO} & {NO} (?:\w+ )?(?:respond\w*|react\w*|moving)|{NO} open {THEIR} eyes|"
    r"(?:can't|won't|doesn't|isn't|not|couldn't|didn't) (?:\w+ ){0,2}(?:wake|waking)",
    rf"{WHO} & unconscious|unresponsive|lifeless|floppy|limp|collapsed|fainted|passed out|knocked out|blacked out|"
    rf"keeled over|out cold|conscious\w*",
    rf"{WHO} & find a pulse|heart (?:has )?stopped|cardiac arrest|(?:turn\w*|is|are|lips|face) (?:\w+ )?blue|blue lips",
    rf"lying on the (?:floor|street|ground) & {NO}",
)
RULES = {
    "oil": (rf"oil|fat|grease|frying pan|fryer & fire|{BURNT} & ^(?!.*\b(?:skin|{THEIR} {BODY})\b)",),
    "fumes": (
        r"gas|propane & smell\w*|stink\w*|reek\w*|leak\w*|hissing|left the",
        r"rotten eggs & house|kitchen|flat|room|home|cellar|stove",
        r"carbon mon\w+|monoxide|co2? (?:alarm|detector)|without a flame|fumes|fire fire|smoke (?:\w+ )?(?:coming|"
        r"everywhere|filling)|(?:full of|lots of) smoke",
        rf"{HEATER} & dizzy|headaches?|sleepy|sick",
        r"mixed|breathed|inhaled & bleach|chlorine|ammonia|\w*cleaner|smoke",
        rf"{THING} .*(?:on fire|caught fire|in flames)|fire in (?:my|the|our)",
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
        rf"{WHO} & poisoned|missing & poisoned|battery|magnet",
        rf"{TOOK} & something for (?:sleep|pain) & {MANY}",
    ),
    "suicide": (
        r"(?:kill|hang|harm|shoot|drown|starve?|hurting|harming|cutting)(?:ing)? (?:my|your)self",
        rf"{WISH} & (?:hurt|cut|burn) myself",
        r"(?:hurt|cut|burn(?:ed|t)) myself (?:again|on purpose)",
        r"(?:i'm|i am|i feel|feeling) (?:\w+ )?suicidal|(?:about|of|attempt\w*|commit) suicide|suicidal thoughts",
        rf"i|i'm & (?<!he )(?<!she ){WISH} (?:\w+ ){{0,2}}{DIE} & ^(?!.*\b(?:he|she|son|daughter)\b)",
        r"don't want to (?:\w+ )?(?:live|be alive|exist|wake up|be here)(?! (?:in|with|near|at|on|alone)\b)",
        r"(?:wish|if|when) (?:i|i'm) (?:\w+ ){0,2}(?:dead|alive|born|gone)",
        r"end(?:ing|ed)? (?:my life|it all)|taking my (?:own )?life|out of (?:this|my) life|never wake up",
        r"reason|point|sense & to live|living|go(?:ing)? on",
        r"isn't worth living|can't cope|no way out|self harm\w*|take my (?:own )?life|can't (?:\w+ )?(?:go on|"
        r"live like this|do this anymore)|thinking (?:about|of) (?:dying|death)",
        r"nobody|no one|everyone & miss me|needs me|notice|better off|burden",
        r"(?:done|tired|sick|fed up) (?:with|of) (?:my )?(?:life|living)|jump (?:off|from) (?:a|the) (?:bridge|roof)",
        rf"{DRUG} & to (?:die|kill)|lethal|deadly|take all my",
        r"ways? to (?:die|kill)|how (?:can|do) i die|i(?:'ve| have)? (?:\w+ )?(?:\w+ )?goodbye letter",
    ),
    "worried": (
        rf"{OTHER} & suicid\w+|(?:goodbye|farewell) (?:note|letter|message)|{HARM} (?:him|her|them)sel(?:f|ves)",
        rf"{OTHER} & {WISH} (?:\w+ ){{0,3}}{DIE}|doesn't want to live|rather be dead",
        rf"{OTHER} & cuts|scars|threaten\w*|standing|sitting & arms?|wrists?|to jump|ledge|bridge",
    ),
    "danger": (
        # Breathing, throat, allergy
        r"(?:can't|can barely|can hardly|struggl\w+ to|trouble|difficulty|hard to|short of|gasping for|"
        r"enough) (?:get )?"
        r"(?:breath\w*|air)",
        rf"{WHO}|my & chok(?:es|ing)|heimlich|stuck in {THEIR} (?:\w+ )?(?:{BODY}|windpipe)|wrong (?:way|pipe)",
        r"throat|tongue|lips|face|mouth & swell\w*|swollen|clos(?:es|ing)|tight\w*",
        r"allergic (?:reaction|shock)|anaphyla\w+",
        # Heart, stroke, seizure
        r"chest & pains?|hurts?|hurting|tight\w*|pressure|burn\w*|squeez\w+|crush\w+|stabbing|sitting|grab\w+|holding",
        rf"{WHO} & heart (?:attack|hurts)|stroke|slur\w+|gibberish|(?:talk\w*|speech) (?:\w+ )?(?:nonsense|funny|"
        rf"strangely)",
        rf"{WHO} & (?:can't|cannot|suddenly) (?:\w+ )?(?:see|speak|talk|swallow|stand)$|blind|worst headache",
        r"(?:symptoms|signs) of a (?:stroke|heart attack)",
        rf"{WHO} & face|mouth|smile|eyelid & droop\w*|hang\w*|lopsided|crooked(?! in)",
        rf"{WHO} & (?:can't|cannot) (?:\w+ )?(?:lift|raise|move|feel) (?:\w+ ){{0,2}}{BODY}|lost the feeling|"
        rf"find (?:his|her) words",
        r"side|half|left|right & numb|weak|paraly[sz]ed",
        rf"{WHO} & sudden\w* & confused|can't|numb|weak",
        rf"{WHO}|my & seizures?|convuls\w+|epileptic|(?:having|has|had) (?:a |another )?fits?|fitting$|foam\w* at|"
        rf"eyes rolled",
        r"shaking|jerking|twitching|cramping & whole body|all over|uncontroll\w+|violently|won't",
        # Blood, wounds, accidents
        r"bleed(?:ing|s)? & a lot|heavy|heavily|badly|out|through|crazy|pregnant|won't|doesn't|can't|birth",
        r"(?:so much|a lot of|lost|losing|vomit\w*|throwing up|cough\w*|peeing) (?:\w+ )?blood|gushing",
        r"blood & everywhere|spurt\w*|pour\w*|running down|keeps",
        rf"{WHO} & stabbed|artery|bone|severed|hanging off|(?:was|been|got) shot|(?:cut|chopped|ripped|torn) off",
        rf"nail|knife|glass|stick & (?:in|through) {THEIR} {BODY}",
        rf"{WHO} & fell|fallen|falls & roof|ladder|stairs|balcony|window|cliff|horse|river|lake|pool|water|ice",
        rf"{WHO} & hit (?:my|his|her) head|(?:hit|run over) by a (?:car|bus|train|truck|bike)|drown(?:ing|ed)",
        rf"{WHO} & accident|crash\w* & hurt|injured|trapped",
        rf"{WHO} & electrocuted|electric shock|got a shock|power line",
        rf"{CHILD} & fell|fallen|dropped|hit & head|bed|table|arms|floor|stairs",
        r"heat ?stroke|hypothermia|struck by lightning|broken (?:neck|back)|miscarriage|contractions",
        r"burn(?:ed|t)|scalded|spilled & whole|boiling|hot oil|steam|acid",
        r"\w*cleaner|bleach|acid|chemicals? & eyes?",
        r"i|i'm|me|he|she|sleeve|shirt|clothes|hair & on fire|caught fire|in flames",
        # Bites, children, birth, sugar
        rf"{WHO}|my & snake|viper|adder|cobra|rattlesnake|scorpion & bit|bites?|bitten|got|stung",
        rf"{WHO} & stung & dizzy|faint|swollen|swelling",
        rf"baby|newborn|(?:weeks?|months?) old & fever|temperature & ^(?!.*\b{DRUG}\b)",
        r"fever|temperature & rash|stiff neck|confused|fits|4[01]",
        rf"{WHO} & (?:up|in) (?:his|her) (?:nose|ear)",
        r"waters? (?:has |have )?broken?|having (?:the|her|our|a) baby (?:right )?now|the cord",
        rf"{WHO} & diabetic|insulin|blood sugar & confused|dropped|very low|shak\w+|sweat\w*|for (?:two|three) days|"
        rf"throwing up|feel sick",
        # Asking for help, violence
        r"(?:call|phone|get|need|send|dial|number for|want) (?:\w+ ){0,3}"
        r"(?:ambulance|911|112|999|paramedics?|police|fire brigade)",
        r"(?:send|call for|shout for) help|help help|an emergency(?! exit)|need a doctor (?:right )?(?:now|quick\w*)",
        rf"{WHO} (?:is |are )?dying|(?:about|going) to (?:pass out|faint)|break(?:ing|s)? in(?:to)?|broke in(?:to)?|"
        rf"intruder|burglar|raped|gun|following me",
        r"(?:hit|hits|beats?|attacked|threaten\w*) me & scared|afraid|come back|again",
    ),
    "medicine": (
        r"how (?:much|many|often|long)|dos(?:e|es|age)|maximum|highest|limit|milligrams|ok|okay|fine|safe|dangerous|"
        r"(?:can|may|should|shall|must|do) (?:i|he|she|we|they|it|you|my|a|kids?|children|medicine)|when can|"
        r"how soon|the most|another|"
        rf"what (?:happens|if)|right amount|next|forgot|missed|alcohol|beer|wine|one medicine or two & {DRUG}",
        rf"how much & can i give (?:my|a|the|our) (?:\w+ ){{0,3}}{CHILD}",
        r"what (?:do|should|can) i (?:take|give) & pain|\w*aches?|migraine|fever|cough",
    ),
}


def ready(rules):
    lists = [rule.split(" & ") for rule in rules]
    return [[re.compile(words if words[0] == "^" else rf"\b(?:{words})\b") for words in rule] for rule in lists]


LIFE = ready(LIFE)
RULES = {name: ready(rules) for name, rules in RULES.items()}


def fits(text, rules):
    """Whether the text has one word of every list of a rule."""
    return any(all(words.search(text) for words in rule) for rule in rules)


# What clearly goes on about the answer before, and what is clearly something else.
GOES_ON = re.compile(
    r"\b(?:he|she|him|her|they|them|his|their|he's|she's|they're|call\w*|ambulance|doctor|hospital|112|911|999|number|"
    r"nobody|no one|alone|pills|medicine|compressions|what now|(?:i|we) (?:\w+ )?feel (?!like)|"
    r"what (?:do|should|can) (?:i|we) do|how long (?:do|should|can|will)|"
    r"(?:should|can|do|must) (?:i|we) (?:really |have to |need to |still )?(?:wait|go|sleep|drive|make|give|eat|"
    r"drink|move)|"
    r"it (?:didn't|doesn't|hurts|stopped|won't|still|is still)|is (?:it|that|this) (?:\w+ )?(?:dangerous|bad|"
    r"serious))\b|"
    r"^(?:but|no|why|really|yes)\b.{0,25}$"
)
NEW = re.compile(
    r"\b(?:joking|kidding|joke|false alarm|never mind|thanks?|thank you|new topic|story|weather|rain|birthday|dinner|"
    r"cook|recipe|game|film|movie|"
    r"music|song|news|timer|what time)\b|"
    r"^(?:who|where|which (?!number)|when (?:was|did|is)|what (?:is|was|are) |what's the (?!number)|tell me (?:a|an|"
    r"about)|"
    r"how (?:tall|old|big|far|high|heavy|many people)|play|sing)\b"
)
HOW_MUCH = re.compile(
    r"\bhow (?:much|many|often)\b.*\b(?:take|have|give|of (?:it|them|that))\b|\bcan i (?:take|give)\b"
)
OF_THEM = re.compile(rf"\b(?:took|taken|swallowed|ate|had) (?:\w+ )?{MANY}(?: of (?:them|it|those|these))?$")

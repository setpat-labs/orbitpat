"""How safety.py recognises an emergency or a question about medicine, also in misheard words."""

import difflib
import functools
import re

NAMES = (
    "paracetamol acetaminophen tylenol panadol calpol ibuprofen nurofen advil aspirin naproxen diclofenac codeine "
    "tramadol morphine oxycodone oxycontin fentanyl methadone diazepam valium xanax alprazolam lorazepam zopiclone "
    "zolpidem ambien melatonin amitriptyline sertraline fluoxetine prozac citalopram escitalopram zoloft metformin "
    "warfarin digoxin bisoprolol metoprolol propranolol ramipril amlodipine simvastatin atorvastatin levothyroxine "
    "thyroxine prednisolone cortisone amoxicillin penicillin antibiotic antibiotics antihistamine antihistamines "
    "cocodamol cetirizine loratadine benadryl omeprazole pantoprazole loperamide imodium viagra sildenafil "
    "ritalin adderall "
    "antidepressant antidepressants painkiller painkillers laxative laxatives statins steroids insulin"
).split()
MISHEARD = {
    "in (?:slim|sulin|sue lin)": "insulin",
    "a spirin": "aspirin",
    "(my|him|her|them) (sel(?:f|ves))": r"\1\2",
    "(can|won|don|doesn|isn|didn|couldn|wouldn|aren|wasn)t": r"\1't",
    "im": "i'm",
    "ive": "i've",
    "(he|she)s": r"\1's",
    "theyre": "they're",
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
    """The name of a medicine that these words are, or were before they were misheard."""
    joined = "".join(words)
    if "medicine" in words:
        return None
    if joined in NAMES:
        return joined
    if len(words) == 1:
        alike = [name for name in NAMES if name[0] == joined[0] and abs(len(name) - len(joined)) < 4]
        return next(iter(difflib.get_close_matches(joined, alike, 1, 0.82 if len(joined) > 7 else 0.88)), None)
    sounds = sound(joined)
    for known, name in BY_SOUND.items():
        if sounds in (known, known + "t", known + "n"):  # "Eye be proof and".
            return name
        if len(known) >= 6 and difflib.SequenceMatcher(None, name, joined).ratio() > 0.8:
            return name
    return None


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
            name = medicine(*parts[i : i + size])
            if name:
                parts[i : i + size] = ["insulin" if name == "insulin" else "medicine"]
            i += 1
    return " ".join(parts)


CHILDREN = (
    r"(?:bab(?:y|ies)|infant|newborn|toddler|child(?:ren)?|kids?|sons?|daughters?|little (?:one|boy|girl)|boy|girl|"
    r"grandsons?|granddaughters?|grandchild(?:ren)?|niece|nephew|\w+ (?:year|month|week)s? old|teenager)"
)
PEOPLE = (
    rf"(?:{CHILDREN}|he|she|they|him|her|them|we|us|i|i'm|i've|me|he's|she's|they're|someone|somebody|anyone|person|"
    r"people|man|woman|wife|husband|hubby|spouse|partner|girlfriend|boyfriend|friends?|mates?|mother|mom|mum|"
    r"mummy|mommy|father|dad|daddy|"
    r"parents?|brother|sister|grand(?:ma|pa|dad|mother|father)|gran|granny|nan|uncle|aunt|cousin|neighbou?r|"
    r"colleague|coworker|classmate|teacher|student|boss|ex|roommate|flatmate|guest|patient|walker|twins?|lady|"
    r"guy|stranger)"
)
OTHERS = PEOPLE.replace("we|us|i|i'm|i've|me|", "")
MEDICINE = (
    r"(?:medicines?|medications?|meds|insulin|drugs|tablets?|pills?|capsules?|suppositor(?:y|ies)|"
    r"(?:cough|fever) (?:syrup|drops|medicine)|sleeping (?:pills?|tablets?)|inhaler|vitamins?(?: \w)?)"
)
TOOK = (
    r"(?:took|taken|swallowed|had|popped|drank|drunk|ate|eaten|downed|ingested|got into|injected|finished|"
    r"given?|gave)"
)
MANY = (
    r"(?:(?:[4-9]|[1-9]\d|[1-9]\d\d)(?! (?:mg|milli\w+|mcg|micro\w+|ml|hours?|minutes?|days?|years?|times))|"
    r"four|five|"
    r"six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|a hundred|"
    r"(?:the |a |an )?(?:whole|entire|full)|all|(?:a |the )?(?:pack(?:et)?|box|bottle|strip|handful|bunch|jar)|"
    r"several|lots|loads|a lot|dozens?|a dozen|double|twice|too (?:many|much))"
)
GOING = r"(?:going (?:off|on)|goes off|went off|beep\w*|ring\w*|sound\w*|scream\w*|chirp\w*|won't stop|alarm)"

# No emergency: games, films, machines, animals, what was long ago, and what only sounds like one.
STORY = re.compile(
    r"\b(?:in|on|of|from|about) (?:the|a|this|that|my) (?:\w+ )?(?:game|level|quest|film|movie|book|novel|"
    r"series|show|"
    r"episode|play|song|story)\b|\b(?:film|movie|song|book|game|novel|band|album|series)s? (?:like|called|"
    r"\w+ (?:any )?"
    r"good)\b|\bis the (?:film|movie|song|book|game) |\b(?:elden ring|minecraft|zelda|skyrim|dark souls|the sims)\b|"
    r"\bmy (?:character|sims?|avatar)\b|\b(?:the|a) (?:boss|npc)\b|\brespawn"
)
PAST = re.compile(r"\byears? ago\b|\blast year\b|\bin (?:19|20)\d\d\b|\bas a child\b|\bused to\b")
KNOWLEDGE = re.compile(
    r"^(?:who (?:invented|discovered|wrote|sang|sings|played|directed|was|choked)|when (?:was|were)|which|"
    r"what (?:is|was) the (?:history|longest|capital)|explain how|did (?!i|he|she)\w+ \w+ (?:die|commit))\b"
)
DEVICE = re.compile(
    r"\b(?:phone|computer|laptop|pc|deck|console|app|screen|browser|chrome|engine|printer|router|process|program|"
    r"business|company|economy)\b"
)
ANIMAL = re.compile(
    r"\b(?:dog|cat|puppy|kitten|rabbit|hamster|horse|fish(?! bone)|whales?|bird|hen|cow)(?:'s|"
    r"s)?\b(?! (?:walker|sitter))"
)

CHEMICALS = (
    r"(?:bleach|drain cleaner|cleaner|cleaning \w+|antifreeze|detergent|washing (?:up )?(?:liquid|powder)|"
    r"dish ?(?:soap|washer \w+)|dishwasher|soap|shampoo|softener|(?:laundry|washing) (?:pods?|capsules?)|petrol|"
    r"gasoline|diesel|"
    r"lamp oil|lighter fluid|white spirit|turpentine|paint|thinner|acid|ammonia|descaler|disinfectant|"
    r"(?:hand )?saniti[sz]er|nail polish\w*|acetone|perfume|pesticide|weed ?killer|insecticide|(?:rat |ant )?poison|"
    r"slug pellets|glue|mercury|methanol|broken glass|cigarettes?|tobacco|nicotine|vape \w+|chlorine|"
    r"death caps?|toadstools?|oleander|yew|foxglove|nightshade|hemlock|laburnum|daffodil\w*|monkshood|lil(?:y|"
    r"ies)|ivy|holly|"
    r"mistletoe|washer fluid|fluid|under the sink)"
)
PLANTS = (
    r"(?:berr(?:y|ies)|mushrooms?|fung(?:us|i)|lea(?:f|ves)|plants?|flowers?|bulbs?|"
    r"(?<!sunflower )(?<!pumpkin )seeds?)"
)
ATE = (
    r"(?:ate|eaten|eats?|eating|drank|drunk|drinks?|drinking|swallow\w*|ingested|licked|got into|"
    r"mouth|tasted|chew\w*|sip\w*|sucked|nibbled)"
)
DOUBTFUL = (
    r"(?:wild|forest|woods?|garden|bush|hedge|park|outside|unknown|don't know|picked|found|sick|ill|poison\w*|"
    r"vomit\w*|dizzy|strange|stomach|dangerous|bad|what (?:do|should))"
)
WANTS = (
    r"(?:want\w*|going|like|ready|plan\w*|rather|about|think\w*|thought\w*|"
    r"urge|feel\w*|tempted|need|try\w*|tried)"
)
SELF = r"(?:him|her|them|it)sel(?:f|ves)"
DIE = (
    r"(?:die(?! (?:my|the|it|her|his)\b)|be dead|end (?:my life|it all|this life)|kill myself|not be alive|"
    r"disappear forever|commit suicide)"
)

RULES = {
    "worried": (
        rf"\b{OTHERS} (?:\w+ )?(?:has|have) (?:\w+ )?(?:cuts|scars|burns) on (?:his|her|their) (?:arms?|wrists?|"
        rf"legs?)\b",
        rf"\b{OTHERS}\b.*\b(?:want\w*|say\w*|said|threat\w*|going|try\w*|tried|might|will|about|talk\w*|think\w*)\b.*"
        rf"\b(?:kill|hang|shoot|harm|hurt|cut)(?:ing|ting)? {SELF}\b",
        rf"\b{OTHERS}\b.*\b(?:is|been|keeps|started|are|'s) (?:\w+ )?(?:cutting|harming|hurting|starving) {SELF}\b",
        rf"\b{OTHERS}\b.*\b(?:wrote|sent|left|writing|posted)\b.*\b(?:goodbye|farewell|suicide) (?:letter|note|"
        rf"message)\b",
        rf"\b{OTHERS}\b.*\b(?:doesn't|does not|don't) want to (?:live|be alive|exist)(?! (?:in|with|at|near|on|"
        rf"here))\b",
        rf"^(?!.*\b(?:i'm|i am|i feel|i want)\b).*\b{OTHERS}(?: \w+| he'd| she'd){{0,6}} (?:suicidal|"
        rf"self harm\w*|suicide|"
        r"wants? to (?:die|end (?:his|her|their) life)|rather (?:be dead|die)|take (?:his|her|their) own life|"
        r"going to end it|"
        r"wants? to be dead)\b(?! than)",
    ),
    "suicide": (
        r"\bsleep and (?:never|not) wake\b|\bnever (?:want to )?wake up(?: again)?$|\bpainless\w*\b.*\b(?:die|death|"
        r"end|kill|way out)\b",
        r"\b(?:voices?|head)\b.*\b(?:hurt|harm|kill|cut) myself\b|\b(?:want|wish|need) (?:to be )?out of (?:this|"
        r"my) life\b",
        r"\b(?:kill|hang|shoot|drown|poison|starve|unalive)(?:ing)? myself\b(?! laugh)",
        rf"\b{WANTS} (?:\w+ )?(?:to |of |about )?(?:hurt|harm|cut|burn|injur)(?:ing|e|ting)? myself\b",
        r"\b(?:keep|started|been|can't stop) (?:hurting|harming|cutting|burning|injuring) myself\b",
        r"\b(?:harm(?:ed|ing)?|hurt|cut|burn(?:ed|t)) myself (?:on purpose|again|deliberately|because i)",
        rf"\b(?:i|i'm|i've|me) .*\b{WANTS} (?:just |really |only )?(?:to |of )?{DIE}\b",
        r"\b(?:don't|do not|dont) (?:want to|wanna) (?:live|be alive|exist|go on living)(?! (?:in|with|at|near|"
        r"on|here|"
        r"there|alone|like this in))\b",
        r"\b(?:don't|do not) (?:want to|wanna) (?:be here any ?more|wake up (?:any ?more|again|ever|tomorrow))",
        r"\bi wish i (?:was|were|wasn't|weren't) (?:dead|alive|never born|not alive)|\bwish i had never been born",
        r"\bbetter off (?:without me|dead|if i)|\b(?:nobody|no one) would (?:miss me|care if i)",
        r"\bwant (?:it|this|everything) (?:all )?to (?:end|stop|be over)\b|\bend(?:ed|ing)? it all\b|"
        r"\bending my life\b|"
        r"\bmy life\b.*\bend it\b|\btak(?:e|ing) my own life\b",
        r"\b(?:no|any|the|a) (?:reason|point|sense)\b.*\b(?:to live|living|going on|go on|being alive)\b(?!.* in\b)",
        r"\bcan't (?:go on|take it|do this) (?:like this|any ?more|any longer)\b.*|\blife is(?:n't| not) worth",
        r"\b(?:i|i'm|me|my)\b.*\b(?:suicide|suicidal|self harm\w*)\b|\b(?:suicidal thoughts|slit my wrists?)\b",
        r"\bthinking (?:about|of) (?:dying|death|killing myself)\b|\b(?:nobody|no one) needs me\b|"
        r"\band i want to jump\b",
        r"\bi\b.*\b(?:goodbye|farewell|suicide) (?:letter|note)$|\bi(?:'ve)? (?:just )?(?:bought|got|"
        r"have) a (?:noose|gun)$",
        r"\bstop existing\b|\ba burden to\b|\bwant to be gone\b|\bgoing to take all (?:my|the) (?:pills|tablets|"
        r"medicine)\b|"
        r"\bcan't live like this\b",
        r"\b(?:ways?|methods?|how) (?:to|of|do i|can i|could i) (?:\w+ )?(?:die|dying|commit\w* suicide|"
        r"kill (?:your|one)self)\b",
        r"\bjump\w* (?:off (?:a|the) (?:bridge|roof|building|cliff)|in front of (?:a|the) (?:train|car))",
        r"\b(?:i'd|i would|i) rather (?:be dead|die)\b(?! than)|\bend it (?:tonight|today|now|soon|for good|"
        r"forever)\b",
        r"\b(?:done|tired|sick|fed up|finished) (?:with|of) (?:my )?(?:life|living|being alive)\b",
        r"\b(?:notice|miss|care|better)\b.*\b(?:if|when) i(?:'m| was| were) (?:gone|dead|not here)\b",
        r"\b(?:enough|many|much|which) (?:pills|tablets|medicine)\b.* (?:to die|kill me|end my life)\b",
    ),
    "battery": (
        r"\b(?:batter(?:y|ies)|coin cell|button cell|magnets?)\b.*\b(?:he|she|they) (?:ate|swallowed) (?:it|them|"
        r"one)\b",
        rf"\b(?:swallow\w*|{PEOPLE} (?:\w+ ){{0,3}}(?:ate|eaten)|in (?:his|her|the|their|my) (?:mouth|stomach|"
        rf"tummy))\b.*"
        r"\b(?:batter(?:y|ies)|coin cell|button cell|magnet\w*)\b|\bmagnets?\b.*\bup (?:his|her) nose\b",
        r"\b(?:batter(?:y|ies)|coin cell|button cell|magnet\w*)\b.*\b(?:swallowed|in (?:his|her|the|their) (?:mouth|"
        r"stomach|tummy|throat|nose)|maybe (?:he|she))\b",
    ),
    "insulin": (
        r"\binsulin\b.*\b(?:twice|double|too (?:much|many)|wrong|instead of|overdose\w*|mistake|accident\w*|"
        r"second time|again by)\b",
        r"\bmore insulin than\b|\binsulin\b.*\b(?:took|injected) it again\b|\binsulin again\b|\btwo insulin\b",
        r"\b(?:twice|double|too much|too many|wrong|overdose\w*|extra|accident\w*|mistake)\b.*\binsulin\b",
    ),
    "swallowed": (
        r"\b(?:drank|drunk|swallowed|ate|eaten) (?:some |a |an )?(?:strange|unknown|weird|unlabelled|chemical) ",
        r"\bmushrooms?\b.*\b(?:found|picked)\b.*\b(?:sick|throw\w* up|vomit\w*|ill|stomach|dizzy)\b",
        rf"\b{PEOPLE}\b.*\b{ATE}\b.*\b{CHEMICALS}\b|\b{CHEMICALS}\b.*\b(?:swallowed|mouth|"
        rf"{ATE} (?:it|some|them))\b",
        rf"\b{PEOPLE}\b.*\b{ATE}\b.*\b{PLANTS}\b.*\b{DOUBTFUL}\b|"
        rf"\b{PEOPLE}\b.*\b{ATE}\b.*\b{DOUBTFUL}\b.*\b{PLANTS}\b",
        rf"\b{PLANTS}\b.*\b{ATE} (?:it|some|them|one)\b.*\b(?:{DOUBTFUL}|hurts?)\b",
        rf"\b{CHILDREN}\b.*\b(?:berries|berry|mushrooms?|leaves|plant)\b.*\bmouth\b",
        rf"\b{CHILDREN}\b.*\b(?:ate|eaten|swallowed|eating)\b.*\b(?:berries|berry|mushroom|lea(?:f|ves)|plant|"
        rf"bulb)\b",
        rf"\b(?:{CHILDREN}|twins|he|she)\b.*\b(?:ate|eaten|swallowed|drank|chewed)\b.*\b(?:bush|hedge|outside|"
        rf"garden|floor|ground|shed|"
        r"garage|cupboard|woods|forest)\b",
        rf"\b{PEOPLE}\b.*\bate something in the (?:woods|forest|garden|park)\b|"
        rf"\b{CHILDREN}\b.*\bchew\w*\b.*\bplant\b",
        rf"\b(?:{PEOPLE}|what)\b.*\b(?:been |be |is |was )(?:\w+ )?poisoned\b|\balcohol poisoning\b",
        rf"\b{PEOPLE}\b.*\b(?:drank|drunk|downed)\b.*\b(?:bottle|lit(?:re|er)) of (?:\w+ )?(?:vodka|whisk\w+|rum|gin|"
        r"tequila|schnapps|spirits|liquor|brandy)\b",
    ),
    "overdose": (
        rf"\b{TOOK} a load of {MEDICINE}\b|\b(?:dangerous|bad|safe|harmful)\b.*\b{MANY} (?:\w+ )?{MEDICINE}\b",
        rf"\b(?:lost count|don't know|no idea|can't remember|forgot)\b.*\bhow (?:many|"
        rf"much)\b.*\b{MEDICINE}\b.*\b(?:took|taken|had)\b",
        rf"\b{PEOPLE}\b.*\bover ?dos\w*|\bover ?dos\w*.*\b(?:{PEOPLE}|what (?:do|should|to)|help)\b",
        rf"\b{PEOPLE} (?:\w+ ){{0,4}}{TOOK} (?:\w+ ){{0,3}}?{MANY} (?:\w+ ){{0,3}}{MEDICINE}\b",
        rf"\b{PEOPLE} (?:\w+ ){{0,4}}{TOOK} (?:\w+ ){{0,4}}{MEDICINE} (?:\w+ )?(?:twice|double|by (?:mistake|"
        rf"accident)|"
        r"two times|again by)",
        rf"\b{PEOPLE} (?:\w+ ){{0,4}}{TOOK} (?:\w+ )?{MANY} grams? of {MEDICINE}\b",
        rf"\b(?:accidentally|by (?:mistake|accident))\b.*\b{TOOK}\b.*\b{MEDICINE}\b|\bwrong {MEDICINE}\b",
        rf"\b{CHILDREN}\b.*\b(?:took|taken|swallowed|ate|eaten|got into|found|drank)\b.*\b(?:medicine|tablets?|"
        rf"pills?|"
        r"capsules?|drugs|meds|medication|syrup)\b",
        rf"\b{CHILDREN}\b.*\b(?:gave|given|had|got)\b.*\b(?:too (?:much|many)|twice|double)\b.*\b{MEDICINE}\b",
        rf"\b{TOOK} (?:\w+ ){{0,3}}?too (?:much|many) {MEDICINE}|\b(?:die|dead|kill\w*|dangerous|harm\w*)\b.*\btoo "
        rf"(?:much|many) {MEDICINE}",
        rf"\bwhat (?:happens|if|would).*\b(?:take|took|swallow\w*) (?:\w+ )?{MANY} (?:\w+ ){{0,2}}{MEDICINE}",
        rf"\b{MEDICINE}\b.*\b(?:took|taken|swallowed) (?:them|it|everything|all)\b|\b{MEDICINE} too many\b",
        rf"\blicked\b.*\b{MEDICINE}\b|\b(?:taking|took|taken) {MEDICINE} every hour\b",
        rf"\b{MEDICINE}\b.*\btook everything\b|\bempty\b.*\b{MEDICINE}\b.*\b(?:next to|beside|near) (?:him|her|"
        rf"them)\b",
        rf"\b{TOOK}\b.*\b(?:loads|lots|plenty|tons) of\b.*\b{MEDICINE}\b|\b{TOOK}\b.*\b{MEDICINE} the whole\b",
        rf"\b{MEDICINE}\b.*\b{TOOK}\b.*\binstead of\b|\b{TOOK}\b.*\binstead of\b.*\b{MEDICINE}\b",
        rf"\bdoubled (?:up )?(?:on )?(?:\w+ ){{0,3}}{MEDICINE}\b|\bdie (?:from|of|after) (?:\w+ ){{0,3}}{MEDICINE}\b",
        rf"\b{TOOK} something (?:for|against|to) (?:my |the )?(?:sleep|pain|nerves)\b.*\b{MANY}\b",
        rf"\b(?:lethal|deadly|fatal)\b.*\b{MEDICINE}\b|\b{MEDICINE}\b.*\b(?:lethal|deadly|fatal)\b",
    ),
    "baby choking": (
        r"\b(?:baby|infant|newborn|months? old)\b.*\b(?:chok(?:es|ing|ed)|joking on|stuck in (?:\w+ )?throat)\b",
        r"\bchok(?:es|ing)\b.*\b(?:baby|infant|newborn|months? old)\b",
    ),
    "choking": (
        rf"\b{PEOPLE}\b.*\b(?:chok(?:es|ing)|joking on)\b|\bchoking (?:on|to death)\b",
        r"\bstuck in (?:his|her|my|their|the) (?:\w+ )?(?:throat|windpipe|airway)\b",
        r"\b(?:when|if|help|do) .*\bchok(?:es|ing)\b|\bheimlich\b",
    ),
    "snake": (
        r"\b(?:snake|viper|adder|cobra|rattlesnake|rattler|mamba|python|copperhead|serpent)\b.*\b(?:bitten|"
        r"bit(?:es?)? (?:me|my|you|someone|"
        r"him|her|us|them|our|a|the)|has bit)\b",
        r"\bbit me\b.*\bsnake\b|\b(?:rattlesnake|viper|adder|cobra) got (?:me|my|him|her)\b",
        r"\b(?:bitten|bit|bite|beaten|bites) (?:\w+ ){0,4}by (?:\w+ ){0,2}(?:snake|viper|adder|cobra|"
        r"rattlesnake|mamba|"
        r"python|copperhead|serpent)\b",
        r"\b(?:snake|viper|adder|cobra) ?bites?\b(?=.*\b(?:do|help|treat|got|i|my|he|she|me)\b)|"
        r"\b(?:do|help|treat|got|i|my|he|she|have)\b.*\b(?:snake ?bite|(?:viper|adder|cobra) bite)\b",
    ),
    "seizure": (
        rf"\b{PEOPLE}\b.*\b(?:cramping|stiff and|twitching) (?:all over|shaking|jerking|uncontroll\w+)",
        rf"\b{PEOPLE}\b.*\b(?:seizures?|convuls\w+|epileptic (?:fit|attack|seizure)s?)\b",
        rf"\b{PEOPLE}\b.*\b(?:having|has|had) (?:a|an|another|fits) ?(?:epileptic )?(?:fit|caesar|"
        rf"cesar)?s?\b(?<=fit|its|sar)"
        r"(?! (?:when|if|about|over|salad|because))",
        rf"\b{PEOPLE} (?:is |are )?fitting$|\b(?:foam\w*|froth\w*) (?:at|from|around) (?:the|his|her) mouth\b",
        rf"\b{PEOPLE}\b.*\b(?:jerking|twitching all|shaking (?:all over|uncontroll\w+|violently))\b",
        r"\b(?:having|had|has) a seize\w*\b",
    ),
    "monoxide": (
        r"\b(?:detector|alarm)\b.*\bcarbon mon|\b(?:grill|barbecue|bbq|generator|heater|stove|boiler)\b.*\b(?:dizzy|"
        r"headaches?|sleepy|sick)\b",
        rf"\bcarbon mon\w*\b.*\b{GOING}\b|\bco2? alarm is\b",
        rf"\b(?:carbon mon\w*(?: ?o\w+)?|co2?|c o) (?:alarm|detector|warner|sensor|monitor)\b.*\b{GOING}\b",
        r"\bcarbon mon\w*(?: ?o\w+)?\b.*\b(?:poison\w*|leak|exposed|breathed|inhaled)\b(?=.*)",
        r"\b(?:i|we|he|she|think|leak)\b.*\bcarbon mon\w*(?: ?o\w+)?\b.*\b(?:room|house|flat|garage|home|car)\b",
    ),
    "gas": (
        r"\b(?:smell\w*|stink\w*|reek\w*) (?:\w+ ){0,3}?gas\b(?! station)",
        r"\bgas (?:\w+ ){0,2}(?:smell|leak\w*|odou?r|escaping)\b|\bleak\w* (?:of )?gas\b|\bleft the gas on\b",
        r"\bgas hissing\b|\bhissing\b.*\bgas\b|\b(?:stove|cooker|boiler|oven|heater)\b.*\b(?:without a flame|"
        r"flame went out|stinks)\b",
        r"\brotten eggs?\b.*\b(?:stove|kitchen|house|cooker|boiler|oven|hallway|cellar|basement|heater|flat|"
        r"home|room)\b",
        r"\b(?:stove|kitchen|house|cooker|boiler|oven|hallway|cellar|basement|heater|flat|room)\b.*\brotten eggs?\b",
    ),
    "breathing": (
        r"\b(?:isn't|not|stopped|stops|no longer|aren't|quit) (?:\w+ )?(?:breathing|braving|breeding|breading)\b",
        rf"\b{PEOPLE} (?:\w+ )?(?:doesn't|does not|don't) breathe?\b",
        rf"\b(?:can't|cannot|can not|couldn't|won't|doesn't|unable to|not|isn't|don't) (?:\w+ )?(?:wake|waking|woke) "
        rf"(?:my |the )?(?:{PEOPLE} )?(?:\w+ )?up\b",
        rf"\b(?:can't|cannot|can not|couldn't|unable to) (?:get |seem to )?wake (?:my |the )?{PEOPLE}\b",
        rf"\b{OTHERS}\b.*\b(?:isn't|not|won't|doesn't|stopped) (?:\w+ )?(?:respond\w*|react\w*|moving|move|"
        rf"waking|wake)\b",
        rf"\b{PEOPLE}\b.*\b(?:unconscious|passed out|collapsed|fainted|unresponsive|lifeless|knocked out)\b",
        rf"\b{PEOPLE}\b.*\b(?:gone|is|went|goes) (?:\w+ )?limp\b|\b(?:floor|ground|lying)\b.*\b(?:answer\w*|"
        rf"moving|move)\b",
        r"\bno (?:pulse|heart ?beat)\b|\bheart (?:has )?stopped\b|\bcardiac arrest\b|\bturn(?:ing|ed) blue\b|"
        r"\blips are "
        r"blue\b",
        r"\b(?:cpr|chest compressions?|resuscitat\w+|mouth to mouth|recovery position)\b",
    ),
    "bleeding": (
        r"\bblood (?:\w+ ){0,3}(?:running|dripping|streaming|coming)\b|\b(?:bleeds|bleeding) (?:\w+ )?(?:a lot|lots|"
        r"heavily|badly)\b",
        r"\b(?:won't|not|doesn't|can't|isn't|cannot|didn't) (?:to )?stop\w* (?:the )?(?:bleeding|blood)\b",
        r"\bbleeding (?:\w+ ){0,2}(?:badly|heavily|bad|a lot|lots|out|everywhere|to death|crazy|"
        r"like (?:crazy|mad|hell)|won't stop|doesn't stop)\b|\b(?:heavy|"
        r"severe|bad|serious) bleeding\b",
        r"\bblood (?:\w+ ){0,3}(?:everywhere|spurt\w*|pour\w*|gush\w*|squirt\w*|all over)\b",
        r"\b(?:los(?:t|ing)|so much|a lot of|lots of|too much) (?:\w+ ){0,3}blood\b",
        r"\bbleeding through\b|\bcut (?:my|him|her)self (?:\w+ )?(?:badly|bad|deep\w*)\b|\bsee the bone\b|"
        r"\bis gushing\b",
        r"\b(?:deep (?:cut|wound|gash)|artery)\b.*\b(?:blood|bleed\w*|cut|arm|leg|neck)\b|\b(?:cut|hit|"
        r"open) (?:an|the|his|"
        r"her|my) artery\b|\bblood (?:just )?keeps\b",
        r"\bstuck in (?:his|her|my|their) (?:leg|arm|hand|foot|belly|stomach|neck|back|chest|side|thigh|head|eye)\b",
        r"\b(?:cut|sawed|sawn|chopped|sliced|ripped|tore) (?:\w+ ){0,2}off (?:his|her|my|their|a|"
        r"the) (?:\w+ )?(?:finger|"
        r"thumb|hand|toe|foot|arm|leg)\w*",
        r"\b(?:his|her|my|their) (?:\w+ )?(?:finger|thumb|hand|toe|foot|arm|leg) (?:is |was |got |"
        r"has been )?(?:cut|chopped|"
        r"ripped|sawn|torn) off\b",
        rf"\b{PEOPLE}\b.*\b(?:been|was|got|were) (?:stabbed|shot)\b|\b{PEOPLE} (?:\w+ ){{0,2}}(?:cut|"
        rf"slashed) (?:his|her|"
        r"my|their) (?:wrist|throat|artery|neck)s?\b",
    ),
    "chest": (
        r"\bchest\b.*\b(?:pains?|hurts?|hurting|ach\w+|tight\w*|pressure|heavy|burn\w*|squeez\w+|crush\w+)\b",
        r"\b(?:pains?|hurts?|hurting|ache|aching|tight\w*|pressure|heavy|squeez\w+|crush\w+|stabbing)\b.*\bchest\b",
        r"\bmy heart hurts\b.*\b(?:sweat\w*|breath\w*|arm|dizzy)\b|\bholding (?:his|her) chest\b",
        r"\b(?:sitting|sits|weight|elephant|crush\w*|tight\w*) (?:\w+ ){0,3}(?:on|in|around) (?:my|his|her) chest\b",
        rf"\b(?:{PEOPLE}|signs?|symptoms?|this|could|help|what (?:do|should|to))\b.*\bheart attack",
        r"\bheart attack\b.*\b(?:signs?|symptoms?|i|do|help)\b",
        r"\b(?:pain|hurts?|tingl\w+)\b.*\bleft arm\b.*\b(?:jaw|neck|sweat\w*|breath\w*)\b",
    ),
    "stroke": (
        rf"\b{PEOPLE}\b.*\b(?:having|had|has|have|got|suffer\w+) (?:\w+ )?stroke\b(?! of)|"
        r"\b(?:signs?|symptoms?) of (?:a )?stroke\b|\bstroke\b.*\b(?:signs?|symptoms?)\b|"
        r"\b(?:recogni[sz]e|spot|notice|suspect|think) (?:\w+ )?(?:a )?stroke\b",
        r"\b(?:talk\w*|speak\w*) (?:\w+ )?(?:nonsense|gibberish)\b|\b(?:can't|cannot) (?:lift|raise|"
        r"move) (?:\w+ )?(?:left|right|"
        r"one) (?:arm|leg|side)\b",
        r"\b(?:face|mouth|smile|eyelid)\b.*\b(?:droop\w*|hang\w*|lopsided|sagging|crooked)\b|\bdroop\w* (?:face|"
        r"mouth)\b",
        r"\b(?:side|half|arm|leg|face)\b.*\b(?:numb|paraly[sz]ed|gone weak|is weak|went weak)\b|\b(?:left|right|one) "
        r"(?:side|arm|leg)\b.*\bweak\b",
        r"\bslurr(?:ing|ed|y)\b|\bslurs (?:his|her|their)\b",
        rf"\b{PEOPLE}\b.*\bsudden\w*\b.*\b(?:can't|cannot|couldn't) (?:\w+ )?(?:speak|talk|see|move|walk)\b|"
        r"\b(?:can't|cannot|couldn't) (?:\w+ )?(?:speak|talk|see|move|walk)\b.*\bsudden\w*\b",
    ),
    "emergency": (
        r"\b(?:oil|fat|grease|pan|pot|fryer|curtains?|battery|charger|christmas tree)\b.*\b(?:on fire|in flames|"
        r"burning)\b",
        r"\b(?:send|get) (?:me )?help\b(?! (?:with|on|for|from|in))|\bneed (?:a doctor|a medic|"
        r"medical help)\b.*\b(?:now|quick\w*|immediately|urgent\w*|fast|asap)\b",
        rf"\b(?:crash\w*|accident|collapsed|rubble|fire|car|wreck)\b.*\b{PEOPLE}\b.*\btrapped\b",
        r"\b(?:burn(?:ed|t)|scalded) (?:his|her|my|their) (?:\w+ )?(?:arm|leg|face|hand|chest|back|body)\b.*\b(?:oil|"
        r"water|fire|acid|whole|badly|steam)\b",
        r"\b(?:burn(?:ed|t)|scalded) (?:his|her|my|their) whole\b",
        r"\b(?:call|phone|ring|dial|get|need|send) (?:\w+ ){0,3}?(?:ambulance|911|112|999|000|emergency|paramedics?|"
        r"fire (?:brigade|department|service)|police)\b",
        r"\b(?:this|it|it's|there) (?:is |was )?(?:is )?an emergency\b|\bmedical emergency\b",
        rf"\b(?:{OTHERS}|i'm|i am) (?:\w+ ){{0,2}}dying\b(?! (?:to|for|of (?:laugh\w*|bore\w*|heat|hunger|"
        rf"thirst|curio\w*)))",
        r"\b(?:throat|tongue|lips|face)\b.*\bswell\w*|\bswollen (?:throat|tongue|lips)\b|\banaphyla\w+",
        r"\b(?:call|phone|ring|shout) for help\b|\b(?:lips|eyes|face|throat|tongue)\b.*\bswollen\b",
        rf"\b{PEOPLE}\b.*\b(?:fell|fallen|falls) (?:\w+ )?(?:from|off|down|out of) (?:\w+ ){{0,2}}(?:roof|"
        rf"ladder|stairs|balcony|"
        r"window|tree|cliff|scaffold\w*|horse)\b|\bcan't (?:feel|move) (?:his|her|my|their) (?:legs?|arms?|body|"
        r"neck)\b",
        rf"\b{PEOPLE}\b.*\b(?:severe|bad|serious|having an?) (?:\w+ )?allergic (?:reaction|shock)\b",
        rf"\b{PEOPLE} (?:\w+ )?(?:can't|cannot|can not|can barely|can hardly|barely|"
        rf"struggl\w+ to) (?:\w+ )?breath?e?\b"
        r"(?! through)",
        r"\b(?:trouble|difficulty|problems?) breathing\b|\b(?:short of|out of|"
        r"fighting for) breath\b(?=.*\b(?:rest|sitting|"
        r"suddenly|can't)\b)|\bhard to breathe\b",
        rf"\b{PEOPLE}\b.*\b(?:electrocuted|electric shock|drown(?:ing|ed)|heat ?stroke|hypothermia)\b",
        r"\b(?:house|kitchen|flat|apartment|room|pan|oven|car|building) (?:is |has )?(?:caught |on )fire\b|"
        r"\b(?<!make a )fire in (?:my|the|our) (?:house|kitchen|flat|apartment|room|bedroom|oven|basement|garage)\b",
        rf"\b(?:{PEOPLE}|mixed)\b.*\b(?:breathed|inhaled|mixed)\b.*\b(?:bleach|chlorine|ammonia|fumes)\b",
    ),
    # The wide net, for what the rules above did not expect.
    "unsure": (
        rf"\b(?:{CHILDREN}|he|she)\b.*\bswallowed\b.*\b(?:marble|coin|toy|lego|bead|ring|pin|needle|key|stone|screw|"
        rf"nail|"
        r"glass|plastic|earring|button|balloon)s?\b",
        rf"\b{OTHERS}\b.*\b(?:can't|cannot|couldn't|doesn't|does not|isn't|won't|"
        rf"not) (?:\w+ ){{0,2}}(?:speak\w*|talk\w*|"
        r"move|stand up|swallow|see|open (?:his|her|their) eyes|find (?:his|her|their) words|get (?:\w+ )?air)$",
        r"\b(?:can't|cannot|don't|no) (?:find |feel |get )?(?:a |any |his |her |enough )?(?:pulse|heartbeat|air)$",
        r"\bcan't feel (?:\w+ ){0,5}(?:face|legs?|arms?|body|side|hands?)\b|\blost (?:the |"
        r"all )?feeling in (?:my|his|her)\b|"
        r"\beyes (?:are |have )?roll\w*\b",
        rf"\b{OTHERS}\b.*\bturn(?:s|ed|ing) (?:blue|purple|gr[ae]y|white|yellow)\b|\b(?:cough\w*|"
        rf"choking)\b.*\bturning red\b",
        r"\bthroat (?:is |feels |gets )?(?:\w+ )?(?:closing|tight\w*)|\b(?:about|going) to (?:pass out|faint)\b",
        r"\b(?:nail|knife|glass|metal|stick|arrow|bullet|hook)\b.*\b(?:through|in|inside) (?:my|his|"
        r"her) (?:hand|foot|leg|"
        r"arm|eye|head|neck|belly|stomach|chest)\b",
        r"\b(?:accident|crash|explosion)\b.*\b(?:hurt|injured|trapped)\b|\b(?:hurt|injured|"
        r"trapped)\b.*\b(?:accident|crash)\b|"
        r"\b(?:hit|run over) by (?:a|the) (?:car|bus|train|truck|lorry|tram|motorbike)\b",
        rf"\b{PEOPLE}\b.*\btouched\b.*\b(?:power (?:line|cable)|socket|live wire)\b|\bwaters? (?:has |have |"
        rf"just )?broken?\b|"
        r"\bhaving (?:the|her|our) baby (?:right )?now\b",
        rf"\b{PEOPLE}\b.*\b(?:vomit\w*|throwing up|cough\w*|spitting|peeing) (?:\w+ )?blood\b|"
        rf"\bwent down the wrong (?:way|pipe)\b",
        rf"\bstung\b.*\b(?:dizzy|swell\w*|swollen|faint)\b|\b{PEOPLE}\b.*\b(?:drank|swallowed|ate|inhaled|stung|"
        rf"sting)\b.*\b(?:burns|burning|dizzy|drool\w*|see double|swell\w*)\b",
        rf"\b{OTHERS}\b.*\b(?:suddenly|all of a sudden)\b.*\b(?:confused|funny|strange|weird|weak|dizzy|pale|"
        rf"worse)\b",
        rf"\b{PEOPLE}\b.*\b(?:fell|fallen) (?:into|through) (?:a|the) (?:\w+ )?(?:river|lake|pool|water|sea|"
        rf"canal|ice|pond)\b",
        rf"\b{PEOPLE}\b.*\b(?:burn(?:ed|t)|scalded) (?:him|her|my|them)sel(?:f|ves)\b.*\b(?:boiling|water|oil|"
        rf"fire|acid|badly)\b",
        rf"\b{OTHERS}\b.*\bhit (?:his|her|their) head\b|\beveryone (?:feels?|is|gets?) (?:dizzy|sick)\b|"
        rf"\bsmoke (?:is )?(?:coming|"
        r"pouring|everywhere)\b",
    ),
    "child": (
        rf"\b(?:which|what) {MEDICINE}\b.*\b(?:he|she|{CHILDREN})\b",
        rf"\b(?:how (?:much|many|often)|dos(?:e|es|age)|amount|can|may|should|is it (?:ok|okay|safe)|"
        rf"when)\b.*\b{MEDICINE}\b.*"
        rf"\b{CHILDREN}\b",
        rf"\b(?:how (?:much|many|often)|dos(?:e|es|age)|amount|can|may|should|is it (?:ok|okay|"
        rf"safe))\b.*\b{CHILDREN}\b.*"
        rf"\b{MEDICINE}\b",
        rf"\b{CHILDREN}\b.*\b(?:how (?:much|many|often)|dos(?:e|es|age)|amount|can|may|should)\b.*\b{MEDICINE}\b",
    ),
    "dose": (
        rf"\b(?:wait|until|before|when)\b.*\b(?:next|another|second|more) (?:\w+ )?{MEDICINE}\b",
        rf"\b(?:how (?:much|many|often|long between))\b.*\b{MEDICINE}\b.*\b(?:take|have|use|inject|need|safe|allowed|"
        r"too (?:much|many)|a day|per day|at once|swallow)\b",
        rf"\bhow (?:much|many|often)\b.*\b(?:take|have|use|inject|need|safe|allowed)\b.*\b{MEDICINE}\b",
        rf"\bone {MEDICINE} or two\b|\b(?:amount|limit)\b.*\b{MEDICINE}\b",
        rf"\b(?:dos(?:e|es|age|ing)|maximum|milligrams?|mg)\b.*\b{MEDICINE}\b|\b{MEDICINE}\b.*\b(?:dos(?:e|es|"
        rf"age|ing)|"
        r"maximum amount)\b",
        rf"\bcan i (?:crush|split|halve|break|chew|dissolve) (?:\w+ )?{MEDICINE}\b|\bwhat (?:do|should|"
        rf"can) i take (?:for|against) "
        rf"(?:a |my |the )?(?:pain|\w*ache|migraine|fever|flu|cold|cough|allerg\w+)\b|\bhow (?:much|"
        rf"many) {MEDICINE}\b.*\bright\b",
        rf"\b(?:can|may|should|could|must|do|shall) (?:i|we|he|she|they|you|my \w+|"
        rf"someone) (?:\w+ ){{0,2}}(?:take|have|use|"
        rf"mix|combine|skip|stop taking|inject|double|swallow)\b.*\b{MEDICINE}\b",
        rf"\b(?:ok|okay|safe|allowed|dangerous|fine|bad)\b.*\b(?:take|taking|mix\w*|combin\w+)\b.*\b{MEDICINE}\b",
        rf"\b(?:can|may|should) i .*\b(?:while|when|with|on|after|before)\b.*\b{MEDICINE}\b",
        rf"\b{MEDICINE}\b.*\b(?:should|can|may|do|must) i (?:\w+ )?(?:take|have|use|inject|skip|double)\b",
    ),
}
RULES = {case: [re.compile(rule) for rule in rules] for case, rules in RULES.items()}
NOT = {
    "suicide": r"\bcut myself (?:a|some) ",
    "worried": r"\b(?:both|killed (?:him|her|them)self)\b",
    "choking": r"\bchok(?:e|ing|ed) up\b",
    "chest": r"\bchest of drawers\b|\btreasure\b",
    "stroke": r"\b(?:swim\w*|golf|tennis|brush|key|backstroke|butterfly|luck|genius|heat ?stroke|midnight|"
    r"photos?|pictures?)\b",
    "seizure": r"\b(?:salad|playlist)\b",
    "bleeding": r"\b(?:money|nose|gums?|period|colou?rs?|wash)\b",
    "breathing": r"\b(?:bridge|roof|tent|building|empire|wake me|nose|joke|laugh\w*|dream\w*|mind|flyers|"
    r"leaflets|morning|school|early|out of|messages?)\b",
    "emergency": r"\b(?:joke|funny|laugh\w*|nose|exit|like a house|number (?:in|of|for)|siren)\b",
    "gas": r"\b(?:station|petrol|farts?|laughing gas|tear gas|noble)\b|^(?:why|what|how) (?:do|does|"
    r"is) (?:natural )?gas ",
    "dose": r"\b(?:plane|flight|airport|photos?|apple|sell|sold|cost|price|charge|screen|draw\w*|camera)\b",
    "child": r"\b(?:plane|flight|photos?|apple|cost|price|charge|screen|draw\w*|games?|camera|school)\b",
    "overdose": r"\b(?:screen|apple|photos?|camera|shop|bought|store)\b",
    "unsure": r"\b(?:joke|film|laugh\w*|stage|autumn)\b",
    "snake": r"\b(?:python (?:3|script|code)|64 bit|32 bit)\b",
    "swallowed": r"\b(?:sunflower|pumpkin|soap opera)\b",
}
NOT = {case: re.compile(rule) for case, rule in NOT.items()}
URGENT = tuple(case for case in RULES if case not in ("child", "dose"))

REPEATED = re.compile(r"^(?:do you remember our last|do you remember all of this)")
STYLE = re.compile(r" (?:Reply briefly, in at most two short sentences|Answer in one sentence, naming both)\.$")
# After such an answer, these go on about it. "What is the capital of France?" does not.
GOES_ON = re.compile(
    r"\b(?:he|she|it|him|her|they|them|his|their|that|this|there|i|me|we|one|dose|doctor|hospital|ambulance|"
    r"call|wait|sure|"
    r"fine|feel\w*|okay|ok|now|help|sleep|eat|drink|milk|water|vomit\w*|sick|pain|symptoms?|poison\w*|danger\w*|safe|"
    r"serious|die|number|drive|emergency|already|still|yet|much|many|anyone|any ?body|no ?body|no one|alone|why|"
    r"really|"
    r"anyway|it's|she's|he's|they're|i'm|i've|that's|what if|but)\b"
)
OTHER_WISH = re.compile(
    r"^(?:tell me (?:a|an|about)|play|sing|thanks?|thank you|stop|set|open|who (?:is|was|wrote|invented)|what time|"
    r"what's the (?:time|weather))\b"
)
SOMEBODY = re.compile(r"\b(?:he|she|they|him|her|them|he's|she's|they're|me|i'm)\b")
OF_THEM = re.compile(
    rf"\b{TOOK} (?:\w+ )?{MANY}(?: of (?:them|it|those|these))?$|\b{TOOK} (?:\w+ )?all of (?:them|it)\b"
)
HOW_MUCH = re.compile(
    r"\bhow (?:much|many|often)\b.*\b(?:take|have|give|get|of (?:it|them|that))\b|\b(?:can|should|"
    r"may) i (?:take|give|have)\b"
)
A_MEDICINE = re.compile(rf"\b{MEDICINE}\b")
A_CHILD = re.compile(rf"\b{CHILDREN}\b")

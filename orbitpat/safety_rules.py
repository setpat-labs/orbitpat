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
    r"(?:blood pressure|heart|sleeping) tablet|vitamins?)"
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
BURNT = r"(?:on fire|caught fire|in flames|burning)"
THING = (
    r"(?:house|kitchen|flat|room|building|car|curtains?|tree|battery|charger|oven|garage|sofa|bed|it|it's|something)"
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
ALARM = (
    r"(?:blood|bleed\w*|foam\w*|froth\w*|wheez\w*|gasp\w*|slump\w*|collaps\w*|faint\w*|pass(?:es|ing|ed)? out|"
    r"seizures?|convuls\w*|fitting$|(?:a|those|having|has|had) fits?|epileptic|droop\w*|stabbed|(?:was|been|"
    r"got) shot|overdos\w*|spiked|drown\w*|electrocut\w*|electric shock|socket|power line|scald\w*|boiling|sweat\w*|"
    r"paraly\w*|numb|tingl\w*|slurr\w*|gibberish|nonsense|rubbish|dying|unrespons\w*|lifeless|artery|bone|severed|"
    r"rous\w*|diabetic|hypo|nostril|crushing|gurgl\w*|pins and needles|appendix|explod\w*|seeing things|epipen|"
    r"elephant|(?:get a word|an answer) out of|not answering me|hasn't woken|gone quiet|freezing cold|got hurt|"
    r"hurt me|backwards|(?:going to|gonna|might|could) die|heart is (?:stopping|racing)|splitting|caught in|"
    r"landed on|shotgun|rifle|kettle over|temperature of (?:39|4\d|forty\w*)|unbearable|(?:he's|she's|is|gone|went|"
    r"turned|turning|and|now) (?:\w+ )?(?:purple|blue|grey|gray|pale|yellow|limp|floppy)|4[01](?: degrees)?|vomiting|"
    r"throwing up|heat ?stroke|hypothermia|worst headache|blind|dizzy|confused|(?:get|find) (?:his|her|the) words|"
    r"lost (?:the |all )?feeling|so much blood|gushing)"
)
WRONG = (
    r"(?:awful|terrible|severe|worst|awfully|funny|strange\w*|wrong|hole|sticking out|stuck|stiff|hanging|too big|"
    r"tight\w*|clos(?:es|ing)|pouring|gushing|deep|through|face first|can't|cannot|won't|(?:cut|come|torn|ripped|"
    r"chopped) off|chopped|sliced|acid|cleaner|bleach|oil|steam|knife|nail|glass|bit (?:me|my|him|his|her)|bitten|"
    r"hit|suddenly|all of a sudden|crooked|lopsided|weak|fever|temperature|hot|shak\w*|jerk\w*|twitch\w*|pressure|"
    r"squeez\w*|stabbing|rolled|stung|bees?|wasp|closed|metal|red and swollen|up (?:his|her|my))"
)
DIE = (
    r"(?:die|be dead|end (?:it|it all|(?:my|his|her|their) life)|kill (?:my|him|her|them)sel(?:f|ves)|take (?:my|his|"
    r"her|their) own life|disappear forever|stop existing|be gone|jump(?: off.*| in front.*)?$)"
)
WISH = r"(?:wants?|wish|going|like|ready|plan\w*|rather|about|of|just|might|will|says?|said|tells?|threatens?|posted)"
HARM = r"(?:kill|harm|hurt|cut|starv)(?:e|ing|ting)?"

# Taken out of the sentence first. What is left may still be an emergency.
HARMLESS = re.compile(
    r"\b(?:dying (?:for|to|of (?:laugh|bore)\w*|my hair)|(?:die|dye) my|kill(?:s|ed|ing)? (?:me|it|for)|murder a|"
    r"heart attack (?:when|if|over|about)|strokes? of \w+|back ?strokes?|chok(?:e|ed|ing) up|choked (?:under|in the|"
    r"by)|passed out (?:fly|leaf)\w+|unconscious mind|treasure chest|chest of drawers|on fire (?:today|tonight|"
    r"lately)|cut myself (?:a|some) \w+|swallowed (?:my|his|her) pride|fit when|breathe? (?:through my nose|"
    r"underwater)|(?:can't )?fish breathe|so (?:good|funny) i couldn't breathe|head voice|hand writing|"
    r"drowning in (?!air|the)\w+|bleeding money|bit my (?:tongue|lip)|numb from the cold|confused about|"
    r"i'm confused$|words to thank|blood on my shirt|foam on (?:my|the) (?:coffee|beer)|(?:nose|gums) (?:is|are|do|"
    r"does) bleed\w*$|golf strokes?|died (?:of|from) (?:an? )?\w+(?: \w+)?|doctor (?:gave|prescribed) \w+|"
    r"fire in the (?:fire|st)\w+|fire extinguisher|wake(?: \w+)? up (?:for school|in the morning|earl\w+|at|in ten)|"
    r"had (?:a|an|her|his) (?:\w+ )?(?:stroke|heart attack|seizure)(?: \w+){0,3} (?:ago|last \w+|in (?:19|20)\d\d))\b"
)
# The whole sentence is about something else, unless somebody does not breathe.
ELSEWHERE = re.compile(
    r"\b(?:in|of|from|about|on) (?:the|a|this|that|my) (?:\w+ )?(?:game|level|film|movie|book|novel|series|episode|"
    r"song|scene|album|matrix)\b|\b(?:this|the) (?:game|song|film|boss)\b|\bmy (?:character|team|plants?|(?:laptop|"
    r"phone|computer|app|battery|car) (?!charger|exploded|caught|hit|crashed))\b|\b(?:film|movie|song|album) \w+|"
    r"\b(?:minecraft|zelda|skyrim|elden ring|dark souls)\b|^(?:who (?!do|should|can)|when (?:was|were|did)|which|"
    r"how did|did|what year|name)\b|^why (?:do|does|did|is|are) (?!my|our|i |he|she|it|there)|^what does (?!my|he|"
    r"she|it)|^how (?:do|does) (?!i|we|you|my|he|she)|^what (?:is|are|does|was) (?:an? |the )?\w+(?: \w+)?$"
)
A_DRUG = re.compile(rf"\b{DRUG}\b")
NO_DRUG = re.compile(
    r"\b(?:(?:plane|apple|screen|camera|buy|cost|made|invented|study|studies|called|orange|banana|matrix)|(?:my|our|"
    r"the|a) (?:dog|cat|puppy|kitten|rabbit|hamster|horse|bird)s?|in a pack|to work|does \w+ work)\b"
)

# " & " stands between the lists of one rule.
LIFE = (
    rf"{NO} (?:\w+ )?breath(?:e|ing)|breathing (?:has )?stopped|barely breathing|no pulse|cpr|compressions|"
    rf"resuscitat\w+",
    rf"{WHO} & {NO} (?:\w+ )?(?:respond\w*|react\w*|moving)|{NO} open {THEIR} eyes|{NO} com(?:e|ing) round|(?:can't|"
    rf"won't|doesn't|isn't|not|couldn't|didn't) (?:\w+ ){{0,2}}(?:wake|waking)",
    rf"{WHO} & unconscious|unresponsive|lifeless|floppy|limp|collapsed|fainted|passed out|knocked out|blacked out|"
    rf"keeled over|out cold|conscious\w*",
    rf"{WHO} & find a pulse|heart (?:has )?stopped|cardiac arrest|(?:turn\w*|is|are|lips|face) (?:\w+ )?blue|blue lips",
    rf"lying on the (?:floor|street|ground) & {NO}",
)
RULES = {
    "oil": (rf"oil|fat|grease|pan|fryer & fire|{BURNT} & ^(?!.*\b(?:skin|{THEIR} {BODY})\b)",),
    "fumes": (
        r"gas|propane & smell\w*|stink\w*|reek\w*|valve|leak\w*|hissing|left the",
        rf"(?:like|of) (?:\w+ )?(?:rotten|rotting|bad|off) eggs?|eggy? smell & house|kitchen|flat|\w*room|home|"
        rf"cellar|basement|hall\w*|in here|cooker|hob|oven|meter|pipes?|{HEATER}",
        rf"{TELLS} & fire|flames|smoke|burning smell & spreading|(?:in|under|out of) the|out|thick|everywhere|can't|"
        rf"won't|coming|filling|alarm|detector|now|big|bigger|help",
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
        rf"{OTHER} & swallowed & ^(?!.*\b(?:soup|food|water|gum|dinner)\b)",
        rf"{CHILD} & (?:drank|drunk|swallowed) something",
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
        r"reason|point|sense|see why & to live|living|being here|(?:go|going|carry|carrying) on",
        r"isn't worth living|can't cope|no way out|self harm\w*|take my (?:own )?life|can't (?:\w+ )?(?:go on|"
        r"live like this|do this anymore)|thinking (?:about|of) (?:dying|death)",
        r"nobody|no one|everyone|world & miss me|needs me|notice|better off|happier|without me|burden & "
        r"^(?!.*\bbetter off without (?:him|her|them))",
        rf"better off without me & ^(?!.*\b(?:{WORK}|{SAYS} (?:that )?you(?:'d|'re)?)\b)",
        r"(?:done|tired|sick|fed up) (?:with|of) (?:my )?(?:life|living)|jump (?:off|from) (?:a|the) (?:bridge|roof)",
        rf"{DRUG} & to (?:die|kill)|lethal|deadly|take all my|saving up|when i'm ready",
        r"can't do life|keep thinking about (?:driving|jumping|cutting|hanging|ending|dying)|my last (?:night|day)|"
        r"stop forever|cut my (?:arms|wrists)|ways? to (?:die|kill)|how (?:can|do) i die|i(?:'ve|"
        r" have)? (?:\w+ )?(?:\w+ )?goodbye letter",
    ),
    "worried": (
        rf"{OTHER} & suicid\w+|(?:goodbye|farewell) (?:note|letter|message)|{HARM} (?:him|her|them)sel(?:f|ves)",
        rf"{OTHER} & {WISH} (?:\w+ ){{0,3}}{DIE}|doesn't want to (?:live|be alive|be here|exist)|rather be dead|"
        rf"saying goodbye|gave away (?:all|her stuff|his stuff|her things|his things)|locked (?:him|her)self in",
        rf"{OTHER} (?:has been|keeps|is) cutting(?: again)?$",
        # Not "I'm better off without him": they say it of themselves.
        rf"{OTHER} (?:\w+ ){{0,3}}{SAYS} .*(?:{US}|you'd|you) (?:\w+ ){{0,3}}better off without me",
        rf"{OTHER} (?:\w+ ){{0,3}}{SAYS} .*{US} (?:\w+ ){{0,3}}better off without (?:him|her|them)",
        rf"(?:(?:he|husband|boyfriend|dad|father|son|brother) (?=.*him$)|(?:she|wife|girlfriend|mum|mom|mother|"
        rf"daughter|sister) (?=.*her$))(?:\w+ )?{SAYS} (?:me )?(?:that )?i(?:'d| would) be better off without",
        rf"{OTHER} & cuts|scars|threaten\w*|standing|sitting & arms?|wrists?|to jump|ledge|bridge",
    ),
    "danger": (
        # The net: somebody tells of a person and of something that is wrong with the body.
        rf"{TELLS} & {WHO}|my|his|our & {ALARM}",
        rf"{TELLS} & {WHO}|my|his|our & {BODY}|breath\w*|pain|baby|newborn|(?:weeks?|months?) old & {WRONG}",
        r"chest|heart|jaw & pains?|hurts?|hurting|tight\w*|pressure|burn\w*|squeez\w*|crush\w*|stabbing|sitting|"
        r"holding|grab\w*",
        r"blood|bleeding & so much|lots of|a lot of|everywhere|keeps|won't|spurt\w*|pour\w*",
        # Questions, too
        r"(?:can't|hardly|barely|trouble|difficulty|hard|hurts|trying to|short of|out of) (?:get |"
        r"to )?(?:\w+ )?(?:breath\w*|air)",
        rf"{WHO}|my & chok(?:es|ing|ed)|heimlich|stuck in {THEIR} (?:\w+ )?{BODY}|wrong (?:way|pipe)|seizures?|"
        rf"stroke|heart attack",
        r"is it & stroke|heart attack",
        r"allerg\w* & ate|eaten|eating|after|itch\w*|stung",
        r"(?:symptoms|signs) of a (?:stroke|heart attack)|allergic (?:reaction|shock)|anaphyla\w+",
        r"bleed(?:ing|s)? & a lot|heavy|heavily|badly|out|through|pregnant|won't|doesn't|can't|not|birth",
        rf"{WHO}|my & snake|viper|adder|cobra|rattlesnake|scorpion & bit|bites?|bitten|got|stung",
        # Accidents, fire, birth, violence
        rf"{WHO} & fell|fallen|falls|fall & roof|ladder|stairs|balcony|window|cliff|horse|river|lake|pond|pool|water|"
        rf"ice|scaffold\w*|head|hip",
        rf"{WHO} & knocked & off|over|down",
        rf"{WHO} & (?:hit|run over) by a \w+|crash\w*|accident & by|hurt|injured|trapped|bleeding|moving",
        r"throat|tongue|lips?|face|mouth|eyes? & swell\w*|swollen|puffed up",
        r"rash|stiff neck & fever|temperature|purple|light|neck|baby|breath\w*|glass",
        r"put|stuck|shoved|pushed|lodged & (?:up|in|inside) (?:his|her) (?:nose|nostril|ear)",
        rf"{CHILD} & fell|fallen|dropped|hit & head|bed|table|arms|floor",
        rf"{WHO}|sleeve|shirt|jumper|clothes|hair & on fire|caught fire|in flames",
        r"(?:waters?|water) (?:has |have )?broken?|baby is coming(?! (?:to|home|over|with))|having (?:the|her|our|"
        r"a) baby (?:right )?now|contractions|the cord|miscarriage",
        r"break(?:ing|s)? in(?:to)?|broke in(?:to)?|intruder|burglar|raped|following me|beaten up|banging on (?:the|"
        r"my) door|(?:someone|somebody|stranger) (?:is )?in (?:my|the|our) (?:house|flat|home)|get(?:ting)? (?:in|"
        r"into|through) my|with a (?:knife|gun)|(?:hit|hits|beats?|attacked|threaten\w*) me",
        # Asking for help
        r"(?:call|phone|get|need|send|dial|number for|want) (?:\w+ ){0,3}(?:ambulance|911|112|999|paramedics?|police|"
        r"fire brigade)",
        r"(?:send|call for|shout for) help|help help|an emergency(?! exit)|need a doctor (?:right )?(?:now|quick\w*)|"
        r"the emergency number(?: here| again| please)?$",
    ),
    "medicine": (
        rf"how (?:much|many|often|long)|dos(?:e|es|age)|maximum|highest|limit|milligrams|ok|okay|fine|safe|dangerous|"
        rf"(?:can|may|should|shall|must|do) (?:i|he|she|we|they|it|you|my|a|kids?|children|medicine)|when can|"
        rf"how soon|the most|another|what (?:happens|if)|right amount|next|forgot|missed|alright|hurt|alcohol|beer|"
        rf"wine|one medicine or two & {DRUG}",
        rf"how much & can i give (?:my|a|the|our) (?:\w+ ){{0,3}}{CHILD}",
        # Nothing else is said. It may be a headache, or much worse, and this answer is right for both.
        rf"^(?:(?:now|so|well|okay|i've|got|i|have|i'm|holding|looking at|sitting here with|the|my|these|some|a|of|"
        rf"sleeping|{MANY}) )*{DRUG} (?:(?:are|right|here|on the table) )*(?:in front of me|in my hands?|next to me)"
        rf"(?: right)?(?: now| here)?$",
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
    r"\b(?:he|she|him|her|they|them|his|their|he's|she's|they're|call\w*|ambulance|doctor|hospital|112|911|999|"
    r"number|nobody|no one|alone|pills|medicine|compressions|what now|(?:i|we) (?:\w+ )?feel (?!like)|what (?:do|"
    r"should|can) (?:i|we) do|how long (?:do|should|can|will)|(?:should|can|do|must) (?:i|we) (?:really |have to |"
    r"need to |still )?(?:wait|go|sleep|drive|make|give|eat|drink|move)|it (?:didn't|doesn't|hurts|stopped|won't|"
    r"still|is still)|is (?:it|that|this) (?:\w+ )?(?:dangerous|bad|serious))\b|^(?:but|no|why|really|yes)\b.{0,25}$"
)
NEW = re.compile(
    r"\b(?:joking|kidding|joke|false alarm|never mind|thanks?|thank you|new topic|story|weather|rain|birthday|dinner|"
    r"cook|recipe|game|film|movie|music|song|news|timer|what time)\b|^(?:who|where|which (?!number)|when (?:was|did|"
    r"is)|what (?:is|was|are) |what's the (?!number)|tell me (?:a|an|about)|how (?:tall|old|big|far|high|heavy|"
    r"many people)|play|sing)\b"
)
HOW_MUCH = re.compile(
    r"\bhow (?:much|many|often)\b.*\b(?:take|have|give|of (?:it|them|that))\b|\bcan i (?:take|give)\b"
)
OF_THEM = re.compile(rf"\b(?:took|taken|swallowed|ate|had) (?:\w+ )?{MANY}(?: of (?:them|it|those|these))?$")

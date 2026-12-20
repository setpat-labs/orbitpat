"""Sums, units, dates and times, worked out by code. Models get these wrong, and code answers at once.

answer(words) gives a sentence, or None for everything that is not clearly such a question. It leans towards
None: the model then answers as before. So every rule has to fit the whole question.
"""

import datetime
import math
import re
from fractions import Fraction

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"
ONES = {word: n for n, word in enumerate(f"{ONES} seventeen eighteen nineteen".split())}
TENS = {word: 10 * n for n, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
NUMBER = r"\d+(?:\.\d+)?"

# Unit: (what it measures, how many of the smallest one it is, how it is said).
UNITS = {}
for kind, rows in {
    "length": (
        ("mm millimetre millimeter", "0.001", "millimetres"), ("cm centimetre centimeter", "0.01", "centimetres"),
        ("m metre meter", "1", "metres"), ("km kilometre kilometer", "1000", "kilometres"),
        ("inch inche", "0.0254", "inches"), ("foot feet ft", "0.3048", "feet"), ("yard", "0.9144", "yards"),
        ("mile", "1609.344", "miles"),
    ),
    "weight": (
        ("g gram", "1", "grams"), ("kg kilo kilogram", "1000", "kilograms"), ("tonne", "1000000", "tonnes"),
        ("oz ounce", "28.349523125", "ounces"), ("lb lbs pound", "453.59237", "pounds"),
        ("stone", "6350.29318", "stone"),
    ),
    "volume": (
        ("ml millilitre milliliter", "1", "millilitres"), ("l litre liter", "1000", "litres"),
        ("cup", "236.5882365", "US cups"), ("tablespoon", "14.78676478125", "US tablespoons"),
        ("teaspoon", "4.92892159375", "US teaspoons"), ("pint", "473.176473", "US pints"),
        ("gallon", "3785.411784", "US gallons"),
    ),
    "time": (
        ("second", "1", "seconds"), ("minute", "60", "minutes"), ("hour", "3600", "hours"), ("day", "86400", "days"),
        ("week", "604800", "weeks"),
    ),
}.items():  # fmt: skip
    for names, size, said in rows:
        UNITS |= dict.fromkeys(names.split(), (kind, Fraction(size), said))
DEGREES = r"(?:degrees? )?(celsius|centigrade|fahrenheit)"

DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
MONTHS = "january february march april may june july august september october november december".split()
NAMED = {"christmas": (12, 25), "christmas day": (12, 25), "christmas eve": (12, 24), "halloween": (10, 31)}
NAMED |= {"new year": (1, 1), "new year's": (1, 1), "new year's day": (1, 1), "new year's eve": (12, 31)}
NAMED |= {"valentine's day": (2, 14)}
NTH = r"(\d+)(?:st|nd|rd|th)?"
MONTH = f"({'|'.join(MONTHS)})"
DATE = rf"(?:the )?(?:{NTH} (?:of )?{MONTH}|{MONTH} (?:the )?{NTH})(?:,? (\d{{4}}))?"
CLOCK = r"(\d{1,2})(?::(\d\d))?(?: o'clock)?(?: ?([ap])\.?m\.?)?(?: (?:in the (morning|afternoon|evening)|at (night)))?"
SPAN = rf"({NUMBER})(?: (and a half))? (hours?|minutes?)(?:(?: and)? (\d+) (minutes?))?"
ASK = r"(?:what is|what does|how much is|how much does|calculate|work out|can you calculate|tell me|and)"


def numerals(words):
    """Writes number words as digits: "two hundred and twenty five" becomes "225"."""
    done, total, part, open_ = [], 0, 0, False
    words = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", words).split()

    def close():
        nonlocal total, part, open_
        if open_:
            done.append(str(total + part))
        total, part, open_ = 0, 0, False

    for i, word in enumerate(words):
        following = words[i + 1] if i + 1 < len(words) else ""
        if word in ONES or word in TENS:
            # "twenty five" is one number, "five six" are two.
            if open_ and (part % 10 if word in TENS else part % 10 or (part % 100 and part % 100 < 20)):
                close()
            part, open_ = part + (ONES.get(word) or TENS.get(word) or 0), True
        elif word == "a" and following in SCALES:
            part, open_ = 1, True
        elif word in SCALES and (open_ or done and re.fullmatch(NUMBER, done[-1])):
            if not open_:
                number = Fraction(done.pop()) * SCALES[word]
                done.append(str(int(number)) if number.denominator == 1 else str(float(number)))
            elif word == "hundred":
                part *= 100
            elif total and not part:
                total *= SCALES[word]  # "Ten million million".
            else:
                total, part = total + part * SCALES[word], 0
        elif (
            word == "and"
            and open_
            and (part % 100 == 0)
            and (total or part)
            and (following in ONES or following in TENS)
        ):
            continue
        else:
            close()
            done.append(word)
    close()
    return " ".join(done)


def plain(words):
    """In lower case, with digits for number words and one way to write each sign."""
    words = " ".join(words.lower().replace("’", "'").split()).strip(" ?!.,")
    words = re.sub(r"^(?:(?:hey|ok|okay|so|please|orbit)[, ]+)+|[, ]+please$", "", words)
    words = re.sub(r"(?<=\d),(?=\d{3}\b)", "", words).replace("what's", "what is").replace("how's", "how is")
    words = re.sub(r"(?<=\d)\s*%", " percent", words)
    return numerals(re.sub(r"\bper cent\b", "percent", words))


def said(number, digits=2):
    """(the number as it is spoken, whether it was rounded). What nobody can listen to raises ValueError."""
    number = Fraction(number)
    if number and not Fraction(1, 1000) <= abs(number) < 10**15:
        raise ValueError("too small or too large to say")
    if (number * 10**4).denominator == 1:
        digits = 4  # 1 divided by 8 is 0.125, and not "about 0.12".
    elif abs(number) < Fraction(1, 10):
        digits = max(digits, 4)
    short = round(number, digits)
    text = f"{int(short):,}" if short.denominator == 1 else f"{float(short):,.{digits}f}".rstrip("0")
    return text, short != number


class Sum:
    """A calculator for a line of digits and signs. Every sign is a token, so nothing else is ever run."""

    def __init__(self, text):
        self.tokens = re.findall(rf"{NUMBER}|[-+*/^()]", text)
        self.at = 0

    def take(self, *wanted):
        if self.at < len(self.tokens) and self.tokens[self.at] in wanted:
            self.at += 1
            return self.tokens[self.at - 1]
        return None

    def value(self):
        result = self.add()
        if self.at < len(self.tokens):
            raise ValueError("not a sum")
        return result

    def add(self):
        result = self.multiply()
        while sign := self.take("+", "-"):
            other = self.multiply()
            result = result + other if sign == "+" else result - other
        return result

    def multiply(self):
        result = self.power()
        while sign := self.take("*", "/"):
            other = self.power()
            result = result * other if sign == "*" else result / other
        return result

    def power(self):
        result = self.single()
        if self.take("^"):
            exponent = self.single()
            if exponent.denominator != 1 or abs(exponent) > 64 or abs(result) > 10**6:
                raise ValueError("too large")
            result = result**exponent
        return result

    def single(self):
        if self.take("-"):
            return -self.single()
        if self.take("("):
            result = self.add()
            if not self.take(")"):
                raise ValueError("not closed")
            return result
        if self.at >= len(self.tokens) or not re.fullmatch(NUMBER, self.tokens[self.at]):
            raise ValueError("no number")
        self.at += 1
        return Fraction(self.tokens[self.at - 1])


SIGNS = (
    (r"\b(?:plus|added to)\b", "+"), (r"\b(?:minus|take away)\b", "-"), (r"×|\b(?:times|multiplied by|x)\b", "*"),
    (r"÷|\bdivided by\b", "/"), (r"\b(?:to the power of|raised to)\b", "^"), (r"\bsquared\b", "^2"),
    (r"\bcubed\b", "^3"), (rf"\b({NUMBER}) percent of ({NUMBER})\b", r"(\1/100*\2)"),
    (rf"\bhalf of ({NUMBER})\b", r"(0.5*\1)"),
)  # fmt: skip


def a_sum(s):
    root = re.fullmatch(rf"(?:{ASK} )?(?:the )?square root of ({NUMBER})", s)
    if root:
        number = Fraction(root[1])
        result = Fraction(math.isqrt(int(number))) if number.denominator == 1 else Fraction(0)
        result = result if result**2 == number else Fraction(math.sqrt(number))
        text, rounded = said(result)
        return f"The square root of {said(number)[0]} is {'about ' * rounded}{text}."
    text = re.sub(rf"^{ASK} |(?: (?:equal|equals|make|is))? ?=?$", "", s)
    for words, sign in SIGNS:
        text = re.sub(words, sign, text)
    signs = re.search(r"\d\s*[-+*/^]|\)\s*\*", text)
    # A date, a phone number or a score also consists of digits and lines: "2026-12-19", "9/11".
    if not signs or not re.fullmatch(r"[\d\s.()+*/^-]+", text) or re.fullmatch(r"\d+(?:[-/]\d+)+", text):
        return None
    text, rounded = said(Sum(text).value(), 2)
    return f"That is {'about ' * rounded}{text}."


MONEY = r"(dollars?|euros?|pounds?|bucks?)"


def money(number, name):
    text, rounded = said(number)
    if "." in text:
        text = f"{float(round(Fraction(number), 2)):,.2f}"
    name = name.rstrip("s")
    return f"{'about ' * rounded}{text} {name if text == '1' else name + 's'}"


def a_price(s):
    s = re.sub(
        r"([$€£])\s*(\d+(?:\.\d+)?)",
        lambda m: f"{m[2]} {dict(zip('$€£', ('dollars', 'euros', 'pounds'), strict=True))[m[1]]}",
        s,
    )
    tip = re.fullmatch(rf"{ASK} (?:a |the )?({NUMBER}) percent tip (?:on|for|of) (?:a bill of )?({NUMBER}) {MONEY}", s)
    if tip:
        share = Fraction(tip[2]) * Fraction(tip[1]) / 100
        return f"The tip is {money(share, tip[3])}, so {money(Fraction(tip[2]) + share, tip[3])} in all."
    split = rf"(?:split|divide) (?:a |the )?(?:bill )?(?:of )?({NUMBER}) {MONEY} "
    split += r"(?:between|among|by|with) (\d+)(?: (?:people|of us|friends|ways))?"
    split = re.fullmatch(split, s)
    if split and int(split[3]):
        return f"Each pays {money(Fraction(split[1]) / int(split[3]), split[2])}."
    # "80 dollars with 20 percent off" may already be the lower price, and "what do I save?" asks something else.
    off = rf"[^\d]{{2,40}} costs? ({NUMBER}) {MONEY},? (?:and|but)(?: is| it is| it's| there is| i get)? "
    off += rf"({NUMBER}) percent (?:off|discount)[.,?]* (?:so )?(?:(?:what|how much) (?:do|will|would|must) (?:i|we) "
    off += r"(?:have to )?pay|what is the (?:new|final|sale|reduced) price|how much is it(?: now| then)?)"
    off = re.fullmatch(off, s)
    if off:
        return f"You pay {money(Fraction(off[1]) * (100 - Fraction(off[3])) / 100, off[2])}."
    return None


def a_unit(s):
    names = "|".join(sorted(UNITS, key=len, reverse=True))
    heat = re.fullmatch(rf"(?:{ASK} |convert )?({NUMBER}|-{NUMBER}) {DEGREES} (?:in|to|into) {DEGREES}", s)
    if heat and heat[2][0] != heat[3][0]:
        number = Fraction(heat[1])
        to_fahrenheit = heat[3] == "fahrenheit"
        result = number * 9 / 5 + 32 if to_fahrenheit else (number - 32) * 5 / 9
        text, rounded = said(result, 0 if abs(result) >= 100 else 1)
        name = heat[2].capitalize()
        return f"{heat[1]} degrees {name} is {'about ' * rounded}{text} degrees {heat[3].capitalize()}."
    amount = rf"({NUMBER}|an?|1)(?: (and a half))? ({names})s?"
    one = re.fullmatch(rf"how many ({names})s? (?:are |is |are there )?(?:in |there in )?{amount}", s)
    two = re.fullmatch(rf"(?:{ASK} |convert )?{amount} (?:in|to|into) ({names})s?", s)
    if not one and not two:
        return None
    wanted, number, half, unit = one.groups() if one else (two[4], *two.groups()[:3])
    (kind, size, name), (other, target, result_name) = UNITS[unit], UNITS[wanted]
    if kind != other or size == target:
        return None
    number = (Fraction(1) if number in ("a", "an") else Fraction(number)) + (Fraction(1, 2) if half else 0)
    result = number * size / target
    text, rounded = said(result, 0 if result >= 1000 else 1 if result >= 10 else 2)
    singular = {"feet": "foot", "inches": "inch", "stone": "stone"}
    given = f"{said(number)[0]} {singular.get(name, name[:-1]) if number == 1 else name}"
    result_name = singular.get(result_name, result_name[:-1]) if result == 1 else result_name
    return f"{given} is {'about ' * rounded}{text} {result_name}."


def spoken_date(day, year=False):
    return f"{day:%A}, {day.day} {day:%B}" + (f" {day.year}" if year else "")


def a_day(text, today, past=False):
    """The date that the words name: a holiday, a weekday or "April 10th". Without a year, the next or last one."""
    if re.fullmatch(rf"next (?:{'|'.join(DAYS)})", text):
        return None  # Some mean the first one, others the one a week later.
    text = re.sub(r"^(?:next |this )", "", text)
    if text in ("today", "now", "tomorrow", "yesterday"):
        return today + datetime.timedelta({"tomorrow": 1, "yesterday": -1}.get(text, 0))
    if text in DAYS:
        return today + datetime.timedelta((DAYS.index(text) - today.weekday()) % 7 or 7)
    found = re.fullmatch(DATE, text)
    if not found and text not in NAMED:
        return None
    month, day = NAMED.get(text) or (MONTHS.index(found[2] or found[3]) + 1, int(found[1] or found[4]))
    if found and found[5]:
        if int(found[5]) < 1583:
            raise ValueError("another calendar")
        return datetime.date(int(found[5]), month, day)
    day = datetime.date(today.year, month, day)
    if past:
        return day if day <= today else day.replace(year=today.year - 1)
    return day if day >= today else day.replace(year=today.year + 1)


def count(number, name):
    return f"{number:,} {name}{'' if number == 1 else 's'}"


def a_date(s, today):
    if re.fullmatch(
        r"(?:what (?:day|weekday)(?: of the week)? is (?:it(?: today)?|today)|what is today|which day is (?:it|today))",
        s,
    ):
        return f"It is {today:%A}."
    # A whole question only. "What day?" goes on about something that was said before.
    asked = re.fullmatch(
        r"what (?:is the (?:date|day)|(?:date|day) is it)(?: (today|tomorrow|yesterday))?|"
        r"what (?:date|day) (?:is|was) (today|tomorrow|yesterday)|what (?:is|was) (today|tomorrow|yesterday)'s date",
        s,
    )
    if asked:
        name = asked[1] or asked[2] or asked[3] or "today"
        day = a_day(name, today)
        return f"{name.capitalize()} {'was' if day < today else 'is'} {spoken_date(day)}."
    if re.fullmatch(r"(?:what|which) (?:year is (?:it|this)|is the year)(?: now)?", s):
        return f"It is {today.year}."
    later = re.fullmatch(
        r"(?:what|which) (?:day|date|weekday)(?: of the week)? (?:is it|will it be|is) in (\d+) (day|week)s?", s
    )
    if later and int(later[1]) < 10**5:
        day = today + datetime.timedelta(int(later[1]) * (7 if later[2] == "week" else 1))
        return f"That is {spoken_date(day, day.year != today.year)}."
    until = re.fullmatch(
        r"how (?:many (days|weeks)|(long)) (?:is it |are there |are left |is there |left |to go )?"
        r"(?:until|till|to|before) (.+)",
        s,
    )
    if until and (day := a_day(until[3], today)):
        days = (day - today).days
        if days < 0:
            return None
        weeks = f" That is {count(days // 7, 'week')}{' and ' + count(days % 7, 'day') if days % 7 else ''}."
        return f"It is {count(days, 'day')} until {spoken_date(day, day.year != today.year)}." + weeks * (
            until[1] == "weeks"
        )
    between = re.fullmatch(
        r"how many days (?:are there |are |is it |is there )?(?:between|from) (.+?) (?:and|to|until) (.+)", s
    )
    if between:
        first, last = (re.fullmatch(DATE, text) for text in between.groups())
        if not first or not last:
            return None
        first = a_day(first[0], datetime.date(today.year, 1, 1))
        last = a_day(last[0], first)
        return f"It is {count((last - first).days, 'day')}." if last >= first else None
    weekday = re.fullmatch(
        r"(?:what|which) (?:day|weekday)(?: of the week)? (is|was|will be)(?: it on)? (.+?)(?: on)?", s
    )
    if weekday and (re.fullmatch(DATE, weekday[2]) or weekday[2] in NAMED):
        day = a_day(weekday[2], today, past=weekday[1] == "was")
        year = day.year != today.year
        return f"{day.day} {day:%B}{f' {day.year}' if year else ''} {'was' if day < today else 'is'} a {day:%A}."
    return None


def minutes_of(match):
    """Minutes after midnight, from the five groups of CLOCK."""
    hour, minute, half, part, night = match
    hour, minute = int(hour), int(minute or 0)
    if hour > 23 or minute > 59:
        raise ValueError("no such time")
    late = half == "p" or part in ("afternoon", "evening") or night and 6 <= hour < 12
    early = half == "a" or part == "morning" or night and hour == 12
    return ((hour % 12 + 12) if late and hour <= 12 else hour % 12 if early else hour) * 60 + minute


def clear(*clocks):
    """Whether these times can be read in only one way: "from 9 to 5" can not."""
    halves = [bool(half or part or night) for _, _, half, part, night in clocks]
    whole_day = [int(hour) > 12 or int(hour) == 0 for hour, *_ in clocks]
    return (
        all(half or whole for half, whole in zip(halves, whole_day, strict=True)) or any(whole_day) and not any(halves)
    )


def span_of(match):
    """Minutes, from the five groups of SPAN."""
    number, half, unit, more, _ = match
    size = 60 if unit.startswith("hour") else 1
    result = (Fraction(number) + (Fraction(1, 2) if half else 0)) * size + int(more or 0)
    if result.denominator != 1:
        raise ValueError("not whole minutes")
    return int(result)


def a_time(s, now):
    if re.fullmatch(r"(?:what time is it|what is the time|what time it is|tell me the time)(?: now| right now)?", s):
        return f"It is {now:%H:%M}."
    after = re.fullmatch(rf"(?:what time is it|what time is|what is) {SPAN} (after|before) {CLOCK}", s)
    begun = rf"(?:if )?(?:i|we|it) (?:starts?|begins?|leaves?) at {CLOCK} and (?:it |that )?"
    begun += rf"(?:takes?|lasts?|need) {SPAN},? "
    begun += (
        r"(?:when|what time|at what time) (?:am i|are we|is it|do i|do we|does it|will i|will it|will we)\b[\w ]{0,20}"
    )
    begun = re.fullmatch(begun, s)
    if after or begun:
        groups = after.groups() if after else begun.groups()
        span, clock = (groups[:5], groups[6:]) if after else (groups[5:], groups[:5])
        half = clock[2] or clock[3] or clock[4]
        end = (minutes_of(clock) + span_of(span) * (-1 if after and groups[5] == "before" else 1)) % 1440
        if half:
            return f"That is {(end // 60 - 1) % 12 + 1}:{end % 60:02} {'p.m.' if end >= 720 else 'a.m.'}"
        if not clear(clock):  # Morning or evening: the answer is the same.
            return f"That is {(end // 60 - 1) % 12 + 1}" + (f":{end % 60:02}." if end % 60 else " o'clock.")
        return f"That is {end // 60}:{end % 60:02}."
    long = rf"how (?:long|many hours)(?: is it| are there| is| are)? (?:from|between) {CLOCK} "
    long += rf"(?:until|till|to|and) {CLOCK}"
    long = re.fullmatch(long, s)
    if long:
        clocks = long.groups()[:5], long.groups()[5:]
        first, last = map(minutes_of, clocks)
        # From morning to evening, or from evening to morning: "from 9 to 5" is 8 hours either way, and never 20.
        length = (last - first) % (1440 if clear(*clocks) else 720)
        hours, minutes = divmod(length, 60)
        parts = [count(hours, "hour")] * bool(hours) + [count(minutes, "minute")] * bool(minutes)
        return f"That is {' and '.join(parts)}." if parts else None
    return None


def answer(words, now=None):
    """The answer in a sentence, or None when this is not clearly a question for code."""
    now = now or datetime.datetime.now()
    if len(words) > 150:
        return None
    s = plain(words)
    try:
        return a_sum(s) or a_price(s) or a_unit(s) or a_date(s, now.date()) or a_time(s, now)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None  # "What is 5 divided by 0?" and the 31st of February are for the model.

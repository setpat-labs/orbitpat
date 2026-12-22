"""One local timer and one local reminder, owned by the running window."""

import io
import math
import re
import struct
import threading
import time
import wave
from dataclasses import dataclass

from . import audio, processes
from .asking import request_body

NUMBERS = {
    name: number
    for number, name in enumerate(
        (
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
        )
    )
}
NUMBERS.update(zip(("twenty", "thirty", "forty", "fifty", "sixty"), range(20, 61, 10), strict=True))
UNITS = {"second": 1, "minute": 60, "hour": 3600}
COUNT = r"(?P<count>\d{1,5}|[a-z]+(?:[- ][a-z]+)?)"
UNIT = r"(?P<unit>seconds?|minutes?|hours?)"
DURATION = rf"{COUNT} {UNIT}"
TIMER = re.compile(rf"(?:set|start) (?:a |the )?timer for {DURATION}", re.I)
TIMED_TIMER = re.compile(rf"(?:set|start) (?:a |an |the )?{COUNT}[- ]{UNIT} timer", re.I)
REMINDER = re.compile(rf"remind me in {DURATION} to (?P<label>.{{1,60}})", re.I)
CANCEL = re.compile(r"cancel (?:the |my )?(timer|reminder)", re.I)
ALERT = r"(?:timer|reminder|alarm)"
INTENT = re.compile(
    rf"(?:(?:set(?:ting)?|start(?:ing)?|cancel(?:ling|ing)?|add(?:ing)?|creat(?:e|ing)|schedul(?:e|ing)) "
    rf"(?:[\w-]+ ){{0,4}}{ALERT}\b|"
    r"remind me\b(?! (?:where|who|whose|which|what|how|why)\b)|reminder for\b|"
    r"(?:send|give|drop) (?:me (?:a|an|the|my) reminder\b(?! (?:template|draft|sample|example)\b)|"
    r"(?:a|the) reminder to me\b)|"
    r"(?:do|have|get|give me) (?:a|an) (?:timer|reminder|alarm) (?:for|in)\b|"
    r"(?:ping|notify|alert|nudge) me (?:in|at|after|when)\b)",
    re.I,
)
HOW_TO_ALERT = "Try “Set a timer for ten minutes” or “Remind me in ten minutes to check the oven”."


@dataclass(frozen=True)
class Command:
    kind: str
    seconds: int = 0
    label: str = ""


def command(words):
    words = re.sub(r",? please$", "", request_body(words).rstrip(".?!"), flags=re.I)
    if match := CANCEL.fullmatch(words):
        return Command(match[1].lower())
    if not (match := TIMER.fullmatch(words) or TIMED_TIMER.fullmatch(words) or REMINDER.fullmatch(words)):
        return Command("") if INTENT.match(words) else None
    count, unit = match["count"].lower(), match["unit"].lower().rstrip("s")
    first, *rest = count.replace("-", " ").split()
    if first.isdecimal():
        amount = int(first)
    elif not rest:
        amount = NUMBERS.get(first, 1 if first in ("a", "an") else 0)
    else:
        tens, ones = NUMBERS.get(first, 0), NUMBERS.get(rest[0], 0)
        amount = tens + ones if tens >= 20 and 0 < ones < 10 else 0
    seconds = amount * UNITS[unit]
    if not 1 <= seconds <= 86400:
        return Command("")
    label = match.groupdict().get("label", "")
    return Command("reminder" if label else "timer", seconds, label)


def clocks():
    """Linux BOOTTIME includes suspend. MONOTONIC measures only awake time."""
    awake = time.monotonic()
    boot = time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else awake
    return awake, boot


def chime():
    rate = 16000
    frames = bytearray()
    for frequency in (660, 880, 660):
        for i in range(rate // 5):
            envelope = min(i / 180, 1, (rate // 5 - i) / 360)
            sample = 9500 * envelope * math.sin(2 * math.pi * frequency * i / rate)
            frames.extend(struct.pack("<h", int(sample)))
        frames.extend(bytes(rate // 8))
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(frames)
    return output.getvalue()


class Alerts:
    def __init__(self, clock=clocks, player_factory=audio.Player):
        self.clock, self.player_factory = clock, player_factory
        self.awake, self.boot = clock()
        self.pending = {}
        self.notices = {}
        self.missed = {}
        self.shown_missed = set()
        self.player = None
        self.closed = False

    @property
    def notice(self):
        return "  •  ".join((*self.missed.values(), *self.notices.values()))

    def notice_shown(self):
        self.shown_missed.update(self.missed)

    def clear_notice(self, kind):
        self.notices.pop(kind, None)
        if kind in self.shown_missed:
            self.missed.pop(kind, None)
            self.shown_missed.remove(kind)

    def apply(self, request):
        if self.closed:
            return "Orbit is closing."
        self.tick()
        if not request.kind:
            return HOW_TO_ALERT
        kind = request.kind
        name = kind.title()
        if not request.seconds:
            if self.pending.pop(kind, None) is None:
                self.clear_notice(kind)
                return f"There’s no active {kind}."
            return f"{name} cancelled."
        if kind in self.pending:
            return f"A {kind} is already running. Cancel it first."
        self.pending[kind] = (self.boot + request.seconds, request.label)
        self.clear_notice(kind)
        return f"{name} set. It can sound while Orbit is open and the Deck is awake."

    def tick(self):
        if self.closed:
            return False
        awake, boot = self.clock()
        resumed = (boot - self.boot) - (awake - self.awake) > 0.25
        self.awake, self.boot = awake, boot
        if resumed and self.player:
            self.player.stop()
            self.player = None
        expired = [kind for kind, (deadline, _) in self.pending.items() if deadline <= boot]
        for kind in expired:
            _, label = self.pending.pop(kind)
            title = f"Missed {kind}" if resumed else f"{kind.title()} due"
            notice = f"{title} · {label}" if label else title
            if resumed:
                self.notices.pop(kind, None)
                self.missed[kind] = notice
                self.shown_missed.discard(kind)
            else:
                self.notices[kind] = notice
        if expired and not resumed:
            self.ring()
        return bool(expired)

    def ring(self):
        if self.player:
            self.player.stop()
        player = self.player = self.player_factory()
        player.allowed = lambda: not self.closed and self.player is player
        player.add(chime())
        player.finish()

        def run():
            if not player.allowed():
                return
            try:
                player.run()
            except (OSError, RuntimeError) as error:
                if player.allowed():
                    processes.note(f"alert audio failed: {error}")

        threading.Thread(target=run, daemon=True).start()

    def close(self):
        self.closed = True
        self.pending.clear()
        if self.player:
            self.player.stop()
            self.player = None

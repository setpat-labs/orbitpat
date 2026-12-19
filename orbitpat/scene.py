"""The canvas that everything is drawn on, and the planet with its face, moon and level bars."""

import math
import random
import time
import tkinter as tk
from tkinter.font import Font

W, H = 1280, 800  # The drawing. All places and sizes are measured on it, see Stage.
SMALL, BASE, LARGE = 22, 26, 42  # The sizes of most text.
X, Y = 256, 314  # The centre of the planet in its own measures.


def true_size(root):
    """What to multiply a text size with, so that it comes out as asked.

    Tk turns pixels into points with one DPI, and the desktop turns them back with another. On a
    Steam Deck text came out a third larger. Every Noto font has lines of 1.362 times its size.
    """
    font = Font(root, family="Noto Sans", size=-1000)
    return 1362 / font.metrics("linespace") if font.actual("family") == "Noto Sans" else 1.0


class Stage(tk.Canvas):
    """A canvas that scales the drawing to the size it gets, and keeps it in the middle."""

    def __init__(self, parent, **options):
        super().__init__(parent, highlightthickness=0, takefocus=0, **options)
        self.k, self.x0, self.y0, self.true = 1.0, 0.0, 0.0, 1.0
        self.skin, self.rooms = None, {}  # rooms: how wide a text may get, see fit().

    def scale_to(self, width, height):
        self.k = min(width / W, height / H)
        self.x0, self.y0 = (width - W * self.k) / 2, (height - H * self.k) / 2

    def like(self, other):
        """For a canvas inside another one: the same scale and skin, from a corner of its own."""
        self.k, self.true, self.skin = other.k, other.true, other.skin
        return self

    def at(self, *points):
        """Places on the drawing as pixels."""
        return [v * self.k + (self.y0 if i % 2 else self.x0) for i, v in enumerate(points)]

    def box(self, item):
        """Where an item is on the drawing."""
        return [(v - (self.y0 if i % 2 else self.x0)) / self.k for i, v in enumerate(self.bbox(item))]

    def font(self, size, bold=False):
        return self.skin.font(size * self.k * self.true, bold)

    def line(self, *points, width=2, **options):
        return self.create_line(*self.at(*points), width=max(1, width * self.k), **options)


def mix(a, b, x):
    channels = (round(int(a[i : i + 2], 16) * (1 - x) + int(b[i : i + 2], 16) * x) for i in (1, 3, 5))
    return "#" + "".join(f"{c:02x}" for c in channels)


def label(cv, x, y, text, size=BASE, colour=None, bold=False, anchor="w", room=None, **options):
    if "width" in options:
        options["width"] *= cv.k
    item = cv.create_text(
        *cv.at(x, y), text=text, fill=colour or cv.skin.text, anchor=anchor, font=cv.font(size, bold), **options
    )
    if room:
        cv.rooms[item] = (size, bold, room)
        fit(cv, item)
    return item


def measure(cv, text, size, bold=False):
    return int(cv.tk.call("font", "measure", cv.font(size, bold), text)) / cv.k


def fit(cv, item):
    """Shrinks the font of a label until the text fits its room."""
    if item not in cv.rooms:
        return
    size, bold, room = cv.rooms[item]
    text = cv.itemcget(item, "text")
    while size > 6 and measure(cv, text, size, bold) > room:
        size -= 1
    cv.itemconfig(item, font=cv.font(size, bold))


def wrap(cv, text, size, width, bold=False):
    """The lines of a text that gets this much room. A word that is too long for a line is cut."""
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            while measure(cv, word, size, bold) > width:
                cut = next(
                    i for i in range(len(word) - 1, 0, -1) if i == 1 or measure(cv, word[:i], size, bold) <= width
                )
                lines += [line] * bool(line) + [word[:cut]]
                line, word = "", word[cut:]
            longer = f"{line} {word}".strip()
            if measure(cv, longer, size, bold) > width:
                lines.append(line)
                longer = word
            line = longer
        lines.append(line)
    return lines


def shorten(cv, text, size, width, bold=False):
    """The text on one line, with … if it has to be cut."""
    if measure(cv, text, size, bold) <= width:
        return text
    low, high = 0, len(text)
    while low < high - 1:
        middle = (low + high) // 2
        low, high = (low, middle) if measure(cv, text[:middle] + "…", size, bold) > width else (middle, high)
    return text[:low].rstrip() + "…"


def corners(x, y, w, h, r):
    """The outline of a box with round corners. Tk's own smooth lines cut them off."""
    points = []
    for step in range(36):  # Nine points for each corner.
        a = math.pi * (1 + (step - step // 9) / 16)
        cx = x + r if step // 9 in (0, 3) else x + w - r
        cy = y + r if step < 18 else y + h - r
        points += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return points


def roundbox(cv, x, y, w, h, r, colour, width=1, **options):
    return cv.create_polygon(*cv.at(*corners(x, y, w, h, r)), fill=colour, width=max(1, width * cv.k), **options)


def path_point(angle, a=223, b=77):
    """A point on the moon's tilted ellipse."""
    dx, dy = a * math.cos(angle), b * math.sin(angle)
    return X + dx * 0.945 + dy * 0.326, Y - dx * 0.326 + dy * 0.945


class Scene:
    """The planet at a place and in a size on the drawing. Its own measures are those of X and Y."""

    def __init__(self, cv, x, y, size, bars=None, phase=0.0, stars=40):
        self.cv, self.x, self.y, self.size, self.bars = cv, x, y, size, bars
        self.phase, self.stars = phase, stars  # The stars begin this far from the left.
        self.intensity = 0.0
        self.last_tick = time.monotonic()
        self._draw()

    def to(self, *points):
        """The planet's own measures as pixels."""
        ends = ((self.x, X), (self.y, Y))
        return self.cv.at(*(ends[i % 2][0] + (v - ends[i % 2][1]) * self.size for i, v in enumerate(points)))

    def _ball(self, x, y, r, colour, **options):
        return self.cv.create_oval(*self.to(x - r, y - r, x + r, y + r), fill=colour, outline="", **options)

    def _line(self, *points, width, **options):
        return self.cv.create_line(*self.to(*points), width=max(1, width * self.size * self.cv.k), **options)

    def _arc(self, a, b, colour, width):
        points = [v for k in range(161) for v in path_point(a + (b - a) * k / 160)]
        self._line(*points, fill=colour, width=width, smooth=True)

    def _draw(self):
        cv, skin = self.cv, self.cv.skin
        for k in range(125, 0, -1):
            self._ball(X, Y, k * 2, mix(skin.aura, skin.bg, (k / 125) ** 1.5))
        rng = random.Random(9217)  # noqa: S311 - star positions
        for _ in range(185 * (W - 40 - self.stars) // (W - 80)):
            (x, y), r = (
                cv.at(rng.randint(self.stars, W - 40), rng.randint(88, 354)),
                rng.choice([0.6, 0.7, 1, 1.3]) * cv.k,
            )
            cv.create_oval(x - r, y - r, x + r, y + r, fill=rng.choice(skin.stars), outline="")
        for x, y in [(98, 205), (408, 434), (120, 444), (449, 243)]:
            self._line(x - 5, y, x + 5, y, fill=skin.sparkle, width=1)
            self._line(x, y - 5, x, y + 5, fill=skin.sparkle, width=1)
        self._arc(math.pi, 2 * math.pi, skin.orbit[0], 2.4)
        for k in range(151, 123, -1):
            ring = self._ball(X, Y, k, mix(*skin.rim, (k - 124) / 27))
            if k == 151:
                self.planet_back = ring
        self._ball(X, Y, 125, skin.accent)
        edge, middle, centre = skin.planet
        for k in range(123, 0, -1):
            p = 1 - k / 123
            inner = mix(middle, centre, (p - 0.25) / 0.75)
            colour = mix(edge, middle, min(1, p * 4)) if p < 0.25 else inner
            self._ball(X + p * 26, Y + p * 50 * 0.55, k, colour)
        self._ball(251, 307, 108, skin.visor)
        for k in range(104, 0, -1):
            self._ball(251, 307, k, mix(*skin.face, k / 104))
        for x in (219, 283):
            cv.create_polygon(*self.to(*corners(x - 8, 275, 16, 39, 4)), fill=skin.eyes, tags="eyes")
        for tag, mouth in (("smile", (231, 333, 251, 349, 271, 333)), ("flat", (235, 341, 251, 341, 267, 341))):
            self._line(*mouth, fill=skin.smile, width=5, capstyle="round", smooth=True, tags=tag)
        self._arc(0, math.pi, skin.orbit[1], 2.4)
        self.moon = self._ball(0, 0, 9, skin.live)
        self.halo = cv.create_oval(0, 0, 0, 0, outline=skin.halo, width=1)

    def _depth(self, item, angle):
        # The upper arc occupies the far half of the same inclined ellipse.
        if math.sin(angle) < 0:
            self.cv.tag_lower(item, self.planet_back)
        else:
            self.cv.tag_raise(item)

    def tick(self, state, levels, voice_start, mic_level):
        """Draws one frame. Returns how many milliseconds to wait before the next."""
        cv = self.cv
        t = time.monotonic()
        dt = min(0.15, t - self.last_tick)
        self.last_tick = t
        index = int((t - voice_start) * 30)
        level = levels[index] if state == "playing" and 0 <= index < len(levels) else 0
        self.intensity = level if level > self.intensity else self.intensity * 0.65 + level * 0.35
        z = self.intensity
        self.phase += dt * (0.43 + z * 2.7)
        cv.delete("glow")
        if z > 0.012:
            self._glow(z, t)
        speaks, trouble = z > 0.16, state == "error"
        cv.itemconfig("smile", state="hidden" if speaks or trouble else "normal")
        cv.itemconfig("flat", state="normal" if trouble and not speaks else "hidden")
        if speaks:
            mouth = self.to(232 - z * 4, 334 - z * 11, 270 + z * 4, 340 + z * 10)
            cv.create_oval(*mouth, fill=cv.skin.mouth, outline="", tags="glow")
        x, y = path_point(self.phase)
        r = 8 + z * 5
        cv.coords(self.moon, *self.to(x - r, y - r, x + r, y + r))
        cv.coords(self.halo, *self.to(x - r - 5, y - r - 5, x + r + 5, y + r + 5))
        self._depth(self.moon, self.phase)
        self._depth(self.halo, self.phase)
        active = state in ("recording", "thinking", "hearing", "playing", "talking")
        if self.bars:
            self._bars(state, active, t, index, levels, mic_level)
        return 32 if state == "playing" else 55 if active else 85

    def _glow(self, z, t):
        cv, skin = self.cv, self.cv.skin
        for j in range(3):
            r = 130 + j * 7 + z * (5 + j * 7)
            colour = mix(skin.pulse, skin.accent, z * (1 - j * 0.25))
            cv.create_oval(*self.to(X - r, Y - r, X + r, Y + r), outline=colour, width=2 * cv.k, tags="glow")
        for part in range(40):
            a = self.phase + part * math.pi / 20
            pulse = 2 + z * (7 + 11 * (0.5 + 0.5 * math.sin(5 * a - 6 * t)))
            u, v = math.cos(a), math.sin(a)
            ray = (X + u * 137, Y + v * 137, X + u * (137 + pulse), Y + v * (137 + pulse))
            self._line(*ray, fill=mix(*skin.rays, z), width=3, capstyle="round", tags="glow")
        for i in range(12, 0, -1):
            angle = self.phase - i * 0.042
            x, y = path_point(angle)
            colour = mix(*skin.trail, 1 - i / 13)
            self._depth(self._ball(x, y, 1 + (1 - i / 13) * 5, colour, tags=("glow", "trail")), angle)

    def _bars(self, state, active, t, index, levels, mic_level):
        cv = self.cv
        cv.delete("bars")
        for i in range(-10, 11):
            if state == "playing":
                k = index - abs(i)
                h = 2 + 18 * (levels[k] if 0 <= k < len(levels) else 0) * math.cos(i * 0.11)
            elif state == "recording":
                h = 3 + 17 * mic_level * math.cos(i * 0.125)
            elif active:
                h = 4 + 11 * abs(math.cos(t * 4 + i * 0.5)) * math.cos(i * 0.125)
            else:
                h = 2 + 3 * abs(math.sin(i * 0.4 + t))
            x, colour = self.x + i * 7.2, cv.skin.live if state == "recording" else cv.skin.accent
            cv.line(x, self.bars - h, x, self.bars + h, fill=colour, width=3, capstyle="round", tags="bars")

"""The picture on the left: planet, face, moon, and the level bars. The canvas carries the skin."""

import math
import random
import time

X, Y = 256, 314  # centre of the planet
SMALL, BASE, LARGE = 14, 18, 28  # The sizes of all text, except for the wordmark.


def mix(a, b, x):
    channels = (round(int(a[i : i + 2], 16) * (1 - x) + int(b[i : i + 2], 16) * x) for i in (1, 3, 5))
    return "#" + "".join(f"{c:02x}" for c in channels)


def label(cv, x, y, text, size=BASE, colour=None, bold=False, anchor="w", room=None, **options):
    colour, font = colour or cv.skin.text, cv.skin.font(size, bold)
    item = cv.create_text(x, y, text=text, fill=colour, anchor=anchor, font=font, **options)
    if room:
        cv.rooms[item] = (size, bold, room)
        fit(cv, item)
    return item


def measure(cv, text, size, bold=False):
    return int(cv.tk.call("font", "measure", cv.skin.font(size, bold), text))


def fit(cv, item):
    """Shrinks the font of a label until the text fits its room.

    Only measuring tells. The desktop's font DPI scales every size: text on a Steam Deck comes
    out a third larger than the same size elsewhere.
    """
    if item not in cv.rooms:
        return
    size, bold, room = cv.rooms[item]
    text = cv.itemcget(item, "text")
    while size > 6 and measure(cv, text, size, bold) > room:
        size -= 1
    cv.itemconfig(item, font=cv.skin.font(size, bold))


def corners(x, y, w, h, r):
    """The outline of a box with round corners. Tk's own smooth lines cut them off."""
    points = []
    for step in range(36):  # Nine points for each corner.
        a = math.pi * (1 + (step - step // 9) / 16)
        cx = x + r if step // 9 in (0, 3) else x + w - r
        cy = y + r if step < 18 else y + h - r
        points += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return points


def roundbox(cv, x, y, w, h, r, colour, **options):
    return cv.create_polygon(corners(x, y, w, h, r), fill=colour, **options)


def path_point(angle, a=223, b=77):
    """A point on the moon's tilted ellipse."""
    dx, dy = a * math.cos(angle), b * math.sin(angle)
    return X + dx * 0.945 + dy * 0.326, Y - dx * 0.326 + dy * 0.945


class Scene:
    def __init__(self, cv, phase=0.0):
        self.cv = cv
        self.phase = phase
        self.intensity = 0.0
        self.last_tick = time.monotonic()
        self._draw()

    def _ball(self, x, y, r, colour, **options):
        return self.cv.create_oval(x - r, y - r, x + r, y + r, fill=colour, outline="", **options)

    def _arc(self, a, b, colour, width):
        points = [v for k in range(161) for v in path_point(a + (b - a) * k / 160)]
        self.cv.create_line(*points, fill=colour, width=width, smooth=True)

    def _draw(self):
        cv, skin = self.cv, self.cv.skin
        for k in range(125, 0, -1):
            self._ball(X, Y, k * 2, mix(skin.aura, skin.bg, (k / 125) ** 1.5))
        rng = random.Random(9217)  # noqa: S311 - star positions
        for _ in range(185):
            x, y = rng.randint(24, 480), rng.randint(118, 517)
            self._ball(x, y, rng.choice([0.6, 0.7, 1, 1.3]), rng.choice(skin.stars))
        for x, y in [(98, 205), (408, 434), (347, 138), (120, 444), (449, 243)]:
            cv.create_line(x - 5, y, x + 5, y, fill=skin.sparkle)
            cv.create_line(x, y - 5, x, y + 5, fill=skin.sparkle)
        self._arc(math.pi, 2 * math.pi, skin.orbit[0], 2)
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
            roundbox(cv, x - 8, 275, 16, 39, 4, skin.eyes, tags="eyes")
        smile = (231, 333, 251, 349, 271, 333)
        cv.create_line(*smile, fill=skin.smile, width=5, capstyle="round", smooth=True, tags="smile")
        self._arc(0, math.pi, skin.orbit[1], 2)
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
        cv.itemconfig("smile", state="hidden" if z > 0.16 else "normal")
        if z > 0.16:
            mouth = (232 - z * 4, 334 - z * 11, 270 + z * 4, 340 + z * 10)
            cv.create_oval(*mouth, fill=cv.skin.mouth, outline="", tags="glow")
        x, y = path_point(self.phase)
        r = 8 + z * 5
        cv.coords(self.moon, x - r, y - r, x + r, y + r)
        cv.coords(self.halo, x - r - 5, y - r - 5, x + r + 5, y + r + 5)
        self._depth(self.moon, self.phase)
        self._depth(self.halo, self.phase)
        active = state in ("recording", "thinking", "hearing", "playing", "talking")
        self._bars(state, active, t, index, levels, mic_level)
        return 32 if state == "playing" else 55 if active else 85

    def _glow(self, z, t):
        cv, skin = self.cv, self.cv.skin
        for j in range(3):
            r = 130 + j * 7 + z * (5 + j * 7)
            colour = mix(skin.pulse, skin.accent, z * (1 - j * 0.25))
            cv.create_oval(X - r, Y - r, X + r, Y + r, outline=colour, width=2, tags="glow")
        for part in range(40):
            a = self.phase + part * math.pi / 20
            pulse = 2 + z * (7 + 11 * (0.5 + 0.5 * math.sin(5 * a - 6 * t)))
            u, v = math.cos(a), math.sin(a)
            ray = (X + u * 137, Y + v * 137, X + u * (137 + pulse), Y + v * (137 + pulse))
            cv.create_line(*ray, fill=mix(*skin.rays, z), width=3, capstyle="round", tags="glow")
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
                h = 2 + 20 * (levels[k] if 0 <= k < len(levels) else 0) * math.cos(i * 0.11)
            elif state == "recording":
                h = 2 + 20 * mic_level * math.cos(i * 0.125)
            elif active:
                h = 4 + 12 * abs(math.cos(t * 4 + i * 0.5)) * math.cos(i * 0.125)
            else:
                h = 2 + 3 * abs(math.sin(i * 0.4 + t))
            x, colour = X + i * 8, cv.skin.live if state == "recording" else cv.skin.accent
            cv.create_line(x, 480 - h, x, 480 + h, fill=colour, width=3, capstyle="round", tags="bars")

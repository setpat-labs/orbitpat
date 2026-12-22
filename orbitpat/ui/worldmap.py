"""The map next to Orbit, while a question about a place is on screen. chart.py works out what is on it."""

from .. import processes
from ..chart import HEIGHT, INSET, INSET_MIDDLE, WIDTH, Chart, apart
from ..scene import Scene, Stage, corners, label, measure, mix, roundbox
from ..transcript import Turn

CARD = (400, 84)  # Its corner on the drawing.
# Where Orbit is: alone, beside the map, and beside the settings, where the stars begin further right.
MIDDLE, BESIDE, CORNER = (640, 208, 0.76, 344, 40), (200, 212, 0.66, 344, 40), (1045, 215, 0.6, None, 850)
MOST_NAMES = 5


def colours(skin):
    land = skin.raised
    return dict(
        sea=skin.surface, land=land, coast=skin.dim, border=mix(land, skin.dim, 0.78), name=skin.body,
        chosen=mix(land, skin.accent, 0.3), edge=skin.accent, dot=skin.live, ink=skin.text, plate=skin.bg,
        small=mix(land, skin.dim, 0.7),
    )  # fmt: skip


class Picture:
    """Draws a chart on a canvas of its own, so that the map ends at its edges."""

    def __init__(self, parent, chart):
        self.chart, self.look = chart, colours(parent.skin)
        cv = self.cv = Stage(parent, bg=self.look["sea"]).like(parent)
        size = dict(width=round(WIDTH * cv.k), height=round(HEIGHT * cv.k))
        parent.create_window(*parent.at(*CARD), window=cv, anchor="nw", tags="map", **size)
        self.lakes, self.signs = [], []  # Boxes that names keep clear of. The signs only mind each other.
        self._land()
        self._places()
        self._names()
        self._frame()

    def _land(self):
        cv, look, chart = self.cv, self.look, self.chart
        for key, points in chart.land:
            fill = look["chosen" if key == chart.chosen else "land"]
            cv.create_polygon(*cv.at(*points), fill=fill, outline="", tags=key[0])
        for points in chart.lakes:
            cv.create_polygon(*cv.at(*points), fill=look["sea"], outline=look["coast"], tags="lake")
            self.lakes.append(cv.box(cv.find_all()[-1]))
        for kind, mine, points in sorted(chart.lines, key=lambda line: line[1]):
            colour = look["edge" if mine else "coast" if kind == "c" else "border"]
            dash = dict(dash=(6, 4), tags="disputed") if kind == "d" else dict(tags="line")
            cv.line(*points, fill=colour, width=3 if mine else 2 if kind == "d" else 1.5, joinstyle="round", **dash)

    def _places(self):
        chart, look, several = self.chart, self.look, len(self.chart.dots) > 1 and not self.chart.way
        size = 13 if several else 9
        names = []
        for place in chart.places:
            others = [p for p in chart.places if p != place and p.name == place.name]
            names.append(place.label(others, plain=bool(chart.way) and not others))
        if chart.way:
            way = [v for point in chart.way for v in point]
            self.cv.line(*way, fill=look["plate"], width=9, tags="way")
            self.cv.line(*way, fill=look["ink"], width=4, dash=(12, 8), tags="way")
        for i, (x, y) in enumerate(chart.dots):
            self._dot(x, y, size, str(i + 1) if several else "")
            self.signs.append((x - size - 8, y - size - 8, x + size + 8, y + size + 8))
        if not chart.dots:
            x, y, *reach = chart.shape
            high = 24 * 1.5 * self.cv.skin.scale
            spot = chart.place(chart.chosen, measure(self.cv, names[0], 24, True) + 24, high)
            if spot:
                self._sign(*spot, names[0], "c")
            else:  # Beside it, so that its edge stays in sight.
                self._sign(x, y, names[0], "wens", reach)
        for (x, y), name in zip(chart.dots, names, strict=False):
            sides = "wnse" if x == min(chart.dots)[0] else "ensw"
            sides = "nsew" if several else sides if chart.way else ("nw", "ne", "sw", "se")
            self._sign(x, y, name, sides, (size + 8, size + 8))
        if chart.way:
            line = [(x - 8, y - 8, x + 8, y + 8) for x, y in chart.way]
            sides = ("s", "n", "se", "sw", "ne", "nw", "e", "w")
            self._sign(*chart.way[len(chart.way) // 2], chart.way_text, sides, (17, 17), 22, line)
            self.signs += line
        if chart.small:
            self._world()

    def _dot(self, x, y, r, number):
        """It looks like Orbit's moon, with a dark and a light ring, so that it stands out on any colour."""
        cv, look = self.cv, self.look
        for radius, colour in ((r + 7, look["plate"]), (r + 5, look["ink"]), (r + 2, look["plate"]), (r, look["dot"])):
            cv.create_oval(*cv.at(x - radius, y - radius, x + radius, y + radius), fill=colour, outline="", tags="dot")
        label(cv, x, y, number, 20, look["plate"], True, "center", tags="number")

    def _sign(self, x, y, text, sides, reach=(0, 0), size=24, also=()):
        """A name on a plate, on the first side where there is room for it. `reach` is the size of what is there."""
        cv, look = self.cv, self.look
        while (w := measure(cv, text, size, True) + 24) > WIDTH - 40:
            size -= 1
        h, boxes = size * 1.5 * cv.skin.scale, []
        for side in sides:
            left = {"w": x - reach[0] - 7 - w, "e": x + reach[0] + 7}.get(side, x - 8 - w if "w" in side else x + 8)
            left = x - w / 2 if side in "nsc" else left
            top = y - reach[1] - 5 - h if "n" in side else y + reach[1] + 5 if "s" in side else y - h / 2
            fits = left >= 8 and top >= 8 and left + w <= WIDTH - 8 and top + h <= HEIGHT - 8
            left, top = max(8, min(WIDTH - 8 - w, left)), max(8, min(HEIGHT - 8 - h, top))
            box = (left, top, left + w, top + h)
            free = all(apart(box, other, 2) for other in [*self.signs, *also])
            boxes.append((not free, not fits, len(boxes), box))
        left, top, right, bottom = box = min(boxes)[-1]
        roundbox(cv, left, top, w, h, min(cv.skin.radius, 10), look["plate"], outline=look["ink"], width=2, tags="sign")
        label(cv, (left + right) / 2, (top + bottom) / 2, text, size, look["ink"], True, "center", tags="sign")
        self.signs.append(box)

    def _world(self):
        """The whole world in a free corner, with a frame around the part that the map shows."""
        (w, h), look, gap = INSET, self.look, 14
        right, bottom = WIDTH - gap - w, HEIGHT - gap - h
        spots = ((right, bottom), (gap, bottom), (gap, gap), (right, gap))
        spot = next((s for s in spots if all(apart((*s, s[0] + w, s[1] + h), t) for t in self.signs)), None)
        if not spot:
            return
        self.signs.append((*spot, spot[0] + w, spot[1] + h))
        cv = Stage(self.cv, bg=look["plate"]).like(self.cv)
        size = dict(width=round(w * cv.k), height=round(h * cv.k))
        self.cv.create_window(*self.cv.at(*spot), window=cv, anchor="nw", tags="world", **size)
        for points in self.chart.small:
            cv.create_polygon(*cv.at(*points), fill=look["small"], outline=look["small"])
        west, south, east, north = self.chart.edges
        scale = w / 360
        x, y = w / 2 + (west + east) / 2 * scale, h / 2 - ((south + north) / 2 - INSET_MIDDLE) * scale
        a, b = max(7, (east - west) / 2 * scale), max(6, (north - south) / 2 * scale)
        for colour, width in ((look["plate"], 6), (look["ink"], 3)):
            for turn in (-w, 0, w):  # The frame may reach over the edge of the world.
                box = cv.at(x + turn - a, y - b, x + turn + a, y + b)
                cv.create_rectangle(*box, fill="", outline=colour, width=max(1, round(width * cv.k)))
        cv.create_rectangle(*cv.at(1, 1, w - 1, h - 1), outline=look["coast"], width=max(1, round(2 * cv.k)))

    def _names(self):
        """The neighbours, as far as there is room inside them."""
        cv, chart, size, shown = self.cv, self.chart, 22, 0
        high = size * 1.2 * cv.skin.scale
        for key in chart.countries()[:14]:
            name = chart.world.names[key]
            wide = measure(cv, name, size)
            spot = None if key == chart.chosen else chart.place(key, wide, high, [*self.lakes, *self.signs])
            if spot and shown < MOST_NAMES:
                label(cv, *spot, name, size, self.look["name"], anchor="center", tags="name")
                self.signs.append((spot[0] - wide / 2, spot[1] - high / 2, spot[0] + wide / 2, spot[1] + high / 2))
                shown += 1

    def _frame(self):
        """Round corners and the edge of the card."""
        cv, w, h = self.cv, WIDTH, HEIGHT
        ring = corners(1, 1, w - 2, h - 2, cv.skin.radius)
        for a, corner in enumerate(((0, 0), (w, 0), (w, h), (0, h))):
            part = cv.at(*corner, *ring[a * 18 : a * 18 + 18])
            cv.create_polygon(*part, fill=cv.skin.bg, outline=cv.skin.bg, width=3)
        cv.create_polygon(*cv.at(*ring), fill="", outline=self.look["coast"], width=max(1, round(2 * cv.k)))


class WorldMap:
    """The part of the window that has the map. It belongs to the last question, and goes with it."""

    chart = chart_of = picture = None

    @property
    def mapped_places(self):
        """Only completed turns count. A correction or a stop can still take a map back."""
        return self.map_recap("history")[0]

    @property
    def last_map(self):
        return self.map_recap("last")[0]

    def map_recap(self, topic):
        turns = self.transcript.turns
        if self.mode != "hermes" or not turns:
            return (), ()
        turn = turns[-1]
        if topic == "last":
            owner = turn.last_map_owner
            if owner is not None and not self.delivery_current(owner):
                return (), ()
            return turn.last_map, (owner,) if owner is not None else ()
        owners = dict(turn.map_owners)
        shown, dependencies = [], []
        for place in turn.mapped_places:
            owner = owners.get(place.identity)
            if self.delivery_current(owner):
                shown.append(place)
                if owner is not None:
                    dependencies.append(owner)
        return tuple(shown), tuple(dependencies)

    @property
    def mapped_names(self):
        return tuple(place.name for place in self.mapped_places)

    def find_map(self, found):
        """The window goes on meanwhile, and so does the answer."""
        turn = self.turns[-1]
        self.work("map", lambda: (turn, Chart(self.atlas.world(), found)))

    def place_orbit(self):
        """Draws Orbit behind everything else."""
        cv, phase = self.cv, self.scene.phase if self.scene else 0.0
        *place, stars = CORNER if self.page else BESIDE if self.picture else MIDDLE
        cv.delete("orbit", "bars", "glow")
        cv.addtag_all("rest")
        self.scene = Scene(cv, *place, phase, stars)
        cv.addtag_withtag("orbit", "!rest")
        cv.tag_raise("rest", "orbit")
        cv.dtag("rest")

    def show_map(self, moment):
        """Only while the question that it belongs to is on screen."""
        if not self.turns or self.turns[-1] is not self.chart_of:
            self.chart = self.chart_of = None
        chart = self.chart if moment.heard and self.delivery_current(self.chart_of) else None
        if chart is (self.picture and self.picture.chart):
            return
        if self.picture:
            self.picture.cv.destroy()
            self.cv.delete("map")
            self.picture = None
        if chart:
            try:
                self.picture = Picture(self.cv, chart)
                if self.mode == "hermes":
                    turn = self.chart_of
                    turn.last_map = chart.places
                    owner = None
                    if turn.note_files:
                        # Keep just the proof, without retaining earlier display snapshots.
                        owner = Turn("", "")
                        owner.note_permit, owner.note_sources = turn.note_permit, turn.note_sources
                        owner.note_generation, owner.note_files = turn.note_generation, turn.note_files
                    turn.last_map_owner = owner
                    owners = dict(turn.map_owners)
                    owners.update((place.identity, owner) for place in chart.places)
                    recent = {}
                    for place in (*chart.places, *turn.mapped_places):
                        recent.setdefault(place.identity, place)
                    turn.mapped_places = tuple(recent.values())[:6]
                    turn.map_owners = tuple(
                        (place.identity, owners[place.identity])
                        for place in turn.mapped_places
                        if owners.get(place.identity) is not None
                    )
            except Exception as error:  # The window must go on: this runs in the same timer as everything else.
                processes.note(f"map not drawn: {type(error).__name__}: {error}")
                self.chart = self.chart_of = None
                self.cv.delete("map")
        self.place_orbit()

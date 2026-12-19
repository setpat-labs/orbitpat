"""Works out a small map: which part of the world it shows, and where every line and name goes on it.

There is no Tk in here, so it can run in a thread of its own. ui/worldmap.py draws the result.
The map is flat, and a degree to the east is as long as it is in the middle of the map. Positions on it are
those of a card of WIDTH by HEIGHT.
"""

import math
from collections import defaultdict
from functools import cached_property

WIDTH, HEIGHT = 840, 268
ROW = 10  # How far apart the lines are that look for room for a name.
FINE = 0.8  # Nobody can see smaller steps of a line.
TOWN = 62  # Degrees from side to side around a single town.
TINY = 1.5
LARGE = 150  # Degrees. Such a map is nearly the whole world already, so it has none in its corner.
SMALL = 26  # A country that is smaller than this on the map gets a dot too.
INSET = 176, 176 * 140 / 360  # The whole world in a corner, from 57 degrees south to 83 north.
INSET_MIDDLE = 13


def box_of(points):
    return min(points[::2]), min(points[1::2]), max(points[::2]), max(points[1::2])


def area(ring):
    return abs(sum(ring[i - 2] * ring[i + 1] - ring[i] * ring[i - 1] for i in range(0, len(ring), 2))) / 2


def crossings(rings, y):
    """From where to where a line at this height is inside the rings."""
    found = []
    for ring in rings:
        for i in range(0, len(ring), 2):
            y1, y2 = ring[i - 1], ring[i + 1]
            if (y1 > y) != (y2 > y):
                found.append(ring[i - 2] + (ring[i] - ring[i - 2]) * (y - y1) / (y2 - y1))
    found.sort()
    return list(zip(found[::2], found[1::2], strict=True))


def inside(ring):
    """A point in the widest part of a shape."""
    _, south, _, north = box_of(ring)
    spans = [(b - a, (a + b) / 2, y) for k in range(1, 20) for y in [south + (north - south) * k / 20.1]
             for a, b in crossings([ring], y)]  # fmt: skip
    return max(spans)[1:] if spans else ring[:2]


def shortest_way(a, b, steps=64):
    """Points (longitude, latitude) on the straight line between two places. On a flat map it is bent."""

    def vector(place):
        p, q = math.radians(place.lat), math.radians(place.lon)
        return math.cos(p) * math.cos(q), math.cos(p) * math.sin(q), math.sin(p)

    one, two, points = vector(a), vector(b), []
    angle = math.acos(max(-1, min(1, sum(u * v for u, v in zip(one, two, strict=True)))))
    for k in range(steps + 1):
        t = k / steps
        f, g = (math.sin((1 - t) * angle), math.sin(t * angle)) if math.sin(angle) > 1e-9 else (1 - t, t)
        x, y, z = (f * u + g * v for u, v in zip(one, two, strict=True))
        lon = math.degrees(math.atan2(y, x))
        if points:  # It goes on over the edge of the map.
            lon += 360 * round((points[-1][0] - lon) / 360)
        points.append((lon, math.degrees(math.atan2(z, math.hypot(x, y)))))
    return points


class World:
    """The shapes of the map file, in degrees. A key is ("country", number) or ("area", number)."""

    def __init__(self, shapes):
        self.lines = []
        for kind, *steps in shapes["lines"]:
            x = y = 0
            points = []
            for i in range(0, len(steps), 2):
                x, y = x + steps[i], y + steps[i + 1]
                points += (x / 100, y / 100)
            self.lines.append((kind, points, box_of(points)))
        self.names = {("country", i): names[1] for i, (_, names, _, _) in enumerate(shapes["countries"])}
        self.numbers = {names[0] + names[1]: i for i, (_, names, _, _) in enumerate(shapes["countries"])}
        self.parts = {("country", i): rings for i, (*_, rings) in enumerate(shapes["countries"])}
        self.parts |= {("area", i): rings for i, (_, rings) in enumerate(shapes["areas"])}
        self.boxes = {}
        for key, rings in self.parts.items():
            ends = [[self.lines[n if n >= 0 else ~n][2] for n in ring] for ring in rings]
            self.boxes[key] = [tuple(f(b[i] for b in e) for i, f in enumerate((min, min, max, max))) for e in ends]
        # Large ones first, so that a country inside another one is drawn on top of it.
        self.order = sorted(self.parts, key=lambda key: -max((c - a) * (d - b) for a, b, c, d in self.boxes[key]))
        self.lakes = [(points, box_of(points)) for lake in shapes["lakes"] for points in [[v / 100 for v in lake]]]

    def ring(self, numbers, line=None):
        """One closed line, put together from the lines that neighbours share."""
        line, points = line or (lambda n: self.lines[n][1]), []
        for n in numbers:
            part = line(n if n >= 0 else ~n)
            if n < 0:
                part = [v for i in range(len(part) - 2, -1, -2) for v in part[i : i + 2]]
            points += part[2:] if points else part
        return points

    def around(self, key):
        """The box of a country with what is close to its largest part, and a point in it.

        France has parts in South America, and the edge of the map cuts through Fiji and Russia.
        """
        rings = [self.ring(numbers) for numbers in self.parts[key]]
        main = max(rings, key=lambda ring: area(ring) * math.cos(math.radians(ring[1])))
        west, south, east, north = box = box_of(main)
        near = 0.35 * max(east - west, north - south, 3)
        for a, b, c, d in self.boxes[key]:
            turn = 360 * round(((west + east) - (a + c)) / 720)
            a, c = a + turn, c + turn
            if a < east + near and c > west - near and b < north + near and d > south - near:
                box = min(box[0], a), min(box[1], b), max(box[2], c), max(box[3], d)
        return box, inside(main)

    @cached_property
    def small(self):
        """The whole world for the corner, as simple shapes."""
        shapes, scale = [], INSET[0] / 360
        for key in self.order:
            for numbers, (a, b, c, d) in zip(self.parts[key], self.boxes[key], strict=True):
                if max(c - a, d - b) * scale >= 1.5:
                    ring, last, points = self.ring(numbers), None, []
                    for x, y in zip(ring[::2], ring[1::2], strict=True):
                        x, y = INSET[0] / 2 + x * scale, INSET[1] / 2 - (y - INSET_MIDDLE) * scale
                        if not last or abs(x - last[0]) + abs(y - last[1]) > 1:
                            last = x, y
                            points += last
                    shapes += [points] * (len(points) >= 6)
        return shapes


class Chart:
    """The map for places.Found."""

    def __init__(self, world, found):
        self.world, self.places, self.way_text = world, found.places, found.line
        first, self.chosen, self.dots, self.way = found.places[0], None, [], []
        if first.kind != "town":
            self.chosen = first.kind, first.number
            (west, south, east, north), middle = world.around(self.chosen)
            wide = east - west
            self._look_at(west, south, east, north, max(14, 1.25 * wide, min(2.7 * wide, wide + 60)), 1.25)
            x, y = WIDTH / 2, HEIGHT / 2 - ((south + north) / 2 - self.lat) * self.sy
            self.shape = x, y, wide / 2 * self.sx, (north - south) / 2 * self.sy  # Its middle, and how far it reaches.
            if max(wide * self.sx, (north - south) * self.sy) < SMALL:
                self.dots = [self.to(*middle)]
        elif len(found.places) == 1:
            if first.country in world.numbers:
                self.chosen = "country", world.numbers[first.country]
            self._look_at(first.lon, first.lat, first.lon, first.lat, TOWN, 0)
        else:
            points = shortest_way(*found.places)
            ends = points if found.line else (points[0], points[-1])
            west, south, east, north = box_of([v for point in ends for v in point])
            wide = east - west
            self._look_at(west, south, east, north, max(1.5, 1.25 * wide, min(3.1 * wide, wide + 70)), 1.6)
            self.way = [self.to(*point) for point in points] if found.line else []
        if first.kind == "town":
            self.dots = [self.to(place.lon, place.lat) for place in found.places]
        self.small = world.small if self.span < LARGE else ()
        self._project()
        self._find_room()

    def _look_at(self, west, south, east, north, span, high):
        self.lon, lat = (west + east) / 2, (south + north) / 2
        flat = math.cos(math.radians(min(80, abs(lat))))
        self.span = min(360, max(span, high * (north - south) * WIDTH / HEIGHT / flat))
        self.sx = WIDTH / self.span
        self.sy = self.sx / flat
        if high:  # From pole to pole it has to be squeezed.
            self.sy = min(self.sy, HEIGHT / (high * max(north - south, 0.01)))
        half = HEIGHT / self.sy / 2
        self.lat = max(half - 90, min(90 - half, lat)) if half < 90 else 0

    def to(self, lon, lat):
        """Where a place is on the card."""
        lon = (lon - self.lon + 180) % 360 - 180
        return WIDTH / 2 + lon * self.sx, HEIGHT / 2 - (lat - self.lat) * self.sy

    def at(self, x, y):
        """The longitude and latitude of a point on the card."""
        return (self.lon + (x - WIDTH / 2) / self.sx + 180) % 360 - 180, self.lat - (y - HEIGHT / 2) / self.sy

    @property
    def edges(self):
        wide, high = self.span / 2, HEIGHT / self.sy / 2
        return self.lon - wide, self.lat - high, self.lon + wide, self.lat + high

    def _turns(self, box):
        """The map may reach over the edge of the data. Then the world goes on there.

        Islands that are too small to see are left out: on a map of the world there are more than a thousand.
        """
        west, south, east, north = self.edges
        if box[1] < north and box[3] > south and max((box[2] - box[0]) * self.sx, (box[3] - box[1]) * self.sy) > TINY:
            return [turn for turn in (-360, 0, 360) if box[0] + turn < east and box[2] + turn > west]
        return []

    def _points(self, points, turn):
        dx, dy = WIDTH / 2 + (turn - self.lon) * self.sx, HEIGHT / 2 + self.lat * self.sy
        out, last, end = [], None, len(points) - 2
        for i in range(0, len(points), 2):
            x, y = dx + points[i] * self.sx, dy - points[i + 1] * self.sy
            if last is None or i == end or abs(x - last[0]) + abs(y - last[1]) > FINE:
                last = x, y
                out += last
        return out

    def _project(self):
        """Everything that is on the card. Countries and areas share their lines, so nothing is drawn twice."""
        world, ready = self.world, {}

        def line(n, turn):
            if (n, turn) not in ready:
                ready[n, turn] = self._points(world.lines[n][1], turn)
            return ready[n, turn]

        self.land = []  # (key, points)
        for key in world.order:
            for numbers, box in zip(world.parts[key], world.boxes[key], strict=True):
                for turn in self._turns(box):
                    points = world.ring(numbers, lambda n, turn=turn: line(n, turn))
                    if len(points) >= 6:
                        self.land.append((key, points))
        mine = {n if n >= 0 else ~n for ring in world.parts.get(self.chosen, ()) for n in ring}
        # (kind, whether it is the edge of what was asked about, points). Where only the map ends there is no line.
        self.lines = [(kind, n in mine, line(n, turn)) for n, (kind, _, box) in enumerate(world.lines)
                      if kind != "x" for turn in self._turns(box)]  # fmt: skip
        self.lakes = [self._points(lake, turn) for lake, box in world.lakes
                      if (box[2] - box[0]) * self.sx > 14 for turn in self._turns(box)]  # fmt: skip

    def _find_room(self):
        """For each country the stretches that are inside it, on lines across the card."""
        shapes, self.room = defaultdict(list), defaultdict(dict)
        for key, points in self.land:
            shapes[key].append(points)
        for key, rings in shapes.items():
            for row in range(1, HEIGHT // ROW):
                spans = [(max(a, 0), min(b, WIDTH)) for a, b in crossings(rings, row * ROW + 0.01)]
                if spans := [(a, b) for a, b in spans if b > a]:
                    self.room[key][row] = spans

    def countries(self):
        """Those with most room on the card first."""
        size = {key: sum(b - a for spans in rows.values() for a, b in spans) for key, rows in self.room.items()}
        return sorted((key for key in size if key[0] == "country"), key=lambda key: -size[key])

    def place(self, key, wide, high, taken=(), margin=12):
        """The middle of a free box of this size inside a country, or None. Close to the middle of the card is best."""
        rows, reach, best = self.room.get(key, {}), math.ceil(high / 2 / ROW), None
        for row in rows:
            y = row * ROW
            if not high / 2 + 6 <= y <= HEIGHT - high / 2 - 6:
                continue
            spans = rows[row]
            for other in range(row - reach, row + reach + 1):
                both = [(max(a, c), min(b, d)) for a, b in spans for c, d in rows.get(other, ())]
                spans = [(a, b) for a, b in both if b > a]
            for a, b in spans:
                a, b = max(a, margin) + wide / 2 + 4, min(b, WIDTH - margin) - wide / 2 - 4
                for x in {(a + b) / 2, a, b, min(max(WIDTH / 2, a), b)} if a <= b else ():
                    box = (x - wide / 2, y - high / 2, x + wide / 2, y + high / 2)
                    if all(apart(box, other) for other in taken):
                        score = min(x - a, b - x, 40) - 0.3 * abs(x - WIDTH / 2) - 0.6 * abs(y - HEIGHT / 2)
                        best = max(best or (score, x, y), (score, x, y))
        return best and best[1:]


def apart(a, b, gap=6):
    return a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1]

"""Builds the map file of Orbitpat from Natural Earth and GeoNames. The same inputs give the same bytes.

python3 -m tools.map.build <folder with the files of SOURCES> <file to write>

The file is plain text, so that everybody can read and compare it. After the notes at the top comes one line of
JSON with the shapes, and then one line for each name of a place. See README.md.
"""

import hashlib
import json
import re
import struct
import sys
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path

from orbitpat.places import fold

NATURAL_EARTH = "https://naciscdn.org/naturalearth/50m"
RELEASE = "https://github.com/setpat-labs/orbitpat/releases/download/map-data-1"
SOURCES = {
    "ne_50m_admin_0_countries.zip": (
        f"{NATURAL_EARTH}/cultural",
        "5fed433373581fa648920435f937d95f2d3c0200e067409c6478dcdf1b853139",
    ),
    "ne_50m_admin_0_breakaway_disputed_areas.zip": (
        f"{NATURAL_EARTH}/cultural",
        "916aa95a9ce65bb1d551cf5fe1f689d96032a3498b053487bbd4a805650f8f4d",
    ),
    "ne_50m_admin_0_boundary_lines_land.zip": (
        f"{NATURAL_EARTH}/cultural",
        "02f369ae10578c4ce33fc4a08f8cdd69ea11eb39b44d7923e88eb7199aaff8ea",
    ),
    "ne_50m_lakes.zip": (
        f"{NATURAL_EARTH}/physical",
        "f28d42c286d96b57a17aac2cbeb432f8c65532c20063495711fbc64e24666df3",
    ),
    "geonames-towns.txt": (RELEASE, "3d87fed89b143119f750d1288622f94570c7c7368890c34de5292f6f02aaa409"),
    "admin1CodesASCII.txt": (RELEASE, "f8f097f17c62ce2d751a235be3cae5ca5d099c5794d8eab3afb0385f08f05813"),
}
NOTES = """\
# Map data for Orbitpat (https://github.com/setpat-labs/orbitpat), version 1.
#
# Names and positions of places: GeoNames, https://www.geonames.org, as of 2026-12-19,
# licensed under CC BY 4.0, https://creativecommons.org/licenses/by/4.0/.
# Changed by Orbitpat: fewer columns, some more English names, some names marked as doubtful, and no country for
# places in disputed areas or at disputed borders. Some places are left out. Provided "as is", without warranty or
# any representation of accuracy.
#
# Shapes: made with Natural Earth, https://www.naturalearthdata.com, public domain: countries and disputed areas
# version 5.1.1, border lines 5.1.0, lakes 5.0.0. Borders are drawn as Natural Earth had them in 2022.
# Changed by Orbitpat: rounded to 0.01 degrees, and disputed areas cut out of the countries.
"""
# English names that GeoNames has only among hundreds of spellings, and its number for the place.
ENGLISH = {
    "New York": 5128581, "Washington DC": 4140963, "Washington D.C.": 4140963, "Cologne": 2886242, "Hanover": 2910831,
    "Frankfurt": 2925533, "Seville": 2510911, "Ghent": 2797656, "Bruges": 2800931, "Mecca": 104515, "Medina": 109223,
    "Kiev": 703448, "Odessa": 698740, "Kharkov": 706483, "Bombay": 1275339, "Calcutta": 1275004, "Madras": 1264527,
    "Bangalore": 1277333, "Peking": 1816670, "Canton": 1809858, "Saigon": 1566083, "Rangoon": 1298824, "Fez": 2548885,
    "Ulaanbaatar": 2028462, "Marrakech": 2542997, "Hull": 2645425, "Lucerne": 2659811, "Heraklion": 261745,
    "Pompeii": 3170335, "Macao": 1821274, "Antioch": 323779, "Brunswick": 2945024, "Smyrna": 311046,
    "Corinth": 259289, "Baroda": 1253573, "Cordova": 2519240, "Lerida": 3118514, "Gerona": 3121456,
    "Naypyidaw": 6611854, "Katmandu": 1283240, "Berne": 2661552, "South Tarawa": 2110257, "Dacca": 1185241,
    "Sri Jayawardenepura Kotte": 1238992, "Sukhumi": 611847, "Hargeisa": 57289, "Aarhus": 2624652, "Basra": 99532,
    "Nizhny Novgorod": 520555, "Veliky Novgorod": 519336, "Rostov": 501175, "Quebec City": 6325494, "Mysore": 1262321,
    "Mangalore": 1263780, "Cochin": 1273874, "Trivandrum": 1254163, "Darjeeling": 1273467, "Benares": 1253405,
    "Chittagong": 1205733, "Zaporizhzhia": 687700, "Mykolaiv": 700569, "Vinnytsia": 689558, "Kryvyi Rih": 703845,
    "Lvov": 702550, "Raqqa": 172955, "Hama": 170017, "Daraa": 170905, "Palmyra": 163808, "Dohuk": 96994,
    "Gaza City": 281133, "Misrata": 2214846, "Patras": 255683, "Salonica": 734077, "St. Gallen": 2658822,
    "Palma de Mallorca": 2512989, "Saragossa": 3104324, "Oporto": 2735943, "Ypres": 2795100, "Cracow": 3094802,
    "Plzen": 3068160, "Port Elizabeth": 964420, "Penang": 1735106, "Pusan": 1838524, "Nara": 1855612,
    "Cuzco": 3941584, "Londonderry": 2643736, "Gomel": 627907, "Grodno": 627904, "Vitebsk": 620127,
    "Syracuse": 2523083, "Reggio": 2523630,
}  # fmt: skip
# The place that people mean by a name, although another one is larger, or a region or a far larger town is called so.
MEANT = {
    "Bethlehem": 284315, "Canterbury": 2653877, "Concepción": 3893894, "Copacabana": 3473664, "Heliopolis": 352262,
    "Hollywood": 5357527, "Newcastle": 2641673, "Salamanca": 3111108, "San Sebastián": 3110044, "Santa Cruz": 3904906,
}  # fmt: skip
# Towns whose short name is not in GeoNames, or is missing there.
SHORTER = {
    "2510693": "Talavera", "2732773": "Viana", "2185018": "Palmerston", "3038350": "Aix", "3519537": "San Cristóbal",
    "3493032": "San Pedro",
}  # fmt: skip
MOVED = {"2262912": (38.7992, -9.3883)}  # Sintra, which GeoNames has in the sea.
FEWEST = 1000  # People. Capitals may have fewer. Anything else that small may be somebody's home.
# Names that are only a note, an address or a formal title in GeoNames.
REPAIRED = {
    "12492662": "Mianzhu", "6822137": "Misato", "1680116": "Valencia", "2661513": "Biel", "2849156": "Reichenbach",
    "2917788": "Greifswald", "2317397": "Bandundu", "3104499": "Vitoria", "3110044": "San Sebastián",
    "3116503": "Mondragón", "3118228": "Llodio", "2476412": "El Hed", "293420": "Maalot Tarshīhā",
    "6695465": "Koppana Agrahara", "7931312": "Maqin", "12492660": "Longling", "12492669": "Pingwu",
    "13405906": "Luohu", "1620919": "Bang Bo", "13494094": "Chatuchak", "7160204": "Milford",
}  # fmt: skip
# The word for "town" or "district" in front of a name.
FORMAL = re.compile(
    r"^(?:gorod|thị xã|thị trấn|thành phố|huyện|nāḩiyat|mueang|amphoe|district of|city of) (?=.)", re.IGNORECASE
)
# Second entries for a place that has one already, some of them far away, and the old city of Victoria in Hong Kong.
TWICE_THERE = {
    "7259466", "7160204", "1931681", "1332083", "48918", "124878", "125206", "142496", "2241372", "2241954", "193627",
}  # fmt: skip
# Numbered or joined quarters of a city, such as "Sector 1", "Lyon 03" and "Makakilo / Kapolei / Honokai Hale".
QUARTER = re.compile(r"\d|/|Circoiscrizione|kerület|Kreis")
NUMBERED = {"6th of October City", "Mile 91"}
# "Newcastle" for "Newcastle upon Tyne". Towns of this size or more are also found by such a short name.
SHORT = re.compile(r"(.+?)[ -](?:upon|on|under|am|an der|im|in der|sur|ob der)[ -].+", re.IGNORECASE)
LARGE = 50000
NO_NAMES = set(
    "city new old north south east west san santa saint sao the al el la le los las de ciudad port fort".split()
)
# Towns that stay although their name is also a spelling of one that is far larger: Perm is Parma in some languages.
KEPT = {
    "abadan", "alessandria", "arrecife", "augusta", "broken hill", "concordia", "edessa", "ennis", "fredericia",
    "hof", "khenifra", "kos", "kronstadt", "kudus", "leh", "menlo park", "nazareth", "olbia", "oss", "palmerston",
    "parma", "penapolis", "pokrovsk", "poti", "pueblo", "puerto de la cruz", "puno", "puyallup", "saint charles",
    "sakata", "salisbury", "slovyansk", "tay ninh", "tortosa", "trnava", "valence", "vigan", "waterloo",
    "williamsburg",
}  # fmt: skip
# Other names of countries. "Congo" and "Korea" are missing on purpose: there are two of each.
COUNTRIES = {
    "US": "United States|USA|US|United States of America|the States", "GB": "United Kingdom|UK|Great Britain|Britain",
    "CN": "China", "NL": "Netherlands|Holland", "CZ": "Czech Republic|Czechia", "CI": "Ivory Coast|Côte d'Ivoire",
    "MM": "Myanmar|Burma", "SZ": "Eswatini|Swaziland", "TL": "East Timor|Timor-Leste", "CV": "Cape Verde|Cabo Verde",
    "MK": "North Macedonia|Macedonia", "VA": "Vatican City|Vatican", "AE": "United Arab Emirates|UAE", "BS": "Bahamas",
    "TR": "Turkey|Türkiye", "GM": "Gambia", "FO": "Faroe Islands|Faroes", "FK": "Falkland Islands|Falklands",
    "MO": "Macau|Macao", "FM": "Micronesia", "IE": "Ireland|Republic of Ireland",
}  # fmt: skip
# Places of these codes lie outside the shapes that Natural Earth has for them.
OTHERS = {
    "RE": "Réunion", "GP": "Guadeloupe", "MQ": "Martinique", "YT": "Mayotte", "GF": "French Guiana", "GI": "Gibraltar",
    "BQ": "the Caribbean Netherlands", "SJ": "Svalbard", "CX": "Christmas Island", "CC": "the Cocos Islands",
}  # fmt: skip
# Every area in Natural Earth's file of disputed ones is a choice: what people call it, "" if it is only drawn.
AREAS = {
    "Crimea": "Crimea", "Abkhazia": "Abkhazia", "South Ossetia": "South Ossetia", "Transnistria": "Transnistria",
    "Somaliland": "Somaliland", "Golan Heights": "Golan Heights", "Aksai Chin": "Aksai Chin",
    "W. Sahara": "Western Sahara", "N. Cyprus": "Northern Cyprus", "Kuril Is.": "Kuril Islands",
    "Artsakh": "Nagorno-Karabakh", "Jammu and Kashmir": "", "Gilgit-Baltistan": "", "Siachen Glacier": "",
    "Shaksam Valley": "", "Arunachal Pradesh": "", "Tirpani Valleys": "", "Bara Hotii Valleys": "", "Demchok": "",
    "Samdu Valleys": "", "Abyei": "", "Ilemi Triangle": "", "Lawa Headwaters": "", "Courantyne Headwaters": "",
    "Donetsk People's Republic": "", "Luhansk People's Republic": "",
}  # fmt: skip
# These two stay a part of Malaysia and of India. The maintainer decided that on 2026-12-19.
NOT_DISPUTED = {"North Borneo", "Junagadh and Manavadar"}
# Natural Earth calls this border international. The maintainer wants it dashed, as any disputed one.
ALSO_DISPUTED = {("RS", "XK")}
ARTICLE = re.compile(
    r"Islands?$|Lands$|Republic|^United|Territor|Netherlands|Philippines|Bahamas|Maldives|Isle|^Gambia"
)
NO_ARTICLE = {
    "Christmas Island", "Norfolk Island", "South Georgia and the South Sandwich Islands",
    "Heard Island and McDonald Islands",
}  # fmt: skip
PARTS_OF_EARTH = {"Seven seas (open ocean)": "", "Antarctica": "", "Caribbean": "the Caribbean"}
EAST_JERUSALEM = "7303419"  # Like Jerusalem itself, which the rules find, it gets no country.
WRONG = 10  # Hundredths of a degree, about 11 km. Further than this inside another country is no rounding any more.
WITH_ARTICLE = {"Turks and Caicos Islands", "Ashmore and Cartier Islands", "French Southern and Antarctic Lands",
                "Northern Mariana Islands"}  # fmt: skip
EDGE = 18000  # 180 degrees, in hundredths.
PARTS = ("PPLX", "PPLQ", "PPLH", "PPLW")  # Parts of a town, and places that nobody lives in any more.


# Reading


def open_sources(folder):
    for name, (address, expected) in SOURCES.items():
        found = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        if found != expected:
            raise SystemExit(f"{address}/{name} has changed.\n  expected {expected}\n  found    {found}")


def rows(blob):
    """The table of a shapefile (dBASE)."""
    count, head, size = struct.unpack("<IHH", blob[4:12])
    fields, i = [], 32
    while blob[i] != 13:
        fields.append((blob[i : i + 11].split(b"\0")[0].decode(), blob[i + 16]))
        i += 32
    for r in range(count):
        at, row = head + r * size + 1, {}
        for name, width in fields:
            row[name] = blob[at : at + width].decode("utf-8").strip(" \0")
            at += width
        yield row


def outlines(blob):
    """The rings of every record, as whole hundredths of a degree (about 1 km), without repeating the first point."""
    at = 100
    while at < len(blob):
        length = struct.unpack(">i", blob[at + 4 : at + 8])[0] * 2
        body, at = blob[at + 8 : at + 8 + length], at + 8 + length
        parts, points = struct.unpack("<ii", body[36:44])
        starts = [*struct.unpack(f"<{parts}i", body[44 : 44 + 4 * parts]), points]
        numbers = struct.unpack(f"<{2 * points}d", body[44 + 4 * parts : 44 + 4 * parts + 16 * points])
        rings = []
        for a, b in zip(starts, starts[1:], strict=False):
            ring = [(round(numbers[2 * k] * 100), round(numbers[2 * k + 1] * 100)) for k in range(a, b)]
            rings.append([p for i, p in enumerate(ring) if p != ring[i - 1]])
        yield rings


def shapefile(path):
    with zipfile.ZipFile(path) as archive:
        table, shapes = (archive.read(f"{path.stem}.{kind}") for kind in ("dbf", "shp"))
    return list(zip(rows(table), outlines(shapes), strict=True))


# Shapes. A shape is a set of edges, each a pair of points with the land on its right.


def edges(rings):
    found = {(ring[i - 1], ring[i]) for ring in rings for i in range(len(ring))}
    return {(a, b) for a, b in found if (b, a) not in found}


def inside(shape, x, y):
    odd = False
    for (x1, y1), (x2, y2) in shape:
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            odd = not odd
    return odd


def middle(edge):
    (x1, y1), (x2, y2) = edge
    return (x1 + x2) / 2, (y1 + y2) / 2


def box(shape):
    xs, ys = [x for (x, _), _ in shape], [y for (_, y), _ in shape]
    return (min(xs), min(ys), max(xs), max(ys)) if shape else (0, 0, 0, 0)


def split(shape, points):
    """Puts points of another shape into the edges that they lie on. Rounding can move them by one step."""
    result = set()
    for a, b in shape:
        (x1, y1), (x2, y2) = a, b
        dx, dy = x2 - x1, y2 - y1
        on = []
        for x, y in points:
            if min(x1, x2) - 1 <= x <= max(x1, x2) + 1 and min(y1, y2) - 1 <= y <= max(y1, y2) + 1:
                along = (x - x1) * dx + (y - y1) * dy
                if 0 < along < dx * dx + dy * dy and ((x - x1) * dy - (y - y1) * dx) ** 2 <= dx * dx + dy * dy:
                    on.append((along, (x, y)))
        way = [a, *(point for _, point in sorted(on)), b]
        result |= {(p, q) for p, q in zip(way, way[1:], strict=False) if p != q}
    return {(a, b) for a, b in result if (b, a) not in result}


def meet(one, other):
    """Both shapes, each with the points of the other one on its edges."""
    a, b = box(one), box(other)
    if a[0] > b[2] + 1 or b[0] > a[2] + 1 or a[1] > b[3] + 1 or b[1] > a[3] + 1:
        return one, other
    return split(one, {p for p, _ in other}), split(other, {p for p, _ in one})


def minus(shape, area):
    """A shape without an area. They use the same points, see meet(), so no edge ever crosses another."""
    a, b = box(shape), box(area)
    if a[0] > b[2] or b[0] > a[2] or a[1] > b[3] or b[1] > a[3]:
        return shape
    back = {(q, p) for p, q in area}

    def within(edge):
        x, y = middle(edge)
        return b[0] <= x <= b[2] and b[1] <= y <= b[3] and inside(area, x, y)

    left = {e for e in shape if e in back or e not in area and not within(e)}
    cut = {(q, p) for p, q in area - shape if (q, p) not in shape and inside(shape, *middle((p, q)))}
    return left | cut


def loops(shape):
    """The edges of a shape as closed rings."""
    following = defaultdict(list)
    for a, b in sorted(shape, reverse=True):
        following[a].append(b)
    for start in sorted(following):
        while following[start]:
            ring, at = [start], following[start].pop()
            while at != start:
                ring.append(at)
                at = following[at].pop()
            yield ring


def arcs(shapes, countries, unsettled):
    """Cuts the rings where three shapes meet, so that every line is stored once. The first shapes are countries.

    Returns the lines as [kind, x, y, dx, dy, ...] and the rings of each shape as numbers of lines. ~n is line n
    backwards. The kinds: "c" coast, "b" border, "d" disputed border or edge of a disputed area, "x" where the map
    itself ends.
    """
    owners, near = defaultdict(set), defaultdict(set)
    for number, shape in enumerate(shapes):
        for a, b in shape:
            owners[min(a, b), max(a, b)].add(number)
            near[a].add(b)
            near[b].add(a)

    def kind(a, b):
        mine = owners[min(a, b), max(a, b)]
        if abs(a[0]) == abs(b[0]) == EDGE or a[1] == b[1] == -EDGE // 2:
            return "x"
        return "c" if len(mine) == 1 else "d" if max(mine) >= countries or either(a, b) in unsettled else "b"

    lines, numbers, result = [], {}, []
    for shape in shapes:
        mine = []
        for ring in loops(shape):
            kinds = [kind(ring[i - 1], ring[i]) for i in range(len(ring))]
            size = len(ring)
            cuts = [i for i in range(size) if len(near[ring[i]]) > 2 or kinds[i] != kinds[(i + 1) % size]]
            cuts = cuts or [ring.index(min(ring))]
            part = []
            for a, b in zip(cuts, [*cuts[1:], cuts[0] + size], strict=True):
                line = [ring[i % size] for i in range(a, b + 1)]
                turned = line[::-1] < line
                key = tuple(line[::-1] if turned else line)
                if key not in numbers:
                    numbers[key] = len(lines)
                    steps = [v for p, q in zip(key, key[1:], strict=False) for v in (q[0] - p[0], q[1] - p[1])]
                    lines.append([kinds[(a + 1) % size], *key[0], *steps])
                part.append(~numbers[key] if turned else numbers[key])
            mine.append(part)
        result.append(mine)
    return lines, result


def either(a, b):
    """An edge, whichever way it runs."""
    return min(a, b), max(a, b)


def disputed_borders(folder):
    """The edges of all borders that Natural Earth does not call international: disputed, or a line of control."""
    found = set()
    for row, lines in shapefile(folder / "ne_50m_admin_0_boundary_lines_land.zip"):
        if not row["FEATURECLA"].startswith("International"):
            found |= {either(p, q) for line in lines for p, q in zip(line, line[1:], strict=False)}
    return found


def build_shapes(folder, unsettled):
    """Countries without the disputed areas, and these as shapes of their own."""
    disputed = []
    for row, rings in shapefile(folder / "ne_50m_admin_0_breakaway_disputed_areas.zip"):
        if row["BRK_NAME"] not in NOT_DISPUTED:
            disputed.append([AREAS[row["BRK_NAME"]], edges(rings)])
    lands = [(row, edges(rings)) for row, rings in shapefile(folder / "ne_50m_admin_0_countries.zip")]
    for area in disputed:
        for i, (row, shape) in enumerate(lands):
            shape, area[1] = meet(shape, area[1])
            lands[i] = row, shape
    countries = []
    for row, shape in lands:
        for _, area in disputed:
            shape = minus(shape, area)
        if not shape:
            continue  # All of it is disputed.
        code = row["ISO_A2_EH"]
        known = COUNTRIES.get(code, row["NAME_EN"]).split("|") if row["TYPE"] != "Dependency" else [row["NAME_EN"]]
        countries.append((code, known, PARTS_OF_EARTH.get(row["SUBREGION"], row["SUBREGION"]), shape))
    countries.sort(key=lambda c: (c[0], -len(c[3]), c[1]))
    for pair in ALSO_DISPUTED:
        one, other = ({either(*edge) for c in countries if c[0] == code for edge in c[3]} for code in pair)
        unsettled |= one & other
    lines, rings = arcs([*(c[3] for c in countries), *(shape for _, shape in disputed)], len(countries), unsettled)
    lakes = [
        [v for point in ring for v in point]
        for row, outline in shapefile(folder / "ne_50m_lakes.zip")
        if int(float(row["scalerank"])) <= 1
        for ring in outline[:1]
    ]
    data = {
        "lines": lines,
        "countries": [[code, names, part, rings[i]] for i, (code, names, part, _) in enumerate(countries)],
        "areas": [[name, rings[len(countries) + i]] for i, (name, _) in enumerate(disputed)],
        "lakes": lakes,
        "others": OTHERS,
    }
    return data, [(c[0], c[3]) for c in countries], disputed


# Places


def far(shape, x, y):
    """The square of the distance to the outline."""
    best = float("inf")
    for (x1, y1), (x2, y2) in shape:
        dx, dy = x2 - x1, y2 - y1
        t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, (x1 + t * dx - x) ** 2 + (y1 + t * dy - y) ** 2)
    return best


def is_disputed(x, y, areas, countries):
    """Whether a place lies in a disputed area. A port may lie in the water of a rough map: the nearest land counts."""
    for left, bottom, right, top, shape in areas:
        if left - 30 < x < right + 30 and bottom - 30 < y < top + 30:
            if inside(shape, x, y):
                return True
            others = [s for a, b, c, d, s in countries if a - 30 < x < c + 30 and b - 30 < y < d + 30]
            if not any(inside(s, x, y) for s in others):
                if far(shape, x, y) < min([900, *(far(s, x, y) for s in others)]):
                    return True
    return False


def contradiction(x, y, code, countries, unsettled):
    """Whether a place lies in another country than its own on this map: "" if not, or only because the map is rough,
    "disputed" at a border that is, and "wrong" if it is far from its own country."""
    own = [shape for *_, owner, shape in countries if owner == code]
    others = [s for a, b, c, d, owner, s in countries if owner != code and a <= x <= c and b <= y <= d]
    other = next((shape for shape in others if inside(shape, x, y)), None)
    if not own or not other or any(inside(shape, x, y) for shape in own):
        return ""
    border = [edge for edge in other for shape in own if edge[::-1] in shape]
    if border and either(*min(border, key=lambda edge: (far([edge], x, y), edge))) in unsettled:
        return "disputed"
    return "wrong" if min(far(shape, x, y) for shape in own) > WRONG**2 else ""


def title(f):
    name = re.sub(r" ?\(.+\)", "", f[1])
    short = FORMAL.sub("", unicodedata.normalize("NFC", name))
    return REPAIRED.get(f[0], short[0].upper() + short[1:] if FORMAL.match(name) else name)


def names_of(f, english):
    """{what to find it by: the name to show} for a town. Nothing for an entry that is no town of its own."""
    (number, name, ascii_name), shown = f[:3], title(f)
    if number in TWICE_THERE or QUARTER.search(shown) and shown not in NUMBERED or "Kreis" in name:
        return {}
    keys = {fold(shown), *(fold(part) for part in re.split(" ?/ ?", name))}
    if number not in REPAIRED:
        keys.add(fold(ascii_name))
    return dict.fromkeys(keys, shown) | {fold(known): known for known in english}


def short_names(f):
    """Other spellings that are a part of the name: "Cebu" for "Cebu City", "Matamoros" for "Heroica Matamoros"."""
    words, found = fold(title(f)).split(), set()
    for other in f[3].split(",") if words[0] != "new" else ():
        part = fold(other).split()
        if any(words[i : i + len(part)] == part for i in range(len(words) - len(part) + 1)):
            found.add(" ".join(part))
    return {short for short in found if len(short) > 2 and not set(short.split()) <= NO_NAMES}


def check(places, countries):
    """Stops on entries that nobody would say or write like that. A published file never changes again."""
    wrong = set()
    for key, name, code, region, lat, lon, people, marks in places:
        if people < FEWEST and "c" not in marks:
            wrong.add(f"a place with {people} people at {lat}, {lon} in {code}")  # Its name may be private.
            continue
        strange = any(
            not (c.isalpha() or unicodedata.category(c) in ("Mn", "Lm") or c in " .-–'’‘`") for c in name + region
        )
        if (
            not key
            or strange
            and name not in NUMBERED
            or re.search(r"DUPLICATE|http|www|\bthe the\b", name, re.IGNORECASE)
        ):
            wrong.add(f"{name!r}, region {region!r}")
        if "c" in marks and "!" in marks:
            wrong.add(f"{name!r}, a capital that cannot be found")
    for _, (article, name, *_), _, _ in countries:
        if article and re.search(r" and |^Saint|^South|^North", name) and name not in WITH_ARTICLE:
            wrong.add(f"{article + name!r}, a wrong article")
    if wrong:
        raise SystemExit("faulty entries:\n  " + "\n  ".join(sorted(wrong)))


def build_places(folder, countries, disputed, unsettled, doubtful):
    regions, famous = {}, defaultdict(set)
    for line in (folder / "admin1CodesASCII.txt").read_text("utf-8").splitlines():
        code, name, *_ = line.split("\t")
        name = re.sub(r" ?\(.+\)", "", name).replace("/", "-").replace("B&H", "Bosnia and Herzegovina")
        regions[code] = "" if name == "Jerusalem" else name  # "In Israel, region Jerusalem" would not be neutral.
    table = [line.split("\t") for line in (folder / "geonames-towns.txt").read_text("utf-8").splitlines()]
    table = [f for f in table if f[7] not in PARTS or int(f[14]) >= 100000 and f[7] == "PPLX"]
    count, largest = defaultdict(int), {}
    for f in table:
        count[f[8]] += 1
    for code, name in regions.items():
        if count[code[:2]] >= 20:  # The parishes of small islands are not famous.
            famous[fold(name)].add(code)
    english = defaultdict(list)
    for name, number in ENGLISH.items():
        english[str(number)].append(name)
    meant = {fold(name): str(number) for name, number in MEANT.items()}
    areas = [(*box(shape), shape) for _, shape in disputed]
    lands = [(*box(shape), shape) for _, shape in countries]
    owned = [(*box(shape), code, shape) for code, shape in countries]
    found, spellings = [], defaultdict(int)
    names = {f[0]: names_of(f, english[f[0]]) for f in table}
    # A district of a city does not take the place of a town that is really called that.
    towns = {key for f in table if f[7] != "PPLX" for key in names[f[0]]}
    for f in table:
        if f[7] == "PPLX":
            names[f[0]] = {k: shown for k, shown in names[f[0]].items() if k not in towns or meant.get(k) == f[0]}
    known, first, weak = {key for keys in names.values() for key in keys}, {}, set()
    for f in sorted(table, key=lambda f: -int(f[14])):
        if not names[f[0]]:
            continue
        short = short_names(f) | {fold(SHORTER.get(f[0], title(f)))}
        # In one country only the largest has such a name: Newcastle upon Tyne, not Newcastle under Lyme.
        if (match := SHORT.fullmatch(title(f))) and not english[f[0]]:
            short.discard(key := fold(match[1]))
            if len(key) > 2 and first.setdefault((f[8], key), f[0]) == f[0]:
                short.add(key)
        # Small towns only share a name that is there already. And Oklahoma is not Oklahoma City.
        short = {key for key in short if int(f[14]) >= LARGE or key in known} - set(famous) - set(names[f[0]])
        short |= {key for key, number in meant.items() if number == f[0]} - set(names[f[0]])
        known |= short
        weak |= {(f[0], key) for key in short}
        names[f[0]] |= dict.fromkeys(short, title(f))
    for f in table:
        number, others = f[0], f[3]
        if not (keys := names[f[0]]):
            continue
        lat, lon = MOVED.get(number, (float(f[4]), float(f[5])))
        code, region, people = f[8], f"{f[8]}.{f[10]}", int(f[14])
        against = contradiction(lon * 100, lat * 100, code, owned, unsettled)
        if against == "wrong":
            continue  # Ceuta, Melilla and Kafia Kingi: the map would show another country than the words.
        # Nicosia lies on the edge of an area. A capital belongs to its country.
        nowhere = f[7] != "PPLC" and is_disputed(lon * 100, lat * 100, areas, lands)
        nowhere = nowhere or against == "disputed" or number == EAST_JERUSALEM
        place = ["", ""] if nowhere else [code, regions.get(region, "")]
        for key, shown in keys.items():
            largest[key] = max(largest.get(key, (0, "", False)), (people, region, f[7] == "PPLC"))
            place_of = [key, shown, *place, f"{lat:.4f}", f"{lon:.4f}", people, "c" if f[7] == "PPLC" else ""]
            # Perth in Scotland comes before Perth Amboy, which has a few more people.
            order = key, meant.get(key) != number, -people // (3 if (number, key) in weak else 1)
            found.append((order, place_of))
        for other in {fold(other) for other in others.split(",") if other.isascii()} - set(keys):
            spellings[other] = max(spellings[other], people)
    kept = {fold(name) for name in ENGLISH} | KEPT | set(meant)
    for _, place in found:
        people, region, capital = largest[place[0]]
        well_known = capital or people >= 250000 or place[0] in meant
        # The name of a region elsewhere, or of a town three times as large, is not a question about this place.
        elsewhere = famous[place[0]] and region not in famous[place[0]] and not well_known
        shadowed = spellings[place[0]] >= 3 * people and place[0] not in kept and not well_known
        place[-1] += "!" if elsewhere or shadowed else "?" * (place[0] in doubtful)
    return [place for _, place in sorted(found)]


def build(folder, doubtful):
    unsettled = disputed_borders(folder)
    shapes, countries, disputed = build_shapes(folder, unsettled)
    for country in shapes["countries"]:
        name = country[1][0]
        country[1] = ["the " if ARTICLE.search(name) and name not in NO_ARTICLE else "", *country[1]]
    places = build_places(folder, countries, disputed, unsettled, doubtful)
    check(places, shapes["countries"])
    lines = [json.dumps(shapes, ensure_ascii=False, separators=(",", ":"))]
    return NOTES + "\n".join([*lines, *("\t".join(map(str, place)) for place in places), "end"]) + "\n"


if __name__ == "__main__":
    source, target = map(Path, sys.argv[1:3])
    open_sources(source)
    words = (Path(__file__).parent / "doubtful.txt").read_text("utf-8")
    words = {fold(word) for word in re.sub(r"#.*", "", words).split(",")}
    target.write_text(build(source, words), "utf-8", newline="\n")
    blob = target.read_bytes()
    print(f"{target.name}: {len(blob)} bytes, sha256 {hashlib.sha256(blob).hexdigest()}")

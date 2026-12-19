"""Questions about places, and the map file behind them.

The few towns here are from GeoNames (https://www.geonames.org, CC BY 4.0), shortened and partly changed.
The shapes are made up.
"""

import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from orbitpat import places
from orbitpat.config import Config
from orbitpat.places import Atlas, distance
from tools.map import build

SHAPES = {
    "lines": [["c", 0, 0, 0, 10, 10, 0, 0, -10, -10, 0]],
    "countries": [
        ["PT", ["", "Portugal"], "Southern Europe", [[0]]],
        ["GE", ["", "Georgia"], "Western Asia", [[0]]],
        ["US", ["the ", "United States", "USA", "US"], "Northern America", [[0]]],
        ["FR", ["", "France"], "Western Europe", [[0]]],
        ["SG", ["", "Singapore"], "South-Eastern Asia", [[0]]],
    ],
    "areas": [["Crimea", [[0]]], ["", [[0]]]],
    "lakes": [],
    "others": {"GB": "the United Kingdom", "ES": "Spain", "FJ": "Fiji", "WS": "Samoa", "AU": "Australia",
               "GI": "Gibraltar", "BR": "Brazil"},
}  # fmt: skip
TOWNS = """
atlanta|Atlanta|US|Georgia|33.7490|-84.3880|510823|
apia|Apia|WS|Tuamasaga|-13.8333|-171.7667|40407|c
boston|Boston|US|Massachusetts|42.3584|-71.0598|653833|
boston|Boston|GB|England|52.9763|-0.0266|45339|
cambridge|Cambridge|GB|England|52.2000|0.1167|145674|
cambridge|Cambridge|US|Massachusetts|42.3751|-71.1056|118403|
florida|Florida|US|Elsewhere|21.5246|-78.2258|63007|!
gibraltar|Gibraltar|GI||36.1447|-5.3526|26544|c
jupiter|Jupiter|US|Florida|26.9342|-80.0942|62707|?
lisbon|Lisbon|PT|Lisbon|38.7251|-9.1498|517802|c
london|London|GB|England|51.5085|-0.1257|8961989|c
los angeles|Los Angeles|US|California|34.0522|-118.2437|3820914|
madrid|Madrid|ES|Madrid|40.4165|-3.7026|3255944|c
new york|New York|US|New York|40.7143|-74.0060|8804190|
paris|Paris|FR|Île-de-France|48.8534|2.3488|2138551|c
paris|Paris|US|Texas|33.6609|-95.5555|24782|
paris|Paris 1|FR|Île-de-France|48.8600|2.3400|16000|
reading|Reading|GB|England|51.4563|-0.9711|318014|?
saint louis|St. Louis|US|Missouri|38.6273|-90.1979|279695|
sao paulo|São Paulo|BR|São Paulo|-23.5475|-46.6361|12400232|
simferopol|Simferopol|||44.9572|34.1108|336460|
singapore|Singapore|SG||1.2897|103.8501|5638700|c
suva|Suva|FJ|Central|-18.1416|178.4415|77366|c
sydney|Sydney|AU|New South Wales|-33.8678|151.2073|5638830|
the hague|The Hague|FR|Elsewhere|52.0767|4.2986|474292|
"""
NOTHING = """
Where is Nemo?|Where is my phone?|Where is the bathroom?|Where is Jupiter?|Where is Florida?|Where is reading?
Where is Reading?|Where is mom?|Where are you?|Where are we?|Where is it?|Where is the nearest pharmacy?
Where is the sun?|Where is the Lisbon?|Where is Lisbon airport?|Where is Lisbon's airport?|Where is Paris Hilton?
Where is Hogwarts?|Where is Lisbon and what can I eat there?|What is Lisbon?|Where was Lisbon founded?
Where do penguins live?|Where is
Where is Paris, Canada?|Where is the city of Georgia?|Where is the country of Lisbon?|Show me the bathroom on the map.
Show me a joke.|How far is the Moon from Earth?|How far is Jupiter from Reading?|How far is Lisbon from here?
How far is my house from London?|How far is Madrid from Lisbon by car?|How far is Paris from Paris?|How far is Lisbon?
How far is Georgia from Portugal?|How far is Florida from London?|How far can you count?|How far along are we?
Tell me about Lisbon.|I was in Lisbon.|lisbon
"""
FOUND = {
    "Where is Lisbon?": "Lisbon is in Portugal.",
    "Where's Lisbon": "Lisbon is in Portugal.",
    "Orbit, where exactly is Lisbon located, please?": "Lisbon is in Portugal.",
    "Do you know where Lisbon is?": "Lisbon is in Portugal.",
    "Can you show me Lisbon on the map, please?": "Lisbon is in Portugal.",
    "Where is the city of Lisbon?": "Lisbon is in Portugal.",
    "Where is Sao Paulo?": "São Paulo is in Brazil.",
    "Where is Saint Louis?": "St. Louis is in the United States, region Missouri.",
    "Where is The Hague?": "The Hague is in France, region Elsewhere.",
    "Where is Jupiter, Florida?": "Jupiter is in the United States, region Florida.",
    "Show me Jupiter on a map.": "Jupiter is in the United States, region Florida.",
    "Where is the city of Reading?": "Reading is in the United Kingdom, region England.",
    "Where is Paris, Texas?": "Paris is in the United States, region Texas.",
    "Where is Paris in France?": "Paris is in France, region Île-de-France.",
    "Where is Portugal?": "Portugal: on the map in Southern Europe.",
    "Where are the United States?": "The United States: on the map in Northern America.",
    "Where is the US?": "The United States: on the map in Northern America.",
    "Where is Georgia?": "Georgia: on the map in Western Asia. This is the country, not the region Georgia in the "
    "United States.",
    "Where is Simferopol?": "Simferopol is in a disputed area.",
    "Where is Crimea?": "Crimea is a disputed area.",
    "Where is Gibraltar?": "Gibraltar is on the map.",
    "Where is Paris?": "There are several places called Paris. The largest is in France, region Île-de-France. "
    "Another one is in the United States, region Texas.",
}


def map_file(folder, text=None):
    towns = [line.replace("|", "\t") for line in TOWNS.strip().split("\n")]
    file = folder / "map/world.txt"
    file.parent.mkdir(exist_ok=True)
    file.write_text(
        text if text is not None else "\n".join(["# Notes", json.dumps(SHAPES), *towns, "end", ""]), "utf-8"
    )
    return file


class PlacesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = map_file(self.folder)
        self.atlas = Atlas(Config(data_dir=self.folder))

    def test_questions_about_places(self):
        for words, facts in FOUND.items():
            with self.subTest(words):
                found = self.atlas.find(words)
                self.assertIsNotNone(found)
                disputed = "disputed" in facts  # Then code answers, because a model would name a country.
                answer = f"{facts} The map shows where it is." if disputed else ""
                self.assertEqual((found.facts, found.answer), (facts, answer))

    def test_everything_else_is_left_alone(self):
        questions = [words for line in NOTHING.strip().split("\n") for words in line.split("|")]
        self.assertGreater(len(questions), 35)
        for words in questions:
            with self.subTest(words):
                self.assertIsNone(self.atlas.find(words))

    def test_the_largest_comes_first_and_the_same_town_only_once(self):
        paris = self.atlas.find("Where is Paris?").places
        self.assertEqual(
            [(p.country, p.region) for p in paris], [("France", "Île-de-France"), ("the United States", "Texas")]
        )
        self.assertEqual((paris[0].lat, paris[0].lon), (48.8534, 2.3488))

    def test_distances(self):
        def town(name):
            return self.atlas.find(f"Where is the city of {name}?").places[0]

        for a, b, known in (("London", "Paris", 344), ("New York", "Los Angeles", 3936), ("London", "Sydney", 16994),
                            ("Suva", "Apia", 1150)):  # fmt: skip
            self.assertAlmostEqual(distance(town(a), town(b)), known, delta=known * 0.005, msg=f"{a}, {b}")

    def test_the_answer_about_a_distance_is_complete(self):
        line = "in a straight line. Any real route is longer."
        for words, answer in (
            ("How far is Madrid from Lisbon?", f"Madrid is about 500 kilometres from Lisbon {line}"),
            ("How far is it from Lisbon to Madrid in miles?", f"Lisbon is about 310 miles from Madrid {line}"),
            ("What's the distance between London and Sydney?", f"London is about 17,000 kilometres from Sydney {line}"),
            ("How many miles is it from London to Paris?", f"London is about 210 miles from Paris {line}"),
            ("How far is Singapore from Sydney?", f"Singapore is about 6,300 kilometres from Sydney {line}"),
            ("How far is Jupiter from London?", f"Jupiter is about 7,000 kilometres from London {line}"),
        ):
            found = self.atlas.find(words)
            self.assertEqual((found.answer, found.facts, len(found.places)), (answer, "", 2))
        self.assertEqual(self.atlas.find("How far is Madrid from Lisbon?").line, "500 km, straight line")
        self.assertEqual(self.atlas.find("How far is Madrid from Lisbon in miles?").line, "310 miles, straight line")

    def test_a_doubtful_distance_says_which_places_it_means(self):
        near = self.atlas.find("How far is Cambridge from Los Angeles?")
        self.assertTrue(near.answer.startswith("Cambridge in Massachusetts is about 4,2"), near.answer)
        self.assertIn("Cambridge in the United Kingdom", self.atlas.find("How far is Cambridge from London?").answer)
        self.assertEqual(self.atlas.find("How far is Cambridge from Boston?").places[0].region, "Massachusetts")

    def test_without_a_whole_file_nothing_is_found(self):
        whole = self.file.read_text("utf-8")
        for text in ("", "end\n", whole[: len(whole) // 2], whole.replace('"lakes"', '"lakes'), "[]\nend\n",
                     whole.replace("|", "").replace("\tPT\t", "\t")):  # fmt: skip
            map_file(self.folder, text)
            with mock.patch.object(places.processes, "note") as note:
                self.assertIsNone(Atlas(Config(data_dir=self.folder)).find("Where is Lisbon?"))
            self.assertEqual(note.call_count, 1)
        self.file.unlink()
        with mock.patch.object(places.processes, "note") as note:
            self.assertIsNone(Atlas(Config(data_dir=self.folder)).find("Where is Lisbon?"))
        note.assert_not_called()


def shapefile(folder, name, records):
    """A shapefile with the few parts that build.py reads. Records: (row, rings of points in degrees)."""
    fields = list(records[0][0])
    head = b"".join(f.encode().ljust(11, b"\0") + b"C" + bytes(4) + bytes([40]) + bytes(15) for f in fields)
    table = struct.pack("<4xIHH20x", len(records), 33 + len(head), 1 + 40 * len(fields)) + head + b"\r"
    table += b"".join(b" " + b"".join(str(row[f]).encode().ljust(40) for f in fields) for row, _ in records)
    shapes = bytes(100)
    for _, rings in records:
        rings = [[*ring, ring[0]] for ring in rings]
        starts = [sum(map(len, rings[:i])) for i in range(len(rings))]
        points = [v for ring in rings for point in ring for v in point]
        body = struct.pack("<i32xii", 5, len(rings), len(points) // 2)
        body += struct.pack(f"<{len(rings)}i{len(points)}d", *starts, *points)
        shapes += struct.pack(">ii", 1, len(body) // 2) + body
    with zipfile.ZipFile(folder / f"{name}.zip", "w") as archive:
        archive.writestr(f"{name}.dbf", table)
        archive.writestr(f"{name}.shp", shapes)


class BuildTest(unittest.TestCase):
    """Two square countries next to each other, with a disputed area across their border. All of it is made up."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        row = dict(TYPE="Sovereign country", SUBREGION="Caribbean")
        west = [(0, 0), (0, 10), (10, 10), (10, 6), (10, 4), (10, 0)]
        east = [(10, 0), (10, 4), (10, 6), (10, 10), (20, 10), (20, 0)]
        lands = [(row | {"ISO_A2_EH": "WW", "NAME_EN": "Westland"}, [west])]
        lands += [(row | {"ISO_A2_EH": "EE", "NAME_EN": "East Islands"}, [east])]
        shapefile(self.folder, "ne_50m_admin_0_countries", lands)
        area = [(8, 4), (8, 6), (10, 6), (12, 6), (12, 4), (10, 4)]
        shapefile(self.folder, "ne_50m_admin_0_breakaway_disputed_areas", [({"BRK_NAME": "Crimea"}, [area])])
        borders = [({"FEATURECLA": kind}, [[(10, a), (10, b)]]) for kind, a, b in
                   (("Disputed (please verify)", 0, 4), ("International boundary (verify)", 6, 10))]  # fmt: skip
        shapefile(self.folder, "ne_50m_admin_0_boundary_lines_land", borders)
        shapefile(self.folder, "ne_50m_lakes", [({"scalerank": "0"}, [[(1, 1), (1, 2), (2, 2)]])])
        (self.folder / "admin1CodesASCII.txt").write_text("WW.01\tNorth\tNorth\t1\nEE.02\tBigtown\tBigtown\t2\n")
        towns = [
            (1, "Bigtown", "", 5, 5, "WW", 900000), (2, "Midtown", "Center", 5, 9, "WW", 50000),
            (3, "Center", "", 5, 18, "EE", 20000), (4, "Smalltown", "Midtown", 5, 19, "EE", 16000),
            (5, "Sunny", "", 1, 19, "EE", 16000), (2886242, "Köln", "", 2, 2, "WW", 70000),
            (6, "Claimed", "", 2, 10.5, "WW", 30000), (7, "Rounded", "", 8, 10.05, "WW", 30000),
            (8, "Nearby", "", 2, 9.5, "WW", 30000), (9, "Exclave", "", 8, 15, "WW", 30000),
            (int(build.EAST_JERUSALEM), "Shared", "", 8, 3, "WW", 30000),
        ]  # fmt: skip
        lines = []
        for number, name, others, lat, lon, code, people in towns:
            f = [number, name, name, others, lat, lon, "P", "PPL", code, "", "01", "", "", "", people]
            lines.append("\t".join(map(str, f)))
        with zipfile.ZipFile(self.folder / "cities15000.zip", "w") as archive:
            archive.writestr("cities15000.txt", "\n".join(lines))
        self.text = build.build(self.folder, {"sunny"})
        map_file(self.folder, self.text)
        self.atlas = Atlas(Config(data_dir=self.folder))

    def outline(self, rings):
        """The corners of a shape, put together from its lines."""
        self.assertTrue(self.atlas.load())
        corners = []
        for ring in rings:
            for number in ring:
                _, x, y, *steps = self.atlas.shapes["lines"][max(number, ~number)]
                line = [(x, y)]
                for dx, dy in zip(steps[::2], steps[1::2], strict=True):
                    line.append((line[-1][0] + dx, line[-1][1] + dy))
                corners += (line if number >= 0 else line[::-1])[:-1]
        return corners

    def test_the_same_files_give_the_same_bytes(self):
        self.assertEqual(self.text, build.build(self.folder, {"sunny"}))
        self.assertIn("creativecommons.org/licenses/by/4.0", self.text[:900])

    def test_a_disputed_area_is_part_of_no_country(self):
        self.atlas.load()
        shapes = self.atlas.shapes
        west = self.outline(next(c[3] for c in shapes["countries"] if c[0] == "WW"))
        bitten = {(0, 0), (0, 1000), (1000, 1000), (1000, 600), (800, 600), (800, 400), (1000, 400), (1000, 0)}
        self.assertEqual(set(west), bitten)
        self.assertIn((1200, 600), self.outline(shapes["areas"][0][1]))
        kinds = sorted(line[0] for line in shapes["lines"])
        self.assertEqual(kinds, ["b", "c", "c", "d", "d", "d"], "each only once, and the disputed border is dashed too")

    def test_a_town_in_a_disputed_area_has_no_country(self):
        self.assertEqual(self.atlas.find("Where is Midtown?").places[0].country, "")
        self.assertEqual(self.atlas.find("Where is Bigtown, Westland?").places[0].country, "Westland")

    def test_the_words_never_name_another_country_than_the_map_shows(self):
        for name, facts in (
            ("Claimed", "Claimed is in a disputed area."),  # GeoNames and the map disagree, at a disputed border.
            ("Shared", "Shared is in a disputed area."),
            ("Nearby", "Nearby is in Westland, region North."),  # They agree, next to the same border.
            ("Rounded", "Rounded is in Westland, region North."),  # Only the map is rough here.
        ):
            self.assertEqual(self.atlas.find(f"Where is {name}?").facts, facts)
        self.assertIsNone(self.atlas.find("Where is Exclave?"), "far inside the other country")

    def test_doubtful_names(self):
        self.assertIsNone(self.atlas.find("Where is Sunny?"), "it is a word")
        self.assertEqual(self.atlas.find("Show me Sunny on the map").places[0].country, "the East Islands")
        self.assertEqual(self.atlas.find("Where is Cologne?").facts, "Cologne is in Westland, region North.")

    def test_changed_sources_are_refused(self):
        with self.assertRaisesRegex(SystemExit, "has changed"):
            build.open_sources(self.folder)

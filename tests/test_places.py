"""Questions about places, and the map file behind them.

The few towns here are from GeoNames (https://www.geonames.org, CC BY 4.0), shortened and partly changed.
The shapes are made up.
"""

import json
import re
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from orbitpat import places, sentences
from orbitpat.config import Config
from orbitpat.context import Snippet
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
        ["AQ", ["", "Antarctica"], "", [[0]]],
        ["FO", ["the ", "Faroe Islands"], "Northern Europe", [[0]]],
        ["NZ", ["", "New Zealand"], "Australia and New Zealand", [[0]]],
    ],
    "areas": [["Crimea", [[0]]], ["Golan Heights", [[0]]], ["Northern Cyprus", [[0]]], ["", [[0]]]],
    "lakes": [],
    "others": {"GB": "the United Kingdom", "ES": "Spain", "FJ": "Fiji", "WS": "Samoa", "AU": "Australia",
               "GI": "Gibraltar", "BR": "Brazil", "IT": "Italy", "DE": "Germany"},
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
halle|Halle|DE|Saxony-Anhalt|51.4820|11.9697|237865|
halle|Halle|DE|North Rhine-Westphalia|52.0607|8.3609|21393|
jupiter|Jupiter|US|Florida|26.9342|-80.0942|62707|?
leipzig|Leipzig|DE|Saxony|51.3396|12.3713|504971|
lisbon|Lisbon|PT|Lisbon|38.7251|-9.1498|517802|c
london|London|GB|England|51.5085|-0.1257|8961989|c
london|London|US|Kentucky|37.1290|-84.0833|18000|
los angeles|Los Angeles|US|California|34.0522|-118.2437|3820914|
madrid|Madrid|ES|Madrid|40.4165|-3.7026|3255944|c
miami|Miami|US|Florida|25.7743|-80.1937|441003|
naples|Naples|IT|Campania|40.8522|14.2681|909048|
naples|Naples|US|Florida|26.1420|-81.7948|21512|
new york|New York|US|New York|40.7143|-74.0060|8804190|
paris|Paris|FR|Île-de-France|48.8534|2.3488|2138551|c
paris|Paris|US|Texas|33.6609|-95.5555|24782|
paris|Paris 1|FR|Île-de-France|48.8600|2.3400|16000|
portugal|Portugal|US|Elsewhere|40.0000|-80.0000|20000|
reading|Reading|GB|England|51.4563|-0.9711|318014|?
saint louis|St. Louis|US|Missouri|38.6273|-90.1979|279695|
sao paulo|São Paulo|BR|São Paulo|-23.5475|-46.6361|12400232|
simferopol|Simferopol|||44.9572|34.1108|336460|
singapore|Singapore|SG||1.2897|103.8501|5638700|c
springfield|Springfield|US|Missouri|37.2153|-93.2982|170188|
springfield|Springfield|US|Massachusetts|42.1015|-72.5898|155929|
springfield|Springfield|US|Illinois|39.8017|-89.6437|114394|
suva|Suva|FJ|Central|-18.1416|178.4415|77366|c
sydney|Sydney|AU|New South Wales|-33.8678|151.2073|5638830|
the hague|The Hague|FR|Elsewhere|52.0767|4.2986|474292|
vigo|Vigo|ES|Galicia|42.2328|-8.7226|293642|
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
How far is Georgia from Portugal?|How far is Portugal from Lisbon?
How far is Florida from London?|How far can you count?|How far along are we?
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
    "Where are the Golan Heights?": "The Golan Heights are a disputed area.",
    "Where is Antarctica?": "Antarctica: on the map.",
    "Where is Gibraltar?": "Gibraltar is on the map.",
    "Where is Paris?": "Paris is in France, region Île-de-France. "
    "There is also a smaller Paris in the United States, region Texas.",
}
# What Orbit says next to the map, or instead of one, when it is asked for a map.
SHOWN = {
    "Show me Lisbon on the map.": "Lisbon is in Portugal.",
    "Can you show me where Lisbon is?": "Lisbon is in Portugal.",
    "Where is Lisbon on the map?": "Lisbon is in Portugal.",
    "Find Saint Louis on the map": "St. Louis is in the United States, in Missouri.",
    "Show me Paris on the map.": "Paris is in France, in Île-de-France. There is also a smaller Paris in the United "
    "States, in Texas.",
    "Show me Portugal on the map.": "Portugal is in Southern Europe.",
    "Show me the US on the map.": "The United States is in North America.",
    "Show me the Faroe Islands on the map.": "The Faroe Islands are in Northern Europe.",
    "Show me New Zealand on the map.": "New Zealand is in Oceania.",
    "Show me Georgia on the map.": "Georgia is in Western Asia. This is the country, not the region Georgia in the "
    "United States.",
    "Show me Antarctica on the map.": "Antarctica is on the map.",
    "Show me Gibraltar on the map.": "Gibraltar is on the map.",
    "Show me the Golan Heights on the map.": "The Golan Heights are a disputed area.",
    "Show me Northern Cyprus on the map.": "Northern Cyprus is a disputed area.",
    "Show me Simferopol on the map.": "Simferopol is in a disputed area.",
}
MISSING = {
    "Show me Hogwarts on the map.": "I can't find Hogwarts on my map. It has countries and larger towns.",
    "Where is Paris, Canada on the map?": "I can't find Paris, Canada on my map. It has countries and larger towns.",
    "Show me Florida on the map.": "My map has a town called Florida, but I'm not sure that you mean it. "
    "Please ask again with the country or the region.",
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
    def test_named_display_recall_accepts_punctuation_inside_names(self):
        for name in ("Washington D.C.", "Carlos A. Carrillo", "Bo'ka", "Bo’ka", "Lisbon"):
            place = places.Place("town", name.replace("’", "'"), "Test Country")
            for prompt in ("Did you show me a map of", "You showed me a map of"):
                with self.subTest(name=name, prompt=prompt):
                    words = f"{prompt} {name}?"
                    self.assertEqual(places.map_topic(words), "history")
                    self.assertIn(place.name, self.atlas.about(words, [place]))
                    for other in ("Tell me a story.", "What day is it?", "What is the population there?"):
                        self.assertEqual(places.map_topic(f"{prompt} {name.rstrip('.')}. {other}"), "")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = map_file(self.folder)
        self.atlas = Atlas(Config(data_dir=self.folder))

    def test_a_country_after_a_town_without_punctuation(self):
        for words in (
            "Can you show me a map of Vigo Spain?",
            "Can you show me a map of Vigo, Spain and give me some context about the city?",
            "Can you show me a map of Vigo Spain and give me some context about the city?",
        ):
            found = self.atlas.find(words)
            self.assertEqual([p.name for p in found.places], ["Vigo"])
            self.assertEqual(found.answer, "Vigo is in Spain, in Galicia.")
        for town, country in (
            ("Lisbon", "Portugal"),
            ("Paris", "France"),
            ("Paris", "United States"),
            ("Paris", "the US"),
            ("St. Louis", "USA"),
        ):
            with self.subTest(town=town, country=country):
                target = self.atlas.find(f"Show me a map of {town}, {country}")
                self.assertEqual(len(target.places), 1)
                self.assertEqual(self.atlas.find(f"Show me a map of {town} {country}"), target)
        self.assertFalse(self.atlas.find("Show me a map of Lisbon France").places)
        self.assertEqual(len(self.atlas.find("Show me a map of Springfield USA").places), 2)
        self.assertIsNone(self.atlas.find("Where is Paris Hilton?"))

    def test_map_coverage_counts_towns_once_per_location(self):
        first = "port|Port|PT||1|2|2000|"
        rows = [first, "harbour|Harbour|PT||1|2|2000|?", "port|Port|US||3|4|5000|"]
        map_file(self.folder, "\n".join([json.dumps(SHAPES), *[row.replace("|", "\t") for row in rows], "end", ""]))
        self.assertIn("2 towns", self.atlas.about("How many towns are on the map?"))
        self.assertIn("Show me a map of Lisbon", self.atlas.about("Can you display maps?"))
        self.assertFalse(self.atlas.about("How many cities are on the map of my game?"))
        self.file.unlink()
        offline = Atlas(Config(data_dir=self.folder))
        for words in ("Can you show maps?", "How many cities are on your map?", "Show me a map of Paris"):
            self.assertIn("unavailable", offline.about(words))

    def test_a_country_selects_between_neighbours_before_merging_nearby_towns(self):
        rows = [
            "falls|Falls|FR|North|1|2|90000|",
            "falls|Falls|US|South|1|2.1|40000|",
            "falls|Falls|US|South|1|2.2|30000|",
        ]
        map_file(self.folder, "\n".join([json.dumps(SHAPES), *[row.replace("|", "\t") for row in rows], "end", ""]))
        for name in ("Falls USA", "Falls, USA", "Falls in the United States", "Falls, South"):
            with self.subTest(name):
                result = self.atlas.find("Show me a map of " + name)
                self.assertEqual([(p.country, p.people) for p in result.places], [("the United States", 40000)])
        french = self.atlas.find("Show me a map of Falls France").places
        self.assertEqual(french[0].country, "France")
        self.assertIn("Falls, France", self.atlas.about("What maps did you show me?", french))
        self.assertFalse(self.atlas.find("Show me a map of Falls Portugal").places)

    def test_long_display_labels_keep_all_six_locations_in_the_spoken_answer(self):
        shown = tuple(
            places.Place("town", "Riverton", "Westland", "The Long Northern District", lat=i, lon=10) for i in range(6)
        )
        answer = self.atlas.about("What maps did you show me?", shown)
        self.assertEqual(sentences.clean(answer), answer)
        for town in shown:
            self.assertIn("Riverton" + town.coordinates, answer)

    def test_a_region_with_the_towns_name_cannot_replace_the_country(self):
        capital = places.Place("town", "Riverton", "Westland", "Riverton", lat=1)
        other = places.Place("town", "Riverton", "Westland", "East", lat=3)
        answer = self.atlas.about("What maps did you show me?", (capital, other))
        self.assertIn("Riverton, Westland", answer)
        self.assertIn("Riverton, East", answer)

    def test_in_can_belong_to_the_town_before_a_country(self):
        towns = "lake in the hills|Lake in the Hills|US|Illinois|42|-88|29000|\n"
        self.file.write_text(self.file.read_text().replace("\nend\n", "\n" + towns.replace("|", "\t") + "end\n"))
        name = "Lake in the Hills"
        expected = self.atlas.named(name)[0]
        self.assertEqual(len(expected), 1)
        for separator in (" ", ", ", " in "):
            self.assertEqual(self.atlas.named(name + separator + "United States")[0], expected)
            self.assertFalse(self.atlas.named(name + separator + "France")[0])
        self.assertFalse(self.atlas.named("the country of Lisbon Portugal")[0])

    def test_in_can_belong_to_the_region_too(self):
        towns = "bay in the hills|Bay in the Hills|US|Valley in the West|42|-89|20000|\n"
        self.file.write_text(self.file.read_text().replace("\nend\n", "\n" + towns.replace("|", "\t") + "end\n"))
        wrong = Snippet("Wikipedia", "Bay, Valley in the East", "A different town.")
        for separator in (", ", " in "):
            name = "Bay in the Hills" + separator + "Valley in the West"
            for prefix in ("Where is ", "Show me a map of "):
                (place,) = self.atlas.find(prefix + name).places
                self.assertEqual(self.atlas.reference(place), "Bay in the Hills, Valley in the West")
            self.assertFalse(self.atlas.named("Bay in the Hills" + separator + "Valley in the East")[0])
            # A shorter alias may point at a different town in a nearby region.
            (source,) = self.atlas.look_up("Where is " + name, lambda _: [wrong])
            self.assertIn("Valley in the West", source.found.answer)

    def test_a_country_containing_the_town_name_still_distinguishes_the_article(self):
        towns = "zealand|Zealand|NZ|North|1|1|25000|\nzealand|Zealand|US|South|4|5|17000|\n"
        self.file.write_text(self.file.read_text().replace("\nend\n", "\n" + towns.replace("|", "\t") + "end\n"))
        right = Snippet("Wikipedia", "Zealand", "Zealand is a town in New Zealand.")
        mixed = Snippet("Wikipedia", "Zealand", "Zealand is in the United States. There is also one in New Zealand.")
        article, _ = self.atlas.look_up("Where is Zealand, New Zealand?", lambda _: [mixed, right])
        self.assertEqual(article, right)
        (source,) = self.atlas.look_up("Where is Zealand, United States?", lambda _: [mixed])
        self.assertIn("United States", source.found.answer)

    def test_only_questions_about_the_offline_map_get_a_map_answer(self):
        shown = self.atlas.find("Show me a map of Lisbon").places
        for text in (None, "corrupt"):
            if text is None:
                self.file.unlink()
            else:
                self.file.write_text(text)
            atlas = Atlas(Config(data_dir=self.folder))
            for words in (
                "Where is Paris on the map?",
                "Show me a map of the city of Lisbon",
                "Show me a map of the country of Portugal",
                "Can you show me a map of Vigo Spain?",
                "How many cities do you have um on the map?",
                "Can you show me a map?",
            ):
                self.assertIn("unavailable", atlas.about(words), words)
            for words in (
                "Show me a map of my network topology.",
                "Show me a map of the human brain.",
                "Show me a map of the Milky Way.",
                "Show me a map of the Solar System.",
                "Show me a map of Middle Earth.",
                "Where is Paris?",
            ):
                self.assertFalse(atlas.about(words), words)
        for words in (
            "You showed me a map of Lisbon. What is the population there?",
            "You just showed me a map of Lisbon, why is it so far from Madrid?",
            "He showed me a map of the solar system. Can you explain the planets?",
            "She showed me a map of her family tree.",
            "Did you show me a map of my story in the book?",
            "Did you show me a map of the Human Brain?",
            "You showed me a map of St. Louis. What is the population there?",
            "You showed me a map of Paris, France. What about hotels?",
        ):
            self.assertFalse(self.atlas.about(words, shown), words)
        for words in (
            "He just showed me a map.",
            "Did you show me a map of Lisbon?",
            "Did you show me a map of Paris, France?",
            "Did you show me a map of St. Louis?",
            "Did you show me a map of Lisbon, Madrid and Vigo?",
            "Which maps did you show me?",
        ):
            self.assertIn("Lisbon", self.atlas.about(words, shown), words)

    def test_questions_about_places(self):
        for words, facts in FOUND.items():
            with self.subTest(words):
                found = self.atlas.find(words)
                self.assertIsNotNone(found)
                self.assertEqual(found.facts, facts)
                # Code answers about a disputed area, because a model would name a country, and when asked for a map.
                self.assertEqual(bool(found.answer), "disputed" in facts or " map" in words)

    def test_code_answers_who_asks_for_a_map(self):
        for words, answer in (SHOWN | MISSING).items():
            with self.subTest(words):
                found = self.atlas.find(words)
                self.assertEqual((found.answer, bool(found.places)), (answer, words in SHOWN))
                self.assertEqual([s.text for s in self.atlas.look_up(words, self.fail)], [answer])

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

    def answer(self, words):
        found = self.atlas.find(words)
        self.assertEqual((found.facts, len(found.places)), ("", 2), words)
        return found.answer.removeprefix("In a straight line, ").removesuffix(" Any real route is longer.")

    def test_the_answer_about_a_distance_is_complete(self):
        self.assertEqual(
            self.atlas.find("How far is Madrid from Lisbon?").answer,
            "In a straight line, Madrid is about 500 kilometres from Lisbon. Any real route is longer.",
        )
        for words, answer in (
            ("How far is it from Lisbon to Madrid in miles?", "Lisbon is about 310 miles from Madrid."),
            ("What's the distance between Madrid and Sydney?", "Madrid is about 17,700 kilometres from Sydney."),
            ("How many miles is it from Lisbon to Miami?", "Lisbon is about 4,100 miles from Miami."),
            ("How far is Singapore from Sydney?", "Singapore is about 6,300 kilometres from Sydney."),
            ("How far is Jupiter from Lisbon?", "Jupiter is about 6,600 kilometres from Lisbon."),
        ):
            self.assertEqual(self.answer(words), answer)
        self.assertEqual(self.atlas.find("How far is Madrid from Lisbon?").line, "500 km, straight line")
        self.assertEqual(self.atlas.find("How far is Madrid from Lisbon in miles?").line, "310 miles, straight line")

    def test_a_distance_names_the_country_or_the_region_if_there_are_several_places(self):
        for words, answer in (
            ("How far is London from Paris?",
             "London in the United Kingdom is about 340 kilometres from Paris in France."),
            ("How far is Leipzig from Halle?", "Leipzig is about 32 kilometres from Halle in Saxony-Anhalt."),
            ("How far is Paris, Texas from Paris?", "Paris in Texas is about 7,800 kilometres from Paris in France."),
        ):  # fmt: skip
            self.assertEqual(self.answer(words), answer)

    def test_a_country_alias_must_name_its_own_capital_to_be_a_route_endpoint(self):
        extra = ["MO", ["", "Macau", "Macao"], "Eastern Asia", [[0]]]
        shapes = SHAPES | {"countries": [*SHAPES["countries"], extra]}
        rows = """
macao|Macao|MO||22.2006|113.5461|649335|c
macau|Macau|MO||22.2006|113.5461|649335|c
macau|Macau|BR|Rio Grande do Norte|-5.1150|-36.6344|32039|
usa|USA|US|Elsewhere|38|-85|20000|
us|US|FR|Elsewhere|48|2|20000|c
"""
        text = self.file.read_text().replace(json.dumps(SHAPES), json.dumps(shapes))
        map_file(self.folder, text.replace("\nend\n", rows.replace("|", "\t") + "end\n"))
        for spelling in ("Macao", "Macau"):
            for first, last in ((spelling, "Lisbon"), ("Lisbon", spelling)):
                route = self.atlas.find(f"How far is it from {first} to {last} in miles?")
                self.assertEqual(route.line, "6,800 miles, straight line")
                self.assertEqual([p.name for p in route.places], [first, last])
                self.assertEqual({p.country for p in route.places}, {"Macau", "Portugal"})
                self.assertEqual(self.atlas.find(f"Show me a map of {first} and {last}.").places, route.places)
        for country in ("US", "USA", "Portugal", "the country of Macao"):
            self.assertIsNone(self.atlas.find(f"How far is {country} from Lisbon?"), country)

    def test_a_distance_is_about_the_places_that_people_mean(self):
        for words, answer in (
            # However close the small one is, people may mean the large one.
            ("How far is Cambridge from Boston?",
             "Cambridge in the United Kingdom is about 5,300 kilometres from Boston in Massachusetts. "
             "Cambridge in Massachusetts is about 4 kilometres from Boston in Massachusetts."),
            ("How far is Cambridge from London?",
             "Cambridge in the United Kingdom is about 79 kilometres from London in the United Kingdom."),
            ("How far is Naples from Miami?",
             "Naples in Italy is about 8,500 kilometres from Miami. "
             "Naples in Florida is about 170 kilometres from Miami."),
        ):  # fmt: skip
            self.assertEqual(self.answer(words), answer)

    def test_no_distance_if_too_many_places_may_be_meant(self):
        found = self.atlas.find("How far is Springfield from Paris?")
        places = "Springfield in Massachusetts and Springfield in Missouri"
        self.assertEqual(
            found.answer,
            f"There are several places called Springfield, such as {places}. "
            "Please ask again with the country or the region.",
        )
        self.assertEqual([place.region for place in found.places], ["Massachusetts", "Missouri"])
        self.assertTrue(self.answer("How far is Springfield, Illinois from Paris?").startswith("Springfield in Ill"))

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
            (10, "Upton upon Water", "", 8, 2, "WW", 60000), (11, "Upton under Hill", "", 1, 5, "WW", 55000),
            (12, "Hill City", "Hill", 8, 5, "WW", 60000), (13, "Midtown Springs", "Midtown", 2, 15, "EE", 20000),
            (14, "Twinton", "", 1, 3, "WW", 20000), (15, "Twinton", "", 1, 17, "EE", 150000),
            (16, "Quarter", "", 2, 17, "EE", 150000), (17, "Center", "", 9, 2, "WW", 40000),
        ]  # fmt: skip
        self.write_towns(towns, districts=(15, 16))
        self.text = build.build(self.folder, {"sunny"})
        map_file(self.folder, self.text)
        self.atlas = Atlas(Config(data_dir=self.folder))

    def write_towns(self, towns, districts):
        lines = []
        for number, name, others, lat, lon, code, people in towns:
            f = [number, name, name, others, lat, lon, "P", "PPLX" if number in districts else "PPL", code, "", "01"]
            lines.append("\t".join(map(str, [*f, "", "", "", people])))
        (self.folder / "geonames-towns.txt").write_text("\n".join(lines), "utf-8")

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

    def test_short_names(self):
        for name, shown in (("Upton", "Upton upon Water"), ("Hill", "Hill City"), ("Bigtown", "Bigtown")):
            self.assertEqual(self.atlas.find(f"Where is {name}?").places[0].name, shown)
        self.assertEqual(len(self.atlas.find("Where is Upton?").places), 1, "only the largest in one country")
        shared = self.atlas.find("Where is Midtown?").places
        self.assertEqual([p.name for p in shared], ["Midtown", "Midtown Springs"], "small ones share a name")

    def test_a_district_comes_after_a_town_of_the_same_name(self):
        self.assertEqual([p.people for p in self.atlas.find("Where is Twinton?").places], [20000, 150000])
        self.assertEqual([p.people for p in self.atlas.find("Where is Quarter?").places], [150000])

    def test_a_distance_does_not_miss_the_place_next_door(self):
        """Real names, in made-up places."""
        towns = [
            (20, "Los Angeles", "", 5, 5, "WW", 3000000), (21, "Universal City", "", 5, 5.1, "WW", 105000),
            (22, "Universal City", "", 1, 19, "EE", 20000), (23, "Madrid", "", 8, 3, "WW", 3000000),
            (24, "Salamanca", "", 8.02, 3, "WW", 147000), (25, "Salamanca", "", 8, 1.5, "WW", 144000),
            (26, "Salamanca", "", 1, 15, "EE", 160000), (27, "Las Palmas", "", 2, 2, "WW", 380000),
            (28, "Santa Cruz de Tenerife", "Santa Cruz", 2, 2.8, "WW", 211000),
            (29, "Santa Cruz de la Sierra", "Santa Cruz", 2, 18, "EE", 1831000),
            *((100 + i, "Place " + "ABCDEFGHIJKLMNOPQRST"[i], "", 3, 3, "WW", 20000) for i in range(20)),
        ]  # fmt: skip
        self.write_towns(towns, districts=(21, 24))
        # In a country with many towns, the name of a region is no short name, but for what people mean.
        (self.folder / "admin1CodesASCII.txt").write_text("WW.03\tSanta Cruz\tSanta Cruz\t3\n")
        with mock.patch.object(build, "MEANT", {"Santa Cruz": 29, "Salamanca": 25}):
            map_file(self.folder, build.build(self.folder, set()))
        atlas = Atlas(Config(data_dir=self.folder))
        for words, first, second in (
            ("Universal City from Los Angeles", "1,600", "11"),
            ("Santa Cruz from Las Palmas", "1,800", "89"),
            ("Salamanca from Madrid", "170", "2"),  # The town comes before the district of Madrid.
        ):
            answer = atlas.find(f"How far is {words}?").answer
            self.assertEqual(re.findall(r"about ([\d,]+) kilometres", answer), [first, second], answer)

    def test_the_place_that_people_mean_comes_first(self):
        with mock.patch.object(build, "MEANT", {"Center": 3}):
            map_file(self.folder, build.build(self.folder, set()))
        facts = Atlas(Config(data_dir=self.folder)).find("Where is Center?").facts
        self.assertEqual(
            facts, "Center is in the East Islands. There is also another Center in Westland, region North."
        )

    def test_a_faulty_entry_stops_the_build(self):
        lands = [("WW", ["", "Westland"], "", []), ("VC", ["the ", "Saint Vincent and the Grenadines"], "", [])]
        good = ["goodtown", "Goodtown", "WW", "North", "1.0000", "1.0000", 20000, ""]
        build.check([good, [*good[:6], 12, "c"]], lands[:1])
        with self.assertRaises(SystemExit) as stopped:
            build.check([good, ["x", "Somebody", *good[2:6], 0, ""]], lands[:1])
        self.assertIn("0 people at 1.0000, 1.0000", str(stopped.exception))
        self.assertNotIn("Somebody", str(stopped.exception), "it may be private")
        for faulty, message in (
            (["x", "Redford DUPLICATE OF https://www.geonames.org", *good[2:]], "DUPLICATE"),
            (["x", "Town (Old)", *good[2:]], "Old"),
            ([*good[:3], "North/South", *good[4:]], "North/South"),
            ([*good[:7], "c!"], "a capital"),
        ):
            with self.assertRaisesRegex(SystemExit, message):
                build.check([good, faulty], lands[:1])
        with self.assertRaisesRegex(SystemExit, "the Saint Vincent.*article"):
            build.check([good], lands)

    def test_every_disputed_area_is_a_choice(self):
        with mock.patch.object(build, "AREAS", {}), self.assertRaises(KeyError):
            build.build(self.folder, set())
        with mock.patch.object(build, "NOT_DISPUTED", {"Crimea"}):
            map_file(self.folder, build.build(self.folder, set()))
        atlas = Atlas(Config(data_dir=self.folder))
        self.assertEqual(atlas.find("Where is Midtown?").places[0].country, "Westland")
        self.assertEqual(atlas.shapes["areas"], [])

    def test_a_border_can_be_dashed_by_decision(self):
        def kinds(text):
            return {line[0] for line in json.loads(text.split("\n")[len(build.NOTES.split("\n")) - 1])["lines"]}

        self.assertIn("b", kinds(self.text))
        with mock.patch.object(build, "ALSO_DISPUTED", {("WW", "EE")}):
            self.assertNotIn("b", kinds(build.build(self.folder, set())))

    def test_changed_sources_are_refused(self):
        with self.assertRaisesRegex(SystemExit, "has changed"):
            build.open_sources(self.folder)

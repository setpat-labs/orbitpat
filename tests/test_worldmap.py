"""The map on the screen: what is on it, where, when it comes and when it goes. The world in here is made up."""

import gc
import json
import os
import tempfile
import threading
import time
import unittest
from itertools import combinations
from pathlib import Path
from unittest import mock

from orbitpat import chart, context, follow, safety, sentences
from orbitpat.chart import HEIGHT, WIDTH, Chart, World
from orbitpat.config import Config
from orbitpat.places import NO_PLACE, Atlas, Found, Place
from orbitpat.skins import SKINS
from orbitpat.ui import worldmap

from .fakes import open_window
from .test_places import map_file
from .test_skins import contrast


def line(kind, *degrees):
    """Corners in degrees, as steps of a hundredth, the way the file has them."""
    steps = [round(100 * v) for v in degrees]
    return [kind, *steps[:2], *(b - a for a, b in zip(steps, steps[2:], strict=False))]


# Westland and Eastland share a border. Edgeland lies between them and is disputed. Middleland lies inside Eastland.
# The edge of the map, 180 degrees east, cuts through Twinland.
SHAPES = {
    "lines": [
        line("c", 10, 0, 0, 0, 0, 10, 10, 10),
        line("b", 10, 0, 10, 3),
        line("d", 10, 3, 10, 6),
        line("b", 10, 6, 10, 10),
        line("c", 10, 0, 20, 0, 20, 10, 10, 10),
        line("d", 10, 3, 13, 3, 13, 6, 10, 6),
        line("b", 15, 4, 17, 4, 17, 6, 15, 6, 15, 4),
        line("c", 180, -16, 178, -16, 178, -18, 180, -18),
        line("x", 180, -18, 180, -16),
        line("c", -180, -16, -179, -16, -179, -18, -180, -18),
        line("x", -180, -18, -180, -16),
    ],
    "countries": [
        ["WE", ["", "Westland"], "the West", [[1, 2, 3, ~0]]],
        ["EA", ["", "Eastland"], "the East", [[4, ~3, ~5, ~1], [6]]],
        ["MI", ["", "Middleland"], "the East", [[6]]],
        ["TW", ["", "Twinland"], "the Far East", [[7, 8], [9, 10]]],
    ],
    "areas": [["Edgeland", [[5, ~2]]]],
    "lakes": [[100, 800, 300, 800, 300, 900, 100, 900]],
    "others": {"IS": "Island"},
}
TOWNS = """
barcelona|Barcelona|EA|North|9|12|80000|
edgeville|Edgeville|||4.5|11.5|50000|
farpoint|Farpoint|TW||-17|178.5|60000|c
oversea|Oversea|IS||-14|-171|40000|c
twinport|Twinport|EA|North|8|18|90000|
twinport|Twinport|WE|South|1.5|1.5|30000|
westport|Westport|WE|West|5|5|70000|c
"""
FILE = "\n".join([json.dumps(SHAPES), *(town.replace("|", "\t") for town in TOWNS.split("\n") if town), "end", ""])


def degrees(chart, x, y):
    """The longitude and latitude of a point on the card."""
    lon = chart.lon + (x - WIDTH / 2) / chart.sx
    return (lon + 180) % 360 - 180, chart.lat - (y - HEIGHT / 2) / chart.sy


def is_in(rings, x, y):
    return any(a < x < b for a, b in chart.crossings(rings, y))


class ChartTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        map_file(Path(folder.name), FILE)
        self.atlas = Atlas(Config(data_dir=Path(folder.name)))

    def chart(self, words):
        found = self.atlas.find(words)
        return Chart(self.atlas.world(), found)

    def drawn(self, chart, key):
        return [points for owner, points in chart.land if owner == key]

    def test_a_dot_is_where_the_data_says(self):
        single = [f"Where is {name}?" for name in ("Westport", "Twinport", "Farpoint")]
        for words in (*single, "How far is Oversea from Farpoint?", "How far is Westport from Oversea?"):
            shown = self.chart(words)
            for place, dot in zip(shown.places, shown.dots, strict=True):
                with self.subTest(words, place=place.name):
                    self.assertTrue(0 < dot[0] < WIDTH and 0 < dot[1] < HEIGHT)
                    for got, wanted in zip(degrees(shown, *dot), (place.lon, place.lat), strict=True):
                        self.assertAlmostEqual(got, wanted, places=6)
        west = self.chart("Where is Westport?")
        self.assertTrue(is_in(self.drawn(west, ("country", 0)), *west.dots[0]), "the dot is inside its country")
        self.assertEqual(west.chosen, ("country", 0))

    def test_a_country_on_the_edge_of_the_map_is_whole(self):
        shown = self.chart("Where is Twinland?")
        parts = sorted(chart.box_of(points) for points in self.drawn(shown, ("country", 3)))
        self.assertEqual(len(parts), 2)
        self.assertAlmostEqual(parts[0][2], parts[1][0], places=6, msg="both parts touch")
        self.assertTrue(parts[0][0] > 0 and parts[1][2] < WIDTH)
        self.assertLess(shown.span, 20, "not the whole way around the world")
        self.assertNotIn("x", {kind for kind, _, _ in shown.lines}, "the end of the map is not a border")

    def test_the_way_goes_over_the_edge_of_the_map(self):
        shown = self.chart("How far is Oversea from Farpoint?")
        self.assertLess(shown.span, 60)
        self.assertEqual(shown.way_text, "1,200 km, straight line")
        for (a, b), (c, d) in zip(shown.way, shown.way[1:], strict=False):
            self.assertLess(abs(a - c) + abs(b - d), 20)
        for end, dot in ((shown.way[0], shown.dots[0]), (shown.way[-1], shown.dots[1])):
            self.assertAlmostEqual(end[0], dot[0], places=3)
            self.assertAlmostEqual(end[1], dot[1], places=3)

    def test_a_disputed_area_belongs_to_no_country(self):
        for words, number in (("Where is Westland?", 0), ("Where is Eastland?", 1), ("Where is Edgeland?", None)):
            with self.subTest(words):
                shown = self.chart(words)
                x, y = shown.to(11.5, 4.5)
                owners = [key for key, points in shown.land if is_in([points], x, y)]
                self.assertEqual(owners, [("area", 0)])
                dashed = [mine for kind, mine, _ in shown.lines if kind == "d"]
                self.assertEqual(sorted(dashed), {0: [False, True], 1: [False, True], None: [True, True]}[number])

    def test_names_stand_inside_their_country(self):
        shown = self.chart("Where is Westport?")
        for number, hole in ((0, None), (1, (("area", 0), ("country", 2)))):
            key = "country", number
            x, y = shown.place(key, 40, 20)
            for corner in ((x - 20, y - 10), (x + 20, y - 10), (x - 20, y + 10), (x + 20, y + 10)):
                self.assertTrue(is_in(self.drawn(shown, key), *corner))
                for other in hole or ():
                    self.assertFalse(is_in(self.drawn(shown, other), *corner))
        self.assertIsNone(shown.place(("country", 2), 400, 20), "no room")
        self.assertIsNone(shown.place(("country", 0), 40, 20, [(0, 0, WIDTH, HEIGHT)]), "something else is there")

    def test_any_place_and_any_distance_fits(self):
        world = World(SHAPES)
        towns = [(lat, lon) for lat in (-78, -30, 0, 47, 78) for lon in (-180, -90, 0, 100, 179.9)]
        for a, b in combinations([Place("town", "A", lat=lat, lon=lon) for lat, lon in towns], 2):
            shown = Chart(world, Found((a, b), line="far"))
            for x, y in (*shown.dots, *shown.way):
                self.assertTrue(-1 <= x <= WIDTH + 1 and -1 <= y <= HEIGHT + 1, (a, b, x, y))


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display, use tests/run.sh")
class MapWindowTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(gc.collect)  # Frees the closed windows in this thread. Tcl aborts if another one does.
        self.data, self.broken, self.asked = Path(folder.name), [], []
        map_file(self.data, FILE)
        self.addCleanup(lambda: self.assertEqual(self.broken, []))
        self.open()

    def open(self, skin="orbit", size="1280x800"):
        app = self.app = open_window(Config(data_dir=self.data, vault=self.data / "vault", skin=skin))
        self.addCleanup(self.close, app)
        app.root.report_callback_exception = lambda kind, error, trace: self.broken.append(repr(error))
        app.speech = False
        app.hermes_reply = lambda words, *_: self.asked.append(words) or "It is there."
        app.root.attributes("-fullscreen", False)
        app.root.geometry(size + "+0+0")
        wide, high = map(int, size.split("x"))
        self.wait_for(lambda: app.size == (wide, high), "the size")
        app.clear()

    def close(self, app):
        if self.app is app:
            self.app = None
            app.close()

    def wait_for(self, condition, what, seconds=20):
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, f"timed out waiting for {what}")
            self.app.root.update()
            time.sleep(0.005)

    def ask(self, words, shown=True):
        app = self.app
        app.words = words
        app.show("review", "You asked", words)
        app.ask()
        self.wait_for(lambda: app.state == "done", "the answer")
        if shown:
            self.wait_for(lambda: app.picture, "the map")
        return app.turns[-1].answer

    def texts(self, tag):
        cv = self.app.picture.cv
        return [cv.itemcget(i, "text") for i in cv.find_withtag(tag) if cv.type(i) == "text"]

    def test_a_question_about_a_place_brings_the_map_and_the_next_one_takes_it_away(self):
        app = self.app
        self.assertEqual(self.ask("Where is Westport?"), "It is there.")
        self.assertIn("[Map]\nWestport is in Westland, region West.", self.asked[0])
        self.assertEqual(app.turns[-1].found, "map (GeoNames CC BY 4.0, Natural Earth)")
        self.assertEqual(self.texts("sign"), ["Westport, Westland"])
        self.assertIn("Eastland", self.texts("name"))
        self.assertEqual((app.scene.x, app.scene.y), worldmap.BESIDE[:2])
        # The dot on the screen, turned back into degrees.
        left, top, right, bottom = app.picture.cv.box("dot")
        lon, lat = degrees(app.chart, (left + right) / 2, (top + bottom) / 2)
        self.assertAlmostEqual(lon, 5, delta=0.1)
        self.assertAlmostEqual(lat, 5, delta=0.1)
        card, mic = app.cv.box("map"), app.cv.box("mic")
        self.assertLess(mic[3], card[1], "the state of the microphone stays in sight")
        self.assertLess(card[3], app.cv.box("words")[1])
        self.ask("Why is it there?", shown=False)
        self.assertIsNone(app.picture)
        self.assertEqual((app.scene.x, app.cv.find_withtag("map")), (worldmap.MIDDLE[0], ()))
        self.assertEqual(self.asked[-1], "Why is it there?")

    def test_map_answers_use_only_drawn_places_in_this_conversation(self):
        challenge = "That's strange because you just showed me a map of Westport and of Barcelona and of"
        self.assertIn("can't confirm", self.ask(challenge, shown=False))
        self.ask("Show me a map of Westport Westland and give me some context about the city.")
        self.ask("Can you show me a map?")
        self.ask("Show me a map of Barcelona Eastland.")
        self.ask("Show me a map of Atlantis.", shown=False)
        self.assertIn("7 towns", self.ask("How many towns do you have um on the map?", shown=False))
        reply = self.ask(challenge, shown=False)
        self.assertIn("Westport", reply)
        self.assertIn("Barcelona", reply)
        self.assertNotIn("Atlantis", reply)
        self.app.reset_chat()
        self.assertIn("can't confirm", self.ask("You just showed me a map.", shown=False))
        self.assertFalse(self.asked)

    def test_the_last_map_is_one_display_not_a_list_of_recent_towns(self):
        recall = "Which city did you just show me?"
        self.assertIn("can't confirm", self.ask(recall, shown=False))
        self.ask("Show me a map of Westport.")
        self.ask("Show me a map of Barcelona.")
        for words in (
            recall,
            "What place did you show me?",
            "What was the name of the city you just showed me?",
            "What city did you just show me a map of?",
            "Which place did you just show?",
            "So, what town have you just shown me?",
            "Which city did you just show me on the map?",
            "What city was on that map?",
            "What did you just show me on the map?",
            "Which map did you just show me?",
        ):
            answer = self.ask(words, shown=False)
            self.assertIn("Barcelona", answer, words)
            self.assertNotIn("Westport", answer, words)
        self.assertIn("Barcelona, Westport", self.ask("What maps did you show me?", shown=False))
        self.ask("Show me Westport and Farpoint on the map.")
        answer = self.ask(recall, shown=False)
        self.assertIn("Westport", answer)
        self.assertIn("Farpoint", answer)
        self.assertNotIn("Barcelona", answer)
        self.app.reset_chat()
        self.assertIn("can't confirm", self.ask(recall, shown=False))
        self.assertFalse(self.asked)

    def test_other_questions_about_cities_still_reach_the_model(self):
        self.app.notes.vault.mkdir(exist_ok=True)  # A complete lookup with no matching note.
        self.ask("Show me a map of Westport.")
        for words in (
            "What city did you just name?",
            "Which city did she just show me?",
            "What place did you show me in the book?",
            "Which city did you just show me? How many people live there?",
            "What city was on that map of my game?",
            "What did you just show me?",
        ):
            self.assertEqual(self.ask(words, shown=False), "It is there.", words)
            self.assertEqual(self.asked[-1], words)

    def test_ask_once_has_the_map_but_no_display_history(self):
        self.app.ask_model = mock.Mock(return_value="It is there.")
        self.ask("Show me a map of Barcelona.")
        self.app.set_mode("quick")
        self.ask("Show me a map of Westport Westland.")
        self.assertFalse(self.app.mapped_names)
        self.assertIn("can't confirm", self.ask("Which city did you just show me?", shown=False))
        self.app.ask_model.assert_not_called()
        self.assertIn("can show", self.ask("Can you show me a map?", shown=False))
        self.assertIn("can't confirm", self.ask("What maps did you show me?", shown=False))
        self.assertIn("7 towns", self.ask("How many cities do you have on the map?", shown=False))
        self.app.set_mode("hermes")
        self.assertEqual(self.app.mapped_names, ("Barcelona",))
        self.assertIn("Barcelona", self.ask("What maps did you show me?", shown=False))
        self.app.set_mode("quick")
        self.app.reset_chat()
        self.app.set_mode("hermes")
        self.assertIn("can't confirm", self.ask("What maps did you show me?", shown=False))

    def test_map_history_follows_corrections_and_their_rollback(self):
        app = self.app
        rows = "paris|Paris|WE|West|5|5|70000|\nperris|Perris|EA|North|9|12|80000|\n"
        map_file(self.data, FILE.replace("\nend\n", "\n" + rows.replace("|", "\t") + "end\n"))
        self.ask("Show me a map of Westport.")
        self.ask("Show me a map of Paris.")
        self.ask("No, I meant Perris.")
        self.assertIs(app.fixed, app.turns[-1])
        self.assertEqual(app.mapped_names, ("Perris", "Westport"))
        self.assertNotIn("Paris", app.transcript.path.read_text())
        self.assertIn("Perris, Westport", self.ask("What maps did you show me?", shown=False))
        saved = app.transcript.path.read_text()
        for text in ("Paris", "mapped_places", "last_map", "map_depth"):
            self.assertNotIn(text, saved)

        # Stop while the corrected map is already visible but the answer is still pending.
        app.reset_chat()
        self.ask("Where is Paris?")
        gate = threading.Event()
        self.addCleanup(gate.set)
        with mock.patch.object(app, "hermes_reply", side_effect=lambda *_: gate.wait(10) and "Late."):
            app.auto = True
            app.heard("No, I meant Perris.")
            app.ask()
            self.wait_for(lambda: app.picture and app.chart_of is app.fixed and app.writing, "the corrected map")
            app.stop_auto()
            gate.set()
        self.assertEqual(app.mapped_names, ("Paris",))
        self.assertIn("Paris", self.ask("Which city did you just show me?", shown=False))
        self.assertIn("Paris", self.ask("What maps did you show me?", shown=False))
        self.assertNotIn("Perris", app.transcript.path.read_text())

        # A failed replacement must also release the old chart and its display list.
        app.reset_chat()
        self.ask("Show me a map of Paris.")
        with mock.patch.object(worldmap, "Chart", side_effect=ValueError("broken")) as chart:
            self.ask("No, I meant Perris.", shown=False)
            self.wait_for(lambda: chart.called, "the failed chart")
        self.assertIsNone(app.chart_of)
        self.assertFalse(app.mapped_places)
        self.assertNotIn("Paris", app.transcript.path.read_text())
        self.assertIsNotNone(app.fixed)
        self.assertIn("can't confirm", self.ask("Which place did you just show me?", shown=False))
        app.reset_chat()
        self.assertEqual((app.chart, app.chart_of, app.picture, app.fixed, app.taken), (None,) * 5)
        self.assertFalse(app.transcript.path.exists())
        self.assertIn("can't confirm", self.ask("What maps did you show me?", shown=False))

    def test_a_clipped_retry_cannot_skip_a_failed_or_stopped_turn(self):
        self.app.notes.vault.mkdir(exist_ok=True)  # A complete lookup with no matching note.
        app = self.app
        retry = "Can you find out where it is?"
        for stop in (True, False):
            app.reset_chat()
            self.ask("What should I get my daughter Barcelona for her birthday?", shown=False)
            self.ask("Show me a map of Westport.")
            gate = threading.Event()
            self.addCleanup(gate.set)
            reply = (lambda *_, gate=gate: gate.wait(10) and "Late.") if stop else OSError
            with mock.patch.object(app, "hermes_reply", side_effect=reply):
                app.auto = stop
                app.heard("Where is my wallet?")
                app.ask()
                if stop:
                    app.stop_auto()
                    gate.set()
                else:
                    self.wait_for(lambda: app.state == "error", "the failed answer")
            self.ask("Can you", shown=False)
            self.assertEqual(self.ask(retry, shown=False), "It is there.")
            self.assertIsNone(app.picture)
            self.assertEqual(self.ask(retry, shown=False), "It is there.")
            self.ask("Show me a map of Westport.")
            self.assertEqual(self.ask("And Barcelona?", shown=False), "It is there.")
            self.assertEqual(app.mapped_names, ("Westport",))
            self.ask("Show me a map of Barcelona.")
            self.ask("Can you", shown=False)
            self.assertIn("Barcelona", self.ask(retry))

    def test_a_restart_restores_lookup_context_but_no_display_evidence(self):
        self.ask("Show me Westport on the map.")
        self.ask("How far is it from Barcelona?")
        self.close(self.app)
        self.open()
        self.assertFalse(self.app.mapped_names)
        self.assertIn("Westport is about", self.ask("And from Oversea?"))
        self.assertEqual(self.app.mapped_names, ("Westport", "Oversea"))
        reply = self.ask("What maps did you show me?", shown=False)
        self.assertNotIn("Barcelona", reply)
        self.assertIn("Oversea", reply)
        self.close(self.app)
        self.open()
        self.assertIn("can't confirm", self.ask("What maps did you show me?", shown=False))
        self.assertIn("can't confirm", self.ask("Which city did you just show me?", shown=False))

    def test_distance_context_survives_restart_without_new_namesakes(self):
        extra = "westport|Westport|EA|South|1|19|900|\n"
        data = FILE.replace("\nend\n", "\n" + extra.replace("|", "\t") + "end\n")
        map_file(self.data, data.replace('"Eastland"', '"East and North"'))
        for a, b in (("Westport", "Barcelona, East and North"), ("Barcelona, East and North", "Westport")):
            self.app.reset_chat()
            self.ask(f"How far is {a} from {b} in miles?")
            signs = self.texts("sign")
            self.assertIn("miles", signs[-1])
            self.close(self.app)
            self.open()
            self.assertFalse(self.app.mapped_places)
            self.ask("How far apart are they?")
            self.assertEqual(self.texts("sign"), signs)
            self.ask("Can you show me the map again?")
            self.assertEqual(self.texts("sign"), signs)
            self.close(self.app)
            self.open()
            # The restored map turns are withheld from the model, so "it" has nothing to refer to there.
            # Orbit asks for the place instead of letting a model guess (decision for items 211 and 281).
            asked = len(self.asked)
            self.assertEqual(self.ask("Can you find out where it is?", shown=False), follow.NAME_PLACE)
            self.assertEqual(len(self.asked), asked)
            self.assertFalse(self.app.mapped_places)
        self.ask("How far is Westport from Barcelona?")
        self.close(self.app)
        self.open()
        self.ask("Can you find out where it is?")
        self.assertEqual(self.texts("sign"), ["Westport, Westland"])
        self.assertEqual(self.app.mapped_names, ("Westport",))
        self.assertNotIn('"lookup"', self.app.transcript.path.read_text())
        self.app.reset_chat()
        self.assertEqual(self.ask("Can you find out where it is?", shown=False), "It is there.")

    def test_a_reopened_clarification_keeps_the_capital_but_no_old_displays(self):
        rows = """
westland|Westland|WE|West|5|4|50000|c
harbour|Harbour|EA|North|8|18|70000|
harbour|Harbour|EA|Central|5|17|60000|
harbour|Harbour|EA|South|2|18|50000|
"""
        map_file(self.data, FILE.replace("\nend\n", rows.replace("|", "\t") + "end\n"))
        for first, retry, names in (
            ("How far is it from Harbour in miles?", "And from Harbour, South?", ("Westland", "Harbour")),
            ("How far is it from Harbour to there?", "And from Harbour, South?", ("Harbour", "Westland")),
        ):
            self.app.reset_chat()
            self.ask("Show me a map of Westland.")
            self.close(self.app)
            self.open()
            self.assertIn("Please ask again", self.ask(first))
            self.assertEqual(self.app.mapped_names, ("Harbour", "Harbour"))
            self.close(self.app)
            self.open()
            self.assertFalse(self.app.mapped_places)
            self.ask(retry)
            self.assertEqual(self.app.mapped_names, names)
            self.assertIn("miles" if "miles" in first else "km", self.texts("sign")[-1])
            self.assertEqual({p.region for p in self.app.mapped_places}, {"West", "South"})
            self.assertNotIn('"lookup"', self.app.transcript.path.read_text())
            self.app.reset_chat()
            self.assertEqual(self.ask(retry, shown=False), "It is there.")

    def test_a_reopened_namesake_never_credits_an_article_about_the_other_town(self):
        wrong = context.Snippet("Wikipedia", "Twinport", "Twinport is in Eastland.")
        right = context.Snippet("Wikipedia", "Twinport, Westland", "The smaller town is in Westland.")
        for articles in ([wrong, right], [wrong], []):
            self.app.reset_chat()
            self.ask("Show me a map of Twinport, Westland.")
            self.close(self.app)
            self.open()
            self.app.wiki.find = mock.Mock(return_value=articles)
            self.asked.clear()
            answer = self.ask("Where is it?")
            self.assertEqual(self.texts("sign"), ["Twinport, Westland"])
            self.assertNotIn("Eastland", self.app.transcript.path.read_text())
            if right in articles:
                self.assertIn(right.text, self.asked[0])
                self.assertNotIn(wrong.text, self.asked[0])
                self.assertIn(right.label, self.app.turns[-1].found)
            else:
                self.assertFalse(self.asked)
                self.assertNotIn("Wikipedia", self.app.transcript.path.read_text())
                self.assertEqual(answer, "Twinport is in Westland, in South.")

    def test_nearby_namesakes_keep_the_selected_region_on_screen_and_after_restart(self):
        rows = """
bridge|Bridge|EA|North|5.10|16|70000|
bridge|Bridge|EA|South|5.06|16|60000|
"""
        map_file(self.data, FILE.replace("\nend\n", rows.replace("|", "\t") + "end\n"))
        self.ask("Show me a map of Bridge.")
        self.assertEqual(len(self.app.chart.places), 1)
        for region, other in (("North", "South"), ("South", "North")):
            self.app.reset_chat()
            name = "Bridge, " + region
            self.ask("Show me a map of " + name)
            self.assertEqual(self.texts("sign"), [name])
            self.close(self.app)
            self.open()
            self.assertFalse(self.app.mapped_places)
            wrong = context.Snippet("Wikipedia", "Bridge, " + other, "In the other region.")
            self.app.wiki.find = mock.Mock(return_value=[wrong])
            self.assertIn(region, self.ask("Where is it?"))
            self.assertNotIn("Wikipedia", self.app.turns[-1].found)
            self.assertEqual(self.texts("sign"), [name])
            self.assertIn("miles", self.ask("How far is it from Westport in miles?"))
            self.close(self.app)
            self.open()
            self.assertIn("kilometres", self.ask("And from Barcelona in km, please?"))
            self.assertEqual(self.texts("sign")[:2], [name, "Barcelona"])
            answer = self.ask(f"Did you show me a map of Bridge, {other}?", shown=False)
            self.assertIn(name, answer)
            self.assertNotIn(other, answer)
            self.assertNotIn("Westport", answer)

    def test_an_alias_uses_one_display_slot_with_the_latest_spelling(self):
        row = "port west|Port West|WE|West|5|5|70000|\n"
        map_file(self.data, FILE.replace("\nend\n", "\n" + row.replace("|", "\t") + "end\n"))
        for name in ("Oversea", "Barcelona", "Farpoint", "Edgeville", "Westport", "Port West", "Eastland"):
            self.ask("Show me a map of " + name)
        self.assertEqual(
            self.app.mapped_names, ("Eastland", "Port West", "Edgeville", "Farpoint", "Barcelona", "Oversea")
        )
        answer = self.ask("What maps did you show me?", shown=False)
        self.assertIn("Port West", answer)
        self.assertNotIn("Westport", answer)
        self.assertIn("Oversea", answer)

    def test_six_namesakes_fit_in_the_final_answer_with_their_qualifiers(self):
        rows = """
ashford|Ashford|WE|England|1|2|70000|
ashford|Ashford|WE|England|5|6|60000|
springfield|Springfield|EA|Massachusetts|2|12|70000|
springfield|Springfield|EA|Missouri|3|14|60000|
halle|Halle|EA|Saxony-Anhalt|9|16|70000|
halle|Halle|EA|North Rhine-Westphalia|5|18|60000|
"""
        map_file(self.data, FILE.replace("\nend\n", rows.replace("|", "\t") + "end\n"))
        signs = []
        for name in ("Ashford", "Springfield", "Halle"):
            self.ask("Show me a map of " + name)
            signs.extend(self.texts("sign"))
        self.assertEqual(len(set(signs)), 6)
        for words in ("What maps did you show me?", "Did you show me a map of Springfield, Illinois?"):
            answer = self.ask(words, shown=False)
            self.assertLessEqual(len(answer), sentences.LONGEST)
            self.assertNotIn("Illinois", answer)
            for label in signs:
                self.assertIn(label, answer)

    def test_reopening_does_not_turn_an_unresolved_clip_into_a_map_reference(self):
        self.app.notes.vault.mkdir(exist_ok=True)  # A complete lookup with no matching note.
        self.ask("Show me a map of Westport.")
        with mock.patch.object(self.app, "hermes_reply", side_effect=OSError):
            self.app.heard("Where is my wallet?")
            self.app.ask()
            self.wait_for(lambda: self.app.state == "error", "the failed answer")
        self.ask("Can you", shown=False)
        self.close(self.app)
        self.open()
        self.assertEqual(self.ask("Can you find out where it is?", shown=False), "It is there.")
        self.assertFalse(self.app.mapped_names)
        self.close(self.app)
        self.open()
        self.assertEqual(self.ask("How far is it from Barcelona?", shown=False), "It is there.")

    def test_a_credited_retry_restores_the_chain_but_no_displays(self):
        for retry in ("Can you find out where it is?", "Could you show me the map again?"):
            self.app.reset_chat()
            self.ask("Show me Westport on the map.")
            self.ask("Can you", shown=False)
            self.assertIn("Westport", self.ask(retry))
            self.ask("How far is it from Barcelona?")
            self.close(self.app)
            self.open()
            self.assertFalse(self.app.mapped_places)
            self.assertIn("Westport is about", self.ask("And from Oversea?"))
            self.assertEqual(self.app.mapped_names, ("Westport", "Oversea"))
            self.assertNotIn("Barcelona", self.ask("What maps did you show me?", shown=False))

    def test_only_the_drawn_namesake_counts_even_when_asked_about_the_other_one(self):
        app = self.app
        self.ask("Show me a map of Twinport Eastland.")
        self.assertEqual(self.texts("sign"), ["Twinport, Eastland"])
        challenge = "Did you show me a map of Twinport, Westland?"
        with mock.patch.object(worldmap, "Picture", side_effect=ValueError("broken")) as draw:
            self.ask("Show me a map of Twinport Westland.", shown=False)
            self.wait_for(lambda: draw.called, "the failed replacement")
        self.assertIsNone(app.chart_of)
        for words in (challenge, "What maps did you show me?", "What city did you just show me?"):
            answer = self.ask(words, shown=False)
            self.assertIn("Twinport, Eastland", answer)
            self.assertNotIn("Westland", answer)
        saved = app.transcript.path.read_bytes()
        app.set_mode("quick")
        self.ask("Show me a map of Twinport Westland.")
        self.assertIn("can't confirm", self.ask(challenge, shown=False))
        app.set_mode("hermes")
        self.assertEqual(app.transcript.path.read_bytes(), saved)
        self.assertIn("Twinport, Eastland", self.ask(challenge, shown=False))

    def test_three_namesakes_are_distinct_in_either_order(self):
        row = "twinport|Twinport|WE|West|5|5|20000|\n"
        map_file(self.data, FILE.replace("\nend\n", "\n" + row.replace("|", "\t") + "end\n"))
        for order in (("Westland", "Eastland"), ("Eastland", "Westland")):
            self.app.reset_chat()
            for country in order:
                self.ask("Show me a map of Twinport " + country)
            answer = self.ask("What maps did you show me?", shown=False)
            for label in ("South", "West", "Eastland"):
                self.assertEqual(answer.count(f"Twinport, {label}"), 1)
            self.assertNotIn("Westland", answer)

    def test_a_region_shared_across_countries_keeps_the_countries_on_screen_and_in_recall(self):
        map_file(self.data, FILE.replace("Twinport\tWE\tSouth", "Twinport\tWE\tNorth"))
        labels = ["Twinport, Eastland", "Twinport, Westland"]
        for mode in ("quick", "hermes"):
            self.app.set_mode(mode)
            self.ask("Show me a map of Twinport, North.")
            self.assertEqual(self.texts("sign"), labels)
            history = self.ask("What maps did you show me?", shown=False)
            if mode == "quick":
                self.assertIn("can't confirm", history)
            else:
                self.assertEqual(history, "Maps in this conversation showed " + ", ".join(labels) + ".")
            for first, last in (("Twinport, North", "Barcelona"), ("Barcelona", "Twinport in North")):
                answer = self.ask(f"How far is it from {first} to {last}?")
                self.assertIn("Twinport in Eastland", answer)
                self.assertIn(labels[0], self.texts("sign"))

    def test_even_the_region_can_be_shared_by_namesakes(self):
        row = "twinport|Twinport|WE|South|5|5|20000|\n"
        map_file(self.data, FILE.replace("\nend\n", "\n" + row.replace("|", "\t") + "end\n"))
        self.ask("Show me a map of Twinport Westland.")
        labels = self.texts("sign")
        self.assertEqual(len(set(labels)), 2)
        answer = self.ask("What maps did you show me?", shown=False)
        for label in labels:
            self.assertIn("Twinport, South", label)
            self.assertIn(label, answer)

    def test_history_distinguishes_namesakes_on_separate_maps(self):
        self.ask("Show me a map of Twinport Eastland.")
        self.ask("Show me a map of Twinport Westland.")
        self.ask("Show me a map of Twinport, Westland.")
        answer = self.ask("Did you show me a map of Twinport, Eastland?", shown=False)
        for country in ("Westland", "Eastland"):
            self.assertEqual(answer.count(f"Twinport, {country}"), 1)
        self.assertFalse(self.asked)

    def test_unrelated_maps_reach_the_model_in_both_modes(self):
        self.app.notes.vault.mkdir(exist_ok=True)  # A complete lookup with no matching note.
        app = self.app
        app.ask_model = lambda *_: "It is there."
        app.atlas.file.unlink()
        for mode in ("hermes", "quick"):
            app.set_mode(mode)
            for words in (
                "You showed me a map of Lisbon. What is the population there?",
                "He showed me a map of the solar system. Can you explain the planets?",
            ):
                self.assertEqual(self.ask(words, shown=False), "It is there.", words)
            for words in ("Where is Paris on the map?", "Show me a map of the human brain."):
                self.assertIn("unavailable", self.ask(words, shown=False))

    def test_a_misheard_correction_shows_the_place_and_is_no_fact(self):
        app, false = self.app, "I cannot show you a map, but it is a small village."
        app.notes.vault.mkdir(exist_ok=True)
        app.picker.ready = lambda: True
        app.hermes_reply = lambda words, *_: self.asked.append(words) or false
        for before in ("Can you show me V Eagle, Sping?", "Can you show me Westbord, Westland?"):
            app.clear()
            self.ask(before, shown=False)
            self.assertEqual(self.ask("No, I'm in Westport, Westland."), "Westport is in Westland, in West.")
            self.assertEqual(app.turns[-1].words, "Show me a map of Westport, Westland.")
            self.assertNotIn(false, str(app.history), "the false sentence is gone")
            self.assertEqual(app.waiting, [])
        self.assertEqual(self.asked, ["Can you show me V Eagle, Sping?"])
        self.ask("Can you show me Westbord, Westland?", shown=False)
        self.assertEqual(app.turns[-1].answer, "Do you mean Westport in Westland?")
        self.assertEqual(self.ask("Yes, Westport."), "Westport is in Westland, in West.")
        self.assertIn("Eastland", self.ask("No, Eastland."))
        self.assertEqual(app.turns[-1].words, "Show me a map of Eastland.")
        for no in ("No.", "No, thanks."):
            self.ask("Can you show me Westbord, Westland?", shown=False)
            self.assertEqual(self.ask(no, shown=False), follow.OTHER)
        self.assertEqual(self.ask("Westport."), "Westport is in Westland, in West.")
        app.clear()
        self.ask("I'm in Westport, Westland.", shown=False)
        self.assertEqual(app.waiting, ["I'm in Westport, Westland"], "without a request it is a statement")
        app.set_mode("quick")  # It answers one question, so it cannot take a "Yes".
        for words in ("Can you show me Westbord, Westland?", "Show me a map of the stars."):
            self.assertTrue(self.ask(words, shown=False).endswith(f"? {follow.ONCE}"))

    def test_a_remark_after_a_map_leaves_the_map_and_is_a_fact(self):
        app = self.app
        app.notes.vault.mkdir(exist_ok=True)
        app.picker.ready = lambda: True
        self.ask("Show me a map of Westport.")
        self.assertEqual(self.ask("I mean, I was born in Westland.", shown=False), "It is there.")
        self.assertEqual(app.turns[-2].words, "Show me a map of Westport.")
        self.assertEqual(app.waiting, ["I was born in Westland"])

    def test_anything_else_gets_no_map(self):
        self.app.notes.vault.mkdir(exist_ok=True)  # A complete lookup with no matching note.
        for words in (
            "Where is Nemo?",
            "Where is my phone?",
            "Where is the bathroom?",
            "How far is Nemo from Westport?",
        ):
            self.ask(words, shown=False)
            self.assertEqual((self.app.picture, self.app.turns[-1].found, self.asked[-1]), (None, "", words))

    def test_code_answers_a_distance(self):
        answer = self.ask("How far is Oversea from Farpoint?")
        self.assertEqual(
            answer, "In a straight line, Oversea is about 1,200 kilometres from Farpoint. Any real route is longer."
        )
        self.assertEqual(self.asked, [], "no model is asked")
        self.assertEqual(self.texts("sign"), ["Oversea", "Farpoint", "1,200 km, straight line"])

    def test_several_places_with_one_name(self):
        self.app.wiki.find = lambda *_: [context.Snippet("Wikipedia", "Twinport, Westland", "The smaller one.")]
        self.ask("Where is Twinport?")
        self.assertNotIn("Wikipedia", self.asked[0], "an article is about one of them, and maybe not the largest")
        self.assertIn("There is also a smaller Twinport in Westland, region South.", self.asked[0])
        self.assertEqual(self.texts("sign"), ["Twinport, Eastland", "Twinport, Westland"])
        self.assertEqual(self.texts("number"), ["1", "2"])

    def test_a_disputed_area_gets_no_country_from_anyone(self):
        app = self.app
        app.wiki.find = lambda *_: [context.Snippet("Wikipedia", "Edgeville", "Edgeville is in Westland.")]
        self.assertEqual(self.ask("Where is Edgeville?"), "Edgeville is in a disputed area.")
        self.assertEqual((self.asked, self.texts("sign")), ([], ["Edgeville, disputed area"]))
        self.assertTrue(app.picture.cv.itemcget("disputed", "dash"))
        for words in ("Where is Eastland?", "Where is Westland?"):
            self.ask(words)
            cv = app.picture.cv
            x, y = cv.at(*app.chart.to(11.5, 4.5))
            fills = [cv.itemcget(i, "fill") for i in cv.find_overlapping(x, y, x, y) if cv.type(i) == "polygon"]
            self.assertEqual([f for f in fills if f], [app.picture.look["land"]], "not filled as part of the country")

    def test_the_words_fit_the_screen_when_somebody_asks_for_a_map(self):
        self.assertEqual(self.ask("Show me Westport on the map."), "Westport is in Westland, in West.")
        self.assertEqual(self.texts("sign"), ["Westport, Westland"])
        answer = self.ask("Show me Atlantis on the map.", shown=False)
        self.assertEqual(answer, f"I can't find Atlantis on my map. {NO_PLACE}")
        self.assertEqual((self.app.picture, self.asked), (None, []))

    def test_follow_up_questions_are_about_the_place_on_the_map(self):
        app = self.app
        self.ask("Show me Westport on the map.")
        self.assertEqual(self.ask("And Barcelona?"), "Barcelona is in Eastland, in North.")
        self.assertIn("Barcelona is about", self.ask("And how far is it from Oversea?"))
        self.assertEqual(self.asked, [])
        app.reset_chat()
        self.assertEqual(self.ask("And how far is it from Oversea?", shown=False), "It is there.")
        # A question that fails is not in the saved chat. It came between as well.
        self.ask("Show me Westport on the map.")
        with mock.patch.object(app, "hermes_reply", side_effect=OSError):
            app.words = "How tall is the tower?"
            app.show("review", "You asked", app.words)
            app.ask()
            self.wait_for(lambda: app.state == "error", "the failure")
        self.assertEqual(self.ask("And how far is it from Oversea?", shown=False), "It is there.")

    def test_a_question_that_was_stopped_came_between(self):
        app = self.app
        reply, stopped = app.hermes_reply, threading.Event()
        self.addCleanup(stopped.set)
        for first in ("How tall is the tower?", "Where is my wallet?", "No, I said Barcelona."):
            for then in ("And how far is it from Oversea?", "Show me that on the map.", "And Barcelona?"):
                with self.subTest(first, then=then):
                    app.clear()
                    self.ask("Where is Westport?")
                    # In a hands-free conversation, Stop takes the question off the screen too.
                    app.hermes_reply, app.auto = lambda *_: stopped.wait(10), True
                    app.words = first
                    app.show("review", "You asked", first)
                    app.ask()
                    app.stop_auto()
                    self.assertEqual(app.turns[-1].words, "Where is Westport?")
                    app.hermes_reply = reply
                    answer = self.ask(then, shown=False)
                    if "map" in then:
                        self.assertIn("Which town", answer)
                    else:
                        self.assertEqual(answer, "It is there.")
                    self.assertIsNone(app.picture)
        self.assertIn("Westport is about", [self.ask("Where is Westport?"), self.ask("How far is it from Oversea?")][1])

    def test_no_model_loads_for_a_map_that_code_answers(self):
        app, loads = self.app, []
        app.get_ready = lambda needed=None: needed and loads.append(needed)
        for words in (
            "Can you show me a map?",
            "How many cities do you have um on the map?",
            "What maps did you show me?",
            "How far is Westport from Barcelona?",
            "Show me Westport on the map.",
        ):
            app.heard(words)
            app.ask()
            self.wait_for(lambda: app.state == "done", "the answer")
        self.assertEqual((loads, self.asked), ([], []))
        app.heard("Where is Westport?")
        app.ask()
        self.wait_for(lambda: app.state == "done", "the answer")
        self.assertEqual((len(loads), len(self.asked)), (2, 1), "a model answers this")

    def test_local_map_metadata_never_looks_up_or_credits_an_article(self):
        app = self.app
        app.wiki.find = mock.Mock(return_value=[context.Snippet("Wikipedia", "Map", "Unrelated.")])
        for mode in ("hermes", "quick"):
            app.set_mode(mode)
            for words in ("How many towns are on the map?", "What maps did you show me?", "Do you have maps?"):
                self.ask(words, shown=False)
                self.assertEqual(app.turns[-1].found, "")
        app.wiki.find.assert_not_called()
        self.assertFalse(self.asked)

    def test_a_capability_fallback_does_not_save_unrelated_credits(self):
        self.ask("Tell me a story.", shown=False)
        note = context.Snippet("Note", "Synthetic itinerary", "Fold the map.")
        self.app.sources[0] = lambda _: [note]
        self.app.wiki.find = lambda *_: [context.Snippet("Wikipedia", "Map", "Cartography.")]
        self.assertIn("can show", self.ask("Can you show me a map?", shown=False))
        self.assertFalse(self.app.turns[-1].found)
        self.assertNotIn(note.title, self.app.transcript.path.read_text())

    def test_an_emergency_stands_alone(self):
        app = self.app
        app.hermes_reply = lambda words, recent, *_: safety.answer(words, recent) or "It is there."
        emergency = self.ask("I'm in Westport and my wife has chest pain.", shown=False)
        self.assertNotEqual(emergency, "It is there.")
        # Right after it the rules take some names for a misheard word, this one for "medicine".
        self.assertEqual(self.ask("Show me Barcelona on the map.", shown=False), emergency)
        self.assertEqual((app.picture, app.turns[-1].found), (None, ""))
        self.assertIn("Barcelona is in Eastland", self.ask("Show me where Barcelona is."))

    def test_a_note_about_somebody_leaves_the_map_and_the_distance(self):
        note = context.Snippet("Note", "Family", "My brother lives in Westport.")
        self.app.sources[0] = lambda words: [note]
        self.assertEqual(self.ask("Where does my brother live?", shown=False), "It is there.")
        self.assertIn(note.text, self.asked[-1])
        self.ask("Where is Westport?")
        self.assertIn("[Map]\nWestport is in Westland", self.asked[-1])
        self.assertIn("kilometres from Westport", self.ask("How far is Oversea from Westport?"))

    def test_somebody_in_a_note_is_no_town(self):
        note = context.Snippet("Note", "Family", "My daughter Barcelona is in Westport until six.")
        self.app.sources[0] = lambda words: [note]
        self.assertEqual(self.ask("Where is Barcelona?", shown=False), "It is there.")
        self.assertEqual((self.app.picture, self.app.turns[-1].found), (None, "Note “Family”"))
        self.assertIn(note.text, self.asked[-1])
        self.assertNotIn("[Map]", self.asked[-1])
        self.ask("Where is Westport?")
        self.assertEqual(self.ask("Show me Barcelona on the map."), "Barcelona is in Eastland, in North.")

    def test_the_credit_stays_complete_next_to_wikipedia(self):
        self.app.wiki.find = lambda *_: [context.Snippet("Wikipedia (CC BY-SA 4.0)", "Westport " * 9, "A town.")]
        for skin in SKINS:
            self.app.select_skin(skin)
            self.ask("Where is Westport?")
            cv = self.app.cv
            (line,) = [cv.itemcget(i, "text") for i in cv.find_withtag("found") if cv.type(i) == "text"]
            self.assertIn("map (GeoNames CC BY 4.0), Wikipedia (CC BY-SA 4.0) “W", line, skin)

    def test_what_comes_before_the_lookup_takes_the_map_away_too(self):
        with mock.patch.object(context, "gather", return_value=[]):
            self.ask("Where is Westport?", shown=False)
        self.assertEqual((self.app.picture, self.asked), (None, ["Where is Westport?"]))

    def test_neither_the_answer_nor_the_window_waits_for_the_map(self):
        app, gate, threads = self.app, threading.Event(), []
        self.addCleanup(gate.set)

        def slow(*args):
            threads.append(threading.current_thread())
            gate.wait(20)
            return Chart(*args)

        with mock.patch.object(worldmap, "Chart", slow):
            self.ask("Where is Westport?", shown=False)
            self.assertIsNone(app.picture)
            self.assertNotIn(threading.main_thread(), threads)
            gate.set()
            self.wait_for(lambda: app.picture, "the map")

    def test_stopping_the_voice_keeps_a_late_map_only_for_its_own_answer(self):
        app, gate, delayed = self.app, threading.Event(), []
        self.addCleanup(gate.set)
        work = app.work

        def delay_map(key, job):
            if key == "map":
                delayed.append((app.turn, key, job()))
            else:
                return work(key, job)

        app.speech, app.push_to_talk = True, True
        app.speech_engine.voice = lambda text, name: gate.wait(20) and b""
        with mock.patch.object(app, "work", delay_map):
            app.heard("Where is Westport?")
            app.ask()
            self.wait_for(lambda: delayed and app.state == "talking", "the answer before its map")
            app.step_back()
        gate.set()
        self.assertEqual((app.state, app.response, app.picture), ("done", "It is there.", None))
        app.events.put(delayed[0])
        self.wait_for(app.events.empty, "the delayed map")
        self.assertIsNotNone(app.picture)
        self.assertEqual(self.texts("sign"), ["Westport, Westland"])

        app.clear()
        app.speech = False
        self.ask("Where is Barcelona?")
        current = app.picture
        app.events.put(delayed[0])
        self.wait_for(app.events.empty, "the stale map")
        self.assertIs(app.picture, current)

    def test_a_late_chart_does_not_count_as_shown(self):
        app = self.app
        with mock.patch.object(app, "find_map") as pending:
            self.ask("Show me a map of Westport.", shown=False)
        old = app.turns[-1]
        self.ask("What maps did you show me?", shown=False)
        app.handle("map", (old, Chart(app.atlas.world(), pending.call_args.args[0])))
        app.update_view()
        self.assertIsNone(app.picture)
        self.assertIsNone(app.chart_of)
        self.assertIn("can't confirm", self.ask("Did you show me a map?", shown=False))

    def test_a_map_that_fails_leaves_the_answer_alone(self):
        for name in ("Chart", "Picture"):
            with mock.patch.object(worldmap, name, side_effect=ValueError("broken")) as made:
                self.ask("Where is Westport?", shown=False)
                self.wait_for(lambda made=made: made.called, name)
                self.app.update_view()
                self.assertEqual((self.app.state, self.app.picture), ("done", None))
        self.assertEqual(self.app.scene.x, worldmap.MIDDLE[0])
        self.assertIn("can't confirm", self.ask("Did you show me a map?", shown=False))

    def test_a_map_that_fails_leaves_a_conversation_alone(self):
        app, gate = self.app, threading.Event()
        self.addCleanup(gate.set)
        app.hermes_reply = lambda *_: gate.wait(20) and "It is there."
        with mock.patch.object(worldmap, "Chart", side_effect=ValueError("broken")) as made:
            app.auto = True
            app.auto_event("heard", "Where is Westport?")
            self.wait_for(lambda: made.called, "the map that fails")
            for _ in range(30):  # Its failure arrives while the model still works on the answer.
                app.root.update()
                time.sleep(0.01)
            self.assertEqual((app.auto, app.state, app.failures), (True, "thinking", 0))
            gate.set()
            self.wait_for(lambda: app.turns[-1].answer == "It is there.", "the answer")
        app.stop_auto()
        self.assertEqual((app.picture, app.failures, app.turns[-1].answer), (None, 0, "It is there."))

    def test_the_chat_and_the_settings_cover_the_map_for_a_while(self):
        app = self.app
        self.ask("Where is Westport?")
        for there, back in ((app.read, app.stop_reading), (app.open_settings, app.close_settings)):
            there()
            app.root.update()
            self.assertEqual((app.picture, app.cv.find_withtag("map")), (None, ()))
            back()
            app.root.update()
            self.assertEqual(self.texts("sign"), ["Westport, Westland"])
            self.assertEqual(app.scene.x, worldmap.BESIDE[0])
        app.audio_check()
        app.root.update()
        self.assertIsNone(app.picture)

    def test_every_skin_and_size_has_room_for_the_names(self):
        for skin, size in [(skin, "1280x800") for skin in SKINS] + [("contrast", "960x600"), ("terminal", "1184x680")]:
            self.close(self.app)
            self.open(skin, size)
            for words in (
                "Where is Westport?",
                "Where is Twinport?",
                "Where is Twinland?",
                "How far is Westport from Edgeville?",
            ):
                with self.subTest(skin=skin, size=size, words=words):
                    self.ask(words)
                    cv = self.app.picture.cv
                    boxes = [
                        cv.box(i) for tag in ("sign", "name") for i in cv.find_withtag(tag) if cv.type(i) == "text"
                    ]
                    boxes += [cv.box(i) for i in cv.find_withtag("world")]
                    for left, top, right, bottom in boxes:
                        self.assertTrue(0 <= left and right <= WIDTH and 0 <= top and bottom <= HEIGHT)
                    for a, b in combinations(boxes, 2):
                        self.assertTrue(chart.apart(a, b, -1), (a, b))


class ColourTest(unittest.TestCase):
    def test_the_map_is_readable_in_every_skin(self):
        for name, skin in SKINS.items():
            look = worldmap.colours(skin)
            text = (("name", "land"), ("ink", "plate"), ("plate", "dot"))
            lines = [(a, b) for a in ("coast", "ink", "edge") for b in ("land", "sea")]
            lines += [("border", "land"), ("dot", "plate"), ("small", "plate")]
            for least, pairs in ((4.5, text), (3, lines)):
                for a, b in pairs:
                    with self.subTest(skin=name, pair=(a, b)):
                        self.assertGreaterEqual(contrast(look[a], look[b]), least)


if __name__ == "__main__":
    unittest.main()

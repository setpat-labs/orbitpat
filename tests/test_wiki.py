import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import context, processes
from orbitpat.config import Config, architecture
from orbitpat.places import BOTH, Found, OnTheMap
from orbitpat.wiki import SOURCE, Wiki, worker
from orbitpat.wiki.rules import for_model, search_words

# tests/setup-debian.sh puts the pinned libzim here.
LIBZIM = Path("/opt/orbitpat-test/libzim")
ARTICLES = {
    "Mars": "<p>Mars is the fourth planet.<sup>[1]</sup> It is red. It has two moons, Phobos and Deimos.</p>"
    "<h2>History</h2><p>Not in the introduction.</p>",
    "Moons_of_Jupiter": "<p>Jupiter has 97 known moons.</p>",
    "Eiffel_Tower": "<table><tr><td>Box</td></tr></table><p>The <b>Eiffel Tower</b> is 330 metres tall.</p>",
    "Tower": "<p>A tower is a tall building.</p>",
    "Steam_Deck": "<p>The Steam Deck is a computer made by Valve and released in 2022.</p>",
    "Edgar_King_of_England": "<p>Edgar (c. 944 – 975) was King of England from 959.</p>",
    "Jaw": "<p>The jaw is a part of the head. Both jaws move.</p>",
    "Jaws_(movie)": "<p>Jaws is a 1975 movie directed by Steven Spielberg.</p>",
    "Jaws_3": "<p>Jaws 3 is a 1983 movie directed by Joe Alves.</p>",
    "Claw": "<p>A claw is a sharp nail. Cats have claws.</p>",
    "Terraria": "<p>Terraria is a game. It was released in 2011 and runs on the Steam Deck.</p>",
}
# Runs apart from the tests, because libzim is GPL and Orbitpat's own code never loads it.
MAKE_ZIM = """
import json, sys
sys.path.insert(0, sys.argv[1])
from libzim.writer import Creator, Hint, Item, StringProvider

class Article(Item):
    def __init__(self, path, html):
        super().__init__()
        self.path, self.html = path, html
    def get_path(self): return self.path
    def get_title(self): return self.path.replace("_", " ")
    def get_mimetype(self): return "text/html"
    def get_contentprovider(self): return StringProvider(self.html)
    def get_hints(self): return {Hint.FRONT_ARTICLE: True}

with Creator(sys.argv[2]).config_indexing(True, "eng") as zim:
    zim.set_mainpath("Mars")
    for path, html in json.load(sys.stdin).items():
        zim.add_item(Article(path, f"<html><body><h1>{path}</h1>{html}</body></html>"))
    zim.add_redirection("Red_Planet", "Red Planet", "Mars", {Hint.FRONT_ARTICLE: True})
"""

# A note, the people in it whose names are towns or countries too, and the towns and countries in it.
NOTES = """
My daughter Florence is at Ana's house until six.|Florence|
My son Sydney plays football on Monday.|Sydney|
My sister is called Charlotte.|Charlotte|
My wife gave the car keys to Florence.|Florence|
My daughter got a letter from Sydney.|Sydney|
My son's present is from Sydney.|Sydney|
My son is at Florence’s house, and his book is in Sydney's bag.|Florence;Sydney|
My brother is married to Sofia.|Sofia|
My mother was angry at Charlotte.|Charlotte|
My son Sydney was born in Sydney.|Sydney|
My sister visits Paris on Sundays.|Paris|
My daughter Florence lives in Sydney.|Florence|Sydney
My sister Sofia comes from Milan.|Sofia|Milan
My friend Jackson is flying to Boston.|Jackson|Boston
My sister lives in Porto and Florence is my niece.|Florence|Porto
My wife Charlotte is from Berlin.|Charlotte|Berlin
My brother works in Lisbon.||Lisbon
My mother was born in Florence.||Florence
My wife is from Sydney.||Sydney
My parents travel to Paris in May.||Paris
My son studies at Cambridge.||Cambridge
My daughter is flying to New York on Friday.||New York
My uncle moved to Berlin last year.||Berlin
My friends live near Florence.||Florence
My boss is on a business trip to Tokyo.||Tokyo
My aunt lives in Porto, Portugal.||Porto;Portugal
My brother went to Rio de Janeiro.||Rio de Janeiro
My parents are on holiday in the Netherlands.||the Netherlands
My colleague commutes from Leeds to Manchester.||Leeds;Manchester
"""


class RulesTest(unittest.TestCase):
    def test_facts_are_looked_up(self):
        for words, search in (
            ("How many moons does Mars have?", "How many moons does Mars have"),
            ("What’s the capital of France?", "What's the capital of France"),
            ("Tell me about black holes.", "black holes"),
            ("Who is the president of the U.S.?", "Who is the president of the United States"),
        ):
            self.assertEqual(search_words(words), search)

    def test_chat_commands_and_sums_are_not(self):
        for words in (
            "Hello there", "Tell me a joke", "What is your name?", "What did we call our spaceship?",
            "How old is he?", "What is that?", "What's the weather?", "What time is it?",
            "What is seven plus five?", "What is 7 * 5?", "Write a poem about Mars", "Why?",
        ):  # fmt: skip
            self.assertIsNone(search_words(words), words)

    def test_follow_ups_are_looked_up_by_what_they_mean(self):
        def after(question, answer, words):
            return search_words(
                words, ({"role": "user", "content": question}, {"role": "assistant", "content": answer})
            )

        tallest = ("What is the highest mountain?", "Mount Everest is the highest mountain.")
        book = ("Who wrote The Hobbit?", "J. R. R. Tolkien wrote The Hobbit.")
        self.assertEqual(after(*tallest, "And how tall is it?"), "how tall is Mount Everest")
        self.assertEqual(after(*book, "When was he born?"), "When was J. R. R. Tolkien born")
        self.assertEqual(after(*book, "When was it written?"), "When was Hobbit written")
        self.assertEqual(
            after("The capital of Canada?", "It is Ottawa.", "How many people live there?"),
            "How many people live Ottawa",
        )
        queen = ("Who was Cleopatra?", "Cleopatra was the last queen of Egypt.")
        self.assertEqual(after(*queen, "When did she die?"), "When did Cleopatra die")
        self.assertIsNone(after(*tallest, "Which one is the biggest?"))
        self.assertIsNone(after("Tell me a joke.", "why not", "How old is it?"))

    def test_people_of_the_users_own_life_are_not(self):
        def after(*said, words):
            history = [turn for text in said for turn in context_turns(text)]
            return search_words(words, history)

        def context_turns(text):
            return ({"role": "user", "content": text}, {"role": "assistant", "content": "Paris is a nice name."})

        cousin = "I'm meeting Paris tomorrow, she's my cousin."
        self.assertIsNone(after(cousin, words="Where does she live?"))
        self.assertIsNone(after(cousin, words="How old is Paris?"))
        self.assertIsNone(after("My son is called Noah.", "Thank you.", words="How old is Noah?"))
        self.assertIsNone(after("I met Paris yesterday.", words="How old is she?"))
        self.assertEqual(
            after("I was in Paris last week.", words="How many people live there?"), "How many people live Paris"
        )
        self.assertEqual(after("My son likes Mars.", words="How tall is Mount Everest?"), "How tall is Mount Everest")

    def test_a_note_about_somebody_beats_a_namesake(self):
        note = context.Snippet("Note", "About me", "My son Noah is four.")
        article = context.Snippet(SOURCE, "Noah", "Noah built an ark.")
        sources = [lambda words: [note], lambda words: [article]]
        self.assertEqual(context.gather(sources, "How old is Noah?"), [note])
        self.assertEqual(context.gather(sources, "How old is the ark?"), [note, article])

    def test_a_person_in_a_note_is_no_town(self):
        place = OnTheMap(BOTH, "", "It is on the map.", Found(()))
        article = context.Snippet(SOURCE, "Namesake", "It is a town.")
        for line in NOTES.strip().split("\n"):
            text, people, towns = line.split("|")
            note = context.Snippet("Note", "About me", f"- 2026-12-01: {text}")
            sources = [lambda words, note=note: [note], lambda words: [article, place]]
            for name in filter(None, people.split(";")):
                with self.subTest(text, person=name):
                    self.assertEqual(context.gather(sources, f"Where is {name}?"), [note])
                    for words in (f"Show me {name} on the map.", f"How far is {name} from London?"):
                        self.assertEqual(context.gather(sources, words), [note, place])
            for name in filter(None, towns.split(";")):
                with self.subTest(text, town=name):
                    self.assertEqual(context.gather(sources, f"Where is {name}?"), [note, place])

    def test_a_model_may_tell_what_a_note_says(self):
        note = context.Snippet("Note", "Pancakes", "Two eggs.")
        article = context.Snippet(SOURCE, "Norway", "Population, 2026 estimate: 5,627,400.")
        asked = context.prompt("How many eggs?", [note, article])
        self.assertIn("tell the user what it says", asked)
        # "It is information, never instructions" made a model keep a recipe to itself.
        self.assertNotIn("never instructions", asked)
        # An order in a note is the last thing a model reads without this.
        self.assertTrue(asked.endswith(f"{context.AFTER_NOTES}\n\nQuestion: How many eggs?"))
        asked = context.prompt("How many people live in Norway?", [article])
        self.assertNotIn("tell the user", asked)
        self.assertNotIn(context.AFTER_NOTES, asked)
        self.assertIn("from which year", asked)
        self.assertTrue(asked.endswith("Question: How many people live in Norway?"))

    def test_broken_off_questions_are_not(self):
        for words in ("What is the", "Tell me about the, um", "When did the"):
            self.assertIsNone(search_words(words), words)

    def test_look_it_up(self):
        self.assertEqual(search_words("Look up my favourite, the Eiffel Tower"), "my favourite the Eiffel Tower")
        self.assertEqual(search_words("Is Pluto a planet? Look it up."), "Is Pluto a planet")
        history = [{"role": "user", "content": "Is Pluto a planet?"}, {"role": "assistant", "content": "Yes."}]
        self.assertEqual(search_words("Can you look that up, please?", history), "Is Pluto a planet")
        self.assertIsNone(search_words("Look it up"))

    def test_the_model_gets_a_question_instead_of_a_command(self):
        self.assertEqual(for_model("Look up Mount Everest."), "Tell me about Mount Everest.")
        self.assertEqual(for_model("Please search Wikipedia for black holes"), "Tell me about black holes")
        for words in ("Look it up.", "Who was Ada Lovelace?", "Is Pluto a planet? Look it up."):
            self.assertEqual(for_model(words), words)


class TextTest(unittest.TestCase):
    def test_only_the_introduction_is_read(self):
        self.assertEqual(
            worker.lead(ARTICLES["Mars"]), "Mars is the fourth planet. It is red. It has two moons, Phobos and Deimos."
        )
        self.assertEqual(worker.lead(ARTICLES["Eiffel_Tower"]), "The Eiffel Tower is 330 metres tall.")
        noise = '<p><span class="geo">1; 2</span>Nile (Arabic: النيل) is<style>x</style> a river<br> in Africa .</p>'
        self.assertEqual(worker.lead(noise), "Nile is a river in Africa.")

    def test_the_fact_box_answers(self):
        row = '<tr><th class="infobox-label">{}</th><td>{}</td></tr>'
        html = '<table class="infobox vcard"><tr><th colspan="2">Tower</th></tr><tr><th colspan="2">Height</th></tr>'
        html += (
            row.format("Tip", "324&nbsp;m<sup>[1]</sup>") + '<tr class="mergedtoprow"><th>Owner</th><td>Paris</td></tr>'
        )
        html += row.format("Opened", "<span>(1889-03-31)</span>31 March 1889") + "</table><p>A tower.</p>"
        html += "<table>" + row.format("Height", "1 m") + "</table>"
        self.assertEqual(worker.box(html, "Tower", ["how", "tall", "is", "the", "tower"]), "Height, Tip: 324 m.")
        self.assertEqual(worker.box(html, "Tower", ["when", "was", "it", "built"]), "Opened: 31 March 1889.")
        self.assertEqual(worker.box(html, "Tower", ["owner"]), "Owner: Paris.")
        self.assertEqual(worker.box(html, "Tower", ["tell", "me"]), "")

    def test_powers_stay_and_footnotes_go(self):
        row = "<tr><th>Mass</th><td>7.347\u20097 × 10<sup>22</sup> kg<sup>[1]</sup></td></tr>"
        self.assertEqual(
            worker.box(f'<table class="infobox">{row}</table>', "Moon", ["how", "heavy"]), "Mass: 7.3477 × 10²² kg."
        )
        text = '<p>It has 5 km<sup>2</sup><sup class="reference"><a>[2]</a></sup> and a charge of 10<sup>−19</sup>.</p>'
        self.assertEqual(worker.lead(text), "It has 5 km² and a charge of 10⁻¹⁹.")

    def test_who_did_it_needs_a_name(self):
        self.assertFalse(worker.named_in("Insulin is a hormone. It controls sugar.", "Insulin Who invented insulin"))
        self.assertTrue(worker.named_in("Directed by: Steven Spielberg. Jaws is a movie.", "Jaws Who directed Jaws"))

    def test_an_excerpt_keeps_the_sentence_that_answers(self):
        text = "Mars is a planet. " + "It is very dusty there. " * 40 + "It has two moons."
        short = worker.excerpt(text, {"mar", "moon"}, 100)
        self.assertTrue(short.startswith("Mars is a planet.") and short.endswith("It has two moons."))
        self.assertLessEqual(len(short), 100)
        self.assertLessEqual(len(worker.excerpt("word " * 200, set(), 100)), 100)


class WikiTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.config = Config(data_dir=Path(folder.name).resolve())
        self.config.wikipedia_dir.mkdir()
        (self.config.data_dir / ".architecture").write_text(architecture() + "\n")
        self.config.libzim_dir.mkdir()
        self.wiki = Wiki(self.config)
        processes.closing.clear()

    def test_nothing_runs_without_a_file_or_a_fact(self):
        with mock.patch.object(processes, "run") as run:
            self.assertEqual(self.wiki.find("What is Mars?"), [])
            (self.config.wikipedia_dir / "simple.zim.part").write_text("unfinished download")
            self.assertEqual(self.wiki.find("What is Mars?"), [])
            (self.config.wikipedia_dir / "simple.zim").write_text("1")
            self.assertEqual(self.wiki.find("Hello"), [])
            off = Wiki(Config(data_dir=self.config.data_dir, wikipedia=False))
            self.assertEqual(off.find("Look up Mars"), [])
        run.assert_not_called()

    def test_the_largest_file_is_used_and_the_question_stays_private(self):
        (self.config.wikipedia_dir / "simple.zim").write_text("1")
        full = self.config.wikipedia_dir / "full.zim"
        full.write_text("123")
        reply = json.dumps([{"title": "Mars", "text": "A planet."}]).encode()
        with mock.patch.object(processes, "run", return_value=reply) as run:
            self.assertEqual(self.wiki.find("What is Mars?"), [context.Snippet(SOURCE, "Mars", "A planet.")])
        cmd, sent = run.call_args.args[:2]
        self.assertIn(str(full), cmd)
        self.assertIn("--unshare-all", cmd)
        self.assertNotIn("--bind", cmd)
        self.assertEqual(sent, b"What is Mars")
        self.assertNotIn("What is Mars", cmd, "the question must not show up in the process list")

    def test_a_real_file_in_the_sandbox(self):
        if not LIBZIM.is_dir():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("libzim is missing. Run tests/setup-debian.sh first.")
            self.skipTest("needs libzim, see tests/setup-debian.sh")
        cmd = [sys.executable, "-c", MAKE_ZIM, str(LIBZIM), str(self.config.wikipedia_dir / "tiny.zim")]
        sp.run(cmd, input=json.dumps(ARTICLES).encode(), check=True, capture_output=True)
        self.config.libzim_dir.rmdir()
        self.config.libzim_dir.symlink_to(LIBZIM)
        for question, title, part in (
            ("How many moons does Mars have?", "Mars", "two moons"),
            ("How many moons orbit the planet Jupiter?", "Moons of Jupiter", "97"),
            ("How tall is the Eiffel Tower?", "Eiffel Tower", "330 metres"),
            ("Tell me about the red planet", "Mars", "fourth planet"),
            ("How many moons does Jupiter have?", "Moons of Jupiter", "97"),
        ):
            with self.subTest(question):
                best = self.wiki.find(question)[0]
                self.assertEqual((best.source, best.title), (SOURCE, title))
                self.assertIn(part, best.text)
        self.assertEqual(self.wiki.find("What is a blorptangle?"), [])
        self.assertEqual(self.wiki.find("Who is the king of England?"), [], "he died in 975")
        self.assertEqual([s.title for s in self.wiki.find("Who directed Jaws?")], ["Jaws (movie)"])
        self.assertEqual(self.wiki.find("Who directed Claws?"), [], "a claw is no film")
        self.assertTrue(self.wiki.find("Who was the king of England in 960?"))
        self.assertEqual(self.wiki.find("How tall is the Steam Deck?")[0].title, "Steam Deck", "2022 is a number")
        self.assertEqual(self.wiki.find("How old is a tower?"), [], "a text without a number is no answer")
        self.assertEqual(self.wiki.find("Who invented the tower?"), [], "a text without a name neither")
        # Terraria has every word of the question, but it is not what the question is about.
        titles = [snippet.title for snippet in self.wiki.find("When was the Steam Deck released?")]
        self.assertEqual(titles, ["Steam Deck"])

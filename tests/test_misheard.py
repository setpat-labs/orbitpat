"""Requests for a map with a place that was heard wrong, and what the user says to put it right.

Both recognisers of the app wrote every sentence in HEARD, SAID and ORDINARY like this. The towns are from GeoNames
(https://www.geonames.org, CC BY 4.0).
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import follow, misheard, places, safety
from orbitpat.config import Config
from orbitpat.context import Snippet
from orbitpat.corrections import sound
from orbitpat.places import Atlas
from orbitpat.transcript import Turn, pair

from .test_places import SHAPES, map_file

TOWNS = """
austin|Austin|US|Texas|30.2672|-97.7431|974447|
berlin|Berlin|DE|State of Berlin|52.5244|13.4105|3426354|c
chino hills|Chino Hills|US|California|33.9938|-117.7589|78822|
beckum|Beckum|DE|North Rhine-Westphalia|51.7557|8.0408|37280|
burnie|Burnie|AU|Tasmania|-41.0558|145.9038|20417|
callao|Callao|PE|Callao|-12.0522|-77.1392|813264|
cali|Cali|CO|Valle del Cauca Department|3.4305|-76.5199|2392877|
carmen|Ciudad del Carmen|MX|Campeche|18.6459|-91.8299|191238|?
carmen|El Carmen de Bolívar|CO|Bolívar|9.7174|-75.1202|47957|?
chennai|Chennai|IN|Tamil Nadu|13.0878|80.2785|4681087|
christchurch|Christchurch|NZ|Canterbury|-43.5333|172.6333|419200|
columbia|Columbia|US|South Carolina|34.0007|-81.0348|142416|
utrecht|Utrecht|NL|Utrecht|52.0908|5.1222|290529|
graz|Graz|AT|Styria|47.0673|15.4420|303270|
kars|Kars|TR|Kars Province|40.5983|43.0855|96915|
laon|Laon|FR|Hauts-de-France|49.5631|3.6271|28688|
lyon|Lyon|FR|Auvergne-Rhône-Alpes|45.7491|4.8479|520774|
mataram|Mataram|ID|West Nusa Tenggara|-8.5833|116.1167|441147|
meru|Meru|KE|Meru County|0.0463|37.6559|240900|
new york|New York|US|New York|40.7143|-74.0060|8804190|
nice|Nice|FR|Provence-Alpes-Côte d'Azur|43.7031|7.2661|342669|
nuh|Nūh|IN|Haryana|28.1071|77.0011|16260|
paris|Paris|FR|Île-de-France|48.8534|2.3488|2138551|c
porto|Porto|PT|Porto|41.1485|-8.6110|252687|
reading|Reading|US|Massachusetts|42.5256|-71.0953|24747|?
seymour|Seymour|US|Indiana|38.9592|-85.8903|19750|
springfield|Springfield|US|Missouri|37.2153|-93.2982|170188|
springfield|Springfield|US|Massachusetts|42.1015|-72.5898|155929|
split|Split|HR|Split-Dalmatia|43.5089|16.4392|149830|
vicar|Vícar|ES|Andalusia|36.8316|-2.6427|22853|?
vienna|Vienna|AT|Vienna|48.2085|16.3721|1691468|c
vigo|Vigo|ES|Galicia|42.2328|-8.7226|293642|
york|York|GB|England|53.9576|-1.0827|153717|
"""
OTHERS = {
    "AT": "Austria",
    "CN": "China",
    "CO": "Colombia",
    "DK": "Denmark",
    "HR": "Croatia",
    "NL": "the Netherlands",
    "ID": "Indonesia",
    "IN": "India",
    "KE": "Kenya",
    "MX": "Mexico",
    "PE": "Peru",
}
OTHERS |= {"GH": "Ghana", "QA": "Qatar", "TN": "Tunisia", "TR": "Turkey"}
SHAPES = SHAPES | {"others": SHAPES["others"] | OTHERS}
FILE = "\n".join([json.dumps(SHAPES), *TOWNS.strip().replace("|", "\t").split("\n"), "end", ""])

VIGO = "Vigo is in Spain, in Galicia."
HEARD = {
    "Can show me Vigo Spen?": VIGO,
    "Show me a map of Vigo and Spain.": "Do you mean Vigo in Spain?",
    "Show me a map of Vico, Spain.": "Do you mean Vigo in Spain?",
    "Can you show me Vico Spain?": "Do you mean Vigo in Spain?",
    "Can you show me Carly, Columbia?": "Do you mean Cali in Colombia?",
    "Can you show me Chris Church, New Zealand?": "Do you mean Christchurch in New Zealand?",
    "Can you show me grass, Austria?": "Do you mean Graz in Austria?",
    "Can you show me a map of Utret in the Netherlands?": "Do you mean Utrecht in the Netherlands?",
    "Show me a map of Lion France.": "Do you mean Lyon in France?",
    "Show me a map of Mataram in Donizier.": "Do you mean Mataram in Indonesia?",
    "Show me a map of Split Crater.": "Do you mean Split in Croatia?",
    # Two mistakes that make another town. It is not the best known one of that name, so Orbit asks.
    "Show me Carmen, Columbia on the map.": "Do you mean El Carmen de Bolívar in Colombia?",
    "Can you show me RS Denmark?": f"I can't find RS Denmark on my map. {places.NO_PLACE}",
}
ASKED = {
    "Can you show me Vigo, Spain?": VIGO,
    "Show me Berlin.": "Berlin is in Germany, in State of Berlin.",
    "Now show me Portugal, please.": "Portugal is in Southern Europe.",
    "Show me a map of Austin, Taxes.": "Austin is in the United States, in Texas.",
    # A country that is one, but without that town.
    "Show me a map of Vienna, Australia.": "Do you mean Vienna in Austria?",
    "Show me a map of Paris Metro.": "Do you mean Paris in France?",
}
ORDINARY = """
Can you show me how to tie a tie?|Show me a joke.|Show me a recipe for pancakes.|Can you show me how it works?
Show me the way.|Can you show me my notes?|Can you show me the time?|Show me something funny.|I'm in Vigo, Spain.
Can you show me a picture of a cat?|Can you show me how to say hello in Spanish?|Show me a list of planets.
Can you show me Hamlet's best line?|Show me a poem about Paris.|Can you show me how to cook rice?
Show me Paris Hilton.|Show me Reading.|Show me Hogwarts.|Show me cars in Turkey.|Show me a song from Spain.
Show me Christmas in Germany.|Show me the flag of France.|Show me the capital of Columbia.|Show me Leo of France.
Where is Vico, Spain?|Show me Marie Curie.|Show me Katy Perry.
"""
# What was asked before, and what is said now: the request that it stands for.
FALSE = "I cannot show you a map, but Vigo Spen is a small village near Hamburg."
SAID = {
    ("Can you show me V Eagle, Sping?", "No, I'm in Vigo, Spain."): "Show me a map of Vigo, Spain.",
    ("Can you show me Vico Spain?", "Now I'm in Vico Spain"): "Show me a map of Vico Spain.",
    ("Can you show me Carly, Columbia?", "No, I said Columbia."): "Show me a map of Carly, Columbia.",
    ("Can you show me V Eagle, Sping?", "Nay, I'm in Vigo, Spain."): "Show me a map of Vigo, Spain.",
    ("Can you show me RS Denmark?", "No, I met Vigo in Spain."): "Show me a map of Vigo in Spain.",
    ("Show me a map of Mataram in Donizier.", "No, I said Indonesia."): "Show me a map of Mataram, Indonesia.",
    ("Can you show me split creature?", "No, I meant split in Croatia."): "Show me a map of split in Croatia.",
    ("Can you show me RS Denmark?", "No, I mean R S Denmark."): "Show me a map of R S Denmark.",
    ("Show me a map of Hogwarts.", "Vigo, Spain."): "Show me a map of Vigo, Spain.",
    ("Show me a map of Hogwarts.", "No, I said show me Vigo."): "Show me Vigo.",
    ("Show me a map of Vico, Spain.", "Yes, please."): "Show me a map of Vigo, Spain.",
    ("Where is Paris, Canada on the map?", "Yes."): "Show me a map of Paris, France.",
    ("Show me a map of Utret, the Netherlands.", "Yes."): "Show me a map of Utrecht, the Netherlands.",
    ("Show me a map of Vico, Spain.", "No, I mean Porto."): "Show me a map of Porto.",
    ("Show me a map of Vigo, Spain.", "No, I meant Porto."): "Show me a map of Porto.",
    # After a map, a "No" is enough. A country is that country, unless it has the same town too.
    ("Show me Porto.", "No, Berlin."): "Show me a map of Berlin.",
    ("Show me a map of Vigo, Spain.", "Now, Berlin."): "Show me a map of Berlin.",
    ("Show me a map of France.", "No, I meant Portugal."): "Show me a map of Portugal.",
    ("Show me a map of Porto, Portugal.", "No, France."): "Show me a map of France.",
    ("Show me Paris.", "No, France."): "Show me a map of France.",
    ("Show me a map of Carmen, Mexico.", "No, Colombia."): "Show me a map of Carmen, Colombia.",
    ("Show me a map of Hogwarts.", "Nuh, India."): "Show me a map of Nuh, India.",
    # The first word of a name is no "No".
    ("Show me a map of Vico, Spain.", "New York."): "Show me a map of New York.",
    ("Show me a map of Hogwarts.", "No, New York."): "Show me a map of New York.",
    ("Show me a map of Hogwarts.", "Chino Hills."): "Show me a map of Chino Hills.",
    ("Show me a map of Vico, Spain.", "Chennai."): "Show me a map of Chennai.",  # Not China.
    ("Show me a map of Hogwarts.", "Now, I mean New York."): "Show me a map of New York.",
    # A request that Orbit did not take for one about a place: the town and its country are said, or nearly the same.
    ("Show me a joke.", "I meant Paris in France."): "Show me a map of Paris in France.",
    ("Can you show me grouts in Austria?", "No, I meant grass in Austria."): "Show me a map of grass in Austria.",
    ("Show me a map of Hogwarts.", "No, I meant grass in Austria."): "Show me a map of grass in Austria.",
    # Without a town there is nothing to show. The whole country would be a wrong map.
    ("Can you show me RS Denmark?", "No, I said Denmark."): "Show me a map of RS Denmark.",
}
STATEMENTS = (
    ("What is the capital of China?", "I'm in Vigo, Spain."),
    ("Show me a joke.", "No, I'm in Vigo, Spain."),
    ("Show me how to cook rice.", "I'm in Berlin."),
    ("Show me Hogwarts.", "I'm in Berlin."),
    ("Show me a map of Vigo, Spain.", "I'm in Vigo, Spain."),
    ("Show me a map of Vigo, Spain.", "No, I'm in Berlin."),
    ("Show me a map of Hogwarts.", "I live in Vigo, Spain."),
    ("Show me a map of Hogwarts.", "Nice."),
    ("Show me a map of Hogwarts.", "Thanks."),
    ("Show me a map of Hogwarts.", "No, I said Help."),
    ("Show me a map of Hogwarts.", "No, I mean call an ambulance in Spain."),
    ("Show me a map of Hogwarts.", "No, I mean Heart Attack."),
    ("Show me a map of Vico, Spain.", "No."),
    ("Show me the flag of France.", "No, I meant Portugal."),
    ("Show me a map of Hogwarts.", "What is the capital of Spain?"),
    ("Show me a map of Hogwarts.", "No, I'm in Pain."),
    # After a map that was shown, only another map takes its place.
    ("Show me a map of Vigo, Spain.", "No, I said what is the capital of Spain?"),
    ("Show me a map of Vigo, Spain.", "I mean, I was born in Spain."),
    ("Show me a map of Vigo, Spain.", "I meant the food in Spain."),
    ("Show me a map of Vigo, Spain.", "I meant Flamenco."),
    ("Show me a map of Vigo, Spain.", "I said show me hotels in Spain."),
    ("Show me a map of Porto, Portugal.", "No, Texas."),
    ("Show me a map of Porto, Portugal.", "No, I meant Texas."),
    ("Show me a map of Porto, Portugal.", "No, enough."),  # It sounds like Ghana.
    ("Show me a map of Porto, Portugal.", "No, Porto."),
    ("Show me Porto.", "No, I meant Porto."),
    ("Show me a map of Vigo, Spain.", "Oh, Porto!"),
    ("Show me a map of Vigo, Spain.", "Yes, Porto."),
    ("Show me a map of Vigo, Spain.", "No, thanks."),
    ("Show me a map of Vigo, Spain.", "No, nice."),
    ("Show me a map of Vigo, Spain.", "No, Porto is too far."),
    ("Show me a map of Vigo, Spain.", "No, Vico, Spain."),
    ("Show me a map of Vigo, Spain.", "Nuh, India."),
    ("Show me a map of Hogwarts.", "I mean, I'm in Porto."),
    ("Show me a map of Hogwarts.", "Yes, Vigo."),
    # "Yes" to the question, and something else.
    ("Show me a map of Vico, Spain.", "Yes, I was in Vigo last year."),
    ("Show me a map of Vico, Spain.", "Oh yes, I'm in Vigo."),
    ("Show me a map of Vico, Spain.", "Yes, but what is the weather like in Spain?"),
    ("Show me a map of Vico, Spain.", "Thank you."),
    ("Show me a map of Vico, Spain.", "Yes, Vigo was full of people in Spain."),
    ("Can you show me grass, Austria?", "Yes, Graz is too far."),
    # Without one, the words before the country have to be nearly a town in it.
    ("Show me a map of Hogwarts.", "I mean, I was born in Spain."),
    ("Show me a map of Hogwarts.", "I said I need help in Spain."),
    ("Show me a map of Hogwarts.", "I meant food in Austria."),
    ("Show me a map of Hogwarts.", "I meant nice places in Austria."),
    ("Show me a map of Vico, Spain.", "No, I said what is the capital of Spain?"),
    # "I meant" goes on about a recipe or a joke much more often than about a map.
    ("Show me how to make coffee.", "I meant the way they make it in Turkey."),
    ("Show me a recipe for chicken and rice.", "No, I said turkey."),
    ("Show me how to cook rice.", "No, I meant rice in Germany."),
    ("Show me a joke.", "I meant a joke about Spain."),
    ("Show me a joke.", "No, I said show me Vigo."),
    ("Show me typical food in Mexico.", "No, I meant Indonesia."),
    ("Show me a list of rivers in France.", "No, I said Spain."),
    ("Show me how to say good night.", "I mean in Germany."),
    ("Show me some songs.", "I meant songs from Austria."),
    ("Show me how to cook rice.", "I meant grass, Austria."),
    ("Can you show me V Eagle, Sping?", "I'm in Berlin."),
    ("Show me Taylor Swift.", "No, I'm in Berlin."),
    ("Show me Italian Food.", "I meant Pizza in Austria."),
)


class MisheardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        map_file(Path(folder.name), FILE)
        self.atlas = Atlas(Config(data_dir=Path(folder.name)))

    def turn(self, words, answer=None):
        found = self.atlas.find(words)
        turn = Turn(words, "Hermes", answer=answer or found and found.answer or FALSE)
        turn.lookup = found if found and found.places else None
        return turn

    def test_a_misheard_place_is_shown_only_when_one_country_fits(self):
        for words, answer in (HEARD | ASKED).items():
            with self.subTest(words):
                found = self.atlas.find(words)
                self.assertEqual(found.answer, answer)
                self.assertEqual(bool(found.places), not answer.endswith("?"))

    def test_ordinary_sentences_want_no_map(self):
        for words in ORDINARY.strip().replace("\n", "|").split("|"):
            with self.subTest(words):
                self.assertIsNone(self.atlas.find(words))
                self.assertEqual(self.atlas.not_there(words), "")

    def test_a_request_for_a_map_never_reaches_a_model(self):
        for words in ("temporary, then lend", "beaches in Portugal", "bread in Austria", "my house"):
            with self.subTest(words):
                self.assertIsNone(self.atlas.find(f"Show me a map of {words}."))
                self.assertIn("Which place", self.atlas.not_there(f"Show me a map of {words}."))
        note = [Snippet("Note", "Home", "My house is in Vigo.")]
        self.assertEqual(self.atlas.not_there("Show me a map of my house.", note), "")
        nothing = Atlas(Config(data_dir=self.atlas.file.parent))
        self.assertEqual(nothing.not_there("Show me a map of the stars."), places.UNAVAILABLE)

    def test_a_correction_asks_again_with_the_right_place(self):
        for (before, said), request in SAID.items():
            for answer in (None, FALSE):  # The model's false sentence can stand in the talk already.
                if answer and said.startswith("Yes"):
                    continue
                with self.subTest(before, said=said, answer=answer):
                    self.assertEqual(follow.repaired(self.turn(before, answer), said, self.atlas), request)

    def test_a_correction_names_the_first_of_two_shown_towns(self):
        # "Springfield" shows two towns. Naming the first one must select it, not be
        # skipped as if the whole map already showed it.
        turn = self.turn("Show me a map of Springfield.")
        self.assertEqual([p.region for p in turn.lookup.places], ["Missouri", "Massachusetts"])
        for said in ("No, I meant Missouri.", "No, Missouri.", "I said Missouri."):
            with self.subTest(said):
                self.assertEqual(follow.repaired(turn, said, self.atlas), "Show me a map of Springfield, Missouri.")
        # The second town still works.
        self.assertEqual(
            follow.repaired(turn, "No, I meant Massachusetts.", self.atlas),
            "Show me a map of Springfield, Massachusetts.",
        )

    def test_a_yes_can_repeat_the_question_or_name_another_place(self):
        vigo, cali = "Show me a map of Vico, Spain.", "Can you show me Carly, Columbia?"
        for before, replies, place in (
            (
                vigo,
                "Yes, Vigo.|Yes, Vigo, Spain.|Yes, Spain.|Yes, that one.|Yes, thank you.|Oh yes.|Okay.",
                "Vigo, Spain",
            ),
            (vigo, "Yes, Vico.|Yes, Vico in Spain.", "Vigo, Spain"),  # Heard wrong again.
            (cali, "Yes, Carly.|Yes, Columbia.", "Cali, Colombia"),
            ("Can you show me grass, Austria?", "Yes, grass in Austria.", "Graz, Austria"),
            (vigo, "Yes, Porto.", "Porto"),
        ):
            for said in replies.split("|"):
                with self.subTest(before, said=said):
                    self.assertEqual(follow.repaired(self.turn(before), said, self.atlas), f"Show me a map of {place}.")

    def test_the_answer_to_a_question_of_orbit(self):
        other = self.turn("No.", follow.OTHER)
        for said, request in (
            ("Vigo.", "Show me a map of Vigo."),
            ("France.", "Show me a map of France."),
            ("The United States.", "Show me a map of The United States."),  # Not Seymour.
            ("Thanks.", None),
            ("Never mind.", None),
        ):
            self.assertEqual(follow.repaired(other, said, self.atlas), request, said)
        # follow.py waits for this town itself, and still knows what is north of what.
        which = self.turn("Show me a map of Vico, north of Paris.", f"I can't identify it. {places.CLARIFY}")
        for said, request in (("Vigo.", None), ("No, I meant Porto.", "Show me a map of Porto.")):
            self.assertEqual(follow.repaired(which, said, self.atlas), request, said)

    def test_anything_else_stays_a_statement(self):
        for before, said in STATEMENTS:
            with self.subTest(before, said=said):
                self.assertIsNone(follow.repaired(self.turn(before), said, self.atlas))

    def test_another_country_gets_no_odd_town(self):
        prior = follow.recent(pair("Show me a map of Vico, Spain.", "Do you mean Vigo in Spain?"))
        turn = self.turn("Show me a map of Vico, Spain.")
        no = ("No.", "Nope.", "No, thanks.", "No, not that one.", "No, that's not right.")
        for said in ("Germany.", "New Zealand.", "No, I mean Germany.", "Yes, Germany.", *no):
            with self.subTest(said):
                self.assertIsNone(follow.repaired(turn, said, self.atlas))
                self.assertEqual(follow.explain(said, prior, self.atlas, once=False), follow.OTHER)
        for said in ("Thanks.", "Yes, I'm in Germany.", "No, I live in Vigo."):
            self.assertEqual(follow.explain(said, prior, self.atlas, once=False), "", said)

    def test_a_turn_with_oil_or_a_fixed_answer_stays(self):
        said, request = "No, I meant Vigo, Spain.", "Show me a map of Vigo, Spain."
        for before, answer, expected in (
            ("Show me how to make chips.", "Peel the potatoes.", request),
            ("Show me how to cool hot oil in a pan.", "Let it stand.", None),
            ("Show me how to make chips.", "Put them into hot oil.", None),  # Only the answer names it.
            ("Show me a map of Hogwarts.", FALSE, request),
            ("Show me a map of Hogwarts.", safety.ANSWERS["medicine"], None),
        ):
            with self.subTest(before, answer=answer):
                self.assertEqual(follow.repaired(self.turn(before, answer), said, self.atlas), expected)

    def test_no_name_loses_a_part(self):
        for name in ("New York", "Nha Trang", "Nnewi, Nigeria", "Nis, Serbia", "Moreno Valley", "Kuwait City", "Wells"):
            for said in (name, f"No, {name}", f"Nay, {name}", f"No. No, {name}", f"Oh no, {name}"):
                self.assertEqual(misheard.without_no(said), name)

    def test_names_that_only_rhyme_are_not_alike(self):
        self.assertEqual(misheard.near(sound("Vigo"), sound("Riga")), 0)
        self.assertGreater(misheard.near(sound("Vigo"), sound("Figo")), misheard.WORDS)

    def test_a_very_long_name_is_not_looked_for(self):
        name = "Vico Spen " * 200
        self.assertTrue(self.atlas.load())
        with mock.patch.object(misheard, "distance", side_effect=AssertionError("compared")):
            self.assertIsNone(misheard.guess(self.atlas, name))
            self.assertFalse(misheard.is_land(self.atlas, name))
            for before in ("Show me a map of Hogwarts.", "Show me a joke."):
                self.assertIsNone(follow.repaired(self.turn(before, FALSE), f"I meant {name}", self.atlas))

    def test_a_model_is_loaded_ahead_unless_a_name_is_asked_for(self):
        for words, code in (("Show me Berlin.", True), ("Show me a poem about Paris.", False)):
            self.assertEqual(follow.local(words, follow.recent(())), code, words)

    def test_a_saved_map_was_shown(self):
        turn = self.turn("Show me a map of Vigo, Spain.")
        turn.lookup, turn.found = None, "map (GeoNames CC BY 4.0, Natural Earth)"
        for said, request in (
            ("No, I'm in Berlin.", None),
            ("I meant Flamenco.", None),
            ("No, Berlin.", "Show me a map of Berlin."),
        ):
            self.assertEqual(follow.repaired(turn, said, self.atlas), request, said)


if __name__ == "__main__":
    unittest.main()

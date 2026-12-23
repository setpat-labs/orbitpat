"""Follow-up questions about the place on the map, and more ways to ask for a map.

The sentences were written before the rules. FOLLOW has to be understood, ORDINARY has to be left alone.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import context, follow, safety
from orbitpat.config import Config
from orbitpat.places import Atlas
from orbitpat.transcript import Turn, pair

from .test_places import SHAPES, map_file

TOWNS = """
barcelona|Barcelona|ES|Catalonia|41.3888|2.1590|1686208|
berlin|Berlin|DE||52.5244|13.4105|3426354|c
bergen|Bergen|NO|Vestland|60.3930|5.3242|291940|
boston|Boston|US|Massachusetts|42.3584|-71.0598|653833|
cambridge|Cambridge|GB|England|52.2000|0.1167|145674|
cambridge|Cambridge|US|Massachusetts|42.3751|-71.1056|118403|
florence|Florence|IT|Tuscany|43.7793|11.2463|349296|
florida|Florida|US|Elsewhere|21.5246|-78.2258|63007|!
jupiter|Jupiter|US|Florida|26.9342|-80.0942|62707|?
kansas city|Kansas City|US|Missouri|39.0997|-94.5786|475378|
kansas city|Kansas City|US|Kansas|39.1142|-94.6275|152933|
lisbon|Lisbon|PT|Lisbon|38.7251|-9.1498|517802|c
madrid|Madrid|ES|Madrid|40.4165|-3.7026|3255944|c
oslo|Oslo|NO|Oslo|59.9127|10.7461|709037|c
paris|Paris|FR|Île-de-France|48.8534|2.3488|2138551|c
paris|Paris|US|Texas|33.6609|-95.5555|24782|
porto|Porto|PT|Porto|41.1496|-8.6110|249633|
portugal|Portugal|US|Elsewhere|40|-80|20000|
reading|Reading|GB|England|51.4562|-0.9711|318014|?
sarajevo|Sarajevo|BA||43.8486|18.3564|696731|c
simferopol|Simferopol|||44.9572|34.1108|336460|
singapore|Singapore|SG||1.2897|103.8501|5638700|c
singapore|Singapore|US|Elsewhere|41|-80|20000|
springfield|Springfield|US|Missouri|37.2153|-93.2982|170188|
springfield|Springfield|US|Massachusetts|42.1015|-72.5898|155929|
springfield|Springfield|US|Illinois|39.8017|-89.6437|114394|
sydney|Sydney|AU|New South Wales|-33.8679|151.2073|5557233|
"""
OTHERS = SHAPES["others"] | {"NO": "Norway", "BA": "Bosnia and Herzegovina"}
COUNTRIES = [*SHAPES["countries"], ["RU", ["", "Russia"], "", [[0]]], ["SY", ["", "Syria"], "", [[0]]]]
FILE = "\n".join(
    [
        json.dumps(SHAPES | {"others": OTHERS, "countries": COUNTRIES}),
        *TOWNS.strip().replace("|", "\t").split("\n"),
        "end",
        "",
    ]
)
NOTES = ["My brother lives in Lisbon.", "My sister lives in Porto, in the north.", "My car is in garage B."]

# What was asked before > what is said now = the question that it stands for.
FOLLOW = """
Where are Lisbon and Madrid on the map? > Can you show me the map again? = Show me a map of Lisbon and Madrid.
Where are Lisbon and Madrid on the map? > How far apart are they? = How far is Lisbon from Madrid?
Where is Lisbon? > Can you please show me the map again? = Show me a map of Lisbon.
Show me a map of Lisbon. > Please show me the map again. = Show me a map of Lisbon.
Show me Lisbon on the map. > Can you show me the map again, please? = Show me Lisbon on the map.
How far apart are Lisbon and Madrid? > Can you show me the map again? = How far apart are Lisbon and Madrid?
How far is Lisbon from Madrid? > Can you find out where it is? = Show me a map of Lisbon.
Show me a map of Lisbon and Madrid. > Can you show me the map again? = Show me a map of Lisbon and Madrid.
How far is Lisbon from Madrid? > Can you show me a map? = How far is Lisbon from Madrid?
Show me a map of Porto Portugal. > Can you > Can you find out where it is? = Show me a map of Porto.
Show me a map of Porto Portugal and give me context about the city. > Can you show me a map? = Show me a map of Porto.
Show me a map of Porto, Portugal. > Can you find out where it is? = Show me a map of Porto.
Show me Lisbon on the map. > And how far is it from Madrid? = How far is Lisbon from Madrid?
Show me Lisbon on the map. > How far is it to Madrid? = How far is Lisbon from Madrid?
Show me Lisbon on the map. > How far is that from Porto? = How far is Lisbon from Porto?
Show me Lisbon on the map. > How far is Madrid from there? = How far is Madrid from Lisbon?
Show me Lisbon on the map. > And how far is it from there to Madrid? = How far is it from Lisbon to Madrid?
Show me Lisbon on the map. > How many miles is it from there to Madrid? = How many miles is it from Lisbon to Madrid?
Where is Lisbon? > And how far away is it from Madrid in miles? = How far is Lisbon from Madrid in miles?
Where is Lisbon? > Can you show it on the map? = Show me Lisbon on the map.
Where is Lisbon? > Show me that on the map, please. = Show me Lisbon on the map.
Where is Lisbon? > Can you show it to me on a map? = Show me Lisbon on the map.
Where is Lisbon? > Show me where it is. = Show me where Lisbon is.
Where is Lisbon? > Where is that on the map? = Where is Lisbon on the map?
Where is Lisbon? > And Porto? = Where is Porto?
Where is Paris, Texas? > Show it on the map. = Show me Paris, Texas on the map.
Show me a map of Paris. > Can you show me the map again? = Show me a map of Paris.
Show me a map of Paris, Texas. > How far is it from Porto? = How far is Paris, Texas from Porto?
Where is Portugal? > Can I see it on a map? = Show me Portugal on the map.
Show me Oslo on the map. > And Bergen? = Show me Bergen on the map.
Show me Oslo on the map. > What about Bergen? = Show me Bergen on the map.
Show me Oslo on the map. > How about Bergen? = Show me Bergen on the map.
Show me Oslo on the map. > Now Bergen. = Show me Bergen on the map.
Show me Oslo on the map. > Now show me Bergen. = Show me Bergen on the map.
Show me Oslo on the map. > Can you show me Bergen? = Show me Bergen on the map.
Show me Oslo on the map. > And now Bergen, please. = Show me Bergen on the map.
Show me Oslo on the map. > Thanks. And Bergen? = Show me Bergen on the map.
Show me Oslo on the map. > And Portugal? = Show me Portugal on the map.
Show me a map of Oslo. > And Paris, Texas? = Show me Paris, Texas on the map.
Show me Crimea on the map. > Which country does it belong to? = Show me Crimea on the map.
Show me Crimea on the map. > What country is that in? = Show me Crimea on the map.
Where is Simferopol? > Who does it belong to? = Where is Simferopol?
Where is Simferopol? > Is it part of Russia? = Where is Simferopol?
Where is Simferopol? > Is it in Georgia or Russia? = Where is Simferopol?
Show me Crimea on the map. > What country is it? = Show me Crimea on the map.
Show me Lisbon and Madrid on the map. > How far apart are they? = How far is Lisbon from Madrid?
Where are the Golan Heights? > Do they belong to Syria? = Where are the Golan Heights?
Where does my brother live? > How far is that from Porto? = How far is Lisbon from Porto?
Where does my brother live? > And how far is it from Madrid? = How far is Lisbon from Madrid?
Where does my brother live? > Show me that on the map. = Show me Lisbon on the map.
Where does my brother live? > Where is that? = Where is Lisbon?
Where does my sister live? > How far is it from Lisbon? = How far is Porto from Lisbon?
How far is Porto from Lisbon? > And from Madrid? = How far is Porto from Madrid?
How far is Porto from Lisbon? > And how far is it from Madrid? = How far is Porto from Madrid?
How far is Porto from Lisbon? > Can you show it on the map? = How far is Porto from Lisbon?
How far is it from Porto to Lisbon? > And to Madrid? = How far is it from Porto to Madrid?
Show me Lisbon on the map. > And Porto? > How far is it from Madrid? = How far is Porto from Madrid?
Show me Lisbon on the map. > How far is it from Madrid? > And from Porto? = How far is Lisbon from Porto?
Where does my brother live? > Show me that on the map. > And Oslo? = Show me Oslo on the map.
"""
# What was asked before > what is said now. Today's way stays: notes, Wikipedia, and then a model.
ORDINARY = """
Show me a map of Paris. > How far is it from Porto?|Can you find out where it is?
Where are Lisbon and Madrid on the map? > Can you find out where it is?
How far apart are Lisbon and Madrid? > Can you find out where it is?|How far is it from Porto?
What is the distance between Lisbon and Madrid? > Can you find out where it is?
How far is it from Lisbon to Madrid? > Can you find out where it is?
Show me a map of Lisbon and Madrid. > Can you find out where it is?
Show me Lisbon on the map. > What is my password? > Can you > Can you find out where it is?
Show me Lisbon on the map. > And how tall is it?|How many people live there?|What can I eat there?|Is it big?|And you?
Show me Lisbon on the map. > And then?|And why?|Thanks.|And the weather?|What about dinner?|What about my sister?
Show me Lisbon on the map. > And Marta?|How far is it?|How far is it from here?|How far is it from my house?|And now?
Show me Lisbon on the map. > How far is it from Madrid by car?|How long does it take to get there?|Show me a recipe.
Show me Lisbon on the map. > Show me the way.|Now show me a joke.|Now tell me a joke.|Can you show me how it works?
Show me Lisbon on the map. > Where is it from?|What about Jupiter?|And Florida?|What about Paris Hilton?|What is that?
Show me Lisbon on the map. > When was it founded?|Is it part of Spain?|Which country does it belong to?|Who lives there?
Show me Lisbon on the map. > And in Portugal?|What about Lisbon's airport?|Where is it raining?|Tell me about it.|Porto?
Show me Lisbon on the map. > How far is it from there?|How far is it from Lisbon?|And from Madrid?|And Porto and Oslo?
Show me Lisbon on the map. > What is the weather like there?|I was there.|Is there a train to Madrid?|And how was it?
Show me Crimea on the map. > Who lives there?|Is it warm there?|Is it nice?|Which country is the largest?|Is it big?
How far is Porto from Lisbon? > And Madrid?|How far is Madrid from there?|How far is that?|And by car?
How far is it from Porto to Lisbon? > How far is it from Madrid?|How far is Madrid from it?
How tall is the Eiffel Tower? > How far is it from Madrid?|Show me that on the map.|And Porto?
Show me Lisbon on the map. > How tall is the Eiffel Tower? > How far is it from Madrid?|And Porto?|Show it on the map.
Show me Hogwarts on the map. > How far is it from Madrid?|And Porto?|Show it on the map.
Where is my car? > How far is it from Madrid?|Show me that on the map.|And Porto?
Where does Ana live? > How far is it from Madrid?|Show me that on the map.
Where does my brother live? > And Porto?|And my sister?|Who lives there?|Which country is it in?|Is it cold?
Where do they live? > How far is it from Madrid?|Show me that on the map.|And Oslo?
My daughter Florence is ill. > Show me Paris on the map. > And Florence?|Show me Florence.
"""
ALONE = """
And Bergen?|How far is it from Madrid?|Show me that on the map.|Show it on the map.
Which country does it belong to?|Where is that?|And from Madrid?|Show me a recipe.|Show me a map.|Do you have a map?
Can I see Paris?|Can I see you?|Let me see.|Show me a picture of Paris.|Show me a map of my house.
Show me a map of the stars.|Show me salt and pepper on the map.
Show me bread and butter on the map.|Show me the way to Lisbon on the map.|Show me a photo of the map.
What is a map of Paris?
Who drew the first map of Portugal?|Can I see the menu?
Put Lisbon on my list.
"""
# More ways to ask for a map.
ASKED = {
    "Show me a map of Lisbon.": "Show me Lisbon on the map.",
    "Show me Lisbon.": "Show me Lisbon on the map.",
    "Can show me Lisbon, please?": "Show me Lisbon on the map.",
    "Can you show me a map of Paris, please?": "Show me Paris on the map.",
    "Can I see Paris on a map?": "Show me Paris on the map.",
    "Can I see a map of Portugal?": "Show me Portugal on the map.",
    "Could I see Oslo on the map, please?": "Show me Oslo on the map.",
    "I want to see Lisbon on the map.": "Show me Lisbon on the map.",
    "I'd like to see a map of Lisbon.": "Show me Lisbon on the map.",
    "Let me see Lisbon on the map.": "Show me Lisbon on the map.",
    "Open a map of Lisbon.": "Show me Lisbon on the map.",
    "Give me a map of Crimea.": "Show me Crimea on the map.",
    "Do you have a map of Oslo?": "Show me Oslo on the map.",
    "Show me the map of Georgia.": "Show me Georgia on the map.",
    "Show me a map of Hogwarts.": "Show me Hogwarts on the map.",
}
# What a model answers when code does not. The last one is not in the notes.
ANSWERS = {
    "Where does my brother live?": "Your brother lives in Lisbon, Portugal.",
    "Where does my sister live?": "Your sister lives in Porto, in the north.",
    "Where do they live?": "Your brother lives in Lisbon and your sister lives in Porto.",
    "Where does Ana live?": "Ana lives in Berlin.",
}


def notes(words):
    return [context.Snippet("Note", "Family", text) for text in NOTES]


def sentences(table):
    """(what was asked before, what is said now)"""
    for line in table.strip().split("\n"):
        *before, said = line.split(" > ")
        yield from ((before, words) for words in said.split("|"))


class FollowTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        map_file(Path(folder.name), FILE)
        self.atlas = Atlas(Config(data_dir=Path(folder.name)))

    def look_up(self, words, history=(), right_after=True, more=lambda *_: []):
        found = follow.look_up(words, history, right_after, self.atlas, notes, more)
        return found[0].found if found else None

    def chat(self, before):
        history = ()
        for words in before:
            found = self.look_up(words, history)
            answer = safety.answer(words, history) or found and found.answer or ANSWERS.get(words, "It is there.")
            history += tuple(pair(words, answer))
        return history

    def test_only_a_unique_town_can_retract_an_unsupported_qualifier(self):
        start = "How far is it from Lisbon to"
        for bad, reply, regions in (
            ("Madrid Portugal?", "Madrid.", ["Lisbon", "Madrid"]),
            ("Paris, Germany?", "Paris.", []),
            ("Reading, Germany?", "Reading.", []),
            ("Kansas City, Texas?", "Kansas City.", []),
            ("Kansas City, Texas?", "United States.", []),
            ("Madrid, Portugal?", "Lisbon.", []),
            ("Madrid, Portugal?", "Porto.", ["Lisbon", "Porto"]),
            ("Madrid, Portugal?", "Paris.", []),
        ):
            with self.subTest(bad=bad, reply=reply):
                history = self.chat([start, bad])
                found = self.look_up(reply, history)
                self.assertEqual([p.region for p in found.places], regions)
                if not regions:
                    self.assertIn("Which town", found.answer)

    def test_a_broader_repeat_preserves_the_country_until_a_state_is_known(self):
        row = "springfield|Springfield|GB|England|51|0|12000|".replace("|", "\t")
        self.atlas.file.write_text(FILE.replace("\nend\n", f"\n{row}\nend\n"))
        for words in (
            ["Is Springfield, England north of Paris?", "Springfield, United States.", "France."],
            [
                "How far is it from Springfield to",
                "Is it from Springfield, United States to Madrid?",
                "Springfield to Madrid.",
            ],
        ):
            with self.subTest(words=words):
                history = self.chat(words)
                self.assertIn("Which town", history[-1]["content"])
                self.assertFalse(self.look_up("England.", history).places)
                found = self.look_up("Illinois.", history)
                self.assertEqual(found.places[0].region, "Illinois")

    def test_only_a_qualified_correction_can_change_a_selected_namesake(self):
        for first in (
            ["Is Singapore, United States north of Paris?"],
            ["How far is it from Singapore, United States to", "Paris?"],
        ):
            for reply, country in (("Singapore.", "the United States"), ("Singapore, Singapore.", "Singapore")):
                with self.subTest(first=first, reply=reply):
                    history = self.chat([*first, reply])
                    self.assertIn("Which town", history[-1]["content"])
                    found = self.look_up("France.", history)
                    self.assertEqual(
                        [(p.name, p.country) for p in found.places], [("Singapore", country), ("Paris", "France")]
                    )

    def test_clarifying_nearby_namesakes_keeps_both_distance_slots(self):
        start = ["How far is it from Kansas City to", "Paris in miles?"]
        for clues, final, regions in (
            (["Kansas City, Kansas."], "Texas.", ["Kansas", "Texas"]),
            (["Texas."], "Kansas.", ["Kansas", "Texas"]),
            (["United States."], "Kansas.", ["Kansas", "Texas"]),
            (["Kansas City, United States.", "France."], "Missouri.", ["Missouri", "Île-de-France"]),
            (["Kansas City, Texas.", "Texas."], "Kansas.", ["Kansas", "Texas"]),
            (["Kansas.", "Kansas City, Missouri."], "Texas.", ["Missouri", "Texas"]),
        ):
            with self.subTest(clues=clues, final=final):
                history = self.chat(start)
                for clue in clues:
                    found = self.look_up(clue, history)
                    self.assertFalse(found.places)
                    history += tuple(pair(clue, found.answer))
                found = self.look_up(final, history)
                self.assertEqual([p.region for p in found.places], regions)
                self.assertTrue(found.miles)

    def test_saved_namesake_needs_a_consistent_answer_and_compatible_clues(self):
        direction = "Is Kansas City north of Paris?"
        answer = "Kansas City in Missouri is north of Paris in Texas."
        start = "How far is it from Lisbon to"
        distance = (
            "In a straight line, Lisbon is about 4,400 miles from Kansas City in Missouri. Any real route is longer."
        )
        for words, saved, regions in (
            (
                ["Is Paris north of Cambridge?", "Great, France.", "England."],
                follow.CLARIFY,
                ["Île-de-France", "England"],
            ),
            ([direction, "Texas."], answer, ["Missouri", "Texas"]),
            ([direction, "Kansas.", "Texas."], answer, []),
            ([direction, "Texas."], answer.replace("north", "south"), []),
            ([start, "Kansas City, Texas in miles?", "United States."], distance, ["Lisbon", "Missouri"]),
            ([start, "Kansas City, Texas in miles?", "Kansas."], distance, []),
        ):
            with self.subTest(words=words, saved=saved):
                turns = [Turn(w, "Hermes", answer=follow.CLARIFY, found="map (test)") for w in words]
                if words[0] == start:
                    turns[0].answer = "What is the destination from Lisbon?"
                    turns[0].found = ""
                turns[-1].answer = saved
                follow.restore_depths(turns)
                history = tuple(m for t in turns for m in pair(t.words, t.answer))
                snippets = follow.look_up(
                    "Show me the map again.", history, True, self.atlas, notes, lambda *_: [], turns=turns
                )
                self.assertEqual([p.region for s in snippets for p in s.found.places], regions)

    def test_town_reference_selects_only_towns_from_a_mixed_lookup(self):
        country = self.atlas.named("Portugal")[0][0]
        city = self.atlas.named("Lisbon")[0][0]
        first = Turn("Show me a map.", "Hermes", answer="Located.", found="map (test)")
        first.lookup = self.atlas.describe([country, city])
        history = tuple(pair(first.words, first.answer))
        for words, expected in (
            ("Show me that city on the map.", [city]),
            ("Show me those towns on the map.", [city]),
            ("Show me the map again.", [country, city]),
            ("Show me that place on the map.", []),
        ):
            with self.subTest(words=words):
                snippets = follow.look_up(words, history, True, self.atlas, notes, lambda *_: [], turns=[first])
                self.assertEqual([p for s in snippets for p in s.found.places], expected)

    def test_correcting_a_town_keeps_its_stem_and_the_other_endpoint(self):
        row = "porto portugal|Porto Portugal|US|Example|38|-80|20000|".replace("|", "\t")
        self.atlas.file.write_text(FILE.replace("\nend\n", f"\n{row}\nend\n"))
        start = "How far is it from Lisbon to"
        for prefix, clue, expected in (
            ([start], "Porto Portugal.", ["Lisbon", "Example"]),
            ([start, "Porto Portugal, Spain."], "United States.", ["Lisbon", "Example"]),
            ([start, "Paris?", "Florida."], "France.", ["Lisbon", "Île-de-France"]),
            ([start, "Pariss?", "Paris, Germany."], "France.", ["Lisbon", "Île-de-France"]),
            ([start, "Paris?", "Cambridge, Germany."], "United States.", ["Lisbon", "Massachusetts"]),
            ([start, "Paris?", "Cambridge, Germany."], "France.", []),
            ([start, "Madrid Portugal?"], "Spain.", ["Lisbon", "Madrid"]),
            ([start, "Madrid, Portugal?"], "Spain.", ["Lisbon", "Madrid"]),
            ([start, "Madrid in Portugal?"], "Spain.", ["Lisbon", "Madrid"]),
            (["Is Paris north of Lisbon?", "Cambridge, Germany."], "England.", ["England", "Lisbon"]),
            (["Is Paris north of Lisbon?", "Lisbon, Germany."], "France.", ["Île-de-France", "Lisbon"]),
        ):
            with self.subTest(prefix=prefix, clue=clue):
                found = self.look_up(clue, self.chat(prefix))
                self.assertEqual([p.region for p in found.places], expected)

    def test_location_source_corroborates_only_the_original_lookup(self):
        words = "Where is Florence?"
        concise = "Florence is in Italy."
        original = self.atlas.find(words)
        local = self.atlas.describe(original.places, "where")
        added = FILE.replace(
            "florence\tFlorence\tIT", "florence\tFlorence\tUS\tOregon\t44\t-124\t12000\t\nflorence\tFlorence\tIT"
        )
        replaced = FILE.replace("florence\tFlorence\tIT\tTuscany", "florence\tFlorence\tUS\tOregon")
        for data, source, answer, allowed in (
            (FILE, None, concise, True),
            (FILE, None, "Florence is in Italy, in Lombardy.", False),
            (FILE, None, "Florence is in the United States.", False),
            (FILE, local.map_source, concise, False),
            (FILE, local.map_source, local.answer, True),
            (FILE, original.map_source, "Here is some information about Paris.", True),
            (added, original.map_source, concise, False),
            (replaced, original.map_source, "Here is some information about Paris.", False),
            (replaced, None, concise, False),
        ):
            with self.subTest(source=source, answer=answer, allowed=allowed):
                self.atlas.file.write_text(data)
                atlas = Atlas(Config(data_dir=self.atlas.file.parent.parent))
                turn = Turn(words, "Hermes", answer=answer, found="map (test)")
                turn.map_source = source
                self.assertEqual(follow._compatible(turn, atlas.find(words), atlas), allowed)

    def test_legacy_location_checks_geographic_claims_in_model_prose(self):
        for name, response, allowed in (
            ("Florence", "Florence is in Tuscany, Italy.", True),
            ("Florence", "Florence is in Italy. It is the capital of Tuscany.", True),
            ("Boston", "Boston is in Massachusetts, in the United States.", True),
            ("Portugal", "Portugal is in Europe.", True),
            ("Florence", "Florence lies in France.", False),
            ("Florence", "Florence is in Italy. It is in France.", False),
            ("Boston", "Boston is in the United States, in an invented region.", False),
            ("Paris", "Paris is in France. There is also a Paris in Texas.", False),
        ):
            with self.subTest(response=response):
                words = f"Where is {name}?"
                turn = Turn(words, "Hermes", answer=response, found="map (test)")
                self.assertEqual(follow._compatible(turn, self.atlas.find(words), self.atlas), allowed)

    def test_saved_direction_cannot_substitute_a_new_namesake(self):
        words = "Is Florence north of Lisbon?"
        found = self.look_up(words)
        turn = Turn(words, "Hermes", answer=found.answer, found="map (test)")
        turn.map_source = found.map_source
        self.assertIsNotNone(turn.map_source)
        self.atlas.file.write_text(FILE.replace("florence\tFlorence\tIT\tTuscany", "florence\tFlorence\tUS\tOregon"))
        changed = Atlas(Config(data_dir=self.atlas.file.parent.parent))
        revised = follow.direction(words, follow.recent(()), changed)
        self.assertEqual(found.answer, revised.answer)
        self.assertFalse(follow._compatible(turn, revised, changed))

    def test_recorded_direction_choice_does_not_replace_the_missing_partner(self):
        data = "\n".join(
            line for line in FILE.split("\n") if not line.startswith(("paris\tParis\tFR", "lisbon\tLisbon\t"))
        )
        self.atlas.file.write_text(data)
        for words, slot in (("Is Lisbon north of Paris?", 1), ("Is Paris north of Lisbon?", 0)):
            with self.subTest(words=words):
                turn = Turn(words, "Hermes", answer=follow.CLARIFY, found="map (test)")
                turn.map_source = ("prompt", str(slot))
                history = tuple(pair(words, turn.answer))
                result = follow.look_up("Oslo.", history, True, self.atlas, notes, lambda *_: [], turns=[turn])
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0].found.answer, follow.CLARIFY)
                self.assertEqual(result[0].found.places, ())
                self.assertEqual(result[0].found.pending, 1 - slot)

    def test_unanswered_split_remains_open_after_the_atlas_narrows(self):
        self.atlas.file.write_text(
            "\n".join(line for line in FILE.split("\n") if not line.startswith("paris\tParis\tFR"))
        )
        turns = [
            Turn("How far is it from Lisbon to", "Hermes", answer="What is the destination from Lisbon?"),
            Turn("Paris in miles?", "Hermes", answer=follow.CLARIFY, found="map (test)"),
        ]
        follow.restore_depths(turns)
        history = tuple(m for turn in turns for m in pair(turn.words, turn.answer))
        for words in ("Show me the map again.", "Show it on the map.", "How far apart are they?"):
            with self.subTest(words=words):
                snippets = follow.look_up(words, history, True, self.atlas, notes, lambda *_: [], turns=turns)
                self.assertFalse([p for snippet in snippets for p in snippet.found.places])

    def test_direct_choices_stay_within_the_previous_map(self):
        words = "Show me a map of Paris."
        original = self.atlas.find(words)
        turn = Turn(words, "Hermes", answer=original.answer, found="map (test)")
        history = tuple(pair(words, original.answer))
        for reply, regions in (
            ("Texas.", ["Texas"]),
            ("The one in Texas.", ["Texas"]),
            ("The second one.", ["Texas"]),
            ("France.", ["Île-de-France"]),
            ("I visited Texas last summer.", []),
            ("Tell me about Texas.", []),
            ("Texas is beautiful.", []),
            ("Spain.", []),
        ):
            with self.subTest(reply=reply):
                result = follow.look_up(reply, history, True, self.atlas, notes, lambda *_: [], turns=[turn])
                self.assertEqual([p.region for s in result for p in s.found.places], regions)
        cold = Atlas(Config(data_dir=self.atlas.file.parent.parent))
        cold_choice = follow.look_up("Texas.", history, True, cold, notes, lambda *_: [], turns=[turn])
        self.assertEqual([p.region for s in cold_choice for p in s.found.places], ["Texas"])
        self.atlas.file.write_text(
            "\n".join(line for line in FILE.split("\n") if not line.startswith("paris\tParis\tFR"))
        )
        changed = Atlas(Config(data_dir=self.atlas.file.parent.parent))
        result = follow.look_up("The first one.", history, True, changed, notes, lambda *_: [], turns=[turn])
        self.assertFalse([p for snippet in result for p in snippet.found.places])

    def test_full_travel_question_receives_the_offline_limit(self):
        for route in ("by car", "by train", "on foot"):
            with self.subTest(route=route):
                words = f"How far is Madrid from Lisbon {route}?"
                prior = follow.recent(())
                self.assertEqual(follow.explain(words, prior, self.atlas, once=False), follow.ROUTE_LIMIT)
                self.assertIsNone(self.look_up(words))

    def test_that_refers_to_the_subject_of_a_directional_distance(self):
        before = self.chat(["How far is Porto from Lisbon?"])
        found = self.look_up("And how far is that from Madrid?", before)
        self.assertEqual([p.name for p in found.places], ["Porto", "Madrid"])

    def test_verified_recap_passes_over_an_unrelated_note_exchange(self):
        before = "Show me Madrid on the map."
        madrid = self.atlas.find(before)
        turns = [
            Turn(before, "Hermes", answer=madrid.answer, found="map (test)"),
            Turn("Where does my brother live?", "Hermes", answer="Your brother lives in Lisbon.", found="Note"),
            Turn("Which city did you just show me?", "Hermes", answer="The last map showed Madrid."),
        ]
        for interrupted in (False, True):
            with self.subTest(interrupted=interrupted):
                for turn in turns:
                    turn.map_depth = 1
                turns[1].interrupted = interrupted
                follow.restore_depths(turns)
                history = tuple(m for turn in turns for m in pair(turn.words, turn.answer))
                read = mock.Mock(side_effect=notes)
                for words in ("Show me that town on the map.", "Show me the map again.", "Show it on the map."):
                    result = follow.look_up(
                        words, history, True, self.atlas, read, lambda *_: [], depth=turns[-1].map_depth, turns=turns
                    )
                    self.assertEqual(
                        [p.name for s in result for p in s.found.places], [] if interrupted else ["Madrid"]
                    )
                self.assertNotIn(mock.call(turns[1].words), read.call_args_list)

    def test_restating_either_corrected_town_preserves_the_other_answer(self):
        # An older writer kept asking for the origin even after the speaker
        # had supplied both missing names and their countries separately.
        prompt = f"I need the starting town. {follow.CLARIFY}"
        start = pair("How far is it from Lisbn to", "What is the destination from Lisbn?")
        for first, last in (("Lisbon, Portugal.", "Madrid, Spain."), ("Madrid, Spain.", "Lisbon, Portugal.")):
            with self.subTest(first=first):
                history = start.copy()
                for clue in ("Madrd?", "Lisbon.", "Madrid.", first, last):
                    history += pair(clue, prompt)
                found = self.look_up("Show me the map again.", tuple(history))
                self.assertIsNotNone(found)
                self.assertEqual([p.region for p in found.places], ["Lisbon", "Madrid"])

    def test_an_obsolete_prompt_cannot_validate_an_answer_for_the_wrong_town(self):
        for reply, amount, name, accepted in (
            ("Oslo.", "1,700", "Oslo", True),
            ("Oslo.", "310", "Madrid", False),
            ("Oslo.", "310", "Oslo", False),
            ("Oslo in kilometres.", "1,700", "Oslo", False),
        ):
            with self.subTest(reply=reply, amount=amount, name=name):
                answer = f"In a straight line, Lisbon is about {amount} miles from {name}. Any real route is longer."
                turns = [
                    Turn("How far is it from Lisbon to", "Hermes", answer="What is the destination from Lisbon?"),
                    Turn("To Madrid in miles?", "Hermes", answer=follow.CLARIFY, found="map (test)"),
                    Turn(reply, "Hermes", answer=answer, found="map (test)"),
                ]
                history = tuple(m for t in turns for m in pair(t.words, t.answer))
                snippets = follow.look_up(
                    "Show me the map again.", history, True, self.atlas, notes, lambda *_: [], turns=turns
                )
                self.assertEqual(
                    [p.region for s in snippets for p in s.found.places], ["Lisbon", "Oslo"] if accepted else []
                )

    def test_a_reinterpreted_clue_must_agree_with_the_saved_answer(self):
        for saved, regions in (
            ("Cambridge in England is north of Lisbon.", ["England", "Lisbon"]),
            ("Paris in France is north of Lisbon.", []),
        ):
            with self.subTest(saved=saved):
                turns = [
                    Turn("Is Paris north of Lisbon?", "Hermes", answer=follow.CLARIFY, found="map (test)"),
                    Turn("Cambridge, Germany.", "Hermes", answer=follow.CLARIFY, found="map (test)"),
                    Turn("England.", "Hermes", answer=saved, found="map (test)"),
                ]
                follow.restore_depths(turns)
                history = tuple(m for t in turns for m in pair(t.words, t.answer))
                snippets = follow.look_up(
                    "Show me the map again.", history, True, self.atlas, notes, lambda *_: [], turns=turns
                )
                self.assertEqual([p.region for s in snippets for p in s.found.places], regions)

    def test_short_names_only_choose_among_the_offered_towns(self):
        start = "How far is it from Lisbon to"
        for proposed, reply, expected in (
            ("Singapore, United States", "Singapore", "Elsewhere"),
            ("Kansas City, Kansas", "Kansas City", "Kansas"),
            ("Kansas City, Kansas", "Kansas City, Missouri", "Missouri"),
        ):
            with self.subTest(proposed=proposed, reply=reply):
                history = self.chat([start, f"Or is it from Madrid to {proposed} in miles?"])
                found = self.look_up(f"Madrid to {reply}.", history)
                self.assertEqual(found.places[-1].region, expected)
                self.assertTrue(found.miles)
        history = self.chat(["Show me Kansas City, Kansas and Kansas City, Missouri on the map."])
        history += tuple(pair("Show me that town on the map.", follow.CLARIFY))
        for clue in ("Kansas City.", "United States.", "Kansas City, United States.", "Kansas City United States."):
            found = self.look_up(clue, history)
            self.assertFalse(found.places)
            self.assertEqual(found.answer, follow.CLARIFY)
            history += tuple(pair(clue, found.answer))
        found = self.look_up("Kansas.", history)
        self.assertEqual([p.region for p in found.places], ["Kansas"])

    def test_spoken_clues_keep_real_names_and_ordinary_commands_release_the_slot(self):
        rows = "in salah|In Salah|ES|Example|32|3|32000|\nplan|Plan|ES|Example|42|0|21000|\n"
        self.atlas.file.write_text(FILE.replace("\nend\n", "\n" + rows.replace("|", "\t") + "end\n"))
        start = "How far is it from Lisbon to"
        for name in ("In Salah", "Plan", "Paris, Texas"):
            with self.subTest(name=name):
                found = self.look_up(name + "?", self.chat([start]))
                self.assertEqual(found.places[-1].name, name.partition(",")[0])
        # A leading "In" only introduces a region, never a different town.
        with self.subTest(name="In Barcelona"):
            self.assertIn("Which town", self.look_up("In Barcelona?", self.chat([start])).answer)
        for prefix in ([start], [start, "Madrid by train?"]):
            history = self.chat(prefix)
            for words in ("Explain.", "Again!", "Elaborate.", "Explain, please.", "Expand.", "Summarize."):
                with self.subTest(prefix=prefix, words=words):
                    recent = follow.recent(history)
                    self.assertFalse(follow.local(words, recent))
                    self.assertFalse(follow.explain(words, recent, self.atlas, once=False))
                    self.assertIsNone(self.look_up(words, history))

    def test_namesake_fills_a_missing_slot_or_corrects_the_named_town(self):
        for prefix, expected in (
            (["How far is it from Paris, France to", "Pariss in miles?"], ["Île-de-France", "Texas"]),
            (["How far is it from Paris, France to", "Cambridge in miles?"], []),
            (["How far is it from Cambridge to", "Paris, France in miles?"], []),
            (["Is Paris, France north of Cambridge?"], []),
            (["Is Cambridge north of Paris, France?"], []),
        ):
            with self.subTest(prefix=prefix):
                history = self.chat([*prefix, "Which model is loaded?"])
                found = self.look_up("Paris, Texas.", history)
                self.assertEqual([p.region for p in found.places], expected)
                if not expected:
                    self.assertIn("Which town", found.answer)
                    history += tuple(pair("Paris, Texas.", found.answer))
                    found = self.look_up("England.", history)
                    self.assertCountEqual([p.region for p in found.places], ["England", "Texas"])
                self.assertEqual(found.miles, len(prefix) == 2)

    def test_short_replies_use_the_same_exclusions_as_complete_pairs(self):
        pending = follow.recent(pair("How far is it from Lisbon to", "What is the destination from Lisbon?"))
        changed = follow.recent(pair("Or is it from Porto to Paris?", follow.CHANGED))
        for name in ("Monday", "9am", "Christmas Day", "2020", "Hello", "Help", "Repeat", "the Moon"):
            for intro in ("", "Nice, ", "Great, ", "Okay, "):
                for prior, words in (
                    (pending, f"{intro}{name}?"),
                    (pending, f"Is it from Lisbon to {intro}{name}?"),
                    (changed, f"{intro}{name} to Porto?"),
                    (changed, f"Or is it from {intro}{name} to Porto?"),
                ):
                    with self.subTest(words=words):
                        self.assertFalse(follow.local(words, prior, installed=False))
                        self.assertFalse(follow.explain(words, prior, self.atlas, once=False))

    def test_recap_and_explanation_do_not_bridge_a_stale_or_interrupted_lookup(self):
        first = "Show me Lisbon and Madrid on the map."
        single = "Show me that town on the map."
        why = "I can show offline maps of countries and larger towns. I need a matching name and sometimes a region."
        credited = self.atlas.find(first).answer
        for answer, recap, reason, gap, expected in (
            (credited, "Lisbon and Madrid", why, -1, ["Madrid"]),
            ("Located.", "Lisbon and Madrid", why, -1, []),
            (credited, "Lisbon and Porto", why, -1, []),
            (credited, "Lisbon and Madrid", "A different answer.", -1, []),
            (credited, "Lisbon and Madrid", why, 0, []),
            (credited, "Lisbon and Madrid", why, 2, []),
            (credited, "Lisbon and Madrid", why, 3, []),
        ):
            with self.subTest(answer=answer, recap=recap, reason=reason, gap=gap):
                turns = [
                    Turn(first, "Hermes", answer=answer, found="map (test)"),
                    Turn("Which city did you just show me?", "Hermes", answer=f"The last map showed {recap}."),
                    Turn(single, "Hermes", answer=follow.CLARIFY),
                    Turn("Why not?", "Hermes", answer=reason),
                    Turn("Which model is loaded?", "Hermes", answer="Status."),
                ]
                if gap >= 0:
                    turns[gap].interrupted = True
                follow.restore_depths(turns)
                history = tuple(m for t in turns for m in pair(t.words, t.answer))
                snippets = follow.look_up(
                    "Madrid.", history, True, self.atlas, notes, lambda *_: [], depth=turns[-1].map_depth, turns=turns
                )
                self.assertEqual([p.name for s in snippets for p in s.found.places], expected)

    def test_repeated_map_prompts_keep_the_first_lookup(self):
        original = "Show me Paris, France and Madrid on the map."
        single = "Show me that town on the map."
        for middle in ([], ["Which model is loaded?"], ["Vigo.", single], ["Show me that city on the map."]):
            with self.subTest(middle=middle):
                turns = []
                for words in (original, single, *middle, single):
                    history = tuple(m for t in turns for m in pair(t.words, t.answer))
                    found = self.look_up(words, history)
                    answer = found.answer if found else follow.CLARIFY if follow.map_reference(words) else "Status."
                    turns.append(Turn(words, "Hermes", answer=answer, found="map (test)" if found else ""))
                follow.restore_depths(turns)
                history = tuple(m for t in turns for m in pair(t.words, t.answer))
                for words, names in (
                    ("Great, Paris.", ["Paris"]),
                    ("Nice, Madrid.", ["Madrid"]),
                    ("Paris, Texas.", []),
                    ("Vigo.", []),
                    ("Map of Porto.", ["Porto"]),
                    ("Show me the map again.", ["Paris", "Madrid"]),
                ):
                    with self.subTest(words=words):
                        snippets = follow.look_up(
                            words,
                            history,
                            True,
                            self.atlas,
                            notes,
                            lambda *_: [],
                            depth=turns[-1].map_depth,
                            turns=turns,
                        )
                        self.assertTrue(snippets)
                        self.assertEqual([p.name for p in snippets[0].found.places], names)

        expired = tuple(pair(single, follow.CLARIFY))
        self.assertEqual(self.look_up("Porto.", expired).answer, follow.COMPLETE)

    def test_clues_resolve_the_same_pair_in_either_order(self):
        for question, a, b, expected in (
            ("North of Paris?", "Lisbon", "France", ("Lisbon", "Paris")),
            ("Show me a map of Lisbn, south of Paris.", "Lisbon", "Texas", ("Lisbon", "Paris")),
            ("Is Cambridge north of Paris?", "England", "Texas", ("Cambridge", "Paris")),
            ("How far is it from Lisbn to", "Lisbon, Portugal", "France", ("Lisbon", "Paris")),
            ("How far is it from Cambridge to", "England", "Texas", ("Cambridge", "Paris")),
        ):
            for first, second in ((a, b), (b, a)):
                with self.subTest(question=question, first=first):
                    prefix = [question, "Paris in miles?"] if question.startswith("How") else [question]
                    history = self.chat([*prefix, first, "Which model is loaded?"])
                    found = self.look_up(second, history)
                    self.assertIsNotNone(found)
                    self.assertEqual(tuple(p.name for p in found.places), expected)
                    self.assertEqual(found.miles, len(prefix) == 2)
                    history += tuple(pair(second, found.answer))
                    self.assertEqual(self.look_up("Show me the map again.", history), found)

    def test_follow_ups_are_understood(self):
        for line in FOLLOW.strip().split("\n"):
            with self.subTest(line):
                said, full = line.split(" = ")
                *before, words = said.split(" > ")
                found = self.atlas.find(full)
                self.assertTrue(found.places)
                self.assertEqual(self.look_up(words, self.chat(before)), found)

    def test_text_replay_expands_a_distance_with_a_pronoun(self):
        for unit in ("", " in miles"):
            with self.subTest(unit=unit):
                history = self.chat(["Where is Lisbon?", f"How far is it from Madrid{unit}?"])
                request = "Show it on the map."
                full = follow.complete(request, history, self.atlas, notes)
                self.assertEqual(full, f"How far is Lisbon from Madrid{unit}")
                live = self.look_up(request, history)
                self.assertEqual([p.name for p in live.places], ["Lisbon", "Madrid"])
                self.assertEqual(live.miles, bool(unit))
                self.assertEqual(self.atlas.find(full), live)

    def test_everything_else_goes_its_way(self):
        asked = [*sentences(ORDINARY), *(([], words) for _, words in sentences(ALONE))]
        self.assertGreater(len(asked), 100)
        for before, words in asked:
            with self.subTest(words, before=before):
                more = mock.Mock(return_value=[])
                history = self.chat(before)
                self.assertIsNone(self.look_up(words, history, more=more))
                more.assert_called_once_with(words, history)

    def test_only_right_after(self):
        history = self.chat(["Show me Lisbon on the map."])
        for words in ("And how far is it from Madrid?", "And Porto?", "Show me that on the map."):
            with self.subTest(words):
                self.assertTrue(self.look_up(words, history))
                self.assertIsNone(self.look_up(words, history, right_after=False))
                self.assertIsNone(self.look_up(words, ()))

    def test_a_cold_or_unavailable_map_keeps_the_wikipedia_follow_up(self):
        history = pair("Tell me about cities.", "There are many.")
        file = self.atlas.file
        article = context.Snippet("Wikipedia", "New York", "An offline article.")
        for state in ("cold", "missing", "corrupt"):
            if state == "missing":
                file.unlink()
            if state == "corrupt":
                file.write_text("invalid")
            atlas = Atlas(Config(data_dir=file.parent.parent))
            wiki = mock.Mock(return_value=[article])
            words = "What about New York?"
            found = follow.look_up(words, history, True, atlas, notes, wiki)
            wiki.assert_called_once_with(words, history)
            self.assertIn(article.text, context.prompt(words, found))

    def test_an_interruption_limits_place_references_but_not_personal_names(self):
        history = self.chat(["What should I get my daughter Florence for her birthday?", "Show me a map of Paris."])
        more = mock.Mock(return_value=[])
        for words in ("And Florence?", "What about Florence?"):
            self.assertFalse(follow.look_up(words, history, True, self.atlas, notes, more, depth=1))
            more.assert_called_with(words, history)
        found = follow.look_up("And Berlin?", history, True, self.atlas, notes, more, depth=1)
        self.assertEqual(found[0].found.places[0].name, "Berlin")
        # Reconstructing the last question on a retry must respect the same guard.
        history += tuple(pair("And Florence?", "A book would be nice."))
        self.assertFalse(follow.look_up("Show me the map again.", history, True, self.atlas, notes, more, depth=2))

    def test_a_named_follow_up_can_be_the_first_lookup_after_reopening(self):
        history = pair("Show me Oslo on the map.", "Oslo is in Norway.")
        self.assertFalse(self.atlas.loaded)
        self.assertEqual(self.look_up("And Bergen?", history).places[0].name, "Bergen")

    def test_reconstruct_geography_only_with_a_credit_and_enough_history(self):
        def replay(turns, depth):
            history = tuple(message for turn in turns for message in pair(turn.words, turn.answer))
            return follow.look_up(
                "Show me the map again.", history, True, self.atlas, notes, lambda *_: [], depth=depth, turns=turns
            )

        comparison = Turn("Is Lisbon south of Porto?", "Hermes")
        self.assertFalse(replay((comparison,), 1))
        comparison.found = "map (GeoNames CC BY 4.0, Natural Earth)"
        self.assertTrue(replay((comparison,), 1))
        start = Turn("How far is it from Lisbon to", "Hermes")
        end = Turn("Porto?", "Hermes", found=comparison.found)
        self.assertFalse(replay((start, end), 1))
        self.assertTrue(replay((start, end), 2))
        status = Turn("Which model is loaded?", "Hermes")
        self.assertFalse(replay((start, status, end), 2))
        self.assertTrue(replay((start, status, end), 3))

    def test_somebody_in_a_note_is_not_the_place_before(self):
        def own(words):
            return [context.Snippet("Note", "Family", "My daughter Florence lives in Oslo.")]

        def after(words, answer, said):
            return follow.complete(said, pair(words, answer), self.atlas, own)

        far = "How far is it from Madrid?"
        self.assertEqual(after("Where is Florence?", "Florence is at Ana's house.", far), far)
        self.assertEqual(after("Where is Florence?", "Florence lives in Oslo.", far), "How far is Oslo from Madrid")
        self.assertEqual(after("Show me Florence on the map.", "It is.", far), "How far is Florence from Madrid")

    def test_an_emergency_stands_alone(self):
        def gathered(words, history):
            source = mock.Mock(side_effect=lambda words: follow.look_up(words, history, True, self.atlas, notes, notes))
            return context.gather([source], words, history)

        history = self.chat(["Show me Lisbon on the map."])
        self.assertEqual(gathered("We are there and my wife has chest pain, how far is it from Madrid?", history), [])
        pain = "We are there and my wife has chest pain."
        # The rules take Barcelona for a misheard "medicine" here. So there was no map of it.
        for emergency in (
            ["I'm in Lisbon and my wife has chest pain."],
            [pain],
            [pain, "Show me Barcelona on the map."],
        ):
            after = self.chat(["Show me Lisbon on the map.", *emergency])
            self.assertTrue(safety.given(after[-1]["content"]))
            for words in ("How far is it from Madrid?", "And Porto?", "Show me that on the map."):
                with self.subTest(words, after=emergency):
                    self.assertIsNone(self.look_up(words, after))

    def test_more_ways_to_ask_for_a_map(self):
        for words, full in ASKED.items():
            with self.subTest(words):
                self.assertEqual(self.look_up(words), self.atlas.find(full))

    def test_two_towns_on_one_map(self):
        for words in ("Show me Lisbon and Madrid on the map.", "Can I see a map of Lisbon and Madrid?"):
            found = self.look_up(words)
            self.assertEqual([place.name for place in found.places], ["Lisbon", "Madrid"])
            self.assertEqual((found.answer, found.line), ("Lisbon is in Portugal. Madrid is in Spain.", ""))
        # Which Springfield? As with a distance, Orbit asks back.
        self.assertIn("Please ask again", self.look_up("Show me Oslo and Springfield on the map.").answer)

    def test_apart_keeps_both_towns_without_choosing_a_subject(self):
        for a, b in (("Lisbon", "Madrid"), ("Madrid", "Lisbon")):
            for first in (
                f"Where are {a} and {b} on the map?",
                f"Show me a map of {a} and {b}.",
                f"How far is {a} from {b} in miles?",
            ):
                with self.subTest(first):
                    history = self.chat([first, "How far apart are they?"])
                    replay = self.look_up("Can you show me the map again?", history)
                    self.assertEqual([p.name for p in replay.places], [a, b])
                    self.assertIn("miles" if "miles" in first else "km", replay.line)
                    for words in ("How far is it from Porto?", "Can you find out where it is?", "And from Porto?"):
                        self.assertIsNone(self.look_up(words, history), words)

    def test_a_conjunction_inside_an_endpoint_does_not_change_the_pair(self):
        city = "Sarajevo, Bosnia and Herzegovina"
        for a, b in ((city, "Madrid"), ("Madrid", city)):
            for first in (
                f"How far is {a} from {b} in miles?",
                f"How far is it from {a} to {b}?",
                f"How far apart are {a} and {b}?",
                f"Show me a map of {a} and {b}.",
            ):
                with self.subTest(first):
                    initial = self.look_up(first)
                    distance = self.look_up("How far apart are they?", self.chat([first]))
                    self.assertEqual(distance.places, initial.places)
                    self.assertIn("miles" if "miles" in first else "km", distance.line)
                    history = self.chat([first, "How far apart are they?", "Show me the map again."])
                    for words in ("Can you find out where it is?", "How far is it from Porto?", "And from Porto?"):
                        self.assertIsNone(self.look_up(words, history))

    def test_retries_keep_the_resolved_endpoint_or_leave_it_open(self):
        locate = "Can you find out where it is?"
        replay = "Can you show me the map again?"
        for first in ("How far is Paris from Madrid?", "How far is Paris, Texas from Madrid?"):
            history = self.chat([first])
            original = self.look_up(first)
            self.assertEqual(self.look_up(locate, history).places, original.places[:1])
            self.assertEqual(self.look_up(replay, history), original)
            self.assertEqual(self.look_up("And from Porto?", history).places[0], original.places[0])
        first = "How far is Cambridge from Boston?"
        history = self.chat([first])
        self.assertIn("Cambridge in Massachusetts", history[-1]["content"])
        self.assertIsNone(self.look_up(locate, history))
        self.assertIsNone(self.look_up("And from Madrid?", history))
        self.assertEqual(self.look_up(replay, history), self.look_up(first))

    def test_a_clarification_keeps_the_agreed_end_and_the_unit(self):
        for first, direction in (
            ("How far is Lisbon from Springfield in miles?", "from"),
            ("How far is it from Springfield to Lisbon in miles?", "from"),
            ("How far is it from Lisbon to Springfield?", "to"),
        ):
            with self.subTest(first):
                initial = self.look_up(first)
                self.assertIn("Please ask again", initial.answer)
                self.assertEqual([p.name for p in initial.places], ["Springfield", "Springfield"])
                self.assertFalse(initial.line)
                answer = self.look_up(f"And {direction} Springfield, Illinois?", self.chat([first]))
                self.assertEqual(answer, self.look_up(first.replace("Springfield", "Springfield, Illinois")))
                self.assertIn("4,100 miles" if "miles" in first else "km", answer.line)
        for first in ("How far is Cambridge from Springfield?", "How far apart are Lisbon and Springfield?"):
            self.assertIsNone(self.look_up("And from Springfield, Illinois?", self.chat([first])))

    def test_a_replacement_endpoint_accepts_the_same_modifiers_as_a_full_distance(self):
        for first, second, line in (
            ("Lisbon from Madrid", "And from Porto in miles", "170 miles"),
            ("Lisbon from Madrid in miles", "What about from Porto, please", "170 miles"),
            ("Lisbon from Madrid in miles", "And from Porto in kilometres", "270 km"),
            ("Lisbon to Madrid in miles", "How about to Porto in km, please", "270 km"),
            ("it from Madrid to Lisbon", "And from Porto in a straight line", "270 km"),
            ("it from Lisbon to Madrid", "And to Porto as the crow flies", "270 km"),
            ("Lisbon from Springfield in miles", "And from Springfield, Illinois, please", "4,100 miles"),
            ("it from Lisbon to Springfield", "And to Springfield, Illinois in miles", "4,100 miles"),
            ("it from Springfield to Lisbon in miles", "And from Springfield, Illinois in kilometers", "6,700 km"),
        ):
            with self.subTest(first, second=second):
                history = self.chat([f"How far is {first}?"])
                found = self.look_up(second + "?", history)
                self.assertEqual(found.line, line + ", straight line")
                self.assertEqual(found, self.atlas.find(follow.complete(second, history, self.atlas, notes)))
        history = self.chat(["How far is Paris, Texas from Madrid in miles?"])
        found = self.look_up("And from Sarajevo, Bosnia and Herzegovina in km?", history)
        self.assertEqual([p.region for p in found.places], ["Texas", ""])
        self.assertFalse(found.miles)
        for bad in (
            "And to Porto in miles?",
            "And from Porto by car?",
            "And from there, please?",
            "And from my house?",
        ):
            self.assertIsNone(self.look_up(bad, history), bad)
        history = self.chat(["How far apart are Lisbon and Madrid?"])
        self.assertIsNone(self.look_up("And from Porto in miles?", history))
        full = follow.complete("How far apart are they?", history, self.atlas, notes)
        self.assertEqual(self.atlas.find(full), self.look_up("How far apart are they?", history))

    def test_nearby_regions_remain_distinct_for_articles_and_recall(self):
        self.assertEqual(len(self.atlas.named("Kansas City")[0]), 1)
        for region, other in (("Missouri", "Kansas"), ("Kansas", "Missouri")):
            name = f"Kansas City, {region}"
            right = context.Snippet("Wikipedia", "Kansas City", f"Kansas City is a city in {region}.")
            wrong = context.Snippet("Wikipedia", "Kansas City", f"Kansas City is a city in {other}.")
            history = self.chat([f"Show me a map of {name}."])
            wiki = mock.Mock(return_value=[wrong, right])
            article, source = follow.look_up("Where is it?", history, True, self.atlas, notes, wiki)
            wiki.assert_called_once_with(f"Where is {name}", history)
            self.assertEqual(article, right)
            self.assertEqual(source.found.places[0].region, region)
            challenge = f"Did you show me a map of Kansas City, {other}?"
            self.assertEqual(
                self.atlas.about(challenge, source.found.places), f"Maps in this conversation showed {name}."
            )
            found = self.look_up("How far is it from Lisbon?", history)
            self.assertEqual(found.places[0].region, region)
            self.assertIn(region, found.answer)

    def test_geographic_clues_distinguish_towns_from_other_meanings(self):
        for name, region, text in (
            ("Jupiter", "Florida", "Jupiter is a planet visible from Florida."),
            ("Reading", "England", "Reading is a way of understanding written words."),
        ):
            wrong = context.Snippet("Wikipedia", name, text)
            right = context.Snippet("Wikipedia", f"{name}, {region}", f"A town in {region}.")
            for form in (f"{name}, {region}", f"{name} in {region}"):
                history = self.chat([f"Show me a map of {form}."])
                wiki = mock.Mock(return_value=[wrong, right])
                article, source = follow.look_up("Where is it?", history, True, self.atlas, notes, wiki)
                wiki.assert_called_once_with(f"Where is {name}, {region}", history)
                self.assertEqual(article, right)
                self.assertEqual(source.found.places[0].label(), right.title)
                wiki.return_value = [wrong]
                for words in ("Where is it?", f"Where is {form}?"):
                    (source,) = follow.look_up(words, history, True, self.atlas, notes, wiki)
                    self.assertIn(region, source.found.answer)
            wiki = mock.Mock(return_value=[wrong])
            self.assertEqual(follow.look_up(f"Where is {name}?", (), True, self.atlas, notes, wiki), [wrong])
            self.assertIsNone(self.look_up(f"What about {name}?", self.chat(["Show me a map of Lisbon."])))

    def test_only_a_countrys_own_same_named_capital_can_stand_for_it(self):
        for country in ("Singapore", "Portugal", "Crimea"):
            history = self.chat([f"Show me a map of {country}."])
            for words in ("How far is it from Sydney?", "How far is Sydney from there?"):
                with self.subTest(country, words=words):
                    found = self.look_up(words, history)
                    if country != "Singapore":
                        self.assertIsNone(found)
                        continue
                    self.assertIn("6,300 km", found.line)
                    self.assertEqual({p.country for p in found.places}, {"Singapore", "Australia"})
                    self.assertEqual(found, self.look_up(words.replace("it", country).replace("there", country)))

    def test_a_namesake_keeps_its_qualifier_when_searching_for_an_article(self):
        texas = context.Snippet("Wikipedia", "Paris, Texas", "A city in Texas.")
        france = context.Snippet("Wikipedia", "Paris", "Paris is the capital of France.")
        illinois = context.Snippet("Wikipedia", "Springfield, Illinois", "The capital of Illinois.")
        other = context.Snippet("Wikipedia", "Springfield, Missouri", "A city in the United States.")
        mixed = context.Snippet("Wikipedia", "Paris", "Paris in Texas shares its name with the capital of France.")
        both = context.Snippet("Wikipedia", "Paris", "Paris is in Texas. Paris is also the capital of France.")
        for name, right, wrong in (
            ("Paris, Texas", texas, france),
            ("Paris, France", france, texas),
            ("Springfield, Illinois", illinois, other),
        ):
            with self.subTest(name):
                history = self.chat([f"Show me a map of {name}."])
                wiki = mock.Mock(return_value=[wrong, right])
                articles = follow.look_up("Where is it?", history, True, self.atlas, notes, wiki)
                wiki.assert_called_once_with(f"Where is {name}", history)
                self.assertEqual(articles[:-1], [right])
                self.assertIn(name.split(", ")[1], articles[-1].text)
                for results in ([wrong], [mixed], [both], []):
                    wiki.return_value = results
                    for words in ("Where is it?", f"Where is {name}?"):
                        (source,) = follow.look_up(words, history, True, self.atlas, notes, wiki)
                        self.assertIn(name.split(", ")[1], source.found.answer)
                        self.assertNotIn("Wikipedia", source.source)


if __name__ == "__main__":
    unittest.main()

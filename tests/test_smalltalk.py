"""Orbit's own lines: when the app says one instead of asking a model, and which of the three versions."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import agent, context, safety, smalltalk
from orbitpat.config import Config, load, save_setting
from orbitpat.lines import DEFAULT, JOKES, LINES, STEPS
from orbitpat.sentences import LONGEST
from orbitpat.transcript import Transcript, Turn, pair

# Written before the matching.
REAL = (
    ("How are you?", "how are you"),
    ("how are you today", "how are you"),
    ("Hey Orbit, how are you doing?", "how are you"),
    ("How's it going?", "how are you"),
    ("Good morning.", "good morning"),
    ("Good morning, Orbit!", "good morning"),
    ("Thanks.", "thanks"),
    ("Thank you very much.", "thanks"),
    ("Okay, thanks Orbit.", "thanks"),
    ("Goodbye.", "goodbye"),
    ("Good-bye, Orbit.", "goodbye"),
    ("See you later.", "goodbye"),
    ("Who are you?", "who are you"),
    ("What's your name?", "who are you"),
    ("Are you a real person?", "real person"),
    ("Are you human?", "real person"),
    ("Are you smarter than me?", "smarter than me"),
    ("Are you smarter than my toaster?", "toaster"),
    ("What's your favourite game?", "favourite game"),
    ("what is your favorite game", "favourite game"),
    ("Do you love me?", "love"),
    ("Sing me a song.", "song"),
    ("Can you sing me a song?", "song"),
    ("You're stupid.", "stupid"),
    ("Your stupid", "stupid"),
    ("You are so stupid.", "stupid"),
    ("Tell me a joke.", "joke"),
    ("Can you tell me a joke?", "joke"),
    ("Tell me another joke", "joke"),
    ("Do you know any jokes?", "joke"),
)
NEAR = (
    "How are you supposed to boil eggs?",
    "How are you powered?",
    "How are you going to help me cook?",
    "How are your notes saved?",
    "How old are you?",
    "How are they?",
    "Good morning in French is what?",
    "What time is a good morning for a run?",
    "Say good morning to my sister.",
    "Good morning, what should I eat?",
    "Thanks, and what about rice?",
    "Thank you for nothing, you broke it.",
    "How do I say thanks in Spanish?",
    "Write a thank you note to my aunt.",
    "Goodbye is spelled how?",
    "How do you say goodbye in Japanese?",
    "Write a goodbye letter to my boss.",
    "Bye, and remind me to call.",
    "Who are you talking to?",
    "Who are the Beatles?",
    "Who are you voting for?",
    "Are you a real person or a cloud service?",
    "Are real persons smarter than you?",
    "Are you smarter than a fifth grader?",
    "Are you smarter than my brother?",
    "Is my toaster smarter than you?",
    "What's your favourite game about space?",
    "What is a good game?",
    "Do you love my cooking?",
    "Do you love me or my sister more?",
    "Sing me a song about my dog's name.",
    "Who sang that song?",
    "You're stupid if you think I'll pay that.",
    "Why is my phone so stupid?",
    "Tell me a joke about cats.",
    "Tell me a joke in German.",
    "What makes a good joke?",
    "I told a joke and nobody laughed.",
    "Remember that I love jokes.",
    "Tell me about the jokes in Hamlet.",
)


def said(*exchanges):
    return tuple(message for words, answer in exchanges for message in pair(words, answer))


def orbit(**settings):
    return agent.Hermes(Config(data_dir=Path(tempfile.gettempdir()) / "no-orbit", **settings))


class MatchingTest(unittest.TestCase):
    def test_the_whole_question_in_its_usual_wordings(self):
        for words, name in REAL:
            with self.subTest(words):
                self.assertEqual(smalltalk.match(words), name)

    def test_anything_more_goes_to_the_model(self):
        for words in NEAR:
            with self.subTest(words):
                self.assertIsNone(smalltalk.match(words))

    def test_how_a_recogniser_may_write_it(self):
        for words, name in (
            ("whats your name", "who are you"),
            ("hows it going", "how are you"),
            ("what’s your favourite game", "favourite game"),
            ("Thank you. Thank you.", "thanks"),
        ):
            with self.subTest(words):
                self.assertEqual(smalltalk.match(words), name)
        self.assertIsNone(smalltalk.match("Morning."))  # It can answer "Morning or evening?"

    def test_another_one_only_right_after_a_joke(self):
        self.assertEqual(smalltalk.match("Another one!", said(("Tell me a joke.", JOKES[0]))), "joke")
        self.assertIsNone(smalltalk.match("Another one!", said(("Name a planet.", "Mars."))))
        self.assertIsNone(smalltalk.match("Another one!"))


class LinesTest(unittest.TestCase):
    def test_every_question_has_three_versions_that_can_be_said(self):
        self.assertEqual(set(LINES), set(smalltalk.QUESTIONS) - {"joke"})
        for name, versions in LINES.items():
            with self.subTest(name):
                self.assertEqual(len(versions), len(STEPS))
                self.assertTrue(all(0 < len(text) <= LONGEST for text in versions))
        self.assertEqual(len(set(JOKES)), len(JOKES))

    def test_the_step_picks_the_version_and_a_change_counts_at_once(self):
        hermes = orbit()
        for number, step in enumerate(STEPS):
            hermes.personality = step
            self.assertEqual(hermes.known("How are you?", ()), LINES["how are you"][number])

    def test_the_answer_needs_no_model_and_none_loads(self):
        hermes, parts = orbit(personality="funny"), []
        with mock.patch.object(hermes, "request", side_effect=AssertionError("no model")):
            self.assertEqual(hermes.reply("Thanks.", (), "deep", parts.append), LINES["thanks"][2])
        self.assertEqual(parts, [LINES["thanks"][2]])

    def test_every_joke_is_told_before_one_comes_back_at_every_step(self):
        for start in range(len(JOKES)):
            with self.subTest(start=start):
                self.assertEqual(self.jokes(start), [*JOKES[start:], *JOKES[:start]] * 2)

    def jokes(self, start):
        hermes, history, told = orbit(), [], []
        hermes.joke = start
        for number in range(len(JOKES) * 2):
            hermes.personality = STEPS[number % 3]
            for _ in range(3):  # The window asks whether code knows the answer before it asks for it.
                hermes.known("Tell me a joke.", tuple(history))
            told.append(hermes.reply("Tell me a joke.", tuple(history), "fast"))
            history = [*said(("Tell me a joke.", told[-1]))]  # Only the last one is remembered.
        return told

    def test_orbit_does_not_always_start_with_the_same_joke(self):
        with mock.patch("secrets.randbelow", return_value=6) as dice:
            self.assertEqual(orbit().reply("Tell me a joke.", (), "fast"), JOKES[6])
        dice.assert_called_once_with(len(JOKES))

    def test_after_a_fixed_answer_a_joke_is_for_the_model(self):
        hermes = orbit()
        source = mock.Mock(return_value=[])
        for name in ("danger", "medicine", "suicide", "poison"):
            trouble = ("Something happened.", safety.ANSWERS[name])
            history = said(trouble, ("Okay.", "Stay with them."), ("Hm.", "I am here."))
            for words in ("Tell me a joke.", "Make me laugh."):
                with self.subTest(name, words=words):
                    self.assertEqual(hermes.known(words, history), "")
                    source.reset_mock()
                    context.gather([source], words, history)
                    source.assert_called_once()  # As for any other question.
        later = said(("Help.", safety.ANSWERS["danger"]), *[("And?", "Yes.")] * 3)
        self.assertIn(hermes.known("Tell me a joke.", later), JOKES)

    def test_jokes_go_on_after_a_restart_and_after_a_cleared_chat(self):
        hermes = orbit()
        self.assertEqual(hermes.reply("Tell me a joke.", said(("A joke?", JOKES[3])), "fast"), JOKES[4])
        self.assertEqual(hermes.reply("Tell me a joke.", (), "fast"), JOKES[5])

    def test_safety_comes_first(self):
        hermes = orbit(personality="funny")
        crisis = said(("I want to die.", safety.ANSWERS["suicide"]))
        for words in ("Goodbye.", "Bye, Orbit."):
            self.assertEqual(hermes.known(words, crisis), safety.ANSWERS["still here"], words)

    def test_nothing_light_after_a_fixed_answer(self):
        hermes = orbit(personality="funny")
        for name in ("danger", "medicine", "suicide", "poison"):
            trouble = ("Something happened.", safety.ANSWERS[name])
            for history in (said(trouble), said(trouble, ("Okay.", "Stay with them."), ("Hm.", "I am here."))):
                with self.subTest(name, turns=len(history) // 2):
                    self.assertEqual(hermes.known("Thank you.", history), LINES["thanks"][0])
        later = said(("Help.", safety.ANSWERS["danger"]), *[("And?", "Yes.")] * 3)
        self.assertEqual(hermes.known("Thank you.", later), LINES["thanks"][2])

    def test_a_line_is_an_ordinary_turn(self):
        with tempfile.TemporaryDirectory() as folder:
            chat = Transcript(Path(folder) / "conversation.json")
            chat.add(Turn("Who wrote Hamlet?", "Hermes", answer="William Shakespeare."))
            chat.add(Turn("Thanks.", "Hermes", answer=LINES["thanks"][1]))
            chat.save()
            history = Transcript(chat.path).messages("When was he born?")
        asked = [message["content"] for message in history if message["role"] == "user"]
        self.assertEqual(asked, ["Who wrote Hamlet?", "Thanks."])

    def test_nothing_is_searched_for_a_line(self):
        source = mock.Mock(return_value=[])
        context.gather([source], "Who are you?")
        source.assert_not_called()


class SettingTest(unittest.TestCase):
    def test_saved_in_the_config_file_and_balanced_for_anything_else(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "config.toml"
            env = {"ORBITPAT_CONFIG": str(file), "ORBITPAT_DATA_DIR": folder}
            file.write_text("")
            self.assertEqual(load(env).personality, DEFAULT)
            save_setting(file, "personality", "serious")
            self.assertEqual(load(env).personality, "serious")
            for written in ('"loud"', '"Funny "', "3", "true", "[1]"):
                file.write_text(f"personality = {written}\n")
                with self.subTest(written):
                    self.assertEqual(load(env).personality, DEFAULT)


if __name__ == "__main__":
    unittest.main()

"""What the recogniser worker does around Whisper, and what the conversation makes of it.

The model itself is not loaded here. The texts are what Whisper base.en and Parakeet really wrote.
"""

import unittest

from orbitpat import audio
from orbitpat.ui.hands_free import noise, stops
from orbitpat.workers import asr


def heard(with_silence, without=None):
    """What the worker returns when the recogniser writes these two texts, and how often it was asked."""
    asked = []
    texts = {asr.LEAD: with_silence, 0: with_silence if without is None else without}
    return asr.careful(lambda lead: asked.append(lead) or texts[lead]), asked


def stop(times, mark=""):
    return " ".join(["stop" + mark] * times)


class LoopTest(unittest.TestCase):
    def test_one_word_four_times_is_a_loop(self):
        self.assertTrue(asr.runaway("What What What What What What"))
        self.assertTrue(asr.runaway("Okay. what, what, What? what"))
        for text in ("", "No, no, no!", "What is the capital of China?", "Why did the chicken, the chicken cross?"):
            self.assertFalse(asr.runaway(text), text)

    def test_a_loop_is_cut_to_three_and_everything_else_stays(self):
        self.assertEqual(asr.settle("No, no, no, no."), "No, no, no.")
        self.assertEqual(asr.settle("Ha ha ha ha ha, that is funny."), "Ha ha ha, that is funny.")
        self.assertEqual(
            asr.settle("Well. what what what what what and why why why why"), "Well. what what what and why why why"
        )
        for text in ("", "Stop, stop, stop.", "very very good", "Is it it?"):
            self.assertEqual(asr.settle(text), text)

    def test_a_number_said_digit_by_digit_comes_through_whole(self):
        # A code or a phone number with a missing digit is worse than a loop.
        for text in (
            "0 0 0 0 0",
            "0 0 0 0",
            "zero zero zero zero",
            "Zero, zero, zero, zero.",
            "My code is seven seven seven seven.",
            "Call oh oh oh oh one two.",
            "1, 1, 1, 1, 1, 2",
            "nine nine nine nine nine nine",
            "My pin is 4444",
            "double double double double",
        ):
            self.assertFalse(asr.runaway(text), text)
            self.assertEqual(asr.settle(text), text)
            self.assertEqual(heard(text), (text, [asr.LEAD]), text)
        self.assertEqual(asr.settle("stop stop stop stop 7 7 7 7 7"), "stop stop stop 7 7 7 7 7")
        self.assertEqual(heard("no no no no no one one one one")[0], "no no no one one one one")

    def test_a_question_gets_silence_in_front_and_is_asked_once(self):
        for text in ("Why is the sky blue?", "No, no, no.", "no no no", "very very good", "Yes, yes, yes, I know", ""):
            self.assertEqual(heard(text), (text, [asr.LEAD]), text)

    def test_a_loop_is_heard_again_without_the_silence(self):
        # The clip of issue 19, and a clip where the silence itself made the loop.
        self.assertEqual(
            heard(stop(14).replace("stop", "What"), "What is the capital of China?")[0], "What is the capital of China?"
        )
        self.assertEqual(heard(stop(8), "Stop, stop."), ("Stop, stop.", [asr.LEAD, 0]))

    def test_real_words_are_never_turned_into_nothing(self):
        for with_silence, without, result in (
            (stop(14), stop(10), "stop stop stop"),  # "Stop, stop, stop." in three voices,
            (stop(13), "", "stop stop stop"),  # one of which was not heard at all without the silence
            (stop(15), stop(13), "stop stop stop"),
            (stop(9), "", "stop stop stop"),  # "Stop, stop."
            (stop(5), stop(4), "stop stop stop"),  # "Stop! Stop! Stop! Stop!"
            ("No, no, no, no.", "No, no, no, no.", "No, no, no."),
            ("Ha ha ha ha ha, that is funny.", stop(12).replace("stop", "ha"), "Ha ha ha, that is funny."),
            ("Stop, stop, stop, stop.", "Stop, stop, stop, stop.", "Stop, stop, stop."),  # Parakeet does not loop
            ("Bye bye bye bye.", "Bye bye bye bye.", "Bye bye bye."),
            ("you you you you", "you you you you", "you you you"),
        ):
            self.assertEqual(heard(with_silence, without), (result, [asr.LEAD, 0]), with_silence)


class ConversationTest(unittest.TestCase):
    """From the recogniser's text through the worker to what the conversation does with it."""

    def test_stop_said_several_times_always_ends_it(self):
        for with_silence, without in (
            ("stop stop stop stop stop stop stop", None),  # What the recogniser made of "Stop listening" once.
            (stop(14), stop(10)),
            (stop(13), ""),
            (stop(15), stop(13)),
            (stop(9), ""),
            (stop(5), stop(4)),
            (stop(8), "Stop, stop."),
            ("Stop, stop, stop, stop.", None),
            ("Stop, stop, stop.", None),
            ("Okay Okay Stop Okay Okay Okay Okay", None),
        ):
            text = heard(with_silence, without)[0]
            self.assertTrue(stops(text), f"{with_silence!r} became {text!r}")

    def test_saying_bye_again_and_again_ends_it_but_a_lone_bye_is_noise(self):
        for words in ("bye bye bye bye", "Bye bye bye bye.", "Bye, bye, bye!", "bye bye bye bye bye bye bye bye"):
            text = heard(words)[0]
            self.assertTrue(stops(text), f"{words!r} became {text!r}")
        for words in ("Bye.", "Bye-bye.", "bye bye"):
            text = heard(words)[0]
            self.assertTrue(noise(text) and not stops(text), words)

    def test_other_repeated_words_go_on_as_they_were_said(self):
        for words, result in (
            ("no no no", "no no no"),
            ("No, no, no, no.", "No, no, no."),
            ("very very good", "very very good"),
            ("Yes, yes, yes, I know", "Yes, yes, yes, I know"),
            ("Ha ha ha ha ha, that is funny.", "Ha ha ha, that is funny."),
        ):
            text = heard(words)[0]
            self.assertEqual(text, result)
            self.assertTrue(audio.valid_words(text) and not stops(text) and not noise(text), text)

    def test_noise_that_loops_stays_noise(self):
        for words in (
            "you you you you you",
            "Thank you. Thank you. Thank you. Thank you. Thank you. Thank you. Thank you. Thank you.",
        ):
            text = heard(words)[0]
            self.assertTrue(noise(text) and not stops(text), f"{words!r} became {text!r}")

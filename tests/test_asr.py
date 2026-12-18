"""What the recogniser worker does around Whisper. The model itself is not loaded here."""

import unittest

from orbitpat.workers import asr


class LoopTest(unittest.TestCase):
    def test_one_word_four_times_is_a_loop(self):
        self.assertTrue(asr.runaway("What What What What What What"))
        self.assertTrue(asr.runaway("Okay. what, what, What? what"))
        for text in ("", "No, no, no!", "What is the capital of China?", "Why did the chicken, the chicken cross?"):
            self.assertFalse(asr.runaway(text), text)

    def test_a_question_gets_silence_in_front(self):
        leads = []
        self.assertEqual(asr.careful(lambda lead: leads.append(lead) or "Why is the sky blue?"), "Why is the sky blue?")
        self.assertEqual(leads, [0.3])

    def test_a_loop_is_heard_again_without_the_silence(self):
        texts = {0.3: "what what what what what", 0: "What is the capital of China?"}
        self.assertEqual(asr.careful(texts.get), "What is the capital of China?")

    def test_a_loop_both_times_counts_as_nothing_heard(self):
        self.assertEqual(asr.careful(lambda lead: "you you you you"), "")

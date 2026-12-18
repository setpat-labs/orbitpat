"""Which words correct a mishearing, and what the previous sentence becomes."""

import unittest

from orbitpat.corrections import corrected


class CorrectionsTest(unittest.TestCase):
    def test_a_misheard_word_is_put_right(self):
        for before, words, after in (
            ("How do I make copy?", "No, I said coffee.", "How do I make coffee?"),
            ("How do I make copy?", "I meant coffee", "How do I make coffee?"),
            ("How do I make copy?", "Not copy, coffee.", "How do I make coffee?"),
            ("How do I make copy?", "No, not copy. Coffee!", "How do I make coffee?"),
            ("How do I make copy?", "No, not copy but coffee.", "How do I make coffee?"),
            ("How do I make copy?", "I said coffee, not copy.", "How do I make coffee?"),
            ("How do I make copy?", "No, I said how do I make coffee", "How do I make coffee?"),
            ("How do I make copy?", "Sorry, I meant: How do I make coffee?", "How do I make coffee?"),
            ("How do I make copy?", "not copy coffee", "How do I make coffee?"),
            ("My name is Anna.", "No, I said Ana.", "My name is Ana."),
            ("my sister lives in Perris", "I meant Paris.", "My sister lives in Paris"),
            ("What is the whether in Oslo?", "I said weather.", "What is the weather in Oslo?"),
            ("Tell me about new work.", "No, I said New York.", "Tell me about New York."),
            ("Is the see cold, or the lake?", "Not see, sea.", "Is the sea cold, or the lake?"),
        ):
            self.assertEqual(corrected(before, words), after, words)

    def test_an_ordinary_turn_stays_one(self):
        for before, words in (
            ("Shall I cook pasta?", "No, I don't like it."),
            ("Shall I cook pasta?", "No."),
            ("Shall I cook pasta?", "No, I said no."),
            ("What time is it?", "No, I said hello."),
            ("Which car is faster?", "I meant the red one."),
            ("Tell me a story.", "I said hello to her yesterday and she did not answer."),
            ("Should I drink tea or coffee?", "Not coffee, tea."),
            ("Should I drink tea or coffee?", "Tea, not coffee."),
            ("How do I make copy for the office?", "No, I said coffee."),  # Copy or office: not sure.
            ("How do I make coffee?", "I said coffee."),  # Nothing to put right.
            ("How do I make coffee?", "Not tea, coffee."),
            ("How do I make coffee?", "I'm not sure, maybe with milk."),
            ("How do I make coffee?", "Why not?"),
            ("How do I make coffee?", "What did I say?"),
            ("Copy that, and copy this.", "Not copy, coffee."),
            ("Is it really true?", "Not really sure."),
            ("Is it really true?", "Not really."),
            ("", "No, I said coffee."),
        ):
            self.assertIsNone(corrected(before, words), words)

import unittest

from orbitpat.router import pick_tier

ONE_EXCHANGE = [{"role": "user", "content": "0"}, {"role": "assistant", "content": "1"}]
ALONE = {
    "fast": (
        "What is the capital of China?",
        "How many moons does Mars have?",
        "Who wrote Hamlet?",
        "Hello!",
        "What is 4 times 3?",
        "Define empathy.",
        "What is the capital of Brazil?",
        "How tall is Everest?",
        "When was Mozart born?",
    ),
    "balanced": (
        "Explain why the sky is blue.",
        "How do I make soup?",
        "Tell me a story.",
        "Describe the northern lights.",
        "What is a good password?",
        "I am looking for some help",
        "Can you help me plan a walk?",
        "Summarize this paragraph.",
        "Write a poem.",
    ),
    "deep": (
        "Prove that there are infinitely many primes.",
        "Which is better for a small boat, solar or wind?",
        "Compare 17 times 3 and 12 times 4.",
        "Diagnose the error in this algorithm.",
        "What is 3 plus 2 times 9?",
        "What are the trade-offs of solar and wind?",
        "Why is it blue? How does that change at sunset?",
        "Write a Python function to sort a list.",
        "Create a detailed plan for my trip.",
        "Debug my code.",
    ),
}
FOLLOW_UPS = (
    ("What city did you just name?", "fast", "fast"),
    ("Why?", "deep", "deep"),
    ("What about Japan?", "fast", "balanced"),
    ("What is the capital of France?", "deep", "fast"),
    ("Explain it in more detail.", "deep", "deep"),
    ("Compare that to Madrid.", "fast", "deep"),
)


class RouterTest(unittest.TestCase):
    def test_single_questions(self):
        for tier, questions in ALONE.items():
            for question in questions:
                with self.subTest(question):
                    self.assertEqual(pick_tier(question)[0], tier)

    def test_follow_ups_use_the_previous_turn(self):
        for question, previous, expected in FOLLOW_UPS:
            with self.subTest(question):
                self.assertEqual(pick_tier(question, ONE_EXCHANGE, previous)[0], expected)

    def test_manual_choice_wins(self):
        for tier in ALONE:
            self.assertEqual(pick_tier("Solve a puzzle", choice=tier), (tier, "Manual choice"))
        with self.assertRaises(ValueError):
            pick_tier("hi", choice="other")

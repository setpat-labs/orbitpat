import unittest

from orbitpat.sentences import HOW_TO_SAVE, LONGEST, STATEMENT, clean, cut, honest

ANSWERS = {
    "Mars has two moons. They are Phobos and Deimos.": ["Mars has two moons.", "They are Phobos and Deimos."],
    "Dr. Smith met Mr. J. R. Jones at St. Mary's. He left.": [
        "Dr. Smith met Mr. J. R. Jones at St. Mary's.",
        "He left.",
    ],
    "It is 3.5 km, e.g. a short walk. Go!": ["It is 3.5 km, e.g. a short walk.", "Go!"],
    "Pi is about 3.14. It never ends.": ["Pi is about 3.14.", "It never ends."],
    "It was 1969. Then came No. 5 in the U.S. Navy.": ["It was 1969.", "Then came No. 5 in the U.S. Navy."],
    "It began on Jan. 5, 1900. It ended in Feb. Nobody knew.": [
        "It began on Jan. 5, 1900.",
        "It ended in Feb.",
        "Nobody knew.",
    ],
    "No. That is wrong.": ["No.", "That is wrong."],
    "Come at 5 p.m. We eat at 6 p.m. on Sundays.": ["Come at 5 p.m.", "We eat at 6 p.m. on Sundays."],
    "Apples, pears, etc. are fruit. Well... maybe.": ["Apples, pears, etc. are fruit.", "Well... maybe."],
    'She said "Stop!" Then (at last.) He did.': ['She said "Stop!"', "Then (at last.)", "He did."],
    "**Yes.** **It** is.": ["Yes.", "It is."],
    "I know *The Hobbit*, `Emma` and 3 * 4.": ["I know The Hobbit, Emma and 3 * 4."],
    "Three things:\n1. Red\n2. Green. It is dark\n3. Blue": [
        "Three things:",
        "1. Red",
        "2. Green.",
        "It is dark",
        "3. Blue",
    ],
    "1) Boil it. 2) Eat it.": ["1) Boil it.", "2) Eat it."],
    "The answer is 1. That is odd.": ["The answer is 1.", "That is odd."],
    "no full stop": ["no full stop"],
    "": [],
}


class SentencesTest(unittest.TestCase):
    def test_whole_answers(self):
        for answer, sentences in ANSWERS.items():
            with self.subTest(answer):
                self.assertEqual(cut(clean(answer), finished=True), sentences)

    def test_more_text_never_changes_an_earlier_sentence(self):
        """What was said cannot be taken back, however the model cuts its text into pieces."""
        for answer in (*ANSWERS, "A rather long sentence, number one. " * 12, "Yes. " * 70):
            whole, before = cut(clean(answer), finished=True), []
            for end in range(len(answer) + 1):
                now = cut(clean(answer[:end]))
                # Once the answer is too long, its last sentence is held back until the end.
                self.assertEqual(now[: len(before)], before[: len(now)], answer[:end])
                before = max(before, now, key=len)
            self.assertEqual(whole[: len(before)], before, answer)
            self.assertEqual(" ".join(whole), clean(answer), "nothing is lost")

    def test_a_sentence_is_ready_when_the_next_one_begins(self):
        self.assertEqual(cut("It is 3."), [], "this can still become 3.5")
        self.assertEqual(cut("It is 3. T"), ["It is 3."])

    def test_long_answers_are_shortened(self):
        self.assertLessEqual(len(clean("word " * 100)), LONGEST)
        self.assertTrue(clean("word " * 100).endswith("word…"))
        short = "A first sentence that fits. "
        self.assertEqual(clean(short + "Word " * 100), short.strip(), "better nothing than half a sentence")

    def test_no_answer_claims_to_have_noted_something(self):
        hint = HOW_TO_SAVE
        for answer, shown in {
            "I have noted that your sister is named Freja and she is a nurse.": hint,
            "Okay, I've noted that Dr. Holm is your doctor. Is there more?": f"{hint} Is there more?",
            "Got it, I'll remember that Tom is allergic to nuts.": hint,
            "Got it, I’ll keep that in mind.": hint,
            "I won't forget that you need milk. I'll remember that.": hint,
            "That's good to know, I'll remember where your car is. I have saved it.": hint,
            "I have added milk to your list.": hint,
            "Noted!": hint,
            "Yes, I noted that Anna's birthday is on 4 May.": hint,
            "I saved that in today's note.": hint,
            'I have noted that Tom is allergic, so please start with "Remember that" to keep it.': hint,
        }.items():
            self.assertEqual(honest(answer), shown)
        for answer in (
            'If you start with "Remember that", I will save it.',
            "I can't save that for you.",
            "I will remember that summer, the sea and you.",
            "I'll keep it short: no.",
            "I will write this poem for you.",
            "She noted that the door was open.",
            "That's a lovely name.",
            hint,
        ):
            self.assertEqual(honest(answer), answer)

    def test_what_only_tells_something(self):
        for words in (
            "my sister is called Freja and she is a nurse",
            "My car is parked on level three.",
            "my name is Tom and I live in Leeds",
            "Tom is allergic to nuts",
            "Anna's birthday is on 4 May",
            "Lea's teacher is called Mrs Brown",
            "it's my birthday on Friday",
            "Okay, I need milk",
            "don't forget that I need milk",
            "Keep in mind that Tom is allergic to nuts",
        ):
            self.assertTrue(STATEMENT.fullmatch(words), words)
        for words in (
            "Are you sure you saved it",
            "Have you noted it",
            "So it is in my notes now",
            "How do you say I won't forget you in Spanish",
            "what is a polite way to say I will keep that in mind",
            "Write a text message that says I will remember your birthday",
            "Write a sentence with the words I have noted",
            "I need a thank you letter for my teacher",
            "Who is the chemist Marie Curie",
            "I'd like a promise from a knight",
            "My sister is called Freja, isn't that nice?",
        ):
            self.assertFalse(STATEMENT.fullmatch(words), words)

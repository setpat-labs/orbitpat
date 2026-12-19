import datetime
import unittest

from orbitpat import context
from orbitpat.reckon import answer, numerals

NOW = datetime.datetime(2026, 12, 19, 14, 5)  # A Saturday.
KNOWN = {
    "What is 347 plus 589?": "That is 936.",
    "What's one thousand two hundred divided by sixteen?": "That is 75.",
    "What is 4,312 times 27?": "That is 116,424.",
    "what is 5 plus 3 times 2": "That is 11.",
    "What is 18 percent of 250?": "That is 45.",
    "What is 10 divided by 3?": "That is about 3.33.",
    "What's 2 to the power of 12?": "That is 4,096.",
    "What is the square root of two hundred and twenty-five?": "The square root of 225 is 15.",
    "How many kilometres is 26 miles?": "26 miles is about 41.8 kilometres.",
    "Convert two and a half miles to kilometers": "2.5 miles is about 4.02 kilometres.",
    "How many feet are in a mile?": "1 mile is 5,280 feet.",
    "What is 350 degrees Fahrenheit in Celsius?": "350 degrees Fahrenheit is about 177 degrees Celsius.",
    "How much is a 15 percent tip on 64 dollars?": "The tip is 9.60 dollars, so 73.60 dollars in all.",
    "Split a bill of 86 euros between four people.": "Each pays 21.50 euros.",
    "A shirt costs 80 dollars and is 25 percent off. What do I pay?": "You pay 60 dollars.",
    "What day is it?": "It is Saturday.",
    "What's the date tomorrow?": "Tomorrow is Sunday, 20 December.",
    "How many days is it until Christmas?": "It is 6 days until Friday, 25 December.",
    "How many days are there between March 3rd and April 10th?": "It is 38 days.",
    "What weekday was the 3rd of May 1999?": "3 May 1999 was a Monday.",
    "What time is it?": "It is 14:05.",
    "How long is it from 10:30 at night until 6:15 in the morning?": "That is 7 hours and 45 minutes.",
    "If I start at 9:45 and it takes two and a half hours, when am I done?": "That is 12:15.",
}
# Not sums, not clear, or impossible: these are for the model.
OTHER = (
    "What is 5 divided by 0?", "What is 9/11?", "What is 24/7?", "What is 1984?", "Call 555-1234",
    "What is love times two?", "How much is 5 pounds in dollars?", "What time is it in Tokyo?",
    "How many days until February 30th?", "How many days has it been since June?", "When is Christmas?",
    "What is 99 to the power of 99?", "How many grams are in a cup?", "What is one?", "Hello", "", "?",
    "If today is Wednesday, what day is it in three days?", "How long is a football match?",
)  # fmt: skip


class ReckonTest(unittest.TestCase):
    def test_known_answers(self):
        for words, sentence in KNOWN.items():
            with self.subTest(words):
                self.assertEqual(answer(words, NOW), sentence)

    def test_everything_else_is_for_the_model(self):
        for words in OTHER:
            with self.subTest(words):
                self.assertIsNone(answer(words, NOW))

    def test_numbers_in_words(self):
        for words, digits in (
            ("two hundred and twenty five", "225"),
            ("seven eight", "7 8"),
            ("three thousand and six", "3006"),
            ("2 million", "2000000"),
            ("salt and pepper", "salt and pepper"),
        ):
            self.assertEqual(numerals(words), digits)

    def test_nothing_is_searched_for_a_sum(self):
        self.assertEqual(context.gather([lambda words: self.fail("searched")], "What is 2 plus 2?"), [])


if __name__ == "__main__":
    unittest.main()

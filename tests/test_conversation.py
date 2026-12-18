"""Which words end a conversation."""

import unittest

from orbitpat.ui.hands_free import stops


class StopWordsTest(unittest.TestCase):
    def test_a_whole_request_to_stop_ends_it(self):
        for words in (
            "Stop.",
            "Stop listening.",
            "Okay, stop.",
            "OK stop now",
            "Please stop listening, Orbit.",
            "No, stop it!",
            "Stop the conversation",
            "Let’s end the chat.",
            "You can stop recording now, thanks.",
            "That's all.",
            "That is all for now",
            "That will be all, thank you.",
            "Goodbye!",
            "Okay, bye bye.",
            "Thanks, goodbye Hermes.",
            "Quit.",
            "stop stop stop stop stop stop stop",  # What the recogniser made of "Stop listening" once.
            "Okay Okay Stop Okay Okay Okay Okay",
        ):
            self.assertTrue(stops(words), words)

    def test_a_sentence_that_only_contains_the_words_goes_to_hermes(self):
        for words in (
            "How do I stop a nosebleed?",
            "When did the war stop?",
            "Stop the music.",
            "The bus stopped at the end of the road.",
            "Why can't I stop thinking about it?",
            "Is that all you know?",
            "That's all I wanted to hear about Mars. What about Venus?",
            "How do you say goodbye in French?",
            "What happens at the end of the conversation?",
            "No.",
            "Okay okay okay.",
            "Okay.",
            "",
        ):
            self.assertFalse(stops(words), words)

"""Which words end a conversation."""

import unittest

from orbitpat.ui.hands_free import noise, stops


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
            "Stopped.",
            "Can you stop?",
            "Could you stop listening?",
            "Stop listening to me.",
            "I want to stop.",
            "Let's stop here.",
            "That's enough.",
            "Okay, that's it.",
            "That's it, thanks.",
            "Never mind.",
            "I'm done.",
            "We're done.",
            "Done.",
            "Enough.",
            "Be quiet.",
            "Shut up.",
            "Good night.",
            "See you later.",
            "Bye for now.",
            "Thank you, goodbye.",
            "Stop. Thank you.",
            "Cancel.",
            "Exit.",
            "Pause.",
            "No more questions.",
            "Turn off the microphone.",
            "Stop! Stop!",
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
            "Well done.",
            "Well done, Orbit.",
            "Finish.",
            "Finish it.",
            "Finish that.",
            "Can you finish?",
            "Please finish.",
            "Could you finish that?",
            "Cancel that.",
            "Close it.",
            "So that's it?",
            "Is that enough?",
            "Done?",
            "Stop the chat about cats.",
            "Can you stop the washing machine?",
            "I want to stop smoking.",
            "Is that it?",
            "That's it for the first question, now the second.",
            "Never mind the weather, what about the traffic?",
            "I'm done with work at five.",
            "Good night is what I say to my children.",
            "How do I cancel a subscription?",
            "Where is the exit?",
            "Be quiet is rude, isn't it?",
            "Thank you.",
            "Thanks.",
            "Bye.",
            "Bye-bye.",
            "You",
            "Thanks for watching!",
            "Okay okay okay.",
            "Okay.",
            "",
        ):
            self.assertFalse(stops(words), words)

    def test_what_is_heard_in_noise_is_no_turn_at_all(self):
        for words in ("Bye.", "Bye-bye.", "Thank you.", "Thank you. Thank you.", "Thanks for watching!", "you"):
            self.assertTrue(noise(words), words)
        for words in ("Okay, bye.", "Thank you for the answer.", "Thanks.", "Are you there?", "Goodbye.", "Stop."):
            self.assertFalse(noise(words), words)

    def test_an_answer_to_a_question_from_hermes_does_not_end_it(self):
        for words in ("Done.", "Yes, that's it.", "Enough.", "I'm done.", "Okay, that's enough.", "No, we're done."):
            self.assertTrue(stops(words), words)
            self.assertFalse(stops(words, asked=True), words)
        for words in ("Stop.", "Okay, stop listening.", "That's all.", "Never mind.", "Goodbye.", "Can you stop?"):
            self.assertTrue(stops(words, asked=True), words)
        for words in ("Done, goodbye.", "Enough, thanks, bye.", "That's it, bye."):
            self.assertTrue(stops(words, asked=True), words)

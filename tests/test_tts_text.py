"""The text side of the voices. Needs neither espeak-ng nor a voice."""

import unittest

from orbitpat.workers import tts


class TextTest(unittest.TestCase):
    def test_joined_vowels_become_one_token(self):
        points, tokens = tts.phoneme_table({"_": [0], "a": [14], "ɪ": [74], "s": [31], "aɪ": [161], "\n": [9]})
        joined = points["aɪ"]
        self.assertGreaterEqual(joined, tts.PRIVATE_USE)
        self.assertEqual(tts.to_points("saɪs", points), [ord("s"), joined, ord("s")])
        self.assertEqual(tts.to_points("a?ɪ", points), [ord("a"), ord("ɪ")], "unknown phonemes are skipped")
        self.assertEqual(tokens, f"_ 0\na 14\nɪ 74\ns 31\n{chr(joined)} 161\n")

    def test_sentences_keep_punctuation_and_numbers(self):
        self.assertEqual(
            tts.sentences("Well, 3.5 is enough. Is it?  Yes", str.upper), ["WELL, 3.5 IS ENOUGH.", "IS IT?", "YES."]
        )
        self.assertEqual(tts.sentences("It costs 10,000...", str.upper), ["IT COSTS 10,000."])
        self.assertEqual(tts.sentences("  ", str.upper), [])
        self.assertEqual(tts.sentences("Two: one; none", str.upper), ["TWO, ONE, NONE."])

    def test_metadata_is_valid_protobuf(self):
        # Field 14, 10 bytes: field 1 "k", field 2 "value".
        self.assertEqual(tts.metadata({"k": "value"}), b"\x72\x0a\x0a\x01k\x12\x05value")
        self.assertEqual(tts.field(1, b"x" * 300)[:3], b"\x0a\xac\x02")

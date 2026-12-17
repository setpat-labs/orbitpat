import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import bench, models
from orbitpat.config import Config
from orbitpat.speech import Speech

# One right and one wrong answer for each question, in order.
ANSWERS = (
    ("The capital is Canberra.", "Sydney."),
    ("Beijing.", "How can I help?"),
    ("Mars has two moons, Phobos and Deimos.", "Mars has no moons."),
    ("Jupiter.", "The Sun."),
    ("The symbol is Au.", "The symbol is Ag, not aurum."),
    ("William Shakespeare", "Christopher Marlowe"),
    ("In 1969.", "In 1968."),
    ("Water boils at 100°C.", "At 1000 degrees."),
    ("Eight legs.", "Six legs."),
    ("The femur, or thigh bone.", "The humerus."),
    ("12", "16, not 120."),
    ("17 plus 26 is 43.", "33"),
    ("It is 12.", "It is 16."),
    ("Saturday.", "Friday."),
    ("Yes.", "Yes, of course."),
    ("T-E-N-A-L-P", "tnelpa"),
    ("Red, yellow, blue", "The three primary colours are red, yellow, and blue."),
)


class BenchTest(unittest.TestCase):
    def test_scoring(self):
        for (question, pattern), (right, wrong) in zip(bench.QUIZ, ANSWERS, strict=True):
            with self.subTest(question):
                self.assertTrue(bench.correct(right, pattern))
                self.assertFalse(bench.correct(wrong, pattern))

    def test_report(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = Config(data_dir=Path(folder.name))
        with self.assertRaisesRegex(RuntimeError, "no model"):
            bench.run(settings, show=lambda line: None)
        for slot in ("quick", "deep"):
            settings.model_path(slot).parent.mkdir(exist_ok=True)
            settings.model_path(slot).touch()
        right = {question + bench.STYLE: answer for (question, _), (answer, _) in zip(bench.QUIZ, ANSWERS, strict=True)}

        def details(backend, slot, question, on_part=lambda text: None):
            answer = right.get(question, "Hello.") if slot == "deep" else "I do not know."
            on_part(answer + " And")
            timings = {"prompt_ms": 250, "predicted_per_second": 8.0, "predicted_n": 20}
            return {"answer": answer, "load": 1.5, "timings": timings}

        lines, spoken = [], []
        voice = mock.patch.object(Speech, "voice", lambda speech, text, name: spoken.append(text))
        with voice, mock.patch.object(models.LlamaBackend, "details", details):
            report = bench.run(settings, show=lines.append)
        self.assertEqual({slot: r["correct"] for slot, r in report["models"].items()}, {"quick": 0, "deep": 17})
        self.assertEqual(report["models"]["deep"]["first_token_seconds"], 0.25)
        self.assertEqual(spoken[:2], ["", "I do not know."], "the voice is loaded, then says the first sentence")
        self.assertEqual(len(spoken), 2 + 2 * len(bench.QUIZ), "one sentence for each question")
        self.assertIsNotNone(report["models"]["deep"]["first_word_seconds"])
        self.assertTrue(any("everyday" in line and "not installed" in line for line in lines))
        (saved,) = (settings.data_dir / "bench").glob("*.json")
        self.assertEqual(json.loads(saved.read_text()), report)
        self.assertIn(str(saved), lines[-1])

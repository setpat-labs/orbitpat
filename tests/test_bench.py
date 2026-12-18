import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import agent, audio, bench, bench_parts, context, models, notes
from orbitpat.config import Config
from orbitpat.speech import Speech
from orbitpat.wiki import Wiki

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
        self.assertEqual(report["models"]["quick"]["words_per_second"], 1.6, "4 words in 20 tokens, 8 tokens/s")
        self.assertTrue(any("search in 500 notes" in line for line in lines))
        self.assertEqual(spoken[:2], ["", "I do not know."], "the voice is loaded, then says the first sentence")
        self.assertEqual(len(spoken), 2 + 2 * len(bench.QUIZ), "one sentence for each question")
        self.assertIsNotNone(report["models"]["deep"]["first_word_seconds"])
        self.assertTrue(any("everyday" in line and "not installed" in line for line in lines))
        self.assertEqual(report["recogniser"], "Whisper base.en (run ./install.sh for Parakeet)")
        self.assertFalse(any("Hears with" in line for line in lines), "the speech packages are not installed")
        (saved,) = (settings.data_dir / "bench").glob("*.json")
        self.assertEqual(json.loads(saved.read_text()), report)
        self.assertIn(str(saved), lines[-1])

    def test_the_run_names_the_recogniser_and_says_when_it_gave_way(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = Config(data_dir=Path(folder.name))
        settings.speech_python.parent.mkdir(parents=True)
        settings.speech_python.touch()
        lines, loaded = [], []
        with mock.patch.object(Speech, "hear", lambda speech: loaded.append(speech)):
            with self.assertRaisesRegex(RuntimeError, "no model"):
                bench.run(settings, show=lines.append)
        self.assertEqual(len(loaded), 1, "it is loaded, so that one that cannot load has given way")
        self.assertEqual(lines[1], "Hears with Whisper base.en (run ./install.sh for Parakeet).")

    def test_parts(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        vault = Path(folder.name) / "my vault"
        settings = Config(data_dir=Path(folder.name), vault=vault, wikipedia=False, notes=False)
        for path in (settings.speech_python, settings.model_path("quick"), settings.wikipedia_dir / "a.zim"):
            path.parent.mkdir(parents=True)
            path.touch()
        settings.hermes_home.mkdir(parents=True)
        clips, turns, vaults, spoken, lines = [], [], [], [], []

        def reply(session, words, history, tier, on_part):
            turns.append((tier, words, len(history)))
            on_part("Yes. And")
            return "Yes. And more."

        def find(store, words):
            vaults.append(store.vault)
            self.assertEqual(len(list(store.vault.glob("*.md"))), bench_parts.NOTES)
            return [context.Snippet("Note", "Note 1", "Shelf 1")]

        with (
            mock.patch.object(agent.Hermes, "reply", reply),
            mock.patch.object(Speech, "voice", lambda speech, text, name: spoken.append(text) or b"wav"),
            mock.patch.object(audio, "to_pcm", lambda wav: b"\1" * 10),
            mock.patch.object(Speech, "hear", lambda speech, pcm: clips.append(pcm) or "text"),
            mock.patch.object(Wiki, "find", lambda wiki, words: []),
            mock.patch.object(notes.Notes, "find", find),
        ):
            questions = [question for question, _ in bench.QUIZ]
            results = bench_parts.measure(settings, questions, bench.ask_aloud, lines.append)
        self.assertEqual(list(results["hermes"]), ["quick"])
        self.assertEqual(
            list(results["parts"]), ["speech to text, 5 s", "text to speech, 1 line", "search in 500 notes"]
        )
        self.assertEqual(spoken.count("Yes."), 6, "only the first sentence counts towards the first word")
        self.assertEqual(turns, [("fast", words, 2 * i) for i, words in enumerate(questions[:6])])
        self.assertEqual({len(clip) for clip in clips}, {5 * 16000 * 2}, "exactly five seconds")
        self.assertEqual(len(clips), bench_parts.REPEATS + 1)
        self.assertNotIn(vault, vaults)
        self.assertFalse(vaults[0].exists(), "the made-up notes are removed")
        self.assertTrue(any("deep" in line and "not installed" in line for line in lines))
        self.assertTrue(any("Wikipedia" in line and "failed: no result" in line for line in lines))

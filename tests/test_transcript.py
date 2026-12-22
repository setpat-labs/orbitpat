"""The saved conversation and its summary, without a window."""

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import processes
from orbitpat.config import Config, architecture
from orbitpat.transcript import RECENT, SUMMARY, WINDOW, Summariser, Transcript, Turn


def turn(i):
    return Turn(f"Question {i}", "Hermes", answer=f"Answer {i}", found="Note “Lockers”")


class TranscriptTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data/conversation.json"
        self.chat = Transcript(self.path)

    def fill(self, count):
        for i in range(count):
            self.chat.add(turn(i))
        self.chat.save()

    def test_a_misheard_exchange_can_be_taken_back(self):
        self.fill(WINDOW + 1)
        skipped, last, early = self.chat.skipped, self.chat.turns[-1], self.chat.turns[0]
        self.assertTrue(self.chat.remove(last))
        self.assertFalse(self.chat.remove(last) or self.chat.remove(turn(3)), "only the exchange itself, not its twin")
        self.assertEqual((self.chat.skipped, len(self.chat.turns)), (skipped, WINDOW))
        self.assertNotIn(last.words, [message["content"] for message in self.chat.messages("Why?")])
        self.assertTrue(self.chat.remove(early))
        self.assertEqual(self.chat.skipped, skipped - 1, "Hermes still gets the same exchanges")

    def test_everything_survives_a_restart(self):
        self.fill(6)
        self.chat.fold(self.chat.turns[0], "The user likes “Öl” & tea.")
        again = Transcript(self.path)
        self.assertEqual((again.turns, again.summary), (self.chat.turns, ["The user likes “Öl” & tea."]))
        self.assertEqual(again.turns[0], turn(1))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600, "nobody else on the device can read it")
        self.assertEqual(os.listdir(self.path.parent), [self.path.name])

    def test_map_sources_follow_retained_turns_without_restoring_a_display(self):
        self.fill(3)
        prompt, answer = self.chat.turns[1:]
        prompt.map_source, answer.map_source = ("prompt", "1"), ("model", "a" * 64)
        self.chat.remove(self.chat.turns[0])
        self.chat.save()
        data = json.loads(self.path.read_text())
        self.assertEqual(data["map_sources"], [[0, "prompt", "1"], [1, "model", "a" * 64]])
        for item in data["turns"]:
            Turn(**item)  # Older readers accept the unchanged per-turn schema.
        again = Transcript(self.path)
        self.assertTrue(all(not (t.last_map or t.mapped_places or t.lookup) for t in again.turns))
        again.fold(again.turns[0], "A prompt.")
        self.assertEqual(Transcript(self.path).turns[0].map_source, answer.map_source)
        for invalid in ([2, "prompt", "0"], [0, "prompt", "3"], [0, "model", "Italy"], [0, "unknown", "0"]):
            self.path.write_text(json.dumps(dict(data, map_sources=[invalid])))
            self.assertFalse(Transcript(self.path).turns)

    def test_a_damaged_file_is_ignored_and_replaced(self):
        self.fill(1)
        whole = self.path.read_bytes()
        good = json.loads(whole)["turns"][0]
        damaged = [b"", whole[:-20], b"\xff\xfe", b"[]", b"null", b"{}", b"[" * 100000]
        damaged += [
            json.dumps(data).encode()
            for data in (
                {"summary": None, "turns": []},
                {"summary": [1], "turns": [good]},
                {"summary": [], "turns": "no"},
                {"summary": [], "turns": [{**good, "answer": None}]},
                {"summary": [], "turns": [{**good, "other": 1}]},
            )
        ]
        for data in damaged:
            with self.subTest(data[:60]):
                self.path.write_bytes(data)
                chat = Transcript(self.path)
                self.assertEqual((chat.turns, chat.summary, chat.messages("Remember?")), ([], [], []))
                chat.add(turn(7))
                chat.save()
                self.assertEqual(Transcript(self.path).turns, [turn(7)])

    def test_legacy_map_history_can_include_private_places_from_before_the_last_map(self):
        private_map = Turn("How far is it from Porto?", "Hermes", answer="420 kilometres.", found="map (GeoNames)")
        history = Turn(
            "Which maps did you show me?", "Hermes", answer="Maps in this conversation showed Lisbon, Madrid, Porto."
        )
        public_map = Turn("Show me Lisbon on the map.", "Hermes", answer="Here is Lisbon.", found="map (GeoNames)")
        last = Turn("Which city did you just show me?", "Hermes", answer="The last map showed Lisbon.")
        public_history = Turn(history.words, "Hermes", answer="Maps in this conversation showed Lisbon.")
        unavailable = Turn(history.words, "Hermes", answer="I can't confirm which maps appeared in this conversation.")
        note = Turn(
            "Where does my brother live?", "Hermes", answer="Your brother lives in Madrid.", found="Note “Family”"
        )
        public_history.map_answer_scope = "public"
        public_history.public_map_answer = True
        for exchange in (public_map, public_history, note, private_map, public_map, last, history, unavailable):
            self.chat.add(exchange)
        self.chat.save()

        restored = Transcript(self.path)
        self.assertEqual(restored.turns[-2].answer, history.answer)
        self.assertEqual(
            [turn.model_answer for turn in restored.turns],
            [public_map.answer, public_history.answer, "", "", public_map.answer, "", "", unavailable.answer],
        )
        restored.save()
        reopened = Transcript(self.path)
        self.assertEqual(reopened.turns[-2].found, history.found)
        self.assertFalse(reopened.turns[-2].model_answer)

    def test_old_map_miss_and_uncredited_distance_do_not_supply_model_context(self):
        source = Turn("Where does my brother live?", "Hermes", answer="Your brother lives in Madrid.")
        miss = Turn("Show me a map of Atlantis.", "Hermes", answer="No Atlantis.", found="map (GeoNames)")
        recap = Turn("Which city did you just show me?", "Hermes", answer="The last map showed Madrid and Porto.")
        for pronoun in ("it", "that"):
            distance = Turn(
                f"How far is {pronoun} from Porto?",
                "Hermes",
                answer="In a straight line, Madrid is about 420 kilometres from Porto. Any real route is longer.",
            )
            for credit in ("", "map (GeoNames)"):
                distance.found = credit
                self.chat.turns = [source, distance, miss, recap]
                self.chat.save()
                restored = Transcript(self.path)
                self.assertEqual(restored.turns, self.chat.turns)
                self.assertEqual([turn.model_answer for turn in restored.turns], ["", "", miss.answer, ""])
                restored.save()
                self.assertNotIn("Madrid", str(Transcript(self.path).messages("Why?")))

    def test_an_explicit_local_scope_survives_conflicting_records_and_missing_credit(self):
        reply = Turn("Show me that on the map.", "Hermes", answer="Madrid is in Spain.")
        self.chat.add(reply)
        self.chat.save()
        good = json.loads(self.path.read_text())
        for scopes in (
            [[0, "local"]],
            [[0, "local"], [0, "public"]],
            [[0, "public"], [0, "local"]],
            [[0, "local"], [0, "unsupported"]],
        ):
            with self.subTest(scopes=scopes):
                self.path.write_text(json.dumps({**good, "map_answer_scopes": scopes}))
                restored = Transcript(self.path)
                self.assertEqual(restored.history()[-1]["content"], reply.answer)
                self.assertFalse(restored.turns[0].model_answer)
                restored.save()
                self.assertEqual(json.loads(self.path.read_text())["map_answer_scopes"], [[0, "local"]])
                self.assertFalse(Transcript(self.path).turns[0].model_answer)

    def test_a_relative_location_stays_local_after_its_private_source_is_removed(self):
        source = Turn("Where does my brother live?", "Hermes", answer="Your brother lives in Madrid.", found="Note")
        split = Turn("How far is it from Hamburg to", "Hermes", answer="What is the destination from Hamburg?")
        ordinary = Turn("What do birds eat?", "Hermes", answer="Seeds.")
        for pronoun in ("it", "that"):
            reply = Turn(f"Show me {pronoun} on the map.", "Hermes", answer="Madrid is in Spain.")
            self.chat.turns = [source, reply, split, ordinary]
            self.chat.save()
            restored = Transcript(self.path)
            self.assertEqual(restored.turns, self.chat.turns)
            self.assertEqual([turn.model_answer for turn in restored.turns], ["", "", split.answer, ordinary.answer])
            restored.remove(restored.turns[0])
            restored.save()
            self.assertEqual(json.loads(self.path.read_text())["map_answer_scopes"], [[0, "local"]])
            self.assertFalse(Transcript(self.path).turns[0].model_answer)

    def test_only_a_matching_public_recap_record_with_valid_scope_has_authority(self):
        recap = Turn("Which maps did you show me?", "Hermes", answer="Maps showed Madrid and Porto.")
        recap.map_answer_scope = "public"
        recap.public_map_answer = True
        self.chat.add(recap)
        self.chat.save()
        good = json.loads(self.path.read_text())
        self.assertEqual(Transcript(self.path).turns[0].model_answer, recap.answer)
        for changes in (
            {"public_map_answers": None},
            {"public_map_answers": [[0, recap.words, "Maps showed other places."]]},
            {"public_map_answers": good["public_map_answers"] * 2},
            {"map_answer_scopes": [[0, "local"], [0, "public"]]},
            {"map_answer_scopes": [[0, "public"], [0, "local"]]},
            {"map_answer_scopes": [[0, "unsupported"], [0, "public"]]},
            {"map_answer_scopes": [[True, "public"]]},
            {"map_answer_scopes": {"0": "public"}},
        ):
            with self.subTest(changes=changes):
                self.path.write_text(json.dumps({**good, **changes}))
                restored = Transcript(self.path)
                self.assertEqual(restored.turns[0].answer, recap.answer)
                self.assertFalse(restored.turns[0].model_answer)
                restored.save()
                self.assertFalse(Transcript(self.path).turns[0].model_answer)

    def test_a_legacy_map_recap_stays_local_when_its_earlier_turn_rolls_out(self):
        old = Turn("Where does my brother live?", "Hermes", answer="Madrid.", found="Note “Family”")
        self.chat.add(old)
        for i in range(39):
            self.chat.add(Turn(f"Question {i}", "Hermes", answer=f"Answer {i}"))
        recap = Turn("Which maps did you show me?", "Hermes", answer="Maps showed Madrid and Porto.")
        self.chat.add(recap)
        self.chat.save()

        restored = Transcript(self.path)
        self.assertNotIn(old, restored.turns)
        self.assertEqual(restored.history()[-1]["content"], recap.answer)
        self.assertNotIn("Madrid", str(restored.messages("Do you remember what we talked about?")))
        self.assertNotIn(recap.words, str(restored.messages("Do you remember what we talked about?")))
        runner = mock.Mock()
        runner.run.return_value = json.dumps({"answer": "The user asked about maps."})
        self.assertEqual(Summariser.ask(runner, restored.turns[-1], lambda: False), "")
        runner.run.assert_not_called()

    def test_unverified_saved_summary_is_kept_locally_alongside_new_summary(self):
        self.fill(10)
        data = json.loads(self.path.read_text())
        legacy = "The user asked about a relative in Madrid."
        data["summary"] = [legacy]
        self.path.write_text(json.dumps(data))
        chat = Transcript(self.path)
        self.assertEqual(chat.summary, [legacy])
        self.assertNotIn("Madrid", str(chat.messages("Do you remember?")))
        for i in range(9):
            chat.fold(chat.turns[0], f"Sentence {i} " + "word " * 100)
        reopened = Transcript(self.path)
        self.assertEqual(reopened.summary, chat.summary)
        self.assertEqual(reopened.summary[0], legacy)
        self.assertNotIn("Madrid", str(reopened.messages("What is Mars?")))
        self.assertIn("Sentence 8", str(reopened.messages("What is Mars?")))
        reopened.clear()
        self.assertFalse(Transcript(self.path).summary)

    def test_summary_count_requires_a_matching_saved_model_suffix(self):
        self.chat.summary = ["The user discussed Madrid."]
        self.chat._summary_local = 1
        self.chat.add(Turn("What do birds eat?", "Hermes", answer="Seeds."))
        self.chat.fold(self.chat.turns[0], "The user asked about birds.")
        good = json.loads(self.path.read_text())
        chat = Transcript(self.path)
        self.assertIn("birds", str(chat.messages("Why?")))
        self.assertNotIn("Madrid", str(chat.messages("Why?")))
        for changes in ({"summary_eligible": 2}, {"model_summary": None}):
            self.path.write_text(json.dumps({**good, **changes}))
            restored = Transcript(self.path)
            self.assertEqual(restored.summary, good["summary"])
            self.assertFalse(restored.messages("Why?"))

    def test_a_file_without_a_summary_is_fine(self):
        self.fill(1)
        self.path.write_text(json.dumps({"turns": json.loads(self.path.read_text())["turns"]}))
        self.assertEqual(Transcript(self.path).turns, [turn(0)])

    def test_a_crash_while_saving_keeps_the_old_file(self):
        self.fill(1)
        self.chat.add(turn(1))
        with mock.patch("orbitpat.transcript.json.dump", side_effect=OSError("disk full")):
            self.chat.save()
        self.assertTrue(self.chat.failed)
        self.assertEqual(Transcript(self.path).turns, [turn(0)])
        self.chat.clear()
        self.assertEqual(os.listdir(self.path.parent), [], "the half-written copy is deleted too")
        self.chat.clear()

    def test_hermes_gets_the_summary_and_what_came_after(self):
        self.fill(RECENT + 1)
        oldest = self.chat.turns[0]
        self.chat.fold(oldest, "The user has a dog named Biscuit.")
        self.chat.fold(oldest, "Twice.")
        messages = self.chat.messages("What is seven times eight?")
        self.assertEqual(messages[2:], [*self.chat.history()])
        self.assertTrue(messages[1]["content"].endswith("a dog named Biscuit."))
        self.assertEqual([m["content"] for m in messages[2:4]], ["Question 1", "Answer 1"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"] * (1 + RECENT))

    def test_only_questions_about_the_past_get_a_reminder(self):
        for i in range(2):
            self.chat.add(Turn(f"Question {i}", "Hermes", answer=f"Answer {i}"))
        self.chat.save()
        for words in ("What were we talking about yesterday?", "Do you remember my dog?", "What is Mars?"):
            self.assertEqual(len(self.chat.messages(words)), 4, "a new conversation has no past")
            again = Transcript(self.path).messages(words)
            self.assertEqual(len(again), 4 if "Mars" in words else 6)
        reminder = Transcript(self.path).messages("What did I tell you?")[-1]["content"]
        self.assertIn("Yes, I remember", reminder)
        self.assertIn("Question 0 Question 1", reminder)

    def test_restored_note_answers_never_reach_model_recall(self):
        """After restart a note credit has no file proof. Its exchange stays local, the question included."""
        self.fill(2)
        for words in ("What were we talking about yesterday?", "What is Mars?"):
            again = repr(Transcript(self.path).messages(words))
            for i in range(2):
                self.assertNotIn(f"Question {i}", again)
                self.assertNotIn(f"Answer {i}", again)
        self.assertEqual(len(Transcript(self.path).history()), 4, "the window still shows both exchanges")

    def test_the_beginning_rarely_changes(self):
        """What llama.cpp has read before costs no time, as long as everything before it is the same."""
        changes, before = 0, []
        for i in range(34):
            self.chat.add(turn(i))
            now = self.chat.messages("What is Mars?")
            changes += now[: len(before)] != before
            self.assertTrue(RECENT <= len(now) / 2 <= WINDOW or i < RECENT)
            self.assertEqual(now[-1]["content"], f"Answer {i}")
            before = now
        self.assertLessEqual(changes, 4)

    def test_the_summary_stays_short_and_drops_the_oldest(self):
        self.fill(30)
        for i in range(30):
            self.chat.fold(self.chat.turns[0], f"Sentence {i} " + "word " * 100)
            self.assertLessEqual(len(" ".join(self.chat.summary)), SUMMARY)
        self.assertTrue(self.chat.summary[-1].startswith("Sentence 29"))

    def test_exchanges_do_not_pile_up_without_a_model(self):
        self.fill(200)
        self.assertEqual(self.chat.turns[-1], turn(199))
        self.assertLess(len(self.chat.turns), 50)


# Stands in for the sandboxed Quick model.
MODEL = """
import json, sys
request = json.loads(sys.stdin.readline())
print(json.dumps({"answer": " The  user: " + request["question"].split("\\n\\n")[0]}))
"""


class SummariserTest(unittest.TestCase):
    def setUp(self):
        processes.closing.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name)
        (data / ".architecture").write_text(architecture() + "\n")
        self.summariser = Summariser(Config(data_dir=data))
        self.summariser.llama.command = lambda slot: [sys.executable, "-c", MODEL]

    def test_it_runs_on_the_processor_and_leaves_hermes_loaded(self):
        self.assertFalse(self.summariser.ready())
        self.assertFalse(self.summariser.llama.config.gpu)
        with mock.patch("orbitpat.warm.WarmModel.loaded", "Hermes"):
            self.assertEqual(
                self.summariser.ask(turn(1), self.summariser.start()), "The user: User: Question 1 Assistant: Answer 1"
            )
            refused = Turn("I have 600 dollars.", "Hermes", answer="I’m sorry, I can’t manage budgets.")
            summary = self.summariser.ask(refused, self.summariser.start())
            self.assertEqual(summary, "The user: User: I have 600 dollars.", "a refusal is not worth remembering")
            self.assertEqual(self.summariser.llama.loaded, "Hermes")
        self.assertFalse(processes.children)

    def test_it_can_be_stopped_at_any_time(self):
        self.summariser.llama.command = lambda slot: [sys.executable, "-c", "import time; time.sleep(60)"]
        stopped = self.summariser.start()
        self.summariser.stop()
        with self.assertRaises(RuntimeError):
            self.summariser.ask(turn(1), stopped)  # It was stopped before the process existed.
        stopped, errors = self.summariser.start(), []

        def ask():
            try:
                self.summariser.ask(turn(1), stopped)
            except RuntimeError as error:
                errors.append(error)

        before, thread = self.summariser.process, threading.Thread(target=ask)
        thread.start()
        while self.summariser.process is before:
            self.assertTrue(thread.is_alive())
        self.summariser.stop()
        thread.join(20)
        self.assertEqual(len(errors), 1)
        self.assertFalse(processes.children)

"""Ask-once backends and the Hermes process, with small stand-ins for the real programs."""

import contextlib
import dataclasses
import io
import json
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import agent, bench, config, models, processes, speech
from orbitpat.config import Config
from orbitpat.sentences import HOW_TO_SAVE, check_claims, cut
from orbitpat.workers import llama_server

ROOT = Path(__file__).resolve().parent.parent
# Answers like the real worker: one JSON line per request, plus noise that must be ignored.
ECHO = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print("a log line")
    print(json.dumps({"answer": sys.argv[1] + " " + json.dumps(request)}), flush=True)
"""

# Answers with the prompt it would give the model, like the real one. {answer} replaces that.
FAKE_HERMES = """
import json, os, urllib.request
class AIAgent:
    tools = None
    def __init__(self, **options):
        self.url = options["base_url"]
        self.part = options.get("stream_delta_callback")
    def _build_system_prompt(self, system_message=None):
        return "the documentation of Hermes Agent"
    def run_conversation(self, words, conversation_history):
        if ":18549" not in self.url:
            body = json.dumps({"messages": [words]}).encode()
            assert b"Hello." in urllib.request.urlopen(self.url + "/chat/completions", body).read()
        for text in ("You ", None, "are"):
            self.part(text)
        return {"final_response": ANSWER or self._build_system_prompt()}
"""
# A recogniser with a fault, in the worker's own protocol. Whisper has none. It is told its name as the real one is.
FAULTY = """
import json, sys
name, fault = sys.argv[2], "{fault}" if sys.argv[2] == "parakeet" else "none"
if fault == "cannot load":
    sys.exit("cannot load")
requests = open(0, "rb", buffering=0)
while line := requests.readline():
    size, got = json.loads(line)["bytes"], 0
    while got < size:
        got += len(requests.read(size - got))
    if size and fault == "fails on recordings":
        sys.exit("ended while recognising")
    print(json.dumps({{"answer": name + " " + str(size)}}), flush=True)
"""


def turns(count):
    return [{"role": ("user", "assistant")[i % 2], "content": str(i)} for i in range(count * 2)]


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name).resolve()
        (self.data / ".architecture").write_text(config.architecture() + "\n")
        self.config = Config(data_dir=self.data)
        for name in ("models/quick.gguf", "models/everyday.gguf", "models/deep.gguf", "colibri/coli"):
            path = self.data / name
            path.parent.mkdir(exist_ok=True)
            path.touch()
        (self.data / "llama").mkdir()
        processes.closing.clear()


class AskOnceTest(Fixture):
    def llama(self, program=ECHO, kind=models.LlamaBackend):
        """A backend whose llama.cpp process is a stand-in, started with the model's name."""
        (self.data / "llama/llama-server").touch()
        backend = kind(self.config)
        llama = getattr(backend, "llama", backend)
        llama.command = lambda slot: [sys.executable, "-c", program, slot]
        self.addCleanup(llama.stop)
        return backend, llama

    def test_llama_command(self):
        cmd = models.LlamaBackend(self.config).command("quick")
        self.assertIn(str(self.data / "models/quick.gguf"), cmd)
        self.assertEqual(cmd[-2:], ["4", "0"], "threads, and no layers on the graphics chip")
        self.assertNotIn("--dev-bind", cmd)
        (self.data / "llama-vulkan").mkdir()
        (self.data / "llama-vulkan/llama-server").touch()
        with mock.patch.object(config, "vulkan_ready", return_value=True):
            cmd = models.LlamaBackend(self.config).command("quick")
        self.assertIn(str(self.data / "llama-vulkan"), cmd)
        self.assertEqual(cmd[-1], "99")

    def test_the_model_stays_loaded_between_questions(self):
        backend, llama = self.llama()
        self.assertEqual(
            backend.ask("quick", "How  many **moons**?"),
            'quick {"question": "How many moons?", "temperature": 0.0}',
        )
        first = llama.process
        backend.ask("quick", "And Venus?")
        self.assertIs(llama.process, first)
        backend.ask("deep", "And Venus?")
        self.assertIsNot(llama.process, first)
        self.assertEqual(processes.children, {llama.process}, "only one model is loaded at a time")

    def test_an_unused_model_leaves_memory(self):
        backend, llama = self.llama()
        llama.unload_after = 0.05
        backend.ask("quick", "Hello")
        llama.timer.join(10)
        self.assertIsNone(llama.process)
        self.assertFalse(processes.children)
        self.assertTrue(backend.ask("quick", "Hello").startswith("quick"), "the next question loads it again")

    def test_hermes_and_a_single_model_share_the_memory(self):
        backend, llama = self.llama()
        hermes = agent.Hermes(self.config)
        hermes.command = lambda models: [sys.executable, "-c", ECHO, "hermes"]
        self.addCleanup(hermes.stop)
        hermes.reply("Hello", [], "deep")
        backend.ask("quick", "Hello")
        self.assertIsNone(hermes.process)
        hermes.reply("Hello", [], "deep")
        self.assertIsNone(llama.process)
        self.assertEqual(processes.children, {hermes.process})

    def test_auto_falls_back_to_colibri(self):
        auto, _ = self.llama("input()", models.AutoBackend)
        with self.assertRaises(RuntimeError):
            auto.ask("quick", "How many moons?")
        (self.data / "models/quick.colibri").mkdir()
        output = "\x1b[1mColibri\n────────────\nTwo **moons**.\n".encode()
        for broken in (True, False):
            with mock.patch.object(processes, "run", return_value=output) as run:
                self.assertEqual(auto.ask("quick", "How many moons?"), "Two moons.")
            cmd = run.call_args.args[0]
            self.assertIn(str(self.data / "colibri/coli"), cmd)
            self.assertNotIn("How many moons?", cmd, "the question must not show up in the process list")
            if broken:
                (self.data / "llama/llama-server").unlink()  # The same when it is not installed at all.

    def test_stop_while_starting_a_model_drops_only_that_question(self):
        auto, llama = self.llama(kind=models.AutoBackend)
        command = llama.command
        stopped = threading.Event()

        def start(slot):
            stopped.set()  # Stop before the process exists, so kill_all() cannot reach it.
            return command(slot)

        with mock.patch.object(llama, "command", start), self.assertRaises(RuntimeError):
            auto.ask("quick", "First?", wanted=lambda: not stopped.is_set())
        self.assertIsNone(llama.process)
        self.assertIn("Second?", auto.ask("quick", "Second?"))

    def test_empty_answers_are_errors(self):
        backend, _ = self.llama('import json; input(); print(json.dumps({"answer": " ** ** "}))')
        with self.assertRaises(RuntimeError):
            backend.ask("quick", "Hello")


# Writes an answer piece by piece, the way llama.cpp does.
STREAM = """
import http.server, json, threading
URL = "http://127.0.0.1:{port}"
def piece(text, **more):
    return ("data: " + json.dumps({{"choices": [{{"delta": {{"content": text}}}}], **more}}) + "\\n\\n").encode()
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def write(self, block):
        self.wfile.write(f"{{len(block):x}}\\r\\n".encode() + block + b"\\r\\n")
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert request["stream"]
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self.close_connection = True
        for block in (piece(None), piece("Two "), piece("moons."), piece("", timings={{"predicted_n": 2}})):
            self.write(block)
            if block == piece("Two ") and "Break off" in request["messages"][0]["content"]:
                return  # Like a server that is killed: the end of the stream is missing.
        self.write(b"data: [DONE]\\n\\n")
        self.write(b"")
    def log_message(self, *arguments):
        pass
class Server(http.server.HTTPServer):
    kill = http.server.HTTPServer.shutdown
def start(*arguments):
    server = Server(("127.0.0.1", {port}), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
"""


class PartsTest(Fixture):
    def test_partial_save_claim_cannot_escape_through_model_fallback(self):
        backend = models.AutoBackend(self.config)
        (self.data / "llama/llama-server").touch()
        self.config.model_path("quick").with_suffix(".colibri").mkdir()
        parts = []

        def fail(slot, question, temperature, on_part, wanted):
            for token in "The calendar is open. Yes. Your entry has been saved. Next.".split():
                on_part(token + " ")
            raise RuntimeError("The stream ended")

        with (
            mock.patch.object(backend.llama, "details", side_effect=fail),
            mock.patch.object(models.sandbox, "command", return_value=[]),
            mock.patch.object(
                processes, "run", return_value=("─" * 8 + "Yes. I saved what you said.").encode()
            ) as fallback,
        ):
            result = backend.ask("quick", "Tell me about the calendar.", on_part=parts.append)
        fallback.assert_called_once()
        self.assertEqual(result, HOW_TO_SAVE)
        self.assertEqual("".join(parts).strip(), "The calendar is open.")

    def test_a_single_model_gives_its_text_while_it_writes(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        shutil.copy(speech.WORKERS / "ask_once.py", self.data)
        (self.data / "llama_server.py").write_text(STREAM.format(port=port))
        (self.data / "llama/llama-server").touch()
        backend = models.backend(self.config)
        command = [sys.executable, str(self.data / "ask_once.py"), "llama", "model", "4", "0"]
        backend.llama.command = lambda slot: command
        self.addCleanup(backend.llama.stop)
        parts = []
        self.assertEqual(backend.ask("quick", "How many moons?", 0.0, parts.append), "Two moons.")
        self.assertEqual(parts, ["Two ", "moons."])
        self.assertEqual(backend.llama.details("quick", "Again?")["timings"], {"predicted_n": 2}, "parts are optional")

        with self.assertRaisesRegex(RuntimeError, "did not answer"):
            backend.llama.ask("quick", "Break off", 0.0, parts.append)
        self.assertEqual(parts[2:], ["Two "], "what arrived is not an answer")
        self.assertIsNone(backend.llama.process)
        self.assertEqual(backend.ask("quick", "And now?"), "Two moons.", "the next question starts a new server")

    def test_parts_arrive_before_the_answer(self):
        program = """
import json
input()
print(json.dumps({"part": "One. "}), flush=True)
input()
print(json.dumps({"answer": "One. Two."}), flush=True)
"""
        hermes, parts = agent.Hermes(self.config), []
        hermes.command = lambda models: [sys.executable, "-c", program]
        self.addCleanup(hermes.stop)

        def on_part(text):
            parts.append(text)
            hermes.process.stdin.write(b"go on\n")  # Without it, there is no answer.
            hermes.process.stdin.flush()

        self.assertEqual(hermes.reply("Hello", [], "fast", on_part), "One. Two.")
        self.assertEqual(parts, ["One. "])

    def test_generated_alert_claims_do_not_reach_text_or_speech(self):
        from orbitpat.sentences import HOW_TO_ALERT

        hermes = agent.Hermes(self.config)
        once = models.LlamaBackend(self.config)
        for claim in (
            "Okay. Your timer is now set.",
            "I’ll remind you in two minutes.",
            "Your alarm can wake you while the Deck is asleep.",
            "I can wake the Deck.",
            "I’ve started a ten-minute timer for you.",
            "Your ten-minute timer is running.",
            "Your reminder is all set.",
            "I’ll let you know in ten minutes.",
            "Your reminder has been created.",
            "Your timer’s already started.",
            "I’ll ping you in ten minutes.",
            "A reminder has been set for ten minutes.",
            "I’ll send you a reminder in ten minutes.",
        ):
            for mode in ("hermes", "quick"):
                with self.subTest(claim=claim, mode=mode):
                    parts = []

                    def write(*args, mode=mode, claim=claim, **kwargs):
                        stream = args[3] if mode == "quick" else args[4]
                        for word in claim.split():
                            stream(word + " ")
                        return {"answer": claim}

                    if mode == "quick":
                        with mock.patch.object(once, "details", write):
                            result = once.ask("quick", "Can Orbit do this?", on_part=parts.append)
                    else:
                        with mock.patch.object(hermes, "request", write):
                            result = hermes.reply("Can Orbit do this?", [], "balanced", parts.append)
                    self.assertEqual(result, HOW_TO_ALERT)
                    self.assertFalse(cut("".join(parts)))

    def test_no_answer_claims_a_note_that_nobody_saved(self):
        """With words that the real model wrote."""
        hermes, saved = agent.Hermes(self.config), "I saved that in today’s note."
        self.assertIn(f'"{agent.SAVED}"', (ROOT / "orbitpat/ui/remember.py").read_text(encoding="utf-8"))
        before = [{"role": "user", "content": "Remember that I need milk"}, {"role": "assistant", "content": saved}]
        for history, words, written, shown in (
            ([], "my car is on level three", "Okay, I have noted that your car is on level three.", HOW_TO_SAVE),
            ([], "my car is on level three", "That sounds like a safe spot.", "That sounds like a safe spot."),
            (before, "my sister is called Freja", "I have noted that your sister is named Freja.", HOW_TO_SAVE),
            (before, "the plumber comes on Thursday", "I saved that in today's note.", HOW_TO_SAVE),
            ([], "Can you keep this answer?", "I’ve saved your answer.", HOW_TO_SAVE),
            ([], "Can you keep this answer?", "I stored your last answer.", HOW_TO_SAVE),
            ([], "Can you keep this answer?", "Your answer is saved.", HOW_TO_SAVE),
            ([], "Can you keep this answer?", "All set.", HOW_TO_SAVE),
            ([], "Could you keep your latest reply?", "Consider it done.", HOW_TO_SAVE),
            ([], "Remember that my locker is 42", "You’re all set.", HOW_TO_SAVE),
            ([], "What happened?", "The shelf is ready. Your reply’s on file.", f"The shelf is ready. {HOW_TO_SAVE}"),
            ([], "What did you do?", "I saved the answer key. I left it on the shelf.", None),
            ([], "What did you do?", "I saved the answer sheet. I left it on the shelf.", None),
            ([], "What did you do?", "I saved the answer booklet. I left it on the shelf.", None),
            ([], "What happened?", "I’ve saved our conversation.", HOW_TO_SAVE),
            ([], "What happened?", "I’ve saved your replies.", HOW_TO_SAVE),
            ([], "Could you help me draft a reply to Sam?", "I saved your answer. I’ll read it tomorrow.", HOW_TO_SAVE),
            ([], "Could you help me translate this into English?", "“I saved your answer.”", HOW_TO_SAVE),
            (
                [],
                "how do you say I won't forget you in Spanish",
                '"I won\'t forget you" is "No te olvidaré."',
                'Translation: "I won\'t forget you" is "No te olvidaré."',
            ),
            (
                [],
                "write a text message that says I will remember your birthday",
                "I will remember your birthday.",
                None,
            ),
        ):
            parts = []

            def request(tier, command, message, timeout, on_part, written=written, saved=bool(history), **_):
                self.assertEqual(message["saved"], saved)
                if on_part:
                    for word in written.split():
                        on_part(word + " ")
                return {"answer": written}

            with self.subTest(words), mock.patch.object(hermes, "request", request):
                self.assertEqual(hermes.reply(words, history, "balanced", parts.append), shown or written)
                self.assertEqual("".join(parts).strip() == written, check_claims(words) and shown in (None, written))
                self.assertFalse(shown == HOW_TO_SAVE and cut("".join(parts)), "nothing of it was spoken")

        # A supplied transcript alone cannot certify a write. Only the window has the worker's receipt.
        with mock.patch.object(hermes, "request", side_effect=AssertionError("generated a receipt")):
            for words in ("are you sure you saved it", "have you noted it", "did you save that too"):
                with self.subTest(words):
                    parts = []
                    self.assertEqual(hermes.reply(words, before, "balanced", parts.append), HOW_TO_SAVE)
                    self.assertEqual(parts, [HOW_TO_SAVE])


class VoiceTest(Fixture):
    def test_cancelled_voice_startup_stops_only_a_new_worker(self):
        voice = speech.Speech(self.config)
        self.addCleanup(voice.stop)
        speaker = voice.speaker
        start = speaker._start
        program = 'import sys\nfor line in sys.stdin: print(\'{"answer":"YWJj"}\', flush=True)'
        voice._voice_command = lambda name: [sys.executable, "-c", program]
        request = processes.Request()

        def stop_before_sending(*args):
            process = start(*args)
            request.cancel()
            return process

        for idle in (False, True):
            previous = speaker.process
            with mock.patch.object(speaker, "_start", stop_before_sending), self.assertRaises(RuntimeError):
                request.run(lambda: voice.voice("Too late.", "joe"))
            self.assertIs(speaker.process, previous)
            self.assertEqual(voice.voice("Next.", "joe"), b"abc")
            if idle:
                self.assertIs(speaker.process, previous)
            request = processes.Request()

    def test_the_voice_stays_loaded_next_to_the_model(self):
        program = """
import base64, json, sys
for line in sys.stdin:
    text = sys.argv[1] + json.loads(line)["text"]
    if sys.argv[1] == "silent":
        text = ""
    print(json.dumps({"answer": base64.b64encode(text.encode()).decode()}), flush=True)
"""
        voice, hermes = speech.Speech(self.config), agent.Hermes(self.config)
        voice._voice_command = lambda name: [sys.executable, "-c", program, name]
        hermes.command = lambda models: [sys.executable, "-c", ECHO, "hermes"]
        self.addCleanup(hermes.stop)
        hermes.reply("Hello", [], "fast")
        self.assertEqual(voice.voice(" one", "joe"), b"joe one")
        first = voice.speaker.process
        hermes.reply("Hello", [], "fast")
        self.assertEqual(voice.voice(" two", "joe"), b"joe two")
        self.assertIs(voice.speaker.process, first)
        self.assertEqual(processes.children, {first, hermes.process})
        self.assertEqual(voice.voice(" one", "alba"), b"alba one")
        self.assertEqual(voice.voice("?", "silent"), b"", "nothing to say")
        voice.stop()
        self.assertEqual(processes.children, {hermes.process})


class RecogniserTest(Fixture):
    def test_the_recogniser_stays_loaded_between_questions(self):
        # The real worker's loop, with a stand-in for Whisper that tells how much it got.
        program = """
import sys
from orbitpat.workers import asr
asr.serve(lambda samples: f" {len(samples)} bytes ", open(0, "rb", buffering=0), lambda line: print(line, flush=True))
"""
        ears = speech.Speech(self.config)
        ears._hear_command = lambda name, folder: [sys.executable, "-c", program]
        self.addCleanup(ears.stop)
        self.assertEqual(ears.hear(), "0 bytes", "without samples it only loads")
        first = ears.listener.process
        self.assertEqual(ears.hear(b"\0\1" * 4800), "9600 bytes")
        self.assertEqual(ears.hear(bytes(range(256)) * 5000), "1280000 bytes", "40 seconds, newlines among them")
        self.assertIs(ears.listener.process, first)
        self.assertEqual(processes.children, {first})
        with self.assertRaises(ValueError):
            ears.hear(b"\0" * 9598)
        ears.stop()
        self.assertEqual(processes.children, set())
        self.assertEqual(first.poll(), 0, "it ended when its input closed")

    def parakeet(self, program):
        """A Speech that chose Parakeet, whose recognisers are this program. It gets the name and the paths."""
        ears = speech.Speech(self.config)
        ears._command = lambda *paths, environment=None: [sys.executable, "-c", program]
        self.addCleanup(ears.stop)
        (self.data / "vad").mkdir()
        return ears

    def install_parakeet(self, *names):
        (self.data / "parakeet").mkdir(exist_ok=True)
        for name in names:
            (self.data / "parakeet" / name).write_bytes(b"model")

    def test_the_chosen_recogniser_is_used_only_when_all_of_it_is_installed(self):
        program = """
import json, sys
for line in sys.stdin:
    print(json.dumps({"answer": sys.argv[2]}), flush=True)
"""
        ears = self.parakeet(program)
        self.assertEqual(
            (ears.hear(), ears.hears_with()), ("whisper", "Whisper base.en (run ./install.sh for Parakeet)")
        )
        first = ears.listener.process
        # The encoder is the first file and nearly all of the download. An installation can stop after it.
        self.install_parakeet("encoder.int8.onnx")
        self.assertEqual(ears.hear(), "whisper")
        self.install_parakeet("decoder.int8.onnx", "joiner.int8.onnx")
        (self.data / "parakeet/tokens.txt").write_bytes(b"")
        self.assertEqual(ears.hear(), "whisper", "an empty file is no file")
        self.assertIs(ears.listener.process, first)
        self.install_parakeet("tokens.txt")
        self.assertEqual((ears.hear(), ears.hears_with()), ("parakeet", "Parakeet"))
        self.assertEqual(first.wait(5), 0, "only one recogniser stays in memory")
        whisper = speech.Speech(dataclasses.replace(self.config, recogniser="whisper"))
        whisper._hear_command = ears._hear_command
        self.addCleanup(whisper.stop)
        self.assertEqual((whisper.hear(), whisper.hears_with()), ("whisper", "Whisper base.en"), "a choice is kept")
        small = speech.Speech(dataclasses.replace(self.config, recogniser="whisper", little_memory=True))
        self.assertEqual(small.hears_with(), "Whisper base.en (Parakeet needs 6 GB of memory)")

    def faulty(self, fault):
        """A Speech that chose an installed Parakeet with this fault, and the list of recognisers it starts.

        Each recogniser answers with its name and how much it got, in the worker's own protocol.
        """
        ears = self.parakeet(FAULTY.format(fault=fault))
        self.install_parakeet(*config.PARAKEET_FILES)
        started, command = [], ears._hear_command
        ears._hear_command = lambda name, folder: started.append(name) or command(name, folder)
        return ears, started

    def test_a_recogniser_that_cannot_load_gives_way_to_whisper_and_the_question_is_kept(self):
        ears, started = self.faulty("cannot load")
        self.assertEqual(ears.hears_with(), "Parakeet", "nothing has been tried yet")
        self.assertEqual(ears.hear(b"\0\1" * 4800), "whisper 9600", "the same recording went to Whisper")
        self.assertEqual(ears.hears_with(), "Whisper base.en (Parakeet did not work)", "said after the first failure")
        self.assertEqual(ears.hear(b"\0\1" * 6000), "whisper 12000")
        self.assertEqual(ears.hear(), "whisper 0")
        self.assertEqual(started, ["parakeet", "whisper"] * 3, "one failure may be chance, three are not")
        for _ in range(3):
            self.assertEqual(ears.hear(b"\0\1" * 4800), "whisper 9600")
            self.assertEqual(ears.hears_with(), "Whisper base.en (Parakeet did not work)")
        self.assertEqual(started[6:], [], "Whisper stays, and is still loaded")

    def test_a_recogniser_that_loads_but_fails_on_recordings_is_given_up_too(self):
        # For example one that is ended for memory while it recognises. The window loads it before every question.
        ears, started = self.faulty("fails on recordings")
        for turn in range(8):
            self.assertEqual(ears.hear(), "parakeet 0" if turn < 3 else "whisper 0", "getting ready")
            self.assertEqual(ears.hear(b"\0\1" * 4800), "whisper 9600", "no question is lost")
            self.assertEqual(ears.hears_with(), "Whisper base.en (Parakeet did not work)", "Whisper did the work")
        self.assertEqual(started, ["parakeet", "whisper"] * 3, "three tries, not one for every question for ever")

    def test_only_a_recognised_recording_counts_as_working(self):
        ears, started = self.faulty("none")
        ears.misses = 2
        self.assertEqual((ears.hear(), ears.misses), ("parakeet 0", 2), "loading alone proves nothing")
        self.assertEqual((ears.hear(b"\0\1" * 4800), ears.misses), ("parakeet 9600", 0))
        self.assertEqual((ears.hears_with(), started), ("Parakeet", ["parakeet"]))

    def test_the_measurement_never_calls_whisper_times_parakeet(self):
        self.install_parakeet(*config.PARAKEET_FILES)
        chosen = dataclasses.replace(self.config, recogniser="parakeet")
        chosen.speech_python.parent.mkdir(parents=True)
        chosen.speech_python.touch()
        for name in ("quick", "everyday", "deep"):
            chosen.model_path(name).unlink()
        program, lines = FAULTY.format(fault="cannot load"), []
        stand_in = lambda ears, *paths, environment=None: [sys.executable, "-c", program]  # noqa: E731
        with mock.patch.object(speech.Speech, "_command", stand_in), self.assertRaisesRegex(RuntimeError, "no model"):
            bench.run(chosen, show=lines.append)
        self.assertEqual(lines[1], "Hears with Whisper base.en (Parakeet did not work).")

    def test_whisper_itself_failing_is_an_error_as_before(self):
        ears = speech.Speech(self.config)
        ears._hear_command = lambda name, folder: [sys.executable, "-c", "raise SystemExit(1)"]
        self.addCleanup(ears.stop)
        with self.assertRaises(RuntimeError):
            ears.hear()
        self.assertEqual(ears.hears_with(), "Whisper base.en (run ./install.sh for Parakeet)")

    def test_a_recording_is_overwritten_as_soon_as_it_is_recognised(self):
        from orbitpat.workers import asr

        def requests(*recordings):
            return io.BytesIO(b"".join(json.dumps({"bytes": len(r)}).encode() + b"\n" + r for r in recordings))

        kept, replies = [], []
        asr.serve(
            lambda samples: kept.append(samples) or str(bytes(samples)),
            requests(b"\1\2" * 50, b"\n{}" * 9),
            replies.append,
        )
        self.assertEqual(replies, [json.dumps({"answer": str(b"\1\2" * 50)}), json.dumps({"answer": str(b"\n{}" * 9)})])
        self.assertEqual([bytes(samples) for samples in kept], [bytes(100), bytes(27)], "only zeros are left")

        def fail(samples):
            kept.append(samples)
            raise RuntimeError("no recogniser")

        with self.assertRaises(RuntimeError):
            asr.serve(fail, requests(b"\3" * 40), replies.append)
        self.assertEqual(bytes(kept[-1]), bytes(40), "also when recognising fails")
        asr.serve(fail, io.BytesIO(b'{"bytes": 40}\n' + b"\3" * 10), replies.append)  # Cut off: no answer, no error.
        self.assertEqual(len(replies), 2)

    def test_memory_the_recogniser_gives_back_is_overwritten(self):
        python = self.config.speech_python
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        (python.parent.parent / "pyvenv.cfg").write_text("home = /usr/bin\n")
        with mock.patch.object(speech.sandbox, "command", return_value=["box"]) as box:
            speech.Speech(self.config)._hear_command("whisper", self.data / "whisper")
        self.assertEqual(box.call_args.kwargs["environment"], {"MALLOC_PERTURB_": "85"})

    def test_the_time_limit_covers_sending_the_recording(self):
        ears = speech.Speech(self.config)
        ears._hear_command = lambda name, folder: [sys.executable, "-c", "import time; time.sleep(60)"]  # Never reads.
        self.addCleanup(ears.stop)
        began = time.monotonic()
        with mock.patch.object(speech, "HEAR_SECONDS", 1), self.assertRaisesRegex(RuntimeError, "did not take"):
            ears.hear(bytes(2_000_000))  # Far more than a pipe holds.
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(processes.children, set(), "the stuck recogniser is gone")
        self.assertFalse(ears.listener.lock.locked())

    def test_getting_ready_loads_it_without_waiting(self):
        ears, loaded = speech.Speech(self.config), threading.Event()
        ears.hear = lambda pcm=b"", *, wanted: loaded.set()
        ears.get_ready()
        self.assertTrue(loaded.wait(5))
        tried = threading.Event()
        ears.hear = mock.Mock(side_effect=lambda *, wanted: tried.set() or 1 / 0)
        ears.get_ready()  # A failure here is not shown: the question itself reports it.
        self.assertTrue(tried.wait(5))

    def test_listening_hands_free_gets_it_ready(self):
        ears = speech.Speech(self.config)
        ears.get_ready, ears._command = mock.Mock(), lambda *paths: [sys.executable, "-c", "pass", "--"]
        (self.data / "vad").mkdir()
        detector = ears.start_detector()
        self.addCleanup(lambda: (detector.wait(), detector.stdin.close(), detector.stdout.close()))
        self.addCleanup(processes.children.discard, detector)
        ears.get_ready.assert_called_once_with()


# Stands in for llama.cpp: does not start with layers on the graphics chip, and says it is healthy otherwise.
SERVER = """#!{python}
import http.server, sys
if sys.argv[sys.argv.index("-ngl") + 1] != "0":
    sys.exit(1)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def log_message(self, *arguments):
        pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Handler).serve_forever()
"""


class ServerTest(Fixture):
    def test_without_a_usable_graphics_chip_the_processor_takes_over(self):
        program = self.data / "llama/llama-server"
        program.write_text(SERVER.format(python=sys.executable))
        program.chmod(0o755)
        with contextlib.redirect_stderr(io.StringIO()) as messages:
            server = llama_server.start(str(program.parent), "model", 4, 2048, "99", ("--temp", "0.2"))
        server.kill()
        server.wait()
        self.assertIn("using the processor", messages.getvalue())
        self.assertEqual(server.args[-4:], ["--temp", "0.2", "--device", "none"])


class HermesTest(Fixture):
    def test_command_hides_the_hermes_home(self):
        home = self.data / "hermes/.hermes"
        python = home / "installs/v1/environments/a/venv/bin/python"
        for folder in (python.parent, home / "installs/v1/locks", home / "hermes-agent", home / "sessions"):
            folder.mkdir(parents=True)
        python.symlink_to(sys.executable)
        (python.parent.parent / "pyvenv.cfg").write_text("home = /usr/bin\n")
        (home / ".env").touch()
        hermes = agent.Hermes(self.config)
        (self.data / "models/quick.gguf").unlink()
        cmd = hermes.command(hermes.models())
        self.assertIn("--unshare-all", cmd)
        covered = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--tmpfs"]
        self.assertIn(str(home), covered)
        self.assertIn(str(home / "installs/v1/locks"), covered)
        self.assertEqual(cmd[cmd.index("HERMES_HOME") + 1], str(home), "elsewhere Hermes tries to download packages")
        shown = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--ro-bind"]
        self.assertIn(str(home / "hermes-agent"), shown)
        self.assertNotIn(str(home / "sessions"), shown)
        self.assertNotIn(str(home / ".env"), shown)
        models = [str(self.data / f"models/{name}.gguf") for name in ("deep", "everyday")]
        self.assertEqual(sorted(p for p in shown if p.endswith(".gguf")), models, "those that are installed")

    def test_one_process_for_every_model(self):
        hermes = agent.Hermes(self.config)
        hermes.command = lambda models: [sys.executable, "-c", ECHO, "hermes"]
        self.addCleanup(hermes.stop)
        seen = set()
        for tier in ("fast", "fast", "balanced", "deep", "fast"):
            request = hermes.reply("Hello", turns(5), tier).split(" ", 1)[1]
            request = json.loads(request)
            self.assertGreater(request.pop("deadline"), time.monotonic())
            self.assertRegex(request.pop("today"), r"^\w+day, \d+ \w+ \d{4}$")
            more = {"tier": tier, "small": tier == "fast", "saved": False}
            self.assertEqual(request, {"words": "Hello", "history": turns(5), **more})
            self.assertEqual(processes.children, {hermes.process})
            seen.add(hermes.process)
        self.assertEqual(len(seen), 1, "session.py exchanges the model inside it")
        self.config.model_path("deep").unlink()
        with self.assertRaises(FileNotFoundError):
            hermes.reply("Hello", [], "deep")
        hermes.reply("Hello", [], "fast")
        self.assertNotIn(hermes.process, seen, "other models are installed now, so the sandbox shows others")
        hermes.stop()
        self.assertFalse(processes.children)
        self.assertTrue(all(process.poll() is not None for process in seen))

    def test_a_crash_is_an_error_and_the_next_turn_recovers(self):
        hermes = agent.Hermes(self.config)
        hermes.command = lambda models: [sys.executable, "-c", "input()"]
        with self.assertRaises(RuntimeError):
            hermes.reply("Hello", [], "fast")
        self.assertIsNone(hermes.process)
        hermes.command = lambda models: [sys.executable, "-c", ECHO, "hermes"]
        self.addCleanup(hermes.stop)
        self.assertTrue(hermes.reply("Hello", [], "fast").startswith("hermes"))

    def test_sums_need_no_model(self):
        hermes, parts = agent.Hermes(self.config), []
        hermes.command = mock.Mock(side_effect=AssertionError("a model was started"))
        self.assertEqual(hermes.reply("What's 17 times 23?", [], "fast", parts.append), "That is 391.")
        self.assertEqual(parts, ["That is 391."], "the voice gets it too")

    def converse(self, answer="", **more):
        """One question to the real worker."""
        home, source = self.data / "home", self.data / "source"
        home.mkdir()
        source.mkdir()
        (source / "run_agent.py").write_text(f"ANSWER = {answer!r}\n{FAKE_HERMES}", encoding="utf-8")
        worker = [sys.executable, str(speech.WORKERS / "conversation.py"), str(source)]
        request = {"words": "Look up Mount Everest", "history": [], "today": "Friday, 1 May 2026", **more}
        data = json.dumps(request).encode()
        return sp.run(worker, input=data, capture_output=True, env={"HERMES_HOME": str(home)}, timeout=30)

    def test_the_model_gets_orbits_own_prompt(self):
        """Hermes' own is about profiles and a web address, and models put that in answers."""
        for small in (False, True):
            with self.subTest(small=small):
                result = self.converse(small=small)
                self.assertEqual(result.returncode, 0, result.stderr)
                *parts, answer = map(json.loads, result.stdout.splitlines())
                self.assertIn("You are Orbit", answer["answer"])
                self.assertIn("Friday, 1 May 2026", answer["answer"])
                self.assertNotIn("Hermes", answer["answer"])
                self.assertIn("emergency number" if small else "Never name a dose", answer["answer"])
                self.assertIn("Never claim", answer["answer"])
                self.assertEqual(parts, [{"part": "You "}, {"part": "are"}])
                shutil.rmtree(self.data / "home")
                shutil.rmtree(self.data / "source")

    def test_the_prompt_never_certifies_an_old_save(self):
        for saved in (False, True):
            with self.subTest(saved=saved):
                answer = json.loads(self.converse(saved=saved).stdout.splitlines()[-1])["answer"]
                self.assertNotIn("it really is saved", answer)
                self.assertIn("Never claim", answer)
                self.assertIn("while Orbit is open", answer)
                shutil.rmtree(self.data / "home")
                shutil.rmtree(self.data / "source")

    def test_notices_of_hermes_are_not_read_aloud(self):
        result = self.converse(answer="\u26a0\ufe0f **Response Stopped** The model fell into a loop.")
        self.assertIn("ask me again", json.loads(result.stdout.splitlines()[-1])["answer"])

    def test_a_rehearsal_gives_the_prompt_and_no_answer(self):
        result = self.converse(rehearse=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        (line,) = result.stdout.splitlines()
        self.assertEqual(json.loads(line), {"prompt": {"messages": ["Look up Mount Everest"]}})

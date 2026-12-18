"""Ask-once backends and the Hermes process, with small stand-ins for the real programs."""

import contextlib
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

from orbitpat import agent, config, models, processes, speech
from orbitpat.config import Config
from orbitpat.workers import llama_server

# Answers like the real worker: one JSON line per request, plus noise that must be ignored.
ECHO = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print("a log line")
    print(json.dumps({"answer": sys.argv[1] + " " + json.dumps(request)}), flush=True)
"""

# Answers with the identity it would give the model, like the real one.
FAKE_HERMES = """
import os
class AIAgent:
    tools = None
    def __init__(self, **options):
        self.own = options.get("load_soul_identity")
        self.part = options.get("stream_delta_callback")
    def run_conversation(self, words, conversation_history):
        for text in ("You ", None, "are"):
            self.part(text)
        path = os.path.join(os.environ["HERMES_HOME"], "SOUL.md")
        return {"final_response": open(path).read() if self.own else "what's verified, and what's left"}
"""
FAKE_SERVER = """
from unittest import mock
URL = ALIAS = "local"
start = mock.Mock(**{{"return_value.poll.return_value": {ended}}})
"""


def turns(count):
    return [{"role": ("user", "assistant")[i % 2], "content": str(i)} for i in range(count * 2)]


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name).resolve()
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
        hermes.command = lambda tier: [sys.executable, "-c", ECHO, tier]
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
        hermes.command = lambda tier: [sys.executable, "-c", program]
        self.addCleanup(hermes.stop)

        def on_part(text):
            parts.append(text)
            hermes.process.stdin.write(b"go on\n")  # Without it, there is no answer.
            hermes.process.stdin.flush()

        self.assertEqual(hermes.reply("Hello", [], "fast", on_part), "One. Two.")
        self.assertEqual(parts, ["One. "])


class VoiceTest(Fixture):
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
        hermes.command = lambda tier: [sys.executable, "-c", ECHO, tier]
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
        ears._hear_command = lambda: [sys.executable, "-c", program]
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
        with mock.patch.object(speech.sandbox, "command", return_value=["box"]) as box:
            speech.Speech(self.config)._hear_command()
        self.assertEqual(box.call_args.kwargs["environment"], {"MALLOC_PERTURB_": "85"})

    def test_the_time_limit_covers_sending_the_recording(self):
        ears = speech.Speech(self.config)
        ears._hear_command = lambda: [sys.executable, "-c", "import time; time.sleep(60)"]  # Never reads.
        self.addCleanup(ears.stop)
        began = time.monotonic()
        with mock.patch.object(speech, "HEAR_SECONDS", 1), self.assertRaisesRegex(RuntimeError, "did not take"):
            ears.hear(bytes(2_000_000))  # Far more than a pipe holds.
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(processes.children, set(), "the stuck recogniser is gone")
        self.assertFalse(ears.listener.lock.locked())

    def test_getting_ready_loads_it_without_waiting(self):
        ears, loaded = speech.Speech(self.config), threading.Event()
        ears.hear = lambda pcm=b"": loaded.set()
        ears.get_ready()
        self.assertTrue(loaded.wait(5))
        tried = threading.Event()
        ears.hear = mock.Mock(side_effect=lambda: tried.set() or 1 / 0)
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
        python.touch()
        (home / ".env").touch()
        cmd = agent.Hermes(self.config).command("balanced")
        self.assertIn("--unshare-all", cmd)
        covered = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--tmpfs"]
        self.assertIn(str(home), covered)
        self.assertIn(str(home / "installs/v1/locks"), covered)
        self.assertEqual(cmd[cmd.index("HERMES_HOME") + 1], str(home), "elsewhere Hermes tries to download packages")
        shown = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--ro-bind"]
        self.assertIn(str(home / "hermes-agent"), shown)
        self.assertNotIn(str(home / "sessions"), shown)
        self.assertNotIn(str(home / ".env"), shown)
        self.assertEqual([p for p in shown if p.endswith(".gguf")], [str(self.data / "models/everyday.gguf")])

    def test_one_process_per_model(self):
        hermes = agent.Hermes(self.config)
        hermes.command = lambda tier: [sys.executable, "-c", ECHO, tier]
        self.addCleanup(hermes.stop)
        seen = []
        for tier in ("fast", "fast", "balanced", "deep", "fast"):
            name, request = hermes.reply("Hello", turns(5), tier).split(" ", 1)
            self.assertEqual(name, tier)
            self.assertEqual(json.loads(request), {"words": "Hello", "history": turns(5)})
            self.assertEqual(processes.children, {hermes.process}, "only one model is loaded at a time")
            if hermes.process not in seen:
                seen.append(hermes.process)
        self.assertEqual(len(seen), 4, "the same model is reused between turns")
        hermes.stop()
        self.assertFalse(processes.children)
        self.assertTrue(all(process.poll() is not None for process in seen))

    def test_a_crash_is_an_error_and_the_next_turn_recovers(self):
        hermes = agent.Hermes(self.config)
        hermes.command = lambda tier: [sys.executable, "-c", "input()"]
        with self.assertRaises(RuntimeError):
            hermes.reply("Hello", [], "fast")
        self.assertIsNone(hermes.process)
        hermes.command = lambda tier: [sys.executable, "-c", ECHO, tier]
        self.addCleanup(hermes.stop)
        self.assertTrue(hermes.reply("Hello", [], "fast").startswith("fast"))

    def converse(self, ended=None):
        """One question to the real worker. `ended` is the exit code of a model server that has stopped."""
        home, source = self.data / "home", self.data / "source"
        home.mkdir()
        source.mkdir()
        (source / "run_agent.py").write_text(FAKE_HERMES)
        (source / "llama_server.py").write_text(FAKE_SERVER.format(ended=ended))
        worker = [sys.executable, str(speech.WORKERS / "conversation.py"), "llama", "model", "4", "0", str(source)]
        request = json.dumps({"words": "Look up Mount Everest", "history": []}).encode()
        return sp.run(worker, input=request, capture_output=True, env={"HERMES_HOME": str(home)}, timeout=30)

    def test_hermes_gets_the_identity_of_a_voice_assistant(self):
        """Its own asks for a report of what is verified and what is left, and models put that in answers."""
        result = self.converse()
        self.assertEqual(result.returncode, 0, result.stderr)
        *parts, answer = map(json.loads, result.stdout.splitlines())
        self.assertIn("voice assistant", answer["answer"])
        self.assertEqual(parts, [{"part": "You "}, {"part": "are"}])

    def test_a_server_that_stops_is_not_an_answer(self):
        """Hermes then returns a sentence about steps and settings, which must not be read aloud."""
        result = self.converse(ended=-9)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'"answer"', result.stdout)

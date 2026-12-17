"""Ask-once backends and the Hermes process, with small stand-ins for the real programs."""

import json
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbitpat import agent, models, processes, speech
from orbitpat.config import Config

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
    def run_conversation(self, words, conversation_history):
        path = os.path.join(os.environ["HERMES_HOME"], "SOUL.md")
        return {"final_response": open(path).read() if self.own else "what's verified, and what's left"}
"""
FAKE_SERVER = """
from unittest import mock
URL = ALIAS = "local"
start = mock.Mock()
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
    def run_backend(self, backend, outputs):
        """Feeds outputs to the backend. Returns its answer and the commands it ran."""
        with mock.patch.object(processes, "run", side_effect=outputs) as run:
            answer = backend.ask("quick", "How many moons?")
        return answer, [call.args[0] for call in run.call_args_list]

    def test_llama(self):
        answer, (cmd,) = self.run_backend(models.backend(Config(self.data, "llama")), [b"**Two**\n moons."])
        self.assertEqual(answer, "Two moons.")
        self.assertIn(str(self.data / "models/quick.gguf"), cmd)
        self.assertNotIn("How many moons?", cmd, "the question must not show up in the process list")

    def test_auto_uses_colibri_once_a_model_is_imported(self):
        auto = models.backend(self.config)
        _, (cmd,) = self.run_backend(auto, [b"Two"])
        self.assertIn(str(self.data / "llama"), cmd)
        (self.data / "models/quick.colibri").mkdir()
        answer, (cmd,) = self.run_backend(auto, ["\x1b[1mColibri\n────────────\nTwo **moons**.\n".encode()])
        self.assertEqual(answer, "Two moons.")
        self.assertIn(str(self.data / "colibri/coli"), cmd)
        self.assertNotIn("How many moons?", cmd, "the question must not show up in the process list")

    def test_auto_falls_back_to_llama(self):
        (self.data / "models/quick.colibri").mkdir()
        for failure in (RuntimeError("exit 1"), b"no separator"):
            answer, commands = self.run_backend(models.backend(self.config), [failure, b"Two"])
            self.assertEqual((answer, len(commands)), ("Two", 2))

    def test_empty_answers_are_errors(self):
        with self.assertRaises(RuntimeError):
            self.run_backend(models.LlamaBackend(self.config), [b" ** ** \n"])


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

    def test_one_process_per_model_and_four_exchanges(self):
        hermes = agent.Hermes(self.config)
        hermes.command = lambda tier: [sys.executable, "-c", ECHO, tier]
        self.addCleanup(hermes.stop)
        seen = []
        for tier in ("fast", "fast", "balanced", "deep", "fast"):
            name, request = hermes.reply("Hello", turns(6), tier).split(" ", 1)
            self.assertEqual(name, tier)
            self.assertEqual(json.loads(request), {"words": "Hello", "history": turns(6)[-8:]})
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

    def test_hermes_gets_the_identity_of_a_voice_assistant(self):
        """Its own asks for a report of what is verified and what is left, and models put that in answers."""
        home, source = self.data / "home", self.data / "source"
        home.mkdir()
        source.mkdir()
        (source / "run_agent.py").write_text(FAKE_HERMES)
        (source / "llama_server.py").write_text(FAKE_SERVER)
        worker = [sys.executable, str(speech.WORKERS / "conversation.py"), "llama", "model", "4", str(source)]
        request = json.dumps({"words": "Look up Mount Everest", "history": []}).encode()
        result = sp.run(worker, input=request, capture_output=True, env={"HERMES_HOME": str(home)}, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("voice assistant", json.loads(result.stdout)["answer"])

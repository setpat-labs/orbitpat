"""Loading models ahead and exchanging them: the real session.py, with stand-ins for Hermes and llama.cpp."""

import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest import mock

from orbitpat import agent, processes, speech
from orbitpat.config import Config

from .test_backends import Fixture

# Takes a while to load, and writes down what happens to it. "broken" ends at the first question.
SERVER = """#!{python}
import json, os, sys, time
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer
model = os.path.basename(sys.argv[sys.argv.index("-m") + 1])
def note(*words):
    with open({log!r}, "a") as file:
        print(model, *words, file=file)
note("starts", os.getpid())
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        note("reads", json.dumps(request))
        self.do_GET()
        if os.path.exists({log!r} + ".broken"):
            os._exit(1)
    def log_message(self, *arguments):
        pass
time.sleep(float(open({log!r} + ".seconds").read()))
ThreadingTCPServer.allow_reuse_address = True
ThreadingTCPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Handler).serve_forever()
"""
HERMES = """
import json, sys, urllib.request
for line in sys.stdin:
    request = json.loads(line)
    if request.pop("rehearse", False):
        print(json.dumps({"prompt": {"messages": [request["words"]], "max_tokens": 120, "stream": True}}), flush=True)
        continue
    print(json.dumps({"part": "An "}), flush=True)
    try:
        urllib.request.urlopen("http://127.0.0.1:18549/", json.dumps({"question": request}).encode()).read()
    except OSError:
        pass
    print(json.dumps({"answer": "An answer."}), flush=True)
"""


class SessionTest(Fixture):
    def setUp(self):
        super().setUp()
        self.log = self.data / "log"
        self.log.touch()
        self.loading_takes(0)
        program = self.data / "llama/llama-server"
        program.write_text(SERVER.format(python=sys.executable, log=str(self.log)))
        program.chmod(0o755)
        self.hermes = agent.Hermes(Config(data_dir=self.data))
        self.hermes.command = lambda models: [
            *(sys.executable, "-u", str(speech.WORKERS / "session.py"), str(program.parent), "4", "0"),
            *(json.dumps(models), sys.executable, "-u", "-c", HERMES),
        ]
        self.addCleanup(self.hermes.stop)

    def loading_takes(self, seconds):
        (self.data / "log.seconds").write_text(str(seconds))

    def wait(self, text, count=1):
        deadline = time.monotonic() + 20
        while self.log.read_text().count(text) < count:
            self.assertLess(time.monotonic(), deadline, self.log.read_text())
            time.sleep(0.01)

    def seen(self):
        """What the model servers did, without the process numbers."""
        lines = [line.split(" ", 2) for line in self.log.read_text().splitlines()]
        return [(model, json.loads(rest) if did == "reads" else did) for model, did, rest in lines]

    def test_loading_ahead_reads_the_start_of_the_prompt_and_the_question_follows(self):
        self.hermes.load([], "balanced")
        self.assertFalse(self.hermes.loading)
        self.wait("reads")
        first = self.hermes.process
        parts = []
        self.assertEqual(self.hermes.reply("Hi", [], "balanced", parts.append), "An answer.")
        self.assertEqual(parts, ["An "])
        self.assertIs(self.hermes.process, first)
        ahead = {"messages": ["Hello"], "max_tokens": 1, "stream": False}
        question = {"question": {"words": "Hi", "history": []}}
        everyday = "everyday.gguf"
        self.assertEqual(self.seen(), [(everyday, "starts"), (everyday, ahead), (everyday, question)])

    def test_a_question_for_another_model_does_not_wait_for_the_first(self):
        self.loading_takes(60)
        loading = threading.Thread(target=self.hermes.load, args=[[], "balanced"])
        loading.start()
        self.wait("starts")
        self.assertTrue(self.hermes.loading)
        self.loading_takes(0)
        began = time.monotonic()
        self.assertEqual(self.hermes.reply("Hi", [], "deep"), "An answer.")
        self.assertLess(time.monotonic() - began, 20)
        loading.join()
        self.assertEqual([model for model, did in self.seen() if did == "starts"], ["everyday.gguf", "deep.gguf"])

    def test_a_model_that_is_surely_needed_does_not_wait_for_a_likely_one(self):
        self.loading_takes(60)
        loading = threading.Thread(target=self.hermes.load, args=[[], "balanced"])
        loading.start()
        self.wait("starts")
        self.loading_takes(0)
        with mock.patch.object(agent.config, "memory_gb", return_value=0.5):
            self.hermes.load([], "deep", sure=True)  # The question is known, so it needs no spare memory.
        loading.join()
        self.assertEqual((self.hermes.model, self.hermes.loading), ("deep", False))

    def test_the_deep_model_is_read_ahead_once_and_only_into_free_memory(self):
        started, start = [], processes.start
        watch = mock.patch.object(processes, "start", lambda cmd, **more: started.append(cmd) or start(cmd, **more))
        with watch, mock.patch.object(agent.config, "memory_gb", return_value=2.9) as free:
            self.hermes.read_ahead()
            self.assertEqual(started, [])
            free.return_value = 3.1
            self.hermes.read_ahead()
            self.hermes.read_ahead()
        (cmd,) = started
        self.assertEqual(cmd[-5:], ["nice", "-n", "19", "cat", str(self.data / "models/deep.gguf")])
        self.assertFalse(processes.children)

    def test_reading_ahead_gives_way_to_the_deep_model_itself(self):
        path = self.data / "models/deep.gguf"
        path.unlink()
        os.mkfifo(path)  # Reading it never ends.
        with (
            mock.patch.object(agent.config, "memory_gb", return_value=9),
            mock.patch.object(Path, "is_file", Path.exists),
        ):
            reading = threading.Thread(target=self.hermes.read_ahead)
            reading.start()
            deadline = time.monotonic() + 20
            while not self.hermes.reader and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(self.hermes.reply("Hi", [], "deep"), "An answer.")
            reading.join(20)
        self.assertFalse(reading.is_alive())
        self.assertFalse(self.hermes.read, "it may be tried again")

    def test_a_question_for_the_same_model_goes_on_with_it(self):
        self.loading_takes(1)
        loading = threading.Thread(target=self.hermes.load, args=[[], "balanced"])
        loading.start()
        self.wait("starts")
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.")
        loading.join()
        self.assertEqual([did for _, did in self.seen()].count("starts"), 1)

    def test_only_one_model_runs_at_a_time(self):
        for tier in ("balanced", "deep", "balanced"):
            self.hermes.reply("Hi", [], tier)
        pids = [line.split()[2] for line in self.log.read_text().splitlines() if " starts " in line]
        self.assertEqual(len(pids), 3)
        self.assertEqual([alive(pid) for pid in pids], [False, False, True])
        self.hermes.stop()
        self.assertFalse(alive(pids[-1]), "nothing stays behind")

    def test_auto_keeps_the_model_that_is_loaded(self):
        self.hermes.reply("Hi", [], "deep")
        self.hermes.load([], "balanced", keep=True)
        self.assertEqual(self.hermes.model, "deep")
        self.assertFalse(self.hermes.timer, "a model that was used stays, as before")
        self.hermes.load([], "balanced")
        self.assertEqual(self.hermes.model, "balanced")

    def test_without_a_question_it_leaves_memory(self):
        with mock.patch.object(agent, "UNLOAD_AFTER", 0.1):
            self.hermes.load([], "balanced")
            self.hermes.timer.join(10)
        self.assertIsNone(self.hermes.process)
        self.assertFalse(processes.children)

    def test_nothing_is_loaded_ahead_when_memory_is_short(self):
        with mock.patch.object(agent.config, "memory_gb", return_value=2.9) as free:
            self.hermes.load([], "balanced")
            self.assertIsNone(self.hermes.process)
            self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.", "a question still loads it")
            free.return_value = 3.1
            self.hermes.load([], "deep")
            self.assertEqual(self.hermes.model, "deep")

    def test_a_server_that_stops_is_not_an_answer(self):
        """Hermes then returns a sentence about steps and settings, which must not be read aloud."""
        (self.data / "log.broken").touch()
        with self.assertRaisesRegex(RuntimeError, "did not answer"):
            self.hermes.reply("Hi", [], "balanced")
        (self.data / "log.broken").unlink()
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.", "the next question recovers")

    def test_a_model_that_cannot_load_is_an_error(self):
        (self.data / "llama/llama-server").write_text("#!/bin/sh\nexit 1\n")
        with self.assertRaisesRegex(RuntimeError, "did not load"):
            self.hermes.load([], "balanced")
        self.assertIsNone(self.hermes.process)
        self.assertFalse(self.hermes.loading)


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False

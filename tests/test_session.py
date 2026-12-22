"""Loading models ahead and exchanging them: the real session.py, with stand-ins for Hermes and llama.cpp."""

import json
import os
import select
import signal
import sys
import textwrap
import threading
import time
from unittest import mock

from orbitpat import agent, processes, speech
from orbitpat.config import Config

from .test_backends import Fixture

# Takes a while to load, and writes down what happens to it. "broken" ends at the first question.
SERVER = """#!{python}
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer
model = os.path.basename(sys.argv[sys.argv.index("-m") + 1])
def note(*words):
    with open({log!r}, "a") as file:
        print(model, *words, file=file)
def end_with(parent):  # In the sandbox everything ends together. Here it would keep the port.
    while os.getppid() == parent:
        time.sleep(0.05)
    os._exit(0)
threading.Thread(target=end_with, args=[os.getppid()], daemon=True).start()
note("starts", os.getpid())
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        note("reads", json.dumps(request))
        self.do_GET()
        if os.path.exists({log!r} + ".eof"):
            self.connection.shutdown(1)
            while not os.path.exists({log!r} + ".received"):
                time.sleep(0.001)
            os._exit(0)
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
        rules = " ".join(str(request[name]) for name in ("today", "small", "saved"))
        messages = [rules, *request["history"], request["words"]]
        print(json.dumps({"prompt": {"messages": messages, "max_tokens": 120, "stream": True}}), flush=True)
        continue
    print(json.dumps({"part": "An "}), flush=True)
    try:
        urllib.request.urlopen("http://127.0.0.1:18549/", json.dumps({"question": request}).encode()).read()
    except OSError:
        pass
    # Observe exit here only in tests of a dead server.
    print(json.dumps({"answer": "An answer."}), flush=True)
"""

# The fake server writes valid HTTP headers before it exits. EOF alone does
# not mean that its parent can observe process exit. Wait in the test client.
WAIT_FOR_EXIT = """
import os, select
with open(LOG) as f:
    pid = int([line.split()[-1] for line in f if " starts " in line][-1])
try:
    fd = os.pidfd_open(pid)
except ProcessLookupError:
    pass
else:
    try:
        assert select.select([fd], [], [], 5)[0], "server did not exit"
    finally:
        os.close(fd)
"""


BISCUIT = [{"role": "user", "content": "My dog is called Biscuit."}]
SILENT = HERMES.replace('    print(json.dumps({"part": "An "}), flush=True)\n', "")  # No word before the whole answer.


def stand_in(folder, seconds=0, hermes=HERMES):
    """Installs a llama.cpp that needs `seconds` to load and writes to folder/log. Returns Hermes.command()."""
    (folder / "log").touch()
    (folder / "log.seconds").write_text(str(seconds))
    program = folder / "llama/llama-server"
    program.parent.mkdir(exist_ok=True)
    program.write_text(SERVER.format(python=sys.executable, log=str(folder / "log")))
    program.chmod(0o755)
    session = [sys.executable, "-u", str(speech.WORKERS / "session.py"), str(program.parent), "4", "0"]
    return lambda models: [*session, json.dumps(models), sys.executable, "-u", "-c", hermes]


class SessionTest(Fixture):
    def setUp(self):
        super().setUp()
        self.log = self.data / "log"
        self.hermes = agent.Hermes(Config(data_dir=self.data))
        self.hermes.command = stand_in(self.data)
        self.addCleanup(self.hermes.stop)
        memory = mock.patch.object(agent.config, "memory_gb", return_value=99)  # Whatever this computer has free.
        self.memory = memory.start()
        self.addCleanup(memory.stop)

    def loading_takes(self, seconds):
        (self.data / "log.seconds").write_text(str(seconds))

    def load(self, *what, **how):
        """Loads in a thread, as the window does."""
        thread = threading.Thread(target=self.hermes.load, args=what, kwargs=how)
        thread.start()
        self.addCleanup(thread.join, 20)
        return thread

    def ask_in_thread(self, *what, **how):
        """Asks as the window does. What goes wrong is in self.failed."""
        self.failed = []

        def ask():
            try:
                self.hermes.reply(*what, **how)
            except RuntimeError as error:
                self.failed.append(str(error))

        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        return thread

    def until(self, condition):
        deadline = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), deadline, self.log.read_text())
            time.sleep(0.01)

    def end_server(self):
        pid = int(self.log.read_text().split(" starts ")[-1].split()[0])
        os.kill(pid, signal.SIGKILL)
        return pid

    def wait(self, text, count=1):
        self.until(lambda: self.log.read_text().count(text) >= count)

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
        asked = self.hermes._message("Hi", [], "balanced")
        del asked["tier"]  # Only for session.py.
        rules = " ".join(str(asked[name]) for name in ("today", "small", "saved"))
        ahead = {"messages": [rules, "Hello"], "max_tokens": 1, "stream": False}
        question = {"question": asked}
        everyday = "everyday.gguf"
        self.assertEqual(self.seen(), [(everyday, "starts"), (everyday, ahead), (everyday, question)])

    def test_a_question_for_another_model_does_not_wait_for_the_first(self):
        self.loading_takes(60)
        loading = self.load([], "balanced")
        self.wait("starts")
        self.assertTrue(self.hermes.loading)
        self.loading_takes(0)
        began = time.monotonic()
        self.assertEqual(self.hermes.reply("Hi", [], "deep"), "An answer.")
        self.assertLess(time.monotonic() - began, 20)
        loading.join()
        self.assertEqual([model for model, did in self.seen() if did == "starts"], ["everyday.gguf", "deep.gguf"])

    def test_a_question_for_the_same_model_goes_on_with_it(self):
        self.loading_takes(1)
        loading = self.load([], "balanced")
        self.wait("starts")
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.")
        loading.join()
        self.assertEqual([did for _, did in self.seen()].count("starts"), 1)

    def test_a_load_that_had_to_wait_does_not_undo_what_the_question_loaded(self):
        self.loading_takes(60)
        first = self.load([], "balanced")
        self.wait("starts")
        second = self.load([], "balanced", keep=True)  # The microphone opens while the first one goes on.
        self.loading_takes(0)
        self.assertEqual(self.hermes.reply("Hi", [], "deep"), "An answer.")
        first.join(20)
        second.join(20)
        self.assertEqual(self.hermes.model, "deep")
        self.assertEqual([model for model, did in self.seen() if did == "starts"], ["everyday.gguf", "deep.gguf"])

    def test_a_load_for_a_known_question_does_not_wait_for_a_likely_one(self):
        self.memory.return_value = 0.5  # The question is there, so it needs no spare memory.
        with mock.patch.object(self.hermes, "_fits", return_value=True):
            self.loading_takes(60)
            likely = self.load([], "balanced")
            self.wait("starts")
        self.loading_takes(0)
        began = time.monotonic()
        self.hermes.load([], "deep", sure=True)
        self.assertLess(time.monotonic() - began, 20)
        likely.join(20)
        self.assertEqual((self.hermes.model, self.hermes.loading), ("deep", False))

    def test_a_hard_question_while_everyday_loads_twice_loads_deep_once(self):
        """As in the window: it opens, the microphone opens, and then the question is known before it is asked."""
        for pause in (0, 0.5):
            self.hermes.stop()
            self.log.write_text("")
            self.loading_takes(60)
            loads = [self.load([], "balanced", keep=True)]
            self.wait("starts")
            loads.append(self.load([], "balanced", keep=True))
            self.loading_takes(0)
            began = time.monotonic()
            loads.append(self.load([], "deep", sure=True))
            time.sleep(pause)  # The notes are searched.
            self.assertEqual(self.hermes.reply("Hi", [], "deep"), "An answer.")
            self.assertLess(time.monotonic() - began, 20)
            for load in loads:
                load.join(20)
            self.assertEqual([model for model, did in self.seen() if did == "starts"], ["everyday.gguf", "deep.gguf"])

    def test_only_the_wanted_model_counts_as_ready(self):
        """Everyday can say that it is ready in the moment in which Deep is asked for."""
        says = ["ready", "balanced"], ["ready", "balanced"], ["ready", "deep"], ["answer", "An answer."]
        program = f"import json\nfor key, value in {says}:\n    print(json.dumps({{key: value}}))\n    input()"
        self.hermes.command = lambda models: [sys.executable, "-u", "-c", program]
        loading = self.load([], "deep")
        deadline = time.monotonic() + 20
        while not self.hermes.process and time.monotonic() < deadline:
            time.sleep(0.01)
        loading.join(0.3)
        self.assertTrue(loading.is_alive() and self.hermes.loading)
        self.hermes.process.stdin.write(b"go on\n")
        self.hermes.process.stdin.flush()
        loading.join(20)
        self.assertFalse(self.hermes.loading)
        self.assertEqual(self.hermes.reply("Hi", [], "deep"), "An answer.")

    def test_a_load_for_an_earlier_chat_is_dropped(self):
        self.loading_takes(60)
        chat = ["old"]
        loads = [self.load(BISCUIT, "balanced", wanted=lambda: chat == ["old"])]
        self.wait("starts")
        loads += [self.load(BISCUIT, "balanced", keep=True, wanted=lambda: chat == ["old"]) for _ in range(5)]
        chat[0] = "new"
        self.loading_takes(0)
        self.hermes.forget()
        for load in loads:
            load.join(20)
        self.assertIsNone(self.hermes.process)
        self.hermes.load(BISCUIT, "balanced", wanted=lambda: chat == ["old"])  # This one was slow to get here.
        self.assertIsNone(self.hermes.process)
        self.hermes.load([], "balanced", keep=True)
        self.wait("reads")
        self.assertEqual([did for _, did in self.seen()].count("starts"), 2)
        self.assertNotIn("Biscuit", self.log.read_text())

    def test_forgetting_does_not_wait_for_an_answer(self):
        self.hermes.command = stand_in(self.data, hermes="import sys; sys.stdin.read()")
        asking = self.ask_in_thread("Hi", [], "balanced")
        self.wait("starts")
        self.hermes.forget()
        asking.join(20)
        self.assertEqual((self.failed, self.hermes.process), (["the model did not answer"], None))

    def test_forgetting_ends_an_answer_that_is_only_about_to_begin(self):
        """The question has its turn already, but nobody can see yet that it is being answered."""
        self.hermes.command = lambda models: ["sleep", "60"]
        start, about_to = self.hermes._start, threading.Event()

        def slow(*what):
            about_to.set()
            while not self.hermes.waiting:
                time.sleep(0.001)
            time.sleep(0.1)  # forget() has looked by now.
            return start(*what)

        self.hermes._start = slow
        asking = self.ask_in_thread("Hi", [], "balanced")
        about_to.wait(20)
        forgetting = threading.Thread(target=self.hermes.forget)
        forgetting.start()
        forgetting.join(20)
        self.assertFalse(forgetting.is_alive(), "the window would stand still for the whole answer")
        asking.join(20)
        self.assertEqual((self.failed, self.hermes.process), (["the model did not answer"], None))

    def test_a_question_that_nobody_waits_for_any_more_reaches_no_model(self):
        chat = ["old"]
        with self.hermes.lock:
            asking = self.ask_in_thread("Biscuit?", BISCUIT, "balanced", wanted=lambda: chat == ["old"])
            self.until(lambda: self.hermes.waiting)
            chat[0] = "new"
        asking.join(20)
        self.assertEqual(self.failed, ["nobody waits for it any more"])
        self.assertIsNone(self.hermes.process)
        self.assertEqual(self.log.read_text(), "")

    def test_a_load_whose_turn_it_is_gives_way_to_a_question_that_waits(self):
        self.hermes.waiting = 1
        self.hermes.load([], "balanced")
        self.assertIsNone(self.hermes.process)
        self.hermes.waiting = 0
        self.hermes.load([], "balanced")
        self.assertEqual(self.hermes.model, "balanced")

    def test_a_model_that_was_ended_is_loaded_again_for_the_question(self):
        self.hermes.command = stand_in(self.data, hermes=SILENT)
        self.hermes.load([], "balanced")
        self.wait("reads")
        self.end_server()  # The question comes before session.py has noticed.
        began = time.monotonic()
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.")
        session = self.hermes.process
        self.end_server()
        self.assertEqual(session.wait(20), 75, "and here after it")
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.")
        self.assertLess(time.monotonic() - began, 40)
        self.assertEqual([did for _, did in self.seen()].count("starts"), 3)

    def failing_server(self, client):
        (self.data / "log.broken").touch()
        wait = WAIT_FOR_EXIT.replace("LOG", repr(str(self.log)))
        client = client.replace(
            "    # Observe exit here only in tests of a dead server.", textwrap.indent(wait, "    ")
        )
        self.hermes.command = stand_in(self.data, hermes=client)

    def test_complete_http_before_server_exit_is_an_answer(self):
        (self.data / "log.eof").touch()
        parts = []
        try:
            self.assertEqual(self.hermes.reply("Hi", [], "balanced", parts.append), "An answer.")
            self.assertEqual(parts, ["An "])
            self.assertEqual([did for _, did in self.seen()].count("starts"), 1)
            pid = int(self.log.read_text().split(" starts ")[-1].split()[0])
            fd = os.pidfd_open(pid)
            try:
                self.assertFalse(select.select([fd], [], [], 0)[0])
            finally:
                os.close(fd)
        finally:
            (self.data / "log.received").touch()

    def conversation(self, outcome, prefix="", after_exit=False):
        # Real conversation.py and session.py, with a tiny stand-in for the
        # cached Hermes API. Its failure result can contain speakable text.
        source = self.data / "fake"
        source.mkdir(exist_ok=True)
        wait = ""
        if after_exit:
            (self.data / "log.broken").touch()
            wait = textwrap.indent(WAIT_FOR_EXIT.replace("LOG", repr(str(self.log))), "        ")
        (source / "run_agent.py").write_text(f"""
import urllib.request
class AIAgent:
    def __init__(self, **options):
        self.part = options["stream_delta_callback"]
    def run_conversation(self, words, conversation_history):
        self.part({prefix!r})
        with urllib.request.urlopen("http://127.0.0.1:18549/", b"{{}}") as response:
            response.read()
{wait}
        return {outcome!r}
""")
        command = stand_in(self.data)
        self.hermes.command = lambda models: [
            *command(models)[:-2],
            str(speech.WORKERS / "conversation.py"),
            str(source),
        ]

    def test_explicit_transport_failure_is_never_an_answer(self):
        for prefix, retry, starts in [("", True, 2), ("An ", True, 1), ("", False, 1)]:
            with self.subTest(prefix=prefix, retry=retry):
                self.hermes.stop()
                self.log.write_text("")
                self.conversation(
                    dict(
                        final_response="Check your settings.",
                        failed=True,
                        completed=False,
                        error="failed",
                        failure_reason="timeout",
                        failure_retryable=retry,
                    ),
                    prefix,
                )
                parts = []
                with self.assertRaisesRegex(RuntimeError, "did not answer"):
                    self.hermes.reply("Hi", [], "balanced", parts.append)
                self.assertEqual(parts, [prefix] if prefix else [])
                self.assertEqual([did for _, did in self.seen()].count("starts"), starts)
                self.assertIsNone(self.hermes.process)

    def test_confirmed_completion_survives_subsequent_server_exit(self):
        self.conversation(dict(final_response="An answer.", completed=True, failed=False), "An ", after_exit=True)
        parts = []
        self.assertEqual(self.hermes.reply("Hi", [], "balanced", parts.append), "An answer.")
        self.assertEqual(parts, ["An "])
        self.assertEqual([did for _, did in self.seen()].count("starts"), 1)

    def test_a_model_that_ends_at_every_question_is_tried_twice(self):
        self.failing_server(SILENT)
        with self.assertRaisesRegex(RuntimeError, "did not answer"):
            self.hermes.reply("Hi", [], "balanced")
        self.assertEqual([did for _, did in self.seen()].count("starts"), 2)

    def test_a_model_that_ends_while_it_answers_is_an_error_at_once(self):
        tries_for_minutes = HERMES.replace("        pass\n", "        import time; time.sleep(60)\n")
        self.assertNotEqual(tries_for_minutes, HERMES)
        self.failing_server(tries_for_minutes)
        began = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "did not answer"):
            self.hermes.reply("Hi", [], "balanced")
        self.assertLess(time.monotonic() - began, 20)

    def test_what_hermes_prints_by_itself_is_no_answer(self):
        self.hermes.command = stand_in(self.data, hermes='print("Loading plugins...")\nprint(5)\n' + HERMES)
        self.hermes.load([], "balanced")
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.")

    def test_a_model_for_a_question_that_never_came_leaves_memory_later_too(self):
        self.hermes.reply("Hi", [], "balanced")
        self.assertFalse(self.hermes.timer, "a model that was used stays, as before")
        with mock.patch.object(agent, "UNLOAD_AFTER", 0.1):
            self.hermes.load([], "deep")
            self.hermes.timer.join(20)
        self.assertIsNone(self.hermes.process)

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

    def test_a_cancelled_tier_change_keeps_the_actual_model_and_memory_check(self):
        hermes = self.hermes
        hermes.reply("Hi", [], "balanced")
        previous, start = hermes.process, hermes._start
        self.memory.return_value = 0.5

        def cancel(*args):
            process = start(*args)
            job.cancel()
            return process

        for operation in (lambda: hermes.load([], "deep", sure=True), lambda: hermes.reply("Hi", [], "deep")):
            job = processes.Request()
            with mock.patch.object(hermes, "_start", cancel), self.assertRaises(processes.Cancelled):
                job.run(operation)
            self.assertIs(hermes.process, previous)
            self.assertEqual((hermes.model, hermes.loading, hermes.used), ("balanced", False, True))
            hermes.load([], "balanced", keep=True)
            with mock.patch.object(hermes, "_fits", wraps=hermes._fits) as fits:
                hermes.load([], "deep")
                fits.assert_called_once_with("deep")
            self.assertEqual([model for model, event in self.seen() if event == "starts"], ["everyday.gguf"])

    def test_a_preload_timer_that_fires_during_start_cannot_unload_the_answered_model(self):
        hermes = self.hermes
        fire, entered = threading.Event(), threading.Event()
        unload = hermes._unload
        observed = []

        def expired(process):
            if fire.wait(10):
                observed.append((threading.current_thread() is hermes.timer, hermes.lock.locked()))
                entered.set()
                unload(process)

        with mock.patch.object(agent, "UNLOAD_AFTER", 0), mock.patch.object(hermes, "_unload", expired):
            hermes.load([], "balanced")
        timer, worker = hermes.timer, hermes.process
        poll = worker.poll

        def during_start():
            # _start checks the preloaded worker under the lock, before _dispatch cancels the timer.
            fire.set()
            self.assertTrue(entered.wait(5))
            return poll()

        try:
            with mock.patch.object(worker, "poll", during_start):
                self.assertEqual(hermes.reply("Hi", [], "balanced"), "An answer.")
        finally:
            fire.set()
            timer.join(5)
        self.assertFalse(timer.is_alive())
        self.assertEqual(observed, [(True, True)])
        self.assertIs(hermes.process, worker)
        self.assertEqual(hermes.reply("Again", [], "balanced"), "An answer.")
        self.assertIs(hermes.process, worker)
        self.assertEqual([did for _, did in self.seen()].count("starts"), 1)

    def test_without_a_question_it_leaves_memory(self):
        with mock.patch.object(agent, "UNLOAD_AFTER", 0.1):
            self.hermes.load([], "balanced")
            self.hermes.timer.join(10)
        self.assertIsNone(self.hermes.process)
        self.assertFalse(processes.children)

    def test_nothing_is_loaded_ahead_when_memory_is_short(self):
        os.truncate(self.data / "models/everyday.gguf", 2_740_000_000)  # Takes no room on the disk.
        self.memory.return_value = 8.0  # Everyday took 5 GB on a Steam Deck, and 3 GB have to stay free.
        self.hermes.load([], "balanced")
        self.assertIsNone(self.hermes.process)
        self.assertEqual(self.hermes.reply("Hi", [], "balanced"), "An answer.", "a question still loads it")
        self.hermes.stop()
        self.memory.return_value = 8.1
        self.hermes.load([], "balanced")
        self.assertEqual(self.hermes.model, "balanced")

    def test_a_server_that_stops_is_not_an_answer(self):
        """Hermes then returns a sentence about steps and settings, which must not be read aloud."""
        self.failing_server(HERMES)
        parts = []
        with self.assertRaisesRegex(RuntimeError, "did not answer"):
            self.hermes.reply("Hi", [], "balanced", parts.append)
        self.assertEqual(parts, ["An "])
        started = [did for _, did in self.seen()].count("starts")
        self.assertEqual(started, 1, "a second try would say the beginning again")
        (self.data / "log.broken").unlink()
        self.hermes.command = stand_in(self.data)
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

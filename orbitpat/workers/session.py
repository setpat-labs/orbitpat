"""Runs in the sandbox, between the window and Hermes. Keeps Hermes running and exchanges only the model server.

Reads one JSON object per line and passes it on to Hermes when the model of its "tier" is loaded. With "only_load"
nobody waits for an answer: the model is loaded, and reads what every question of this conversation starts with.
It says {"ready": tier} when a model is loaded. A question for another model ends whatever is loading, so it never
waits for a model it does not need.
"""

import json
import os
import subprocess as sp
import sys
import threading
import time
import urllib.request

import llama_server

# Hermes needs a 64K context window. Storing it in 8 bits saves up to a gigabyte of memory.
COMPACT = ("--cache-type-k", "q8_0", "--cache-type-v", "q8_0")
# Hermes names no temperature, and the server's own default of 0.8 is meant for creative text.
FACTUAL = ("--temp", "0.2", "--top-p", "0.8", "--top-k", "20", "--min-p", "0")


GONE = 75  # The exit code when the model server has ended by itself. warm.py then tries once more.


class Ended(Exception):
    """This model is not wanted any more."""


class Model:
    """A model server, from its start on. Everything slow happens in a thread of its own."""

    def __init__(self, session, tier):
        self.session, self.tier = session, tier
        self.server = None
        self.prompt = None  # What Hermes would send, once it has said so.
        self.ready, self.rehearsed = threading.Event(), threading.Event()
        self.asked, self.ended = threading.Event(), threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.load, daemon=True)
        self.thread.start()

    def load(self):
        folder, threads, gpu_layers, models = self.session.settings
        options = (threads, 65536, gpu_layers, COMPACT + FACTUAL, self.started)
        try:
            llama_server.start(folder, models[self.tier], *options)
        except Ended:
            return
        except Exception as error:
            if not self.ended.is_set():
                self.session.give_up(f"no model: {error}")
            return
        self.session.say({"ready": self.tier})
        self.ready.set()
        while not (self.ended.is_set() or self.asked.is_set()):
            if self.rehearsed.wait(0.05):
                if self.prompt:
                    self.read_ahead()
                break
        while not self.ended.wait(0.5):
            with self.lock:
                if self.server.poll() is not None and not self.ended.is_set():
                    # For example when the system needed the memory. Hermes would go on trying for minutes.
                    self.session.give_up("the model server stopped", GONE)

    def started(self, server):
        with self.lock:
            self.server = server
            if self.ended.is_set():
                server.kill()
                server.wait()
                raise Ended

    def read_ahead(self):
        """The server keeps what it has read, so the question itself is all that is left to read."""
        request = {**self.prompt, "max_tokens": 1, "stream": False}
        request.pop("stream_options", None)
        url, kind = llama_server.URL + "/v1/chat/completions", {"Content-Type": "application/json"}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, json.dumps(request).encode(), kind)) as reply:
                reply.read()
        except Exception as error:  # Then the question takes a little longer. Or this model has ended.
            print("prompt not read ahead:", error, file=sys.stderr)

    def end(self):
        with self.lock:
            self.ended.set()
            if self.server:
                self.server.kill()
                self.server.wait()
        self.thread.join()


class Session:
    def __init__(self, settings, hermes, answers):
        self.settings, self.answers = settings, answers
        self.lock = threading.Lock()
        self.model, self.rehearsing, self.stopping = None, [], False
        self.timeout = None
        # It starts next to the model server, not before it.
        self.hermes = sp.Popen(hermes, stdin=sp.PIPE, stdout=sp.PIPE)
        threading.Thread(target=self.pass_back, daemon=True).start()

    def say(self, message):
        with self.lock:
            self.answers.write(json.dumps(message).encode() + b"\n")
            self.answers.flush()

    def tell(self, message):
        self.hermes.stdin.write(json.dumps(message).encode() + b"\n")
        self.hermes.stdin.flush()

    def pass_back(self):
        for line in self.hermes.stdout:
            try:
                message = json.loads(line)
                if "prompt" in message:
                    model = self.rehearsing.pop(0)
                    model.prompt = message["prompt"]
                    model.rehearsed.set()
                    continue
            except (ValueError, TypeError):
                continue  # Something that Hermes prints by itself.
            if not isinstance(message, dict):
                continue
            if message.get("failed"):
                self.give_up("Hermes could not complete the request", GONE if message.get("retry") else 1)
            # A server exiting after a confirmed completion does not invalidate
            # that answer. Older workers send no outcome, so retain the exit check.
            if "answer" in message and not message.pop("completed", False) and self.model.server.poll() is not None:
                self.give_up("the model server stopped", GONE)  # Hermes explains that in words, like an answer.
            if "answer" in message:
                self.clear_timeout()
            self.say(message)
        if not self.stopping:
            self.give_up("Hermes stopped")

    def clear_timeout(self):
        with self.lock:
            if self.timeout is not None:
                self.timeout.cancel()
                self.timeout = None

    def expire(self):
        with self.lock:
            if self.timeout is threading.current_thread():
                self.give_up("Hermes request deadline expired")

    def handle(self, request):
        tier, only_load = request.pop("tier"), request.pop("only_load", False)
        if not only_load and (deadline := request.pop("deadline", None)) is not None:
            with self.lock:
                self.timeout = threading.Timer(max(0, deadline - time.monotonic()), self.expire)
                self.timeout.daemon = True
                self.timeout.start()
        if self.model is None or self.model.tier != tier:
            if self.model:
                self.model.end()  # First, so that there is never more than one in memory.
            self.model = Model(self, tier)
            if only_load:
                self.rehearsing.append(self.model)
                self.tell({**request, "rehearse": True})
        if not only_load:
            self.model.asked.set()
            self.model.ready.wait()
            self.tell(request)

    def stop(self):
        self.stopping = True
        self.clear_timeout()
        if self.model:
            self.model.end()
        self.hermes.kill()
        self.hermes.wait()

    def give_up(self, reason, code=1):
        """The window sees that everything has ended, and starts anew with the next question."""
        print(reason, file=sys.stderr, flush=True)
        for process in (self.hermes, self.model and self.model.server):
            if process:
                process.kill()
        os._exit(code)


def main():
    folder, threads, gpu_layers, models, *hermes = sys.argv[1:]
    session = Session((folder, threads, gpu_layers, json.loads(models)), hermes, sys.stdout.buffer)
    try:
        for line in sys.stdin:
            session.handle(json.loads(line))
    finally:
        session.stop()


if __name__ == "__main__":
    main()

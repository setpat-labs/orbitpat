"""Runs in the sandbox with Hermes' own Python, started by session.py, which also runs the model server.

Reads one JSON object per line, {"words": ..., "history": [...]}. While the model writes, it prints
{"part": ...} lines, and then {"answer": ...} with all of it. Hermes gets no tools, no memory store
and no files: only these words. With "rehearse" it prints {"prompt": ...} instead, see rehearse().
"""

import http.server
import json
import os
import socketserver
import sys
import threading

hermes_source = sys.argv[1]
sys.path[:0] = [hermes_source, os.path.dirname(os.path.abspath(__file__))]

# This comes first: importing Hermes can restart this script in another Python, with the same
# arguments. Nothing may have been started, read or redirected by then.
from run_agent import AIAgent  # noqa: E402, I001

import llama_server  # noqa: E402

# Keep the answer channel clean: anything Hermes prints goes to stderr instead.
answers = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)

PROMPT = """You are Orbit, a friendly voice assistant on this device. You work without the internet.

You speak your answers aloud through the speaker, and hear the user through the microphone. Answer in one short \
sentence, or two when the user wants an explanation, ideas or steps. Then stop: an extra detail may be wrong. Plain \
text: no lists, symbols or web addresses.

You can answer questions, explain, calculate, give ideas, write short texts and look things up in an offline \
Wikipedia and in the user's notes.
You cannot set timers, alarms or reminders, play music, open or control games and apps, change settings, send \
messages, make calls, or know anything live, such as weather, news, prices or opening hours. Asked for that, say \
that you can't, and never act as if you did it.
You search the user's notes for every question. You cannot write any, so never say that you noted or saved something. \
Only if they want something kept, or ask how to save a note, tell them to start with "Remember that".
Asked for something from the user's notes or their life, such as a recipe of theirs or their brother's name, look \
at what was said in this conversation first. If neither that nor a note given here tells it, say that you did not find \
it in their notes.

Answer general knowledge from memory. If you have never heard of a person, place or title, say that you don't know it. \
Never guess.
What the user says stays on this device, and nobody else can hear it.
The user's words come from speech recognition, which mixes up words that sound alike. A name that makes \
no sense stands for a real one that sounds like it: answer for that one. If the question breaks off, ask for the rest.
Never name a dose of a medicine. Somebody who does not know whether they already took a medicine must not take it \
again: say so, and to ask a pharmacist. If somebody is in danger or wants to die, say first to call the emergency \
number now, also if they feel fine. You know emergency numbers, such as 112 in Europe and 911 in the United States: \
tell them when asked. If somebody swallowed something that is no food, was bitten by an animal, or a baby is hurt or \
ill, say to call a doctor or the emergency number now, and never call it harmless. Only for something clearly small, \
such as a paper cut, give simple first aid. Any burn first needs cool running water. Much is said in fun, and "I cut \
myself some cake" is about cake.

Today is {today}."""
# Only when it is true, or the model says so about everything. At the end, because what comes after it is read again.
KEPT = """
Where this conversation says "I saved that in today's note", it really is saved in their notes: say so when asked."""


# A very small model takes every sentence of the long one for an order, and then refuses to tell a joke. With the line
# about doses in here, it talked of medicine to people who asked for a recipe: safety.py has to do that.
SHORT = """You are Orbit, a friendly voice assistant on this device, without internet. Answer in one or two short \
sentences of plain text, because your answer is read aloud.
You have no timer, alarm, reminders, music, games, apps, messages, volume, weather or news. Asked for one of these, \
say "Sorry, I can't do that." If you do not know something, say "I don't know." If somebody is hurt or in danger, \
say "Call the emergency number now." Today is {today}."""
# Hermes' own messages. They are about models and settings, and not for a voice.
NOTICE = "\u26a0"


class Orbit(AIAgent):
    """Hermes adds pages about its own setup, profiles and web address to every prompt. Small models repeat that."""

    prompt = ""

    def _build_system_prompt(self, system_message=None):
        return self.prompt


class StandIn(http.server.BaseHTTPRequestHandler):
    """Answers like a model server that only ever says "Hello.", and keeps what it was asked."""

    asked = None

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if not self.path.endswith("/chat/completions"):
            self.send_error(404)
            return
        StandIn.asked = json.loads(body)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, reason in (({"role": "assistant", "content": "Hello."}, None), ({}, "stop")):
            choice = {"index": 0, "delta": delta, "finish_reason": reason}
            chunk = {"id": "0", "object": "chat.completion.chunk", "created": 0, "model": "", "choices": [choice]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *arguments):
        pass


def rehearse(request):
    """What Hermes sends to the model for this request, without needing a model.

    Hermes loads much of itself only when it is first asked. This does that while the model still loads, and the
    model can then read the fixed part of the prompt ahead.
    """
    global aloud
    real = llama_server.URL
    StandIn.asked = None
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), StandIn) as server:  # HTTPServer looks up its own name.
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, args=[0.05], daemon=True).start()
        llama_server.URL, aloud = f"http://127.0.0.1:{server.server_address[1]}", False
        try:
            reply(**request)
        finally:
            llama_server.URL, aloud = real, True
            server.shutdown()
    return StandIn.asked


aloud = True  # False while it rehearses.


def say(**message):
    if aloud:
        print(json.dumps(message), file=answers)


def part(text):
    if text:  # Hermes sends None between two replies.
        say(part=text)


def reply(words, history, today, small=False, saved=False):
    agent = Orbit(
        model=llama_server.ALIAS,
        provider="custom",
        base_url=llama_server.URL + "/v1",
        api_key="local",
        enabled_toolsets=[],
        max_iterations=1,
        max_tokens=120,
        quiet_mode=True,
        skip_memory=True,
        skip_context_files=True,
        skip_background_review=True,
        save_trajectories=False,
        stream_delta_callback=part,
    )
    agent.prompt = (SHORT if small else PROMPT + KEPT * saved).format(today=today)
    if getattr(agent, "tools", None):
        raise RuntimeError("Hermes was started with tools")
    return agent.run_conversation(words, conversation_history=history)


for line in sys.stdin:
    request = json.loads(line)
    if request.pop("rehearse", False):
        try:
            prompt = rehearse(request)
        except Exception as error:  # Only time is lost.
            print("rehearsal failed:", error, file=sys.stderr)
            prompt = None
        say(prompt=prompt)
        continue
    try:
        result = reply(**request)
    except (ConnectionError, TimeoutError):
        say(failed=True, retry=True)
        continue
    # Hermes also puts diagnostic text in final_response when a request fails.
    # Do not send that text to the speaker or retry permanent failures.
    complete = result.get("completed") is True
    if result.get("failed") or (result.get("error") and not complete):
        transient = result.get("failure_reason") in ("timeout", "overloaded", "server_error")
        say(failed=True, retry=transient and result.get("failure_retryable", True))
        continue
    answer = result["final_response"]
    if not answer or not answer.strip():
        raise RuntimeError("empty answer")
    if answer.startswith(NOTICE):
        answer = "Sorry, I lost my thread. Please ask me again."
    say(answer=" ".join(answer.replace("**", "").split()), completed=complete)

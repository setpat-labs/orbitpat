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

# Hermes' own identity asks for a report of "what's verified, and what's left" after finished work.
# Small models can add that to an answer. SOUL.md replaces it with the same words without that part.
# This home is an empty folder of the sandbox.
with open(os.path.join(os.environ["HERMES_HOME"], "SOUL.md"), "w", encoding="utf-8") as soul:
    soul.write(
        "You are Hermes, a voice assistant. Be direct: a one-line question gets a one-line answer. No filler, no "
        "restating the request back, no lists or reports. Plain claims over adjectives; when unsure, say so plainly."
    )

STYLE = (
    "You are a voice assistant running entirely on this device. "
    "Answer in at most two short sentences of plain text, because your answer is read aloud."
)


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


def reply(words, history):
    agent = AIAgent(
        model=llama_server.ALIAS,
        provider="custom",
        base_url=llama_server.URL + "/v1",
        api_key="local",
        enabled_toolsets=[],
        max_iterations=1,
        max_tokens=120,
        quiet_mode=True,
        ephemeral_system_prompt=STYLE,
        skip_memory=True,
        skip_context_files=True,
        load_soul_identity=True,
        skip_background_review=True,
        save_trajectories=False,
        stream_delta_callback=part,
    )
    if getattr(agent, "tools", None):
        raise RuntimeError("Hermes was started with tools")
    return agent.run_conversation(words, conversation_history=history)["final_response"]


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
    answer = reply(**request)
    if not answer or not answer.strip():
        raise RuntimeError("empty answer")
    say(answer=" ".join(answer.replace("**", "").split()))

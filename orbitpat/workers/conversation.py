"""Runs in the sandbox with Hermes' own Python. Keeps one model loaded between turns.

Reads one JSON object per line, {"words": ..., "history": [...]}. While the model writes, it prints
{"part": ...} lines, and then {"answer": ...} with all of it. Hermes gets no tools, no memory store
and no files: only these words.
"""

import json
import os
import sys

folder, model, threads, gpu_layers, hermes_source = sys.argv[1:6]
sys.path[:0] = [hermes_source, os.path.dirname(os.path.abspath(__file__))]

# This comes first: importing Hermes can restart this script in another Python, with the same
# arguments. Nothing may have been started, read or redirected by then.
from run_agent import AIAgent  # noqa: E402, I001

import llama_server  # noqa: E402

# Keep the answer channel clean: anything Hermes prints goes to stderr instead.
answers = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
# Hermes needs a 64K context window. Storing it in 8 bits saves up to a gigabyte of memory.
COMPACT = ("--cache-type-k", "q8_0", "--cache-type-v", "q8_0")
# Hermes names no temperature, and the server's own default of 0.8 is meant for creative text.
FACTUAL = ("--temp", "0.2", "--top-p", "0.8", "--top-k", "20", "--min-p", "0")
server = llama_server.start(folder, model, threads, 65536, gpu_layers, COMPACT + FACTUAL)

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


def say(**message):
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


try:
    for line in sys.stdin:
        request = json.loads(line)
        answer = reply(request["words"], request["history"])
        if server.poll() is not None:
            raise RuntimeError("the model server stopped")  # Hermes explains that in words, like an answer.
        if not answer or not answer.strip():
            raise RuntimeError("empty answer")
        say(answer=" ".join(answer.replace("**", "").split()))
finally:
    server.kill()

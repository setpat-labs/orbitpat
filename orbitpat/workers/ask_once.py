"""Runs in the sandbox. Single questions to one model, which stays loaded between them.

Reads one JSON object per line, {"question": ..., "temperature": ..., "tokens": most in the answer,
"before": earlier messages}. While the model writes, it prints {"part": ...} lines, and then
{"answer": ..., "load": seconds, "timings": ...} with all of it. With "chances", that line also has how
likely each first word was: {"first": {"Yes": 0.9, ...}}. Nothing is remembered: every question is sent alone.
"""

import json
import math
import sys
import time
import urllib.request

import llama_server

folder, model, threads, gpu_layers = sys.argv[1:5]
began = time.monotonic()
server = llama_server.start(folder, model, threads, 2048, gpu_layers)
load = time.monotonic() - began


def say(**reply):
    print(json.dumps(reply), flush=True)


def likely(logprobs):
    """The words that could have come first, and how likely each of them was."""
    words = (logprobs or {}).get("content") or [{}]
    return {word["token"]: math.exp(word["logprob"]) for word in words[0].get("top_logprobs", [])}


def ask(question, temperature, tokens=72, chances=False, before=()):
    """The whole answer, llama.cpp's timings, which come with the last piece, and the chances."""
    body = {
        "messages": [*before, {"role": "user", "content": question}],
        "temperature": float(temperature),
        "max_tokens": int(tokens),
        "stream": True,
        **({"logprobs": True, "top_logprobs": 20} if chances else {}),
    }
    request = urllib.request.Request(
        llama_server.URL + "/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    answer, timings, first = "", {}, {}
    with urllib.request.urlopen(request, timeout=90) as response:
        for line in response:
            if line.startswith(b"data: [DONE]"):
                return answer, timings, first
            if not line.startswith(b"data: {"):
                continue  # An empty line.
            piece = json.loads(line[6:])
            if "choices" not in piece:
                raise RuntimeError("the model server reported an error")
            timings = piece.get("timings", timings)
            text = "".join(choice["delta"].get("content") or "" for choice in piece["choices"])
            for choice in piece["choices"]:
                first = first or likely(choice.get("logprobs"))
            if text:
                answer += text
                say(part=text)
    raise RuntimeError("the model server stopped halfway")  # Python sees a broken stream as a normal end.


try:
    for line in sys.stdin:
        answer, timings, first = ask(**json.loads(line))
        say(answer=answer, load=load, timings=timings, **({"first": first} if first else {}))
finally:
    server.kill()

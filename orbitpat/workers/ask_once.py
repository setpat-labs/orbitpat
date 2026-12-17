"""Runs in the sandbox. Single questions to one model, which stays loaded between them.

Reads one JSON object per line, {"question": ..., "temperature": ...}. While the model writes, it
prints {"part": ...} lines, and then {"answer": ..., "load": seconds, "timings": ...} with all of it.
Nothing is remembered: every question is sent alone.
"""

import json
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


def ask(question, temperature):
    """The whole answer and llama.cpp's timings, which come with the last piece."""
    body = {
        "messages": [{"role": "user", "content": question}],
        "temperature": float(temperature),
        "max_tokens": 72,
        "stream": True,
    }
    request = urllib.request.Request(
        llama_server.URL + "/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    answer, timings = "", {}
    with urllib.request.urlopen(request, timeout=90) as response:
        for line in response:
            if line.startswith(b"data: [DONE]"):
                return answer, timings
            if not line.startswith(b"data: {"):
                continue  # An empty line.
            piece = json.loads(line[6:])
            if "choices" not in piece:
                raise RuntimeError("the model server reported an error")
            timings = piece.get("timings", timings)
            text = "".join(choice["delta"].get("content") or "" for choice in piece["choices"])
            if text:
                answer += text
                say(part=text)
    raise RuntimeError("the model server stopped halfway")  # Python sees a broken stream as a normal end.


try:
    for line in sys.stdin:
        answer, timings = ask(**json.loads(line))
        say(answer=answer, load=load, timings=timings)
finally:
    server.kill()

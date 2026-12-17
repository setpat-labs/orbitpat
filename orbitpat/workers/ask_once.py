"""Runs in the sandbox. Single questions to one model, which stays loaded between them.

Reads one JSON object per line, {"question": ..., "temperature": ...}, and answers each with one
line, {"answer": ..., "load": seconds, "timings": ...}. Nothing is remembered: every question is sent alone.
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


def ask(question, temperature):
    body = {
        "messages": [{"role": "user", "content": question}],
        "temperature": float(temperature),
        "max_tokens": 72,
    }
    request = urllib.request.Request(
        llama_server.URL + "/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


try:
    for line in sys.stdin:
        reply = ask(**json.loads(line))
        answer = reply["choices"][0]["message"]["content"]
        print(json.dumps({"answer": answer, "load": load, "timings": reply.get("timings", {})}), flush=True)
finally:
    server.kill()

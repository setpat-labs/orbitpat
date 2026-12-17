"""Runs in the sandbox. Single questions to one model, which stays loaded between them.

Reads one JSON object per line, {"question": ..., "temperature": ..., "tokens": most in the answer,
"before": earlier messages}, and answers each with one line, {"answer": ..., "load": seconds, "timings": ...}. With
"chances" it adds how likely each first word was: {"first": {"Yes": 0.9, ...}}. Nothing is remembered: every
question is sent alone.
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


def ask(question, temperature, tokens=72, chances=False, before=()):
    body = {
        "messages": [*before, {"role": "user", "content": question}],
        "temperature": float(temperature),
        "max_tokens": int(tokens),
        **({"logprobs": True, "top_logprobs": 20} if chances else {}),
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
        choice = reply["choices"][0]
        result = {"answer": choice["message"]["content"], "load": load, "timings": reply.get("timings", {})}
        first = ((choice.get("logprobs") or {}).get("content") or [{}])[0].get("top_logprobs", [])
        result["first"] = {word["token"]: math.exp(word["logprob"]) for word in first}
        print(json.dumps(result), flush=True)
finally:
    server.kill()

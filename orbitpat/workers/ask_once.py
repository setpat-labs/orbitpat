"""Runs in the sandbox. One question on stdin, one short answer on stdout, no memory."""

import json
import sys
import urllib.request

import llama_server

folder, model, threads, temperature = sys.argv[1:5]
question = sys.stdin.read()
server = llama_server.start(folder, model, threads, 2048)
try:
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
        print(json.load(response)["choices"][0]["message"]["content"])
finally:
    server.kill()

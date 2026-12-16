"""Runs in the sandbox. Starts llama.cpp's server on the sandbox's private loopback."""

import os
import subprocess as sp
import time
import urllib.error
import urllib.request

PORT = 18549
URL = f"http://127.0.0.1:{PORT}"
ALIAS = "local"


def start(folder, model, threads, context):
    env = dict(os.environ, LD_LIBRARY_PATH=folder)
    cmd = [
        folder + "/llama-server", "--host", "127.0.0.1", "--port", str(PORT), "-m", model,
        "--alias", ALIAS, "-ngl", "0", "-t", str(threads), "-np", "1", "-c", str(context),
        "--jinja", "--reasoning", "off",
    ]  # fmt: skip
    server = sp.Popen(cmd, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("the model server stopped")
        try:
            with urllib.request.urlopen(URL + "/health", timeout=2):
                return server
        except (urllib.error.URLError, OSError):
            time.sleep(0.2)
    server.kill()
    raise RuntimeError("the model server did not start")

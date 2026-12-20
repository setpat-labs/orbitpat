"""Runs in the sandbox. Starts llama.cpp's server on the sandbox's private loopback."""

import os
import subprocess as sp
import sys
import time
import urllib.error
import urllib.request

PORT = 18549
URL = f"http://127.0.0.1:{PORT}"
ALIAS = "local"


def start(folder, model, threads, context, gpu_layers="0", options=(), started=None):
    """The running server. If the graphics chip cannot be used, the model runs on the processor.

    started(process) gets the server while it still loads, for whoever may want to end it early.
    """
    try:
        return _start(folder, model, threads, context, gpu_layers, options, started)
    except RuntimeError:
        if int(gpu_layers) == 0:
            raise
        print("no model on the graphics chip, using the processor", file=sys.stderr)
        return _start(folder, model, threads, context, "0", options, started)


def _start(folder, model, threads, context, gpu_layers, options, started):
    env = dict(os.environ, LD_LIBRARY_PATH=folder)
    cmd = [
        folder + "/llama-server", "--host", "127.0.0.1", "--port", str(PORT), "-m", model,
        "--alias", ALIAS, "-ngl", gpu_layers, "-t", str(threads), "-np", "1", "-c", str(context),
        "--jinja", "--reasoning", "off",
        # The default keeps up to 8 GB of old prompts in memory.
        "--cache-ram", "512",
        *options,
    ]  # fmt: skip
    if int(gpu_layers) == 0:
        cmd += ["--device", "none"]  # Otherwise a Vulkan build still sends it part of the work.
    server = sp.Popen(cmd, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL)
    if started:
        started(server)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("the model server stopped")
        try:
            with urllib.request.urlopen(URL + "/health", timeout=2):
                return server
        except (urllib.error.URLError, OSError):
            time.sleep(0.05)
    server.kill()
    raise RuntimeError("the model server did not start")

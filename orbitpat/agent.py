"""The Hermes session: one sandboxed process that keeps the current model loaded."""

import json
import os
import select
import subprocess as sp
import threading
import time

from . import processes, sandbox
from .router import TIERS
from .speech import WORKERS


class Hermes:
    def __init__(self, config):
        self.config = config
        self.lock = threading.Lock()
        self.process = None
        self.tier = None

    def stop(self):
        process, self.process, self.tier = self.process, None, None
        if process is None:
            return
        processes.children.discard(process)
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
        if process.poll() is None:
            try:
                process.wait(2)
            except sp.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()

    def command(self, tier):
        """Only Hermes' program files, llama.cpp and the chosen model are visible inside.

        Hermes' home is covered with an empty folder, so its settings, keys, logs and past
        sessions stay out of reach, and whatever it writes disappears with the process.
        """
        config = self.config
        home = config.hermes_home.resolve(strict=True)
        model = config.model_path(TIERS[tier]).resolve(strict=True)
        llama = config.llama_dir.resolve(strict=True)
        python = next(home.glob("installs/*/environments/*/venv/bin/python"))
        programs = [home / name for name in ("installs", "tools", "hermes-agent", "runtime")]
        covered = [home, *home.glob("installs/*/locks"), *home.glob("installs/*/leases")]
        cmd = sandbox.command(
            [llama, model, WORKERS, *(path for path in programs if path.exists())],
            tmpfs=covered,
            # Anywhere else, Hermes would first try to download its packages again.
            environment={"HERMES_HOME": str(home)},
            threads=config.threads,
        )
        worker = [str(python), "-u", str(WORKERS / "conversation.py")]
        worker += [str(llama), str(model), str(config.threads), str(home / "hermes-agent")]
        return processes.low_priority(cmd + worker)

    def reply(self, words, history, tier):
        with self.lock:
            if processes.closing.is_set():
                raise RuntimeError("closing")
            if self.process is None or self.process.poll() is not None or self.tier != tier:
                self.stop()
                self.process = processes.start(self.command(tier), stdin=sp.PIPE, stdout=sp.PIPE)
                self.tier = tier
            process = self.process
            try:
                request = json.dumps({"words": words, "history": history[-8:]}) + "\n"
                process.stdin.write(request.encode())
                process.stdin.flush()
                return self._answer(process, time.monotonic() + 175)
            except Exception:
                self.stop()
                raise

    @staticmethod
    def _answer(process, deadline):
        # Reads the pipe directly: select() cannot see lines that a buffered reader already holds.
        waiting = b""
        while time.monotonic() < deadline:
            if not select.select([process.stdout], [], [], 1)[0]:
                continue
            block = os.read(process.stdout.fileno(), 65536)
            if not block:
                break
            *lines, waiting = (waiting + block).split(b"\n")
            for line in lines:
                try:
                    return json.loads(line)["answer"]
                except (ValueError, TypeError, KeyError):
                    continue
        raise RuntimeError("Hermes did not answer")

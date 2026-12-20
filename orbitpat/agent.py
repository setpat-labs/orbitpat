"""The Hermes session: one sandboxed process that keeps Hermes running and the current model loaded."""

import json
import shutil
import subprocess as sp
import threading

from . import config, processes, sandbox
from .router import TIERS
from .speech import WORKERS
from .warm import WarmModel

UNLOAD_AFTER = 300  # Seconds until a model that was loaded ahead leaves memory again, if nobody asks anything.
# Memory that stays free for everything else when a model is loaded before anybody has asked, in GB.
SPARE_GB = 3


class Hermes(WarmModel):
    def __init__(self, config):
        super().__init__()
        self.config = config
        self.reader = None  # The program that reads the Deep model ahead.
        self.reading = threading.Lock()
        self.read = False

    def models(self):
        """The model file of every size that is installed."""
        files = {tier: self.config.model_path(slot) for tier, slot in TIERS.items()}
        return {tier: str(file.resolve()) for tier, file in files.items() if file.is_file()}

    def command(self, models):
        """Only Hermes' program files, llama.cpp and these models are visible inside.

        Hermes' home is covered with an empty folder, so its settings, keys, logs and past
        sessions stay out of reach, and whatever it writes disappears with the process.
        """
        config = self.config
        home = config.hermes_home.resolve(strict=True)
        llama = config.llama_dir.resolve(strict=True)
        python = next(home.glob("installs/*/environments/*/venv/bin/python"))
        programs = [home / name for name in ("installs", "tools", "hermes-agent", "runtime")]
        covered = [home, *home.glob("installs/*/locks"), *home.glob("installs/*/leases")]
        cmd = sandbox.command(
            [llama, *models.values(), WORKERS, *(path for path in programs if path.exists())],
            tmpfs=covered,
            # Anywhere else, Hermes would first try to download its packages again.
            environment={"HERMES_HOME": str(home)},
            threads=config.threads,
            gpu=config.gpu,
        )
        worker = ["/usr/bin/python3", "-u", str(WORKERS / "session.py"), str(llama), str(config.threads)]
        worker += [str(config.gpu_layers if config.gpu else 0), json.dumps(models)]
        worker += [str(python), "-u", str(WORKERS / "conversation.py"), str(home / "hermes-agent")]
        return processes.low_priority(cmd + worker)

    def reply(self, words, history, tier, on_part=None):
        return self.request(*self._process(tier), self._message(words, history, tier), 175, on_part)["answer"]

    @staticmethod
    def _message(words, history, tier):
        """For a question, and for loading ahead: the model can only read ahead what will be the same."""
        return {"words": words, "history": history, "tier": tier}

    def _process(self, tier):
        if tier == "deep" and self.reader:
            self.reader.kill()  # Now the model server reads it, and nothing should be in its way.
        models = self.models()
        if tier not in models:
            raise FileNotFoundError(self.config.model_path(TIERS[tier]))
        return models, lambda: self.command(models)

    def load(self, history, tier, keep=False, sure=False):
        """Loads a model before the question is there, and has it read what every question starts with.

        With `keep`, any model that is loaded will do. Unless it is `sure` that the question needs it, this does
        nothing when that would leave too little memory for everything else on this computer.
        """
        models, command = self._process(tier)
        if sure:
            self.asking.set()  # What is loading now may be the wrong model.
        with self.lock:  # An answer that was just broken off ends first.
            loaded = self.model if self.process and self.process.poll() is None else None
        if keep and loaded:
            tier = loaded
        if tier != loaded and not sure:
            free, size = config.memory_gb(kind="MemAvailable"), self.config.model_path(TIERS[tier]).stat().st_size / 1e9
            if free is not None and free < size * 1.2 + SPARE_GB:
                processes.note(f"{tier} not loaded ahead: {free:.1f} GB free")
                return
        # Only the words differ from a real question, and they come last.
        message = self._message("Hello", history, tier) | {"only_load": True}
        self.get_ready(models, command, message, UNLOAD_AFTER)

    def read_ahead(self):
        """Reads the Deep model's file once, at the lowest priority, so that it loads without waiting for the disk.

        The system keeps it only in memory that nobody uses, and gives that to the first program that wants it.
        """
        file, free = self.config.model_path("deep"), config.memory_gb(kind="MemAvailable")
        if not file.is_file() or free is None or free < file.stat().st_size / 1e9 + SPARE_GB:
            return
        if self.read or self.model == "deep" or not self.reading.acquire(blocking=False):
            return
        try:
            idle = ["ionice", "-c", "3"] if shutil.which("ionice") else []
            self.reader = processes.start([*idle, "nice", "-n", "19", "cat", str(file)], stdout=sp.DEVNULL)
            if processes.closing.is_set():
                self.reader.kill()
            self.read = self.reader.wait() == 0
        finally:
            processes.children.discard(self.reader)
            self.reader = None
            self.reading.release()

"""The Hermes session: one sandboxed process that keeps Hermes running and the current model loaded."""

import json

from . import config, processes, sandbox
from .router import TIERS
from .speech import WORKERS
from .warm import WarmModel

UNLOAD_AFTER = 300  # Seconds until a model that was loaded ahead leaves memory again, if nobody asks anything.
# Memory that stays free for everything else when a model is loaded before anybody has asked, in GB.
SPARE_GB = 3
# What Hermes and a model take in addition to the model's file. Measured on the processor: 1.5 GB with Everyday, 0.9 GB
# with Deep.
BESIDES_GB = 1.6


class Hermes(WarmModel):
    def __init__(self, config):
        super().__init__()
        self.config = config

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
        models = self.models()
        if tier not in models:
            raise FileNotFoundError(self.config.model_path(TIERS[tier]))
        return models, lambda: self.command(models)

    def load(self, history, tier, keep=False, sure=False, wanted=lambda: True):
        """Loads a model before the question is there, and has it read what every question starts with.

        With `keep`, any model that is loaded will do. Does nothing when wanted() says no by the time it is its turn.
        Unless it is `sure` that a question needs the model, the same when that would leave too little memory for
        everything else on this computer.
        """

        def choose():
            if not wanted():
                return None
            loaded = self.model if self.process and self.process.poll() is None else None
            chosen = loaded if keep and loaded else tier
            models, command = self._process(chosen)
            if chosen != loaded and not sure and not self._fits(chosen):
                return None
            # Only the words differ from a real question, and they come last.
            return models, command, self._message("Hello", history, chosen) | {"only_load": True}

        self.get_ready(choose, UNLOAD_AFTER, sure)

    def _fits(self, tier):
        free = config.memory_gb(kind="MemAvailable")
        needed = self.config.model_path(TIERS[tier]).stat().st_size / 1e9 + BESIDES_GB
        if free is None or free >= needed + SPARE_GB:
            return True
        processes.note(f"{tier} not loaded ahead: {free:.1f} GB free")
        return False

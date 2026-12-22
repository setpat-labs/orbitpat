"""The Hermes session: one sandboxed process that keeps Hermes running and the current model loaded."""

import datetime
import json
import re

from . import config, processes, reckon, safety, sandbox
from .asking import checking_notes, user_words
from .router import TIERS
from .sentences import HOW_TO_SAVE, STATEMENT, action_guidance, careful_parts, check_claims, honest, quote_reply
from .speech import WORKERS
from .warm import WarmModel

SAVED = "I saved that in today’s note."  # What ui/remember.py says after it saved a note.
UNLOAD_AFTER = 300  # Seconds until a model that was loaded ahead leaves memory again, if nobody asks anything.
# Memory that stays free for everything else when a model is loaded before anybody has asked, in GB.
SPARE_GB = 3
# What Hermes, the voice and a model take in addition to the model's file. Measured on a Steam Deck: 2.2 GB with
# Everyday, 1.7 GB with Deep.
BESIDES_GB = 2.3


class Hermes(WarmModel):
    worker_deadline = True

    def __init__(self, config):
        super().__init__(data_dir=config.data_dir, setup="hermes")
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
        settings = self.config
        home, python = config.setup_runtime(settings.hermes_home.parent, "hermes")
        llama = settings.llama_dir.resolve(strict=True)
        programs = [home / name for name in ("installs", "tools", "hermes-agent", "runtime")]
        covered = [home, *home.glob("installs/*/locks"), *home.glob("installs/*/leases")]
        cmd = sandbox.command(
            [llama, *models.values(), WORKERS, *(path for path in programs if path.exists())],
            tmpfs=covered,
            # Anywhere else, Hermes would first try to download its packages again.
            environment={"HERMES_HOME": str(home)},
            threads=settings.threads,
            gpu=settings.gpu,
        )
        worker = ["/usr/bin/python3", "-u", str(WORKERS / "session.py"), str(llama), str(settings.threads)]
        worker += [str(settings.gpu_layers if settings.gpu else 0), json.dumps(models)]
        worker += [str(python), "-u", str(WORKERS / "conversation.py"), str(home / "hermes-agent")]
        return processes.low_priority(cmd + worker)

    def reply(self, words, history, tier, on_part=None, wanted=lambda: True):
        """The answer: from code when that knows it, or from a model, if it is still wanted() when that is free."""
        if known := self.known(words, history):
            if on_part:
                on_part(known)
            return known
        process, message = self._process(tier), self._message(words, history, tier)
        check = check_claims(words)
        topic = safety.review_topic(words, history)
        parts = None if topic else careful_parts(on_part, check, question=words)
        text = self.request(*process, message, 175, parts, wanted=wanted)["answer"]
        return honest(safety.reviewed(text, topic), check, question=words)

    @staticmethod
    def known(words, history):
        """The answer that needs no model: a fixed one for an emergency, or a sum. Empty if a model has to answer."""
        if fixed := safety.answer(words, history):
            return fixed
        if quote := quote_reply(words):
            return safety.reviewed(quote, safety.review_topic(words, history))
        if guidance := action_guidance(words):
            return guidance
        # Only the window has the worker's live receipt. A generated answer in history isn't evidence.
        if checking_notes(words):
            return HOW_TO_SAVE
        if (
            len(history) >= 2
            and re.fullmatch(
                r"(?:you got (?:that|it)(?: right)?|did you get (?:that|it))",
                safety.plain(user_words(words)),
            )
            and not history[-1]["content"].startswith(SAVED)
            and STATEMENT.fullmatch(history[-2]["content"])
        ):
            return HOW_TO_SAVE
        return reckon.answer(words)

    @staticmethod
    def _message(words, history, tier):
        """For a question, and for loading ahead: the model can only read ahead what will be the same."""
        # The sandbox does not know the time zone.
        today = datetime.date.today()
        return {
            "words": words,
            "history": history,
            "tier": tier,
            "today": f"{today:%A}, {today.day} {today:%B %Y}",
            "small": tier == "fast",
            "saved": any(said["content"].startswith(SAVED) for said in history),
        }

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

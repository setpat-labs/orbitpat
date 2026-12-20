"""The Hermes session: one sandboxed process that keeps the current model loaded."""

import datetime

from . import processes, reckon, safety, sandbox
from .router import TIERS
from .sentences import CLAIM, STATEMENT, honest
from .speech import WORKERS
from .warm import WarmModel

SAVED = "I saved that in today’s note."  # What ui/remember.py says after it saved a note.


class Hermes(WarmModel):
    def __init__(self, config):
        super().__init__()
        self.config = config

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
            gpu=config.gpu,
        )
        worker = [str(python), "-u", str(WORKERS / "conversation.py")]
        worker += [str(llama), str(model), str(config.threads), str(config.gpu_layers if config.gpu else 0)]
        worker += [str(home / "hermes-agent")]
        return processes.low_priority(cmd + worker)

    def reply(self, words, history, tier, on_part=None):
        known = safety.answer(words, history) or reckon.answer(words)
        if known:
            if on_part:
                on_part(known)
            return known
        # The sandbox does not know the time zone.
        today = datetime.date.today()
        message = {"words": words, "history": history, "today": f"{today:%A}, {today.day} {today:%B %Y}"}
        message["small"] = tier == "fast"
        message["saved"] = any(said["content"].startswith(SAVED) for said in history)
        told = STATEMENT.fullmatch(words.rpartition("\n\nQuestion: ")[2])
        if not told or message["saved"]:
            return self.request(tier, lambda: self.command(tier), message, 175, on_part)["answer"]
        draft = ""

        def careful(text):
            """Nothing is spoken before the next sentence begins, so a claim never is."""
            nonlocal draft
            draft += text
            if not CLAIM.search(draft):
                on_part(text)

        answer = self.request(tier, lambda: self.command(tier), message, 175, on_part and careful)["answer"]
        return honest(answer)

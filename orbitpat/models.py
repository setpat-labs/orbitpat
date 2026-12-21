"""Ask-once models: one question, one short answer, no memory.

A backend is anything with ask(slot, question, temperature, on_part, wanted). The default, "auto", uses
llama.cpp, which stays loaded between questions and gives on_part the text as it is written. It falls
back to Colibri, which loads the model every time and only has the whole answer.
"""

import json
import re
import threading
from dataclasses import replace

from . import processes, safety, sandbox
from .speech import WORKERS
from .warm import WarmModel

UNLOAD_AFTER = 300  # Seconds without a question until the model leaves memory.


def tidy(text):
    text = " ".join(text.replace("**", "").split())
    if not text:
        raise RuntimeError("empty answer")
    return text


class LlamaBackend(WarmModel):
    def __init__(self, config):
        super().__init__(UNLOAD_AFTER)
        self.config = config

    def ready(self):
        return (self.config.llama_dir / "llama-server").is_file()

    def command(self, slot):
        config = self.config
        model = config.model_path(slot).resolve(strict=True)
        llama = config.llama_dir.resolve(strict=True)
        cmd = sandbox.command([llama, model, WORKERS], threads=config.threads, gpu=config.gpu)
        cmd += ["/usr/bin/python3", "-u", str(WORKERS / "ask_once.py"), str(llama), str(model)]
        return processes.low_priority([*cmd, str(config.threads), str(config.gpu_layers if config.gpu else 0)])

    def details(self, slot, question, temperature=0.0, on_part=None, wanted=lambda: True):
        """The whole reply: the answer, the seconds it took to load the model, and llama.cpp's timings."""
        message = {"question": question, "temperature": temperature}
        return self.request(slot, lambda: self.command(slot), message, 100, on_part, wanted=wanted)

    def ask(self, slot, question, temperature=0.0, on_part=None, wanted=lambda: True):
        return safety.answer(question) or tidy(self.details(slot, question, temperature, on_part, wanted)["answer"])


class SideModel:
    """A model for work that can wait. It runs on the processor, in a process of its own that ends afterwards.

    That way Hermes' model stays loaded, so the next answer is as fast as ever.
    """

    def __init__(self, config, slot):
        self.llama, self.slot = LlamaBackend(replace(config, gpu_layers=0)), slot
        self.stopped = threading.Event()
        self.process = None

    def ready(self):
        return self.llama.ready() and self.llama.config.model_path(self.slot).is_file()

    def start(self):
        self.stopped = threading.Event()
        return self.stopped

    def stop(self):
        self.stopped.set()
        if self.process is not None and self.process.poll() is None:
            self.process.kill()

    def run(self, messages, seconds, stopped):
        """What ask_once.py prints. Setting `stopped` before the process runs ends it at once."""

        def started(process):
            self.process = process
            if stopped.is_set():
                process.kill()

        data = "".join(json.dumps(message) + "\n" for message in messages).encode()
        return processes.run(self.llama.command(self.slot), data, seconds, started)


class ColibriBackend:
    """Reads <model>.colibri, which `coli import` writes next to the GGUF (the installer runs it)."""

    loading = True  # It loads the model for every question.

    def __init__(self, config):
        self.config = config

    def ready(self, slot):
        bundle = self.config.model_path(slot).with_suffix(".colibri")
        return (self.config.colibri_dir / "coli").is_file() and bundle.is_dir()

    @staticmethod
    def parse(raw):
        raw = re.sub(r"\x1b\[[0-9;]*m", "", raw)
        parts = re.split("─{8,}", raw)
        if len(parts) < 2:
            raise RuntimeError("unexpected Colibri output")
        return tidy(parts[-1])

    def ask(self, slot, question, temperature=0.0, on_part=None, wanted=lambda: True):
        fixed = safety.answer(question)
        if fixed:
            return fixed
        model = self.config.model_path(slot).resolve(strict=True)
        bundle = model.with_suffix(".colibri").resolve(strict=True)
        colibri = self.config.colibri_dir.resolve(strict=True)
        cmd = sandbox.command(
            [colibri, bundle, model, WORKERS],
            environment={"COLI_PREFIX_STORE": "0"},
            threads=self.config.threads,
        )
        cmd += ["/usr/bin/python3", str(WORKERS / "colibri_once.py"), str(colibri / "coli")]
        cmd += ["--model", str(bundle), "--gpu", "none", "--ctx", "2048"]
        cmd += ["--temp", str(temperature), "--no-think", "--ngen", "72"]

        def started(process):
            if not wanted():  # Stop may have come while the process was starting.
                process.kill()

        if not wanted():
            raise RuntimeError("nobody waits for it any more")
        raw = processes.run(processes.low_priority(cmd), question.encode(), 100, started)
        return self.parse(raw.decode(errors="replace"))


class AutoBackend:
    def __init__(self, config):
        self.colibri = ColibriBackend(config)
        self.llama = LlamaBackend(config)

    @property
    def loading(self):
        return self.llama.loading if self.llama.ready() else self.colibri.loading

    def ask(self, slot, question, temperature=0.0, on_part=None, wanted=lambda: True):
        if self.llama.ready():
            try:
                return self.llama.ask(slot, question, temperature, on_part, wanted)
            except (RuntimeError, OSError):
                if processes.closing.is_set() or not self.colibri.ready(slot):
                    raise
        if not wanted():  # Killing llama.cpp to stop a question is not a reason to ask it again.
            raise RuntimeError("nobody waits for it any more")
        return self.colibri.ask(slot, question, temperature, wanted=wanted)


def backend(config):
    kinds = {"auto": AutoBackend, "llama": LlamaBackend, "colibri": ColibriBackend}
    return kinds[config.backend](config)

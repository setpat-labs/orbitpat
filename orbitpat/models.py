"""Ask-once models: one question, one short answer, no memory.

A backend is anything with ask(slot, question, temperature, on_part). The default, "auto", uses
llama.cpp, which stays loaded between questions and gives on_part the text as it is written. It falls
back to Colibri, which loads the model every time and only has the whole answer.
"""

import re

from . import processes, sandbox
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

    def details(self, slot, question, temperature=0.0, on_part=None):
        """The whole reply: the answer, the seconds it took to load the model, and llama.cpp's timings."""
        message = {"question": question, "temperature": temperature}
        return self.request(slot, lambda: self.command(slot), message, 100, on_part)

    def ask(self, slot, question, temperature=0.0, on_part=None):
        return tidy(self.details(slot, question, temperature, on_part)["answer"])


class ColibriBackend:
    """Reads <model>.colibri, which `coli import` writes next to the GGUF (the installer runs it)."""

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

    def ask(self, slot, question, temperature=0.0, on_part=None):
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
        raw = processes.run(processes.low_priority(cmd), question.encode(), 100)
        return self.parse(raw.decode(errors="replace"))


class AutoBackend:
    def __init__(self, config):
        self.colibri = ColibriBackend(config)
        self.llama = LlamaBackend(config)

    def ask(self, slot, question, temperature=0.0, on_part=None):
        if self.llama.ready():
            try:
                return self.llama.ask(slot, question, temperature, on_part)
            except (RuntimeError, OSError):
                if processes.closing.is_set() or not self.colibri.ready(slot):
                    raise
        return self.colibri.ask(slot, question, temperature)


def backend(config):
    kinds = {"auto": AutoBackend, "llama": LlamaBackend, "colibri": ColibriBackend}
    return kinds[config.backend](config)

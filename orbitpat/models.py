"""Ask-once models: one question, one short answer, no memory.

A backend is anything with ask(slot, question, temperature). The default, "auto", uses Colibri when
it is installed and falls back to llama.cpp.
"""

import re
import subprocess

from . import processes, sandbox
from .speech import WORKERS


def tidy(text):
    text = " ".join(text.replace("**", "").split())
    if not text:
        raise RuntimeError("empty answer")
    return text


class LlamaBackend:
    def __init__(self, config):
        self.config = config

    def ask(self, slot, question, temperature=0.0):
        model = self.config.model_path(slot).resolve(strict=True)
        llama = self.config.llama_dir.resolve(strict=True)
        threads = self.config.threads
        cmd = sandbox.command([llama, model, WORKERS], threads=threads)
        cmd += ["/usr/bin/python3", str(WORKERS / "ask_once.py"), str(llama), str(model), str(threads)]
        cmd += [str(temperature)]
        return tidy(processes.run(processes.low_priority(cmd), question.encode(), 100).decode())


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

    def ask(self, slot, question, temperature=0.0):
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

    def ask(self, slot, question, temperature=0.0):
        if self.colibri.ready(slot):
            try:
                return self.colibri.ask(slot, question, temperature)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                if processes.closing.is_set():
                    raise
        return self.llama.ask(slot, question, temperature)


def backend(config):
    kinds = {"auto": AutoBackend, "llama": LlamaBackend, "colibri": ColibriBackend}
    return kinds[config.backend](config)

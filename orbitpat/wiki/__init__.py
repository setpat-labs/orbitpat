"""Answers from an offline Wikipedia: a ZIM file from Kiwix, read by libzim in the sandbox."""

import json
from pathlib import Path

from .. import config, processes, safety, sandbox
from ..context import Snippet
from .rules import search_words

FOLDER = Path(__file__).resolve().parent
# Wikipedia's licence asks for this credit wherever its text is used.
SOURCE = "Wikipedia (CC BY-SA 4.0)"


class Wiki:
    def __init__(self, config):
        self.config = config

    def file(self):
        """The largest installed ZIM file, or None."""
        files = [path for path in self.config.wikipedia_dir.glob("*.zim") if path.is_file()]
        return max(files, key=lambda path: path.stat().st_size, default=None)

    def find(self, words, history=()):
        """Snippets from the best articles. Empty when nothing is installed or the question is not factual."""
        file = self.file() if self.config.wikipedia else None
        question = search_words(words, history) if file and not safety.answer(words, history) else None
        if not question:
            return []
        with config.native_access(self.config.data_dir):
            libzim, file = self.config.libzim_dir.resolve(), file.resolve()
            cmd = sandbox.command([libzim, file, FOLDER], threads=self.config.threads)
            cmd += ["/usr/bin/python3", str(FOLDER / "worker.py"), str(libzim), str(file)]
            articles = json.loads(processes.run(cmd, question.encode(), 20))
        return [Snippet(SOURCE, article["title"], article["text"]) for article in articles]

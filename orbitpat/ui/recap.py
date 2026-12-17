"""Keeps the conversation with Hermes, and shows it again after a restart."""

from ..transcript import Transcript


class Recap:
    def open_transcript(self, config):
        self.transcript = Transcript(config.data_dir / "conversation.json")

    @property
    def history(self):
        """What Hermes remembers word for word. It changes only through the transcript."""
        return self.transcript.history() if self.mode == "hermes" else ()

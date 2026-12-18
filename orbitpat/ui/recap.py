"""Keeps the conversation with Hermes: shows it again after a restart, and sums up what is older."""

from ..transcript import FULL, RECENT, Summariser, Transcript

QUIET = 5000  # Milliseconds without anything going on before older exchanges are summed up.


class Recap:
    def open_transcript(self, config):
        self.transcript = Transcript(config.data_dir / "conversation.json")
        self.summariser = Summariser(config)

    @property
    def history(self):
        """What Hermes remembers word for word. It changes only through the transcript."""
        return self.transcript.history() if self.mode == "hermes" else ()

    def fold_later(self, above=FULL):
        """Called whenever the state changes, so an answer never shares the processor with a summary."""
        self.summariser.stop()
        if "fold" in self.timers:
            self.root.after_cancel(self.timers.pop("fold"))
        quiet = self.state in ("idle", "done", "error") and not self.auto and not self.checking
        if quiet and len(self.transcript.turns) > above and self.summariser.ready():
            self.timers["fold"] = self.root.after(QUIET if above == FULL else 1, self.fold)

    def fold(self):
        if self.stop_learning:
            return  # learned() tries again.
        turn, stopped = self.transcript.turns[0], self.summariser.start()
        self.work("folded", lambda: (turn, self.summariser.ask(turn, stopped)))

    def folded(self, turn, sentence):
        self.transcript.fold(turn, sentence)
        self.fold_later(RECENT)

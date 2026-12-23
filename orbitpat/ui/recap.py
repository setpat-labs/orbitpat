"""Keeps the conversation with Hermes: shows it again after a restart, and sums up what is older."""

from .. import follow, processes
from ..corrections import corrected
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

    def put_right(self):
        """The sentence that the words correct and the turn it replaces, if they say how that should have been heard.

        That turn is then gone: from the screen, from what Hermes gets, from the saved conversation and so
        from its summary. Samples and requests about notes are left alone.
        """
        wrong = self.turns[-1] if self.turns else None
        if self.mode != "hermes" or self.source == "sample" or not wrong or wrong.sample or "•" not in wrong.speaker:
            return None
        try:
            sentence = corrected(wrong.words, self.words) or follow.repaired(wrong, self.words, self.atlas)
        except Exception as error:  # Whatever the words are, they must never stop the window. Then it is a turn.
            processes.note(f"correction not understood: {type(error).__name__}")
            return None
        if not sentence:
            return None
        self.turns.pop()  # An earlier, identical exchange must stay.
        saved = self.transcript.remove(wrong)
        if saved:
            self.transcript.save()
        self.taken = (wrong, saved, self.got_reply)
        return sentence, wrong

    def bring_back(self):
        """The corrected question was cut off before its answer. The earlier one stands again, instead of nothing."""
        wrong, saved, self.got_reply = self.taken
        for owners in self.said_in.values():
            owners[:] = [wrong if turn is self.fixed else turn for turn in owners]
        self.taken = self.fixed = None
        self.turns.append(wrong)
        if saved:
            self.transcript.add(wrong)
            self.transcript.save()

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

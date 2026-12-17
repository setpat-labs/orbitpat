"""What the notes do without a model: save, tell and forget."""

from collections.abc import Callable
from dataclasses import dataclass

from ..notes import facts, note_in


@dataclass
class Wish:
    """Something to do with the notes: the button that confirms it, what shows meanwhile, and the work."""

    button: str
    title: str
    job: Callable


class Remember:
    just_saved = that = ()  # The lines that the last exchange saved, and the same when the next one began.

    def wish(self):
        """What the words ask of the notes, if anything. Works in every tab, because no model is needed."""
        if not self.notes.on:
            return None
        note = note_in(self.words)
        if note:
            return Wish("Save note", "Saving your note", lambda: self._save(note))
        kind, thing = facts.request(self.words) or ("", "")
        if kind == "tell":
            return Wish("Tell me", "Looking in your notes", lambda: facts.told(self.notes.facts()))
        if kind == "forget":
            return Wish("Forget it", "Looking in your notes", lambda: self._forget(thing))
        return None

    def new_exchange(self):
        """Only what was saved just before can be "that"."""
        self.that, self.just_saved = self.just_saved, ()

    def _save(self, note):
        self.notes.save(note)
        self.just_saved = (self.notes.saved,)
        return "I saved that in today’s note."

    def _forget(self, thing):
        lines = self.notes.facts()
        if thing:
            gone, maybe = facts.choose(lines, thing)
        else:
            gone, maybe = [line for line in lines if line in self.that], []
        if gone:
            self.notes.unlearn(gone)
            return facts.forgotten(gone)
        if maybe:
            return facts.which(maybe)
        if thing:
            return "I have nothing like that in my notes."
        return "What should I forget? Say the whole sentence, for example: forget that I like tea."

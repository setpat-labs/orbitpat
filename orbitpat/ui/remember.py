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
    def wish(self):
        """What the words ask of the notes, if anything. Works in every tab, because no model is needed."""
        if not self.notes.on:
            return None
        note = note_in(self.words)
        if note:
            return Wish(
                "Save note", "Saving your note", lambda: self.notes.save(note) and "I saved that in today’s note."
            )
        kind, thing = facts.request(self.words) or ("", "")
        if kind == "tell":
            return Wish("Tell me", "Looking in your notes", lambda: facts.told(self.notes.facts()))
        if kind == "forget":
            return Wish("Forget it", "Looking in your notes", lambda: self._forget(thing))
        return None

    def _forget(self, thing):
        line = facts.matching(self.notes.facts(), thing)
        if not line:
            return "I have nothing like that in my notes about you."
        self.notes.unlearn([line])
        return f"I forgot that {facts.spoken(line)}."

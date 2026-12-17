"""What the notes do without a model answering: save, tell and forget. And learning facts about the user.

Learning waits until Orbit has been idle for a moment, and stops as soon as there is something else to do.
"""

import textwrap
import threading
from collections.abc import Callable
from dataclasses import dataclass

from .. import processes
from ..notes import facts, note_in
from ..scene import SMALL, label
from .common import Button

IDLE_MS = 1500
MOST_WAITING = 12  # Statements kept for later while the user goes on talking.
QUIET = ("idle", "done", "error")


@dataclass
class Wish:
    """Something to do with the notes: the button that confirms it, what shows meanwhile, and the work."""

    button: str
    title: str
    job: Callable


class Remember:
    def set_up_memory(self):
        self.learns = self.config.remember
        self.picker = facts.Picker(self.config)
        self.waiting = []  # what the user said and nobody has looked at yet
        self.remembered = []  # the new lines in the note that Undo removes
        self.memory_text = ""
        self.stop_learning = None

    # Asked for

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

    # Without being asked

    def learning(self):
        return self.learns and self.notes.on

    def learn_from(self, words):
        """Keeps what may be a fact for a quiet moment. The samples are not about the user."""
        if self.learning() and self.source != "sample" and self.picker.ready():
            self.waiting = list(dict.fromkeys([*self.waiting, *facts.statements(words)]))[-MOST_WAITING:]

    def mind_memory(self):
        """Called whenever the state changes."""
        if "learn" in self.timers:
            self.root.after_cancel(self.timers.pop("learn"))
        if self.state in QUIET and not self.auto and not self.checking:
            if self.waiting and not self.stop_learning:
                self.timers["learn"] = self.root.after(IDLE_MS, self._learn)
            return
        if self.stop_learning:
            self.picker.stop()
        if self.state == "recording":
            self.remembered, self.memory_text = [], ""

    def _learn(self):
        del self.timers["learn"]
        if not self.learning():
            self.leave_memory()
            return
        statements, stop = list(self.waiting), self.picker.start()
        self.stop_learning = stop

        def job():
            lines, left = [], []
            try:
                unknown = self.notes.unknown(statements)
                if unknown:
                    found, seen = self.picker.pick(unknown, stop)
                    lines = self.notes.learn(found)
                    left = unknown[seen:] if stop.is_set() else []  # It goes on there next time.
            except Exception as error:
                processes.note(f"learning failed: {type(error).__name__}")
            done = [words for words in statements if words not in left]
            self.events.put((0, "learned", (stop, done, lines)))

        threading.Thread(target=job, daemon=True).start()

    def learned(self, stop, statements, lines):
        if stop is self.stop_learning:
            self.stop_learning = None
        self.waiting = [words for words in self.waiting if words not in statements]
        self.mind_memory()
        self.fold_later()  # It waited, so that only one of them uses the processor.
        if lines:  # Also when the user has gone on already. Then it shows after the next answer.
            self.remembered = lines
            text = "Remembered: " + "  •  ".join(map(facts.bare, lines))
            self.memory_text = textwrap.shorten(text, width=64, placeholder="…")  # two lines
        self.show_memory()

    def leave_memory(self):
        """Drops what is not in the note yet."""
        self.waiting, self.remembered, self.memory_text = [], [], ""
        if self.stop_learning:
            self.picker.stop()

    def undo(self):
        lines, self.remembered = self.remembered, []
        self.memory_text = ""

        def job():
            try:
                self.notes.unlearn(lines)
            except Exception as error:
                processes.note(f"undo failed: {type(error).__name__}")
                self.events.put((self.turn, "fail", "note"))

        threading.Thread(target=job, daemon=True).start()
        self.show_memory()
        self.set_focus(self.left)

    def _build_memory(self):
        cv = self.cv
        self.memory_line = label(cv, 40, 114, "", SMALL, cv.skin.dim, width=340)
        self.undo_button = Button(cv, 392, 92, 88, 44, "Undo", self.undo, help="Removes this from your notes again")

    def show_memory(self):
        visible = self.state in QUIET and not self.auto and not self.checking
        self.text(self.memory_line, self.memory_text if visible else "")
        self.undo_button.show(visible and bool(self.remembered))

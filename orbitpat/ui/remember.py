"""What the notes do without a model answering: save, tell and forget. And learning facts about the user.

Learning waits until Orbit has been idle for a moment, and stops as soon as there is something else to do.
"""

import textwrap
import threading
from collections.abc import Callable
from dataclasses import dataclass

from .. import processes
from ..notes import NoteChanged, facts, note_in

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
        self.note_jobs = 0  # Let completed deletions reach the window before learning resumes.
        self.offering = []  # the new lines in the note that Undo removes
        self.undoing = None  # Only one Undo can be pending. New offers wait behind it.
        self.retry_undo = []
        self.offered = False  # They have been on screen, and not only below a problem.
        self.added = []  # every line that this window has written to the note
        # Which turns said each statement, also after they have left the screen. A correction takes back
        # only what its own turn caused.
        self.said_in = {}
        self.stop_learning = None
        self.learner = None
        self.saving = threading.Lock()  # Held while facts are written, and to call that off.
        self.called_off = threading.Event()
        self.just_saved, self.just_said = [], ()  # What the last exchange was about, for "Forget that".
        self.that = ()  # The same, once the next exchange has begun.

    # Asked for

    def wish(self):
        """What the words ask of the notes, if anything. Works in every tab, because no model is needed."""
        if not self.notes.on:
            return None
        turn = self.turn
        note = note_in(self.words)
        if note:
            receipt = self.just_saved
            return Wish("Save note", "Saving your note", lambda: self._save(note, turn, receipt))
        kind, thing = facts.request(self.words) or ("", "")
        if kind == "tell":
            return Wish("Tell me", "Looking in your notes", lambda: facts.told(self.notes.facts()))
        if kind == "forget":
            if not thing and self.retry_undo:
                return Wish("Forget it", "Looking in your notes", lambda: "Please say exactly what I should forget.")
            that, waiting, learner = self.that, tuple(self.waiting), self.learner
            owners = {key: tuple(turns) for key, turns in self.said_in.items()}
            return Wish(
                "Forget it", "Looking in your notes", lambda: self._forget(thing, that, waiting, learner, turn, owners)
            )
        return None

    def new_exchange(self):
        """Only what was said or saved just before can be "that"."""
        # Each save fills its own list under the notes lock, before the next request can
        # read the file. Stop may discard its spoken reply, but not what was saved.
        self.that, self.just_saved = self.just_saved, []
        self.that.extend(self.just_said)
        self.just_said = ()

    def _save(self, note, turn, receipt):
        self.notes.save(note, wanted=lambda: turn == self.turn, receipt=receipt)
        return "I saved that in today’s note."

    def _forget(self, thing, that, waiting, learner, turn, owners):
        if learner:
            learner.join(10)  # It was stopped. What it had found is in the note then.
        if turn != self.turn:
            raise RuntimeError("the note request was stopped")
        lines = self.notes.facts()
        if not thing and self.notes.interrupted is that:
            return "I couldn’t confirm that save. Please check the note. I left it unchanged."
        if thing:
            gone, maybe = facts.choose(lines, thing)
            never = facts.choose(waiting, thing)[0]
        else:
            gone, maybe = [line for line in lines if line in that or facts.bare(line) in that], []
            never = [words for words in waiting if words in that]
        if gone or never:
            previous = (*self.added, *self.offering, *self.retry_undo, *(self.undoing or ()))
            if turn != self.turn:
                raise RuntimeError("the note request was stopped")
            if gone:
                try:
                    self.notes.unlearn(gone, wanted=lambda: turn == self.turn)
                except (RuntimeError, OSError):
                    # The worker may have replaced the file just before it stopped. Do not
                    # let idle learning write those pending statements back on its own.
                    self.events.put((None, "forgot", ([], never, owners, previous)))
                    raise
            self.events.put((None, "forgot", (gone, never, owners, previous)))
            return facts.forgotten([*gone, *never])
        if maybe:
            return facts.which(maybe)
        if thing:
            return "I have nothing like that in my notes."
        return "What should I forget? Say the whole sentence, for example: forget that I like tea."

    def unlearn(self, wrong, right):
        """Drops what a misheard turn said about the user: what still waits, and what is in the note by now.

        Only what that turn alone caused. A statement that another turn made too stays, wherever that
        turn is now, and so does every line that was in the note before this window. What the corrected
        turn still says belongs to it from now on, whether or not it gets an answer.
        """
        still, mistaken = facts.statements(right.words), []
        for statement, turns in list(self.said_in.items()):
            if any(turn is wrong for turn in turns):
                turns[:] = [turn for turn in turns if turn is not wrong] + [right] * (statement in still)
                if not turns:
                    mistaken.append(statement)
                    del self.said_in[statement]
        self.just_said = ()  # "Forget that" must not mean it either.
        self.waiting = [words for words in self.waiting if words not in mistaken]
        learner = self.learner

        def job():
            if learner:
                learner.join(10)  # It is stopped now. What it had found is in the note then.
            gone = [line for line in self.added if facts.bare(line) in mistaken]
            try:
                if gone:
                    self.notes.unlearn(gone)
            except Exception as error:
                processes.note(f"correction not unlearned: {type(error).__name__}")
                return
            self.events.put((None, "forgot", (gone, mistaken)))

        if mistaken:
            threading.Thread(target=job, daemon=True).start()

    def forgot(self, gone, never, owners=None, previous=None):
        """A committed change survives Stop. Later statements and offers keep their own owners."""

        def remaining(lines):
            return [
                line
                for line in lines
                if line not in gone or (previous is not None and all(line is not old for old in previous))
            ]

        self.added = remaining(self.added)
        for statement in (*map(facts.bare, gone), *never):
            turns = self.said_in.get(statement, [])
            if owners is not None:
                turns[:] = [turn for turn in turns if all(turn is not old for old in owners.get(statement, ()))]
            if owners is None or not turns:
                self.said_in.pop(statement, None)
        self.waiting = [words for words in self.waiting if words not in never or words in self.said_in]
        self.retry_undo = remaining(self.retry_undo)
        if self.undoing:
            self.undoing = remaining(self.undoing)
        self._offer(remaining(self.offering))

    # Without being asked

    def learning(self):
        return self.learns and self.notes.on

    def learn_from(self, words):
        """Keeps what may be a fact for a quiet moment. The samples are not about the user."""
        if self.learning() and self.source != "sample" and self.picker.ready():
            self.just_said = facts.statements(words)
            for statement in self.just_said:
                self.said_in.setdefault(statement, []).append(self.turns[-1])
            self.waiting = list(dict.fromkeys([*self.waiting, *self.just_said]))[-MOST_WAITING:]

    def mind_memory(self):
        """Called whenever the state changes."""
        if "learn" in self.timers:
            self.root.after_cancel(self.timers.pop("learn"))
        if self.state in QUIET and not self.auto and not self.checking:
            if self.waiting and not self.stop_learning and not self.note_jobs:
                self.timers["learn"] = self.root.after(IDLE_MS, self._learn)
            return
        if self.stop_learning:
            self.picker.stop()
        if self.state == "recording" and self.offered:
            self.offering = []

    def _learn(self):
        del self.timers["learn"]
        if not self.learning():
            self.leave_memory()
            return
        statements, stop = list(self.waiting), self.picker.start()
        self.stop_learning = stop
        called_off = self.called_off = threading.Event()

        def job():
            lines, left = [], []
            try:
                unknown = self.notes.unknown(statements)
                if unknown:
                    found, seen = self.picker.pick(unknown, stop)
                    with self.saving:
                        lines = [] if called_off.is_set() else self.notes.learn(found)
                        self.added += lines
                    left = unknown[seen:] if stop.is_set() else []  # It goes on there next time.
            except Exception as error:
                processes.note(f"learning failed: {type(error).__name__}")
            done = [words for words in statements if words not in left]
            self.events.put((0, "learned", (stop, done, lines)))

        self.learner = threading.Thread(target=job, daemon=True)
        self.learner.start()

    def learned(self, stop, statements, lines):
        if stop is self.stop_learning:
            self.stop_learning = None
        self.waiting = [words for words in self.waiting if words not in statements]
        self.mind_memory()
        self.fold_later()  # It waited, so that only one of them uses the processor.
        if lines:  # Also when the user has gone on already. Then it shows after the next answer.
            self._offer([*([] if self.offered else self.offering), *lines])
            if self.state in QUIET and not (self.retry_undo or self.auto or self.reading or self.checking or self.page):
                self.just_saved.extend(lines)

    @property
    def remembered(self):
        return self.retry_undo or self.offering

    @property
    def memory_text(self):
        text = "  •  ".join(map(facts.bare, self.remembered)).replace("'", "’")
        return textwrap.shorten(text, width=100, placeholder="…")

    def _offer(self, lines):
        """Shows what was remembered, with Undo."""
        self.offering, self.offered = lines, False
        self.refresh()

    def leave_memory(self):
        """Drops what is not in the note yet. Nothing that was said until now gets there any more."""
        with self.saving:
            self.called_off.set()
        self.just_said = ()
        self.waiting, self.offering = [], []
        if self.stop_learning:
            self.picker.stop()

    def undo(self):
        if self.undoing is not None or not self.remembered:
            return
        lines = self.undoing = self.remembered
        self.undo_turn = self.turn
        if self.retry_undo:
            self.retry_undo = []
        else:
            self.offering = []
            self.undo_owners = {key: list(self.said_in.get(key, [])) for key in map(facts.bare, lines)}
            # A second "Forget that" must not target a replacement after an uncertain Undo.
            self.just_saved[:] = [entry for entry in self.just_saved if all(entry is not line for line in lines)]
            self.just_said = tuple(words for words in self.just_said if words not in self.undo_owners)

        def job():
            try:
                self.notes.unlearn(lines, owned=True)
            except NoteChanged:
                self.events.put((None, "undo_changed", None))
            except Exception as error:
                processes.note(f"undo failed: {type(error).__name__}")
                self.events.put((None, "fail", "note"))
            else:
                self.events.put((None, "undone", None))

        threading.Thread(target=job, daemon=True).start()
        self.set_focus(self.left)
        self.refresh()

    def finish_undo(self, failed):
        lines, self.undoing = self.undoing, None
        if failed:
            self.retry_undo = lines
        else:
            self.added = [entry for entry in self.added if all(entry is not line for line in lines)]
            for line in lines:
                statement = facts.bare(line)
                turns = self.said_in.get(statement, [])
                old = self.undo_owners[statement]
                turns[:] = [turn for turn in turns if all(turn is not owner for owner in old)]
                if not turns:
                    self.said_in.pop(statement, None)
            self.undo_owners = {}
        self.refresh()

    def undo_changed(self):
        self.added = [entry for entry in self.added if all(entry is not line for line in self.undoing)]
        self.undoing, self.undo_owners = None, {}
        if self.turn == self.undo_turn and self.state in QUIET and not (self.auto or self.checking):
            self.show("error", "The note changed", "I couldn’t verify the original entry. Please check your notes.")
        else:
            self.refresh()
            self.advise("The note changed. Please check it before removing anything.")

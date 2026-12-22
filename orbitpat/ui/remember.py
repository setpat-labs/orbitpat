"""What the notes do without a model answering: save, tell and forget. And learning facts about the user.

Learning waits until Orbit has been idle for a moment, and stops as soon as there is something else to do.
"""

import textwrap
import threading
from collections.abc import Callable
from dataclasses import dataclass

from .. import agent, processes, safety
from ..asking import RECEIPT, store_answer
from ..notes import NoteChanged, NotSent, RemovalRefused, Unconfirmed, facts, note_in

IDLE_MS = 1500
MOST_WAITING = 12  # Statements kept for later while the user goes on talking.
QUIET = ("idle", "done", "error")
RECOVERY = "Check Orbitpat/.orbitpat-copy and .orbitpat-copy-* (inside too), .orbitpat-empty."
UNDO_PROMPT = ("What should I forget?", "Please say the whole sentence.")
UNDO_CHANGED = "The note changed"


@dataclass(eq=False)
class Memory:
    """Offers belong to this view. Ownership of committed changes follows the chat."""

    chat: object


@dataclass(frozen=True)
class Target:
    """Keep the live receipt separate from what was said or subsequently shown."""

    receipt: list[str]
    offered: tuple[str, ...] | None = ()  # None when the offer was only partly visible.
    said: tuple[str, ...] = ()
    fact_shown: bool = False


@dataclass
class Wish:
    """Something to do with the notes: the button that confirms it, what shows meanwhile, and the work."""

    button: str
    title: str
    job: Callable
    forget: bool = False
    store: bool = False


@dataclass(frozen=True)
class UnconfirmedWrite:
    """The worker received a change but did not report its outcome."""

    action: str


@dataclass
class PendingOffer:
    """Wait for any Forget commands overlapping one learner before offering its facts."""

    learner: threading.Event | None
    lines: list[str]
    fresh: list[str] | None  # Only these lines can become voice targets after cancellation.
    pending: int = 0
    uncertain: bool = False


def last_statements(said, lines, waiting):
    """With no receipt or visible offer, 'that' means the preceding utterance as a whole."""
    keys = set(map(facts.statement_key, said))
    gone = [line for line in lines if not facts.CLOCK.match(line) and facts.statement_key(line) in keys]
    return gone, matching(waiting, keys)


def matching(waiting, keys):
    """Keep the original queue strings so that each owner can be reconciled."""
    return [words for words in waiting if facts.statement_key(words) in keys]


class Remember:
    def set_up_memory(self):
        self.vault_changed = False
        self.memory_generation = self.notes.generation
        self.learns = self.config.remember
        self.picker = facts.Picker(self.config)
        self.memory = Memory(object())
        self.waiting = []  # what the user said and nobody has looked at yet
        self.note_jobs = 0  # Let completed deletions reach the window before learning resumes.
        self.offering = []  # the new lines in the note that Undo removes
        self.deferred = []  # Fresh lines that have yet to appear on screen.
        self.note_problem = self.unconfirmed = self.shown_warning = ""
        self.undoing = None  # Only one Undo can be pending. New offers wait behind it.
        self.retry_undo = []
        self.offered = None  # Unseen. False if seen only below an error, True once shown normally.
        self.added = []  # every line that this window has written to the note
        # Which turns said each statement, also after they have left the screen. A correction takes back
        # only what its own turn caused.
        self.said_in = {}
        self.stop_learning = None
        self.pending_offer = None
        self.learner = None
        self.learning_lines = []  # Only lines actually added by this learner, never pending repeats.
        self.judged = set()  # Statements finished by the learner before its UI callback.
        self.saving = threading.Lock()  # Held while facts are written, and to call that off.
        self.called_off = threading.Event()
        self.just_saved, self.just_offered, self.just_said = [], (), ()
        self.fact_shown = False
        self.that = Target([])

    def memory_event(self, memory, key, data):
        """A removal or warning belongs to the chat. Buttons belong only to the current view."""
        if memory.chat is not self.memory.chat:
            return
        current = memory is self.memory
        if key in ("forgot", "undone"):
            if key == "undone" and current:
                self.undoing, self.undo_owners = None, {}
            self.forgot(*data, current=current)
        elif key == "note_warning" or (not current and key in ("undo_changed", "fail")):
            if key != "note_warning":
                detail = RECOVERY if key == "undo_changed" and data else "Please check your notes."
                data = "Undo failed. " + detail
            if isinstance(data, UnconfirmedWrite):
                self.unconfirmed, self.shown_warning = data.action, ""
            elif RECOVERY not in self.note_problem:
                self.note_problem, self.shown_warning = data, ""
            self.refresh()
        elif (
            current
            or (key == "learned" and data[0] is not None and data[0] is self.stop_learning)
            or (key == "forget_finished" and data[0] is self.pending_offer)
        ):
            if key == "learned":
                self.learned(*data)
            elif key == "forget_finished":
                offer, outcome = data
                offer.pending -= 1
                if outcome != "cancelled":
                    offer.fresh = None
                offer.uncertain |= outcome == "unknown"
                self.release_offer(offer)
            elif key == "undo_changed":
                self.undo_changed(data)
            elif key == "fail":
                self.retry_undo, self.undoing = self.undoing, None
                self.refresh()

    @property
    def note_warning(self):
        if not self.unconfirmed:
            return self.note_problem
        # A stopped daily write and an independent Undo can both need attention.
        warning = f"I couldn’t confirm the {self.unconfirmed}. "
        if RECOVERY in self.note_problem or self.unconfirmed == "deletion":
            return warning + "Check Orbitpat/.orbitpat-copy, .orbitpat-copy-* contents, .orbitpat-empty."
        if self.unconfirmed == "save" and not self.note_problem:
            return warning + "Check today’s note for missing or incomplete text."
        return warning + (self.note_problem or "Check your notes before trying again.")

    # Asked for

    def wish(self, pending=None, previous=None):
        """What the words ask of the notes, if anything. Works in every tab, because no model is needed."""
        if safety.urgent(self.words, self.history):
            return None
        if store_answer(self.words):
            receipt, memory, turn = self.just_saved, self.memory, self.turn
            changed = self.vault_changed
            once = threading.Lock()

            def store():
                # Even a repeated dispatch of the same job has one chance to write.
                if not once.acquire(blocking=False):
                    return None
                return self._store_answer(previous, turn, receipt, memory, pending, changed)

            return Wish("Store answer", "Storing your last answer", store, store=True)
        kind, thing = facts.request(self.words) or ("", "")
        if kind == "bulk":
            return Wish("Check request", "Checking your request", self._bulk)
        if not self.notes.on:
            return None
        turn = self.turn
        note = note_in(self.words, self.history)
        if self.vault_changed and (note or kind == "forget"):
            return Wish("Check request", "Checking your request", self._changed_folder)
        if note:
            receipt, memory = self.just_saved, self.memory
            return Wish("Save note", "Saving your note", lambda: self._save(note, turn, receipt, memory))
        if (
            self.history
            and RECEIPT.fullmatch(self.words)
            and self.that.receipt
            and self.notes.saved_in is self.that.receipt
            and self.history[-1]["content"] == agent.SAVED
        ):
            return Wish("Ask", "Checking the receipt", lambda: agent.SAVED)
        if kind == "tell":
            if pending is not None:  # Previews have no submitted turn.
                pending.recall_sources = tuple(self.sources)
            return Wish("Tell me", "Looking in your notes", lambda: self._tell(pending))
        if kind == "forget":
            memory, retry = self.memory, bool(self.retry_undo or self.undoing)
            that, waiting, learner = self.that, tuple(self.waiting), self.learner
            writing = self.learning_lines if self.stop_learning else []
            owners = {key: tuple(turns) for key, turns in self.said_in.items()}
            pending = self.turns[-1] if self.turns else None
            return Wish(
                "Forget it",
                "Looking in your notes",
                lambda: self._forget(thing, that, waiting, learner, writing, turn, owners, memory, retry, pending),
                forget=True,
            )
        return None

    def _changed_folder(self):
        self.notes.refresh()
        return "The note changed. Please check the note. I left it unchanged."

    def _bulk(self):
        return "I can’t forget everything at once. Nothing was removed. Name one fact or edit your notes directly."

    def _tell(self, pending):
        try:
            lines = self.notes.facts(require_storage=True)
            pending.note_changes = getattr(lines, "snapshot", None)
            return facts.told(lines)
        except (OSError, RuntimeError, ValueError):
            processes.check_request()
            return "I couldn’t read your notes. Please check the notes folder."

    def new_exchange(self):
        """Only what was said or saved just before can be "that"."""
        # Each save fills its own list under the notes lock, before the next request can
        # read the file. Stop may discard its spoken reply, but not what was saved.
        self.vault_changed = not self.notes.current(self.memory_generation)
        if self.vault_changed:
            self.leave_memory()
            self.memory_generation = self.notes.generation
        self.that = Target(self.just_saved, self.just_offered, self.just_said, self.fact_shown)
        self.just_saved, self.just_offered, self.just_said = [], (), ()
        self.fact_shown = False
        if self.shown_warning == self.note_warning:
            self.unconfirmed = self.shown_warning = ""
            if RECOVERY not in self.note_problem:
                self.note_problem = ""

    def unconfirmed_write(self, memory, action):
        # Stop can discard the turn. Keep the warning with its conversation.
        outcome = UnconfirmedWrite(action)
        self.events.put((memory, "note_warning", outcome))
        return outcome

    def _save(self, note, turn, receipt, memory):
        try:
            self.notes.save(note, wanted=lambda: turn == self.turn and memory.chat is self.memory.chat, receipt=receipt)
        except Unconfirmed:
            return self.unconfirmed_write(memory, "save")
        return "I saved that in today’s note."

    def _store_answer(self, source, turn, receipt, memory, pending, changed):
        if not self.notes.on:
            return "Notes are off. Turn them on to store an answer."
        if changed:
            return "The notes folder changed. Please check your notes."
        if source is None or not source.storable or not source.delivered or not source.answer:
            return "There’s no completed answer to store."
        if not self.delivery_current(source):
            return "I couldn’t use that answer because its source changed."

        def wanted():
            return (
                turn == self.turn
                and memory.chat is self.memory.chat
                and (source.note_permit is None or source.note_sources == tuple(self.sources))
            )

        try:
            self.notes.save(
                source.answer,
                wanted=wanted,
                receipt=receipt,
                source=(source.note_permit, source.note_files, source.note_generation),
            )
        except Unconfirmed:
            return self.unconfirmed_write(memory, "save")
        except processes.Cancelled:
            processes.check_request()
            return "I couldn’t use that answer because its source changed."
        except NoteChanged as error:
            if error.published:
                return self.unconfirmed_write(memory, "save")
            return "The notes folder changed. Please check your notes."
        except (OSError, RuntimeError, ValueError):
            processes.check_request()
            return "I couldn’t save that answer. Please check your notes."
        pending.save_receipt = receipt
        pending.store_source = source
        return agent.SAVED

    def track_forget(self, job):
        """Only a cancellation before dispatch leaves a fresh voice target."""
        if self.pending_offer is None:
            # An offer can wait through several hands-free requests. Even when
            # it is no longer a voice target, Stop must not reveal it mid-write.
            # Offers seen only below a microphone error also return after
            # recording. Hide them until the deletion's outcome is known.
            lines = []
            if not self.offered:
                lines, self.offering = self.offering, []
            if not self.stop_learning and not lines:
                return job
            self.pending_offer = PendingOffer(self.stop_learning, lines, self.deferred)
            self.deferred = []
        offer, memory = self.pending_offer, self.memory
        offer.pending += 1

        def run():
            outcome = "unknown"
            try:
                result = job()
                if not isinstance(result, UnconfirmedWrite):
                    outcome = "answered"
                return result
            except processes.Cancelled:
                outcome = "cancelled"
                raise
            finally:
                self.events.put((memory, "forget_finished", (offer, outcome)))

        return run

    def release_offer(self, offer):
        if offer.pending or offer.learner is not None:
            return
        self.pending_offer = None
        if offer.uncertain:
            return  # The worker may have removed these facts even though it never replied.
        # A completed deletion may already have removed some of the original lines.
        # An intervening edit also revokes ownership, so never offer an Undo that
        # Notes.unlearn would refuse on the click.
        if not self.notes.owns_current():
            return
        owned = set(map(id, self.added))
        learned = self.notes.learned

        def kept(line):
            return id(line) in owned and learned.get(line) is line

        lines = [line for line in offer.lines if kept(line)]
        fresh = [line for line in offer.fresh or () if kept(line)]
        self.offer_learned(lines, fresh)

    def _forget(self, thing, that, waiting, learner, writing, turn, owners, memory, retry, reply_turn):
        def wanted():
            return turn == self.turn and memory is self.memory

        if learner:
            learner.join(10)  # It was stopped. What it had found is in the note then.
        if not wanted():
            raise processes.Cancelled("the note request was stopped")
        if learner and learner.is_alive():
            return "I’m still checking your notes. Nothing was removed. Please try again."
        # A learner may have saved or rejected a statement while we waited.
        # Its event can still be queued. Never count that statement a second time.
        judged = self.judged
        waiting = [words for words in waiting if words not in judged and words in self.waiting]
        try:
            saved = None if thing else self.notes.saved_for(that.receipt)
        except Unconfirmed:
            return "I couldn’t confirm that save. Please check the note. I left it unchanged."
        processes.check_request()
        lines, repeated, earlier = None, [], False
        if saved and that.fact_shown:
            return "Which should I forget, the fact I showed you or the saved note? Please say the whole sentence."
        elif saved:
            gone, never = [saved], []
        elif not thing and (retry or that.offered is None):
            return "What should I forget? Please say exactly what I should forget."
        elif not thing and that.offered:
            # Use the actual objects from the offer, never equal text from a new read.
            gone = list(that.offered)
            never = matching(waiting, set(map(facts.statement_key, gone)))
        else:
            try:
                lines = self.notes.facts(require_storage=bool(thing))
            except (OSError, RuntimeError, ValueError):
                # Losing a read reply cannot have removed anything.
                return "I couldn’t read your notes. Nothing was removed. Please try again."
            finally:
                # Stop can kill the worker during a lookup, before any deletion.
                processes.check_request()
            if thing:
                # Ask once across both sources. A unique pending match must
                # neither override an ambiguous note nor hide a different match.
                stored = set(map(facts.statement_key, lines))
                pending = []
                for words in waiting:
                    key = facts.statement_key(words)
                    if key not in stored:
                        pending.append(words)
                        stored.add(key)
                chosen, maybe = facts.choose([*lines, *pending], thing, waiting=[*pending, *writing])
                if maybe:
                    reply_turn.note_changes = getattr(lines, "snapshot", None)
                    return facts.which(maybe)
                gone = [line for line in lines if line in chosen]
                never = matching(waiting, set(map(facts.statement_key, chosen)))
            else:
                gone, never = last_statements(that.said, lines, waiting)
                keys = set(map(facts.statement_key, that.said))
                repeated = [line for line in lines if facts.CLOCK.match(line) and facts.statement_key(line) in keys]
                # The queue coalesces repeated statements. The preceding utterance owns only its own repeat.
                for words in never:
                    previous_owners = owners.get(words, ())
                    current = previous_owners[-1:] if words in that.said else ()
                    if len(previous_owners) > len(current):
                        owners[words] = current
                        earlier = True
        if gone or never:
            manual = [facts.statement_key(line) for line in gone if not facts.day(line)]
            if len(set(manual)) != len(manual):
                return "I found similar entries. Nothing was deleted. Please check the copies in your notes."
            previous = (*self.added, *self.offering, *self.retry_undo, *(self.undoing or ()))
            if not wanted():
                raise processes.Cancelled("the note request was stopped")
            another_copy, confirmation = False, []
            if gone:
                try:
                    if saved:
                        another_copy = self.notes.unlearn(
                            gone, wanted=wanted, receipt=that.receipt, confirm=confirmation
                        )
                    elif not thing and that.offered:
                        self.notes.unlearn(gone, wanted=wanted, owned=True, confirm=confirmation, scoped=that.offered)
                    else:
                        self.notes.unlearn(
                            gone,
                            wanted=wanted,
                            selection=lines,
                            confirm=confirmation,
                            scoped=() if thing else that.said,
                        )
                except NotSent:
                    processes.check_request()
                    return "I couldn’t send the request. Nothing was deleted."
                except RemovalRefused as error:
                    if error.ambiguous:
                        return "I found identical entries. Nothing was deleted. Please edit the copies in your notes."
                    return "I couldn’t remove that. Nothing was deleted."
                except NoteChanged as error:
                    if error.published:
                        self.events.put((memory, "forgot", ([], never, owners, previous)))
                    if error.recovery:
                        self.events.put((memory, "note_warning", "The note changed. " + RECOVERY))
                        return "The note changed. Please check the recovery files."
                    return "The note changed. Please check the note. I left it unchanged."
                except Unconfirmed as error:
                    # Only a dispatched deletion can have committed. Keep pending
                    # statements that were never part of the write.
                    affected = matching(never, set(map(facts.statement_key, gone)))
                    self.events.put((memory, "forgot", (error.removed, affected, owners, previous)))
                    if error.recovery:
                        self.events.put((memory, "note_warning", "The note changed. " + RECOVERY))
                    return self.unconfirmed_write(memory, "deletion")
            self.events.put((memory, "forgot", (gone, never, owners, previous)))
            proof = getattr(lines, "snapshot", None)
            if confirmation:
                proof, remaining = confirmation[0]
                if not thing and not saved:
                    keys = set(map(facts.statement_key, that.offered or that.said))
                    repeated = matching(remaining, keys)
            reply_turn.note_changes = proof
            if another_copy is True:
                return "I removed the last saved entry. Another copy remains in your notes."
            if saved and matching(waiting, {facts.statement_key(saved)}):
                return "I removed only the last saved entry. The same fact is still waiting to be learned."
            if repeated or earlier:
                notices = ["I took back the latest statement."]
                if repeated:
                    notices.append(
                        "An earlier copy remains in your notes. It says "
                        + "; ".join(dict.fromkeys(map(facts.spoken, repeated)))
                        + "."
                    )
                if earlier:
                    notices.append("An earlier statement is still waiting to be learned.")
                return " ".join(notices)
            return facts.forgotten([*gone, *never])
        if repeated:
            reply_turn.note_changes = getattr(lines, "snapshot", None)
            return "An earlier copy remains in your notes. Please name the whole fact to remove it."
        if thing:
            reply_turn.note_changes = getattr(lines, "snapshot", None)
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
        learner, memory = self.learner, self.memory

        def wanted():
            return memory.chat is self.memory.chat

        def eligible(line):
            return facts.bare(line) not in self.said_in

        def job():
            if learner:
                learner.join(10)  # It is stopped now. What it had found is in the note then.
            # A completed Undo or Forget may have replaced the list during the join.
            if not wanted():
                return
            originals = [line for line in self.added if facts.bare(line) in mistaken]
            if not originals:
                return
            try:
                gone = self.notes.unlearn(originals, owned=True, retry=True, wanted=wanted, eligible=eligible)
            except (NoteChanged, Unconfirmed) as error:
                recovery = isinstance(error, Unconfirmed) or error.recovery
                message = RECOVERY if recovery else "Please check the correction in your notes."
                self.events.put((memory, "note_warning", "The note changed. " + message))
                # Retire the unverifiable offers too. A replacement must never
                # inherit their Undo buttons or the original lines' ownership.
                gone = [line for line in originals if eligible(line)]
            except Exception as error:
                processes.note(f"correction not unlearned: {type(error).__name__}")
                return
            if gone:
                self.events.put((memory, "forgot", (gone, [], {}, gone)))

        if mistaken:
            threading.Thread(target=self.notes.bound(job), daemon=True).start()

    def forgot(self, gone, never, owners=None, previous=None, *, current=True):
        """A committed change survives Stop. Later statements and offers keep their own owners."""

        def remaining(lines):
            return [
                line
                for line in lines
                if line not in gone or (previous is not None and all(line is not old for old in previous))
            ]

        self.added = remaining(self.added)
        # A daily receipt has no ownership of an identical statement in About me.
        removed = [facts.bare(line) for line in gone if not facts.CLOCK.match(line)]
        for statement in (*removed, *never):
            turns = self.said_in.get(statement, [])
            if owners is not None:
                turns[:] = [turn for turn in turns if all(turn is not old for old in owners.get(statement, ()))]
            if owners is None or not turns:
                self.said_in.pop(statement, None)
        self.waiting = [words for words in self.waiting if words not in never or words in self.said_in]
        self.offering = remaining(self.offering)
        if not current:
            self.refresh()
            return
        self.retry_undo = remaining(self.retry_undo)
        if self.undoing:
            self.undoing = remaining(self.undoing)
        self.deferred = remaining(self.deferred)
        self.refresh()

    # Without being asked

    def learning(self):
        return self.learns and self.notes.on

    def learn_from(self, words):
        """Keeps what may be a fact for a quiet moment. The samples are not about the user."""
        if (
            self.learning()
            and self.notes.current(self.memory_generation)
            and self.source != "sample"
            and not safety.given(self.response)
            and safety.can_learn(words, self.history[:-2])
            and self.picker.ready()
        ):
            self.just_said = facts.statements(words)
            for statement in self.just_said:
                self.said_in.setdefault(statement, []).append(self.turns[-1])
            self.waiting = list(dict.fromkeys([*self.waiting, *self.just_said]))[-MOST_WAITING:]

    def mind_memory(self):
        """Called whenever the state changes."""
        if "learn" in self.timers:
            self.root.after_cancel(self.timers.pop("learn"))
        if self.mode != "hermes":
            return  # Keep the conversation's queue paused in a one-question tab.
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
            return
        if not self.notes.current(self.memory_generation):
            self.leave_memory()
            return
        statements, stop = list(self.waiting), self.picker.start()
        memory = self.memory
        self.stop_learning = stop
        judged = self.judged = set()
        writing = self.learning_lines = []
        called_off = self.called_off = threading.Event()

        def job():
            lines, left, unknown = [], [], None
            try:
                unknown = self.notes.unknown(statements)
                if unknown:
                    found, seen = self.picker.pick(unknown, stop)
                    with self.saving:
                        if called_off.is_set():
                            left = unknown  # Paused by a tab before the write.
                        else:
                            lines = self.notes.learn(found)
                            writing.extend(lines)
                            self.added += lines
                            left = unknown[seen:] if stop.is_set() else []
            except Exception as error:
                if unknown is None:
                    left = statements  # An unreadable source has not judged any of the queue.
                processes.note(f"learning failed: {type(error).__name__}")
            done = [words for words in statements if words not in left]
            judged.update(done)
            self.events.put((memory, "learned", (stop, done, lines, unknown is None)))

        self.learner = threading.Thread(target=self.notes.bound(job), daemon=True)
        self.learner.start()

    def learned(self, stop, statements, lines, read_failed=False):
        if not self.notes.current(self.memory_generation):
            self.leave_memory()
            return
        if stop is self.stop_learning:
            self.stop_learning = None
        self.waiting = [words for words in self.waiting if words not in statements]
        self.judged = set()
        if not read_failed:  # Retry the lookup on the next state change, not in an idle loop.
            self.mind_memory()
        self.fold_later()  # It waited, so that only one of them uses the processor.
        offer = self.pending_offer
        if not self.notes.still_current(getattr(lines, "snapshot", None)) and not offer:
            # The acknowledgement went stale. Consume the learner's queue once, without offering a stale Undo.
            self.added = [line for line in self.added if all(line is not old for old in lines)]
            return
        if offer and stop is not None and stop is offer.learner:
            offer.learner = None
            offer.lines.extend(lines)
            if offer.fresh is not None:
                offer.fresh.extend(lines)
            self.release_offer(offer)
        else:
            self.offer_learned(lines, lines)

    def offer_learned(self, lines, fresh):
        if lines:
            self.deferred.extend(fresh)
            self._offer([*([] if self.offered else self.offering), *lines])

    @property
    def remembered(self):
        return (self.retry_undo or self.offering) if self.notes.on and self.mode == "hermes" else []

    @property
    def full_offer(self):
        return " • ".join(map(facts.bare, self.remembered)).replace("'", "’")

    @property
    def memory_text(self):
        return textwrap.shorten(self.full_offer, width=100, placeholder="…")

    def offer_visible(self):
        # A quote may be shortened twice, first to 100 characters and then to fit the help line.
        shown = self.words_view.moment.quote or self.words_view.shown_help
        return shown.endswith(f"“{self.full_offer}”")

    @property
    def saved_text(self):
        """Only show a definite target beside an older Retry Undo."""
        if not self.just_saved or self.fact_shown:
            return ""
        return textwrap.shorten(facts.bare(self.just_saved[0]), width=60, placeholder="…")

    def _offer(self, lines):
        """Shows what was remembered, with Undo."""
        self.offering, self.offered = lines, None
        self.refresh()

    def note_displayed(self):
        """Record what the user saw before recording can hide it, even while Undo is busy."""
        if not self.remembered or self.retry_undo:
            return
        # Any displayed fact competes with a daily save, even when carried over
        # from a microphone error. Only a fresh offer can itself be removed.
        self.fact_shown = True
        if self.deferred:
            self.just_offered = tuple(self.deferred)
            self.deferred = []
        if not self.offer_visible() or not set(map(id, self.just_offered or ())).issubset(map(id, self.remembered)):
            self.just_offered = None
        self.offered = self.offered or self.state != "error"

    def leave_memory(self, *, same_chat=False, keep_save=False):
        """Invalidate background jobs and onscreen offers. Only Clear and notes off end ownership."""
        if "learn" in self.timers:
            self.root.after_cancel(self.timers.pop("learn"))
        self.called_off.set()
        with self.saving:
            self.memory = Memory(self.memory.chat if same_chat else object())
            if not same_chat:
                self.added, self.said_in = [], {}
                self.note_problem = self.unconfirmed = self.shown_warning = ""
        # Turning off learning hides the offer, but cannot resolve an ambiguity
        # in favour of a daily save (whose receipt may still be on its way).
        if not keep_save:
            self.just_saved = []
            self.fact_shown = False
        self.just_offered, self.just_said, self.that = (), (), Target([])
        self.deferred, self.retry_undo = [], []
        self.undo_owners, self.undoing = {}, None
        if self.stop_learning:
            self.picker.stop()
        if same_chat and not keep_save:
            # A tab is temporary. Keep the queue and ordinary Undo, never
            # carry voice targets or Retry Undo across views.
            return
        self.waiting, self.offering, self.offered = [], [], None
        self.stop_learning = self.learner = self.pending_offer = None
        self.judged = set()

    def undo(self):
        if self.undoing is not None or not self.remembered:
            return
        if not self.offer_visible():
            if self.unconfirmed or RECOVERY in self.note_problem:
                self.show("error", *UNDO_PROMPT)
            else:
                self.note_problem = " ".join(UNDO_PROMPT)
                self.refresh()
            return
        lines = self.undoing = self.remembered
        memory, retry = self.memory, bool(self.retry_undo)
        self.undo_turn = self.turn
        if self.retry_undo:
            self.retry_undo = []
        else:
            self.offering, self.deferred = [], []
            self.undo_owners = {key: list(self.said_in.get(key, [])) for key in map(facts.bare, lines)}
            # A second "Forget that" must not target a replacement after an uncertain Undo.
            if not self.just_saved:
                self.just_offered = ()
            self.just_said = tuple(words for words in self.just_said if words not in self.undo_owners)
        owners = self.undo_owners

        def job():
            try:
                self.notes.unlearn(lines, owned=True, retry=retry, wanted=lambda: memory.chat is self.memory.chat)
            except NoteChanged as error:
                self.events.put((memory, "undo_changed", error.recovery))
            except Exception as error:
                processes.note(f"undo failed: {type(error).__name__}")
                if isinstance(error, Unconfirmed):
                    self.events.put((memory, "note_warning", "Undo interrupted. " + RECOVERY))
                self.events.put((memory, "fail", "note"))
            else:
                self.events.put((memory, "undone", (lines, [], owners, lines)))

        threading.Thread(target=self.notes.bound(job), daemon=True).start()
        self.set_focus(self.left)
        self.refresh()

    def undo_changed(self, recovery):
        self.added = [entry for entry in self.added if all(entry is not line for line in self.undoing)]
        self.undoing, self.undo_owners = None, {}
        detail = RECOVERY if recovery or RECOVERY in self.note_problem else "Please check your notes."
        self.note_problem, self.shown_warning = "The note changed. " + detail, ""
        if self.turn == self.undo_turn and self.state in QUIET and not (self.auto or self.checking):
            self.show("error", UNDO_CHANGED, "I couldn’t verify the original entry. " + detail)
        else:
            self.refresh()

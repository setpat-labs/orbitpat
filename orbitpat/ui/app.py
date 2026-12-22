"""The window and the turn-by-turn logic behind it.

Slow work runs in a thread through work(). Its result comes back through a queue that pump() reads
on the Tk thread. `turn` numbers every request, so a result that arrives after the user has moved
on is dropped.
"""

import queue
import threading
import tkinter as tk
from dataclasses import replace
from pathlib import Path

from .. import APP_NAME, APP_SLUG, SCREEN_NAME, agent, alerts, audio, context, follow, models, processes, safety
from ..asking import RECEIPT, checking_notes
from ..notes import Notes
from ..places import Atlas, OnTheMap
from ..scene import Stage, true_size
from ..sentences import ACTION_GUIDANCE, UnstorableAnswer, clean, requested_guidance, requested_quote
from ..speech import Speech
from ..wiki import Wiki
from .audio_check import AudioCheck
from .chat import MOST_TURNS
from .common import MAX_QUESTION, credits
from .hands_free import HandsFree
from .keys import Keys, names
from .layout import Layout
from .pointer import Pointer
from .recap import Recap
from .remember import QUIET, Memory, Remember, UnconfirmedWrite
from .reply import Reply
from .settings import Settings
from .talk import Talk
from .worldmap import WorldMap

ICONS = Path(__file__).resolve().parent.parent / "icons"


class App(Layout, Settings, Keys, Talk, Reply, Recap, HandsFree, AudioCheck, Remember, WorldMap):
    alerts = None

    def __init__(self, config):
        self.config = config
        self.closed = False
        self.alerts = alerts.Alerts()
        self.speech_engine = Speech(config)
        self.hermes = agent.Hermes(config)
        self.asker = models.backend(config)
        self.ask_model = self.asker.ask
        self.hermes_reply = self.hermes.reply
        self.notes, self.wiki, self.atlas = Notes(config), Wiki(config), Atlas(config)
        self.open_transcript(config)

        def facts(words):
            depth = self.turns[-1].map_depth - 1 if self.turns else 0
            reads, inherited = [], []

            def use_turn(turn):
                if turn.has_note_credit and not turn.note_files:
                    return False
                if turn.note_files:
                    if not self.delivery_current(turn):
                        return False
                    inherited.append(turn)
                return True

            snippets = follow.look_up(
                words,
                self.history,
                bool(depth),
                self.atlas,
                self.notes.find,
                self.wiki.find,
                depth=depth,
                turns=tuple(self.transcript.turns[-depth:]) if depth else (),
                use_turn=use_turn,
                use_note=reads.append,
            )
            return [
                replace(item, note_reads=tuple(reads), note_turns=tuple(inherited))
                if isinstance(item, OnTheMap)
                else item
                for item in snippets
            ]

        # Each takes a question and returns context.Snippets. Ask once promises not to use notes.
        self.sources = [self.notes.find, facts]
        self.once_sources = [facts]
        self.mic_status = audio.mic_status
        self.muted = audio.muted
        processes.closing.clear()
        self.notes.prepare()

        # Tabs, left to right: Hermes first, then the models that answer one question.
        slots = ["quick", "everyday", "deep"]
        if config.model_path("creative"):
            slots.append("creative")
        self.slots = slots
        self.modes = [*slots, "hermes"]

        self.events = queue.Queue()
        self.mode = "hermes"
        self.state = "idle"
        self.speech = True
        self.voices = config.installed_voices()
        self.voice_name = config.voice if config.voice in self.voices else self.voices[0]
        self.turns = list(self.transcript.turns)  # what the conversation shows
        self.view = ("", "")
        self.words = self.source = self.response = ""
        self.wav = b""
        self.retry_voice = False  # Stopped before the whole answer was turned into sound.
        self.draft = ""  # what the model has written so far
        self.writing = False
        self.answering_note = False
        self.sentences = self.player = None  # for the voice, while it speaks
        self.said, self.clips = [], []  # The answer as sentences, and those that are sound already.
        self.turn = 0
        self.request = processes.Request()
        self.detector = None
        self.pending_detector = None
        self.detector_lock = threading.Lock()
        self.chats = 0  # Counts them, so that nothing of an earlier one is loaded again.
        self.mic = self.mic_open = None  # The recorder, and the same once it has delivered something.
        self.mic_level = 0.0
        self.started = 0.0
        self.was_muted = False
        self.levels = []
        self.voice_start = 0.0
        self.policy = "auto"
        self.last_tier = self.turn_tier = None
        self.route_reason = ""
        self.checking = self.first = False  # The sound and microphone test is on, and it started by itself.
        self.step = 0
        self.saved_view = None
        self.push_to_talk = config.push_to_talk
        self.auto = False  # A conversation is going on.
        self.talked = False  # It has had an answer.
        self.woken = False  # Some model has answered since the start.
        self.reading = False  # The earlier chat is open.
        self.auto_handle = None
        self.note = ()  # Why the last turn of the conversation came to nothing: a title and a text.
        self.spoke = 0.0  # When the first word of this turn was heard.
        self.failures = 0
        self.fixed = None  # The turn that a spoken correction has put right.
        # A failed or stopped question breaks follow-ups although it is absent from the saved chat.
        self.got_reply = not self.transcript.turns or not self.transcript.turns[-1].interrupted
        self.last_storable = None
        self.taken = None  # The displaced turn, its saved state and its follow-up eligibility.
        self.listener = None  # The thread that waits for the microphone.
        self.page, self.row = "", 0  # The page of settings that is open, and the row with the focus.
        self.voice_before = None  # What it was when the settings were opened.
        self.fullscreen = config.fullscreen

        self.timers = {}
        self.set_up_memory()
        self.root = tk.Tk(className=APP_NAME)  # The desktop matches this to the menu entry.
        self.root.title(f"{SCREEN_NAME}   •   Local ship computer")
        self.icons = [tk.PhotoImage(master=self.root, file=ICONS / f"{APP_SLUG}-{size}.png") for size in (256, 48)]
        self.root.iconphoto(True, *self.icons)
        self.root.geometry("1184x680+42+26")
        self.root.minsize(960, 600)
        self.root.attributes("-fullscreen", self.fullscreen)
        self.cv = Stage(self.root, width=1184, height=680)
        self.cv.true = true_size(self.root)
        self.cv.pointer = Pointer(self.root, self.cv)
        self.cv.pack(fill="both", expand=True)
        self.close_from = 0.0  # Until then "Close" does nothing, see step_back().
        self.keys, self.advice, self.scene, self.focus = names(), "", None, None
        self._paint(config.skin)
        self._bind()
        self.clear()
        self.set_mode("hermes")
        self.pump()
        self.animate()
        if self.is_new():
            self.audio_check(first=True)
        else:
            self.not_new()
            self.timers["ready"] = self.root.after(300, self.get_ready)  # When the window is there.

    def next_request(self):
        self.turn += 1
        self.retire_detector()
        self.request.cancel()
        self.request = processes.Request()

    def work(self, key, function):
        turn, request = self.turn, self.request
        if key == "note":
            self.note_jobs += 1

        def job():
            try:
                result = function() if key in ("map", "folded") else request.run(function)
                self.events.put((turn, key, result))
            except Exception as error:  # Any failure becomes a message on screen.
                processes.note(f"{key} failed: {type(error).__name__}: {error}")
                self.events.put((turn, "fail", key))

        thread = threading.Thread(target=job, daemon=True)
        thread.start()
        return thread

    def pump(self):
        try:
            while not self.closed and not self.events.empty():
                turn, key, data = self.events.get()
                if key == "note" or (isinstance(turn, int) and (key, data) == ("fail", "note")):
                    self.note_jobs -= 1
                    self.mind_memory()
                if isinstance(turn, Memory):
                    self.memory_event(turn, key, data)
                elif key == "armed":
                    self.detector_ready(turn, *data)
                elif (key, data) == ("fail", "map"):
                    pass  # The answer does without it, in a conversation too.
                elif key == "map":
                    # Stopping the voice advances the counter but keeps the answer and its map.
                    if self.turns and self.turns[-1] is data[0]:
                        self.chart_of, self.chart = data
                elif turn == self.turn and not (self.auto and self.auto_event(key, data)):
                    self.handle(key, data)
            if self.closed:
                return
            if self.alerts is not None and self.alerts.tick():
                self.refresh()
            self.show_draft()
            self.update_view()
            bounds = self.cv.bbox(self.topline)
            shown = bounds and (
                0 <= bounds[0] <= bounds[2] <= self.cv.winfo_width()
                and 0 <= bounds[1] <= bounds[3] <= self.cv.winfo_height()
            )
            if shown and self.alerts.notice and self.alerts.notice in self.advice.splitlines():
                self.alerts.notice_shown()
            if (
                shown
                and self.state in QUIET
                and self.note_warning in self.advice.splitlines()
                and not (self.page or self.reading or self.auto)
            ):
                self.shown_warning = self.note_warning
            self.cv.pointer.rest()
        finally:
            if not self.closed:
                self.timers["pump"] = self.root.after(70, self.pump)

    def handle(self, key, data):
        if self.checking and self.check_event(key, data):
            return
        if key in ("part", "found", "place", "answer", "clip", "voiced", "played") or (
            key == "fail" and data in ("voiced", "played")
        ):
            if self.stale_reply():
                return
        if key == "stored_answer":
            if not self.writing or data is None:
                return
            pending = self.turns[-1]
            if data == agent.SAVED and not (
                pending.store_source is not None
                and pending.save_receipt is self.just_saved
                and self.delivery_current(pending)
            ):
                pending.store_source = pending.save_receipt = None
                data = self.unconfirmed_write(self.memory, "save")
            key = "note"
        if key == "pcm":
            if len(data) < 9600 or max(memoryview(data).cast("h"), default=0) < 140:
                self.show(
                    "error", "I didn’t catch that", "Hold the button until you have said everything.\nThen try again."
                )
                return
            self.show("hearing", "Transcribing", "")
            hear = self.speech_engine.transcriber()
            self.work("heard", lambda: hear(data))
        elif key == "heard":
            self.heard(data)
        elif key == "found":
            self.turns[-1].found = data
        elif key == "place":
            if self.mode == "hermes":
                self.turns[-1].map_source = data.map_source
            if data.places:
                if self.mode == "hermes":
                    self.turns[-1].lookup = data
                self.find_map(data)
        elif key == "map":
            if self.turns and data[0] is self.turns[-1]:
                self.chart_of, self.chart = data
        elif key == "part":
            self.draft += data
        elif key == "note" and isinstance(data, UnconfirmedWrite):
            self.hush()
            title = f"I couldn’t confirm the {data.action}"
            detail = "The note may already have changed.\nCheck it before repeating the request."
            if self.auto:
                self.listen_next((title, detail))
            else:
                self.show("error", title, detail)
        elif key == "contact" and data:
            # Recheck after the first result has reached the UI queue. A concurrent change
            # (including a newly conflicting source) invalidates the entire selection.
            words = self.words

            pending = self.turns[-1]

            def check_contact():
                if not self.delivery_current(pending) or not self.notes.verified_contacts(data):
                    return []
                current = self.notes.collect(pending.note_permit, self.notes.find, words)
                return current if current == data and self.notes.verified_contacts(data) else []

            self.work("checked_contact", check_contact)
        elif key in ("answer", "note", "contact", "checked_contact", "alert") and not self.checking:
            if key == "note" and self.turns[-1].note_generation is not None and data != agent.SAVED:
                if not self.notes.current(self.turns[-1].note_generation):
                    self.turns[-1].note_generation = None  # The refusal contains no private result.
                    self.turns[-1].note_changes = None
                    data = "The note changed. Please check the note."
            if key == "note" and self.vault_changed:
                self.memory_generation = self.notes.generation
            if key == "note" and data == agent.SAVED:
                receipt = self.that.receipt if RECEIPT.fullmatch(self.words) else self.just_saved
                if not self.notes.current(self.memory_generation) or not self.notes.confirms(receipt):
                    self.turns[-1].note_generation = self.turns[-1].store_source = self.turns[-1].save_receipt = None
                    data = "I couldn’t confirm that save. Please check the note."
                else:
                    self.turns[-1].note_generation = self.memory_generation
                    self.turns[-1].save_receipt = receipt
            contact = self.turns[-1].contact
            if contact:
                pending = self.turns[-1]
                active = pending.note_permit and self.delivery_current(pending)
                snippets = data if active and self.notes.verified_contacts(data) else []
                data = context.boiler_contact(self.words, snippets)
                if data == context.NO_BOILER:
                    pending.note_permit, pending.note_sources = None, ()
                else:
                    pending.contact_snapshot = snippets
                    pending.found = credits(snippets)
            quote = requested_quote(self.words)
            exact = bool(quote and data == quote)
            if (
                key == "answer"
                and data
                and not isinstance(data, UnstorableAnswer)
                and not requested_guidance(self.words)
                and (exact if quote else not any(guidance in data for guidance in ACTION_GUIDANCE))
                and not checking_notes(self.words)
                and not safety.urgent(self.words, self.history)
            ):
                self.turns[-1].storable = True
            self.woken |= key == "answer"
            turn = self.turn
            self.write(data if exact else clean(data), finished=True)
            if turn != self.turn or self.stale_reply():
                return
            del self.turns[:-MOST_TURNS]
            if self.mode == "hermes" and not contact:
                self.last_tier, self.taken, self.got_reply = self.turn_tier, None, True
                self.transcript.add(self.turns[-1])
                if key == "answer":
                    self.learn_from(self.words)
            if not self.speech:
                self.reply_ready()
            elif self.sentences is None:  # The voice has failed by now.
                self.text_only()
            elif self.state == "thinking":
                self.show("talking", self.speaker_name(), self.response)
            if self.mode == "hermes" and contact:
                self.transcript.break_topic()
            if self.mode == "hermes" and not contact:
                if self.stale_reply():
                    return
                self.transcript.save()  # Last, because it waits for the disk.
                if self.transcript.failed:
                    self.refresh()
        elif key == "folded":
            self.folded(*data)
        elif key == "fail" and data == "folded":
            pass  # It was interrupted, or the model failed. The next quiet moment tries again.
        elif key == "clip":
            self.play_clip(data)
        elif key == "explained":
            self.play_explanation(data)
        elif key == "voiced":
            self.voiced()
        elif key == "played":
            self.reply_ready()
        elif key == "fail" and data == "note":
            self.hush()
            self.show("error", "The note was not saved", f"Check the notes folder: {self.vault_name()}")
        elif key == "fail" and data in ("voiced", "played"):
            self.voice_failed()
        else:
            if key == "fail" and data == "answer":
                self.hush()
                self.turns[-1].answer = ""
            advice = "Please try again. If it keeps happening, run ./install.sh,\nwhich checks every file."
            self.show("error", "That did not work", advice)

    def heard(self, words):
        if not audio.valid_words(words):
            advice = "Hold the button until the last word, a little closer to the microphone."
            self.show("error", "I didn’t catch that", advice)
        elif len(words) > MAX_QUESTION:
            self.show("error", "That was too long", "Please ask a shorter question.")
        elif self.checking:
            self.check_heard(words)
        elif self.source == "mic" and self.hesitating(words):
            self.show("error", "I didn’t catch the question", "Hold the button and ask again when you’re ready.")
        else:
            self.words = words
            # A note, an emergency, a sum and a map need no model.
            if self.mode == "hermes" and not self.wish() and not self.alert_command():
                depth = self.transcript.turns[-1].map_depth if self.got_reply and self.transcript.turns else 0
                if not self.by_code(words, self.transcript.messages(words), depth):
                    self.get_ready(self.pick(words)[0])  # While the words are read and confirmed.
            self.show("review", "You asked", words)

    def animate(self):
        delay = self.scene.tick(self.state, self.levels, self.voice_start, self.mic_level)
        if self.state == "playing":
            self.words_view.follow(self.spoken_part())
        self.timers["animate"] = self.root.after(delay, self.animate)

    def close(self):
        if self.closed:
            return
        self.closed = True
        processes.closing.set()
        if self.alerts is not None:
            self.alerts.close()
        self.release()
        self.hush()
        self.summariser.stop()
        self.hermes.forget()
        self.notes.stop()
        self.leave_memory()
        processes.kill_all()
        try:
            self.asker.close()
        finally:
            if self.listener:
                self.listener.join(5)  # Its recorder has ended now, and it must not be the last to know the window.
            self.speech_engine.stop()
            for timer in self.timers.values():
                self.root.after_cancel(timer)
            self.root.destroy()

    def run(self):
        self.root.mainloop()

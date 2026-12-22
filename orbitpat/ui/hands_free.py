"""A conversation with Hermes: Orbit listens, answers, and listens again until it is told to stop."""

import array
import os
import re
import select
import subprocess as sp
import threading
import time
from contextlib import ExitStack

from .. import audio, follow, processes, safety
from ..config import ConfigError
from .common import MAX_QUESTION, TURN_SECONDS

GAP_MS = 650  # Between the end of an answer and the next listening, so that Orbit does not hear itself.
BEFORE = 25600  # Bytes kept from before the first word: 0.8 s.
CHECK_SECONDS = 3  # How often the microphone is looked at while Orbit listens.
MOST_FAILURES = 3  # In a row. Then the conversation ends, so that it cannot go round in circles.
PAUSED = "The microphone is off. I still know what\nwe talked about, so you can go on any time."

SHORTER = "Please say it in fewer words. I’m listening."
SILENT = (
    "I hear nothing at all",
    "Check that the microphone is switched on.\nIt is off here now. Then try again.",
    "error",
)
BROKEN = (
    "The microphone stopped",
    "It is off now. Try again, or choose\nTest sound and microphone in Settings.",
    "error",
)

STALLED = 4  # Seconds without a single sample. A recorder writes them for silence too.
SLOW_START = 20  # The same before the first sample. A Bluetooth headset can take a while to open.

# "Well done" is praise, not a request.
_OPENING = (
    r"(?:(?:ok|okay|alright|all right|well(?! done)|so|now|no|yes|and|please|thanks|thank you|hey|orbit|hermes) )*"
)
_ENDING = r"(?: (?:now|then|please|ok|okay|thanks|thank you|for now|for today|orbit|hermes|goodbye|bye))*"
_ASKING = r"(?:please |can you |could you |would you |will you |you can |we can |let's |lets |i want to |i'd like to )?"
_WHAT = r"(?: (?:it|this|that|here|there|talking|listening|recording|to me|(?:the |this |our )?(?:conversation|chat)))*"
STOP = re.compile(
    _OPENING + rf"(?:{_ASKING}(?:stop|quit|end){_WHAT}|cancel|exit|pause|stopped"
    r"|that's (?:all|it|enough)|that is (?:all|it|enough)|that will be all|enough|done|no more questions"
    r"|never ?mind|(?:i'm|i am|we're|we are) (?:done|finished)|be quiet|quiet|shut up"
    r"|goodbye|good bye|good night|see you(?: later| soon| tomorrow)?|bye|ciao"
    r"|turn off the mic(?:rophone)?|turn the mic(?:rophone)? off)" + _ENDING
)
# Also what one says to a question from Hermes: "Are you done?" "Done." Then it is an answer.
ANSWER = re.compile(
    _OPENING + r"(?:done|enough|quiet|that's (?:it|enough)|that is (?:it|enough)"
    r"|(?:i'm|i am|we're|we are) (?:done|finished))" + _ENDING.replace("|goodbye|bye", "")  # "Done, goodbye" ends it.
)
# What the recogniser tends to write for noise. Alone, it neither ends the conversation nor goes to Hermes.
# "Okay, bye" and "Bye for now" still end it.
NOISE = frozenset(("bye", "thank you", "thanks for watching", "thank you for watching", "you"))


# A lone "Bye" or "Bye-bye" is what noise sounds like. Three or more is somebody leaving.
FAREWELL = re.compile(r"bye(?: bye){2,}")


def _plain(words):
    return " ".join(re.sub("[^a-z' ]", " ", words.lower().replace("’", "'")).split())


def spoken(words):
    """The words alone, in small letters. The recogniser sometimes repeats a word or two many times."""
    plain = _plain(words)
    for group in (r"(\w+)", r"(\w+ \w+)"):
        plain = re.sub(rf"\b{group}(?: \1\b)+", r"\1", plain)
    return plain


def stops(words, asked=False):
    """Whether all of it asks to end the conversation. "How do I stop a nosebleed?" does not.

    `asked` says that Hermes has just asked something. A question of the user's own only ends it with
    one of the plain words: "Can you stop?" does, "So that's it?" does not.
    """
    if FAREWELL.fullmatch(_plain(words)):
        return True
    plain = spoken(words)
    if not STOP.fullmatch(plain) or plain in NOISE:
        return False
    if words.rstrip().endswith("?") and not re.search(r"\b(?:stop|quit|end)\b", plain):
        return False
    return not (asked and ANSWER.fullmatch(plain))


def noise(words):
    """Whether it is one of the things that are heard when nobody spoke, such as a lone "Bye." """
    return spoken(words) in NOISE


def end(*programs):
    for process in programs:
        if process.poll() is None:
            process.kill()
        process.wait()
        processes.children.discard(process)
        for pipe in (process.stdin, process.stdout):
            if pipe:
                pipe.close()


def detector_alive(detector):
    with processes.children.lock:
        fd = detector.sandbox_fd
        return detector.poll() is None and (fd is None or not processes.pipe_ready(fd, select.POLLIN, 0))


def end_detector(detector):
    if detector.returncode is not None and detector.sandbox_fd is not None:
        processes.kill(detector)
    processes._end_owned(detector)


class HandsFree:
    def hesitating(self, words):
        """A pause after an acknowledgement. Keep answers to questions, including confirmations."""
        return re.fullmatch(r"(?:(?:ok|okay)[,.! ]+)?(?:um+|uh+)[,.! ]*", words, re.I) and not (
            self.turns and self.turns[-1].answer.rstrip().endswith("?")
        )

    def converses(self):
        """Whether the main button starts a conversation. Without a voice there is only push to talk."""
        return self.mode == "hermes" and self.speech and not self.push_to_talk and not self.checking

    def toggle_auto(self):
        if self.auto:
            self.stop_auto()
            return
        if self.checking or self.mode != "hermes" or self.state not in ("idle", "error", "done"):
            return
        if not self.speech or self.muted():
            self.show(
                "error", "The speakers are muted", "I answer out loud, so please unmute them.\nThen try again here."
            )
            return
        self.auto, self.talked, self.failures = True, False, 0
        self.listen_next()

    def stop_auto(self, reason="Conversation over", detail="", state="idle"):
        """`state` is "error" if the user has to put something right first."""
        if not self.auto:
            return
        self.auto = False
        if self.auto_handle is not None:
            self.root.after_cancel(self.auto_handle)
            self.auto_handle = None
        self.retire_detector()
        for process in (self.mic, self.detector):
            if process and process.poll() is None:
                process.kill()
        if reason == "Conversation over":
            self.cancel_place_prompt()
        self.cut_off(failed=state == "error")
        self.show(state, reason, detail or (PAUSED if self.turns else "The microphone is off."))

    def stop_answer(self):
        """The same for push to talk and for one question. An answer that is only being read out stays."""
        if self.mic and self.mic.poll() is None:
            # Unlike letting go at the end of a question, Stop discards the recording.
            self.mic.kill()
            self.mic.wait()
            if self.listener:
                self.listener.join(0.4)
        self.cancel_place_prompt()
        if self.state in ("talking", "playing") and not self.writing:
            self.hush()
            self.retry_voice = not self.wav
            self.reply_ready()
            return
        if self.writing:
            self.cut_off()
        self.clear()

    def cancel_place_prompt(self):
        if self.mode == "hermes" and self.transcript.turns and self.transcript.turns[-1].answer == follow.NAME_PLACE:
            self.got_reply = False
            self.transcript.interrupt()

    def cut_off(self, *, failed=False):
        """Ends whatever is going on, and forgets an answer that is not complete."""
        writing = self.writing
        # Only an explicit stop restores the displaced question. Failure or
        # closing during a correction leaves a gap in the saved conversation.
        restore = bool(
            not failed and self.taken and self.turns and self.turns[-1] is self.fixed and not self.answering_note
        )
        self.hush(restoring=restore)
        # A cut-off answer is not remembered, so its turn does not stay on screen. A note request does: the
        # note may be saved by now.
        if writing and self.turns and not self.answering_note:
            self.turns.pop()
            if restore:
                self.bring_back()  # The corrected question goes, so the earlier one stands again.
        if writing:
            self.get_ready()
        self.mic_level = 0.0
        self.source = self.words = ""
        self.wav = b""

    def on_blur(self):
        self.held = self.back_held = False  # The end of a held key goes to the other window, or to a menu.
        if self.auto:
            self.stop_auto("Conversation paused", "You went to another window, so the microphone is off.")
        else:
            self.release()

    def listen_soon(self):
        """After an answer. With muted speakers too: the answer is kept, and listen_next() says why it ends."""
        if self.auto_handle is None:
            self.auto_handle = self.root.after(GAP_MS, self.listen_next)

    def listen_next(self, note=()):
        """Opens the microphone for the next turn. The note says why the last one came to nothing."""
        self.auto_handle = None
        if self.closed or not self.auto:
            return
        if self.root.focus_displayof() is None:
            self.stop_auto("Conversation paused", "You went to another window, so the microphone is off.")
            return
        if self.muted():
            self.stop_auto(
                "The speakers are muted", "Unmute them, then try again here.\nThe microphone is off.", "error"
            )
            return
        device, message = self.mic_status()
        if message:
            self.stop_auto(*audio.mic_trouble(message), "error")
            return
        self.next_request()
        self.source, self.words, self.wav = "auto", "", b""
        self.note = note
        self.get_ready()
        self.show("hearing", "Getting ready", "")

        def adopt(detector):
            self.detector = self.pending_detector = detector

        try:
            try:
                detector = self.speech_engine.start_detector(_adopt=adopt)
            except (OSError, ConfigError, processes.StartupError) as error:
                processes.note(f"detector startup failed: {error}")
                if not self.closed:
                    self.stop_auto(*BROKEN)
                return

            def ready():
                # The window owns the detector through delivery. The worker borrows
                # a pipe descriptor so Stop can close the process's pipes during select.
                with self.detector_lock:
                    if self.pending_detector is not detector:
                        raise processes.Cancelled("the speech detector was retired")
                    fd = os.dup(detector.stdout.fileno())
                try:
                    started = select.select([fd], [], [], 8)[0] and os.read(fd, 1) == b"R"
                finally:
                    os.close(fd)
                if not started:
                    raise RuntimeError("the speech detector did not start")
                return detector, device

            self.listener = self.work("armed", ready)
        except BaseException:
            self.retire_detector()
            if not self.closed:
                self.stop_auto(*BROKEN)
            raise

    def retire_detector(self):
        if self.pending_detector is None:
            return
        with processes._defer_sigint():
            with self.detector_lock:
                detector = self.pending_detector
                self.pending_detector = self.detector = None
            end_detector(detector)

    def detector_ready(self, turn, detector, device):
        if self.pending_detector is not detector:
            return
        try:
            if self.closed or turn != self.turn or not self.auto:
                self.retire_detector()
            elif not detector_alive(detector):
                self.stop_auto(*BROKEN)
            else:
                self.start_capture(turn, detector, device)
        except KeyboardInterrupt:
            if not self.closed and turn == self.turn:
                self.stop_auto(*BROKEN)

    def start_capture(self, turn, detector, device):
        handoff = threading.Lock()
        listening = False

        def require_detector():
            if self.closed or turn != self.turn or not self.auto or self.detector is not detector:
                raise processes.Cancelled("the listening turn ended before capture")
            if not detector_alive(detector):
                raise processes.StartupError("the speech detector stopped before capture")

        def listen():
            # Thread.start can be interrupted after the listener has started running.
            with handoff:
                if not listening:
                    raise processes.Cancelled("the segment listener was not installed")
            return self._listen(recorder, detector, device, turn)

        rollback = ExitStack()
        try:
            try:
                with processes._defer_sigint(), self.detector_lock:
                    rollback.callback(end_detector, detector)
                    self.pending_detector = None
                with handoff:
                    recorder = processes.start(
                        [*audio.CAPTURE, "--device=" + device],
                        stdout=sp.PIPE,
                        bufsize=0,
                        _adopt=lambda process: rollback.callback(processes._end_owned, process),
                        _before_exec=require_detector,
                    )
                    self.mic, self.started, self.spoke = recorder, time.monotonic(), 0.0
                    self.update_view()  # The screen asks to wait until the recorder delivers its first sample.
                    self.listener = self.work("segment", listen)
                    listening = True
            finally:
                if not listening:
                    rollback.close()
        except processes.Cancelled:
            pass
        except OSError:
            if not self.closed and turn == self.turn:
                self.stop_auto(*audio.mic_trouble(""), "error")
        except RuntimeError as error:
            processes.note(f"segment startup failed: {error}")
            if not self.closed and turn == self.turn:
                self.stop_auto(*BROKEN)

    def _listen(self, recorder, detector, device, turn=None):
        """Records until the speaker pauses, however long that takes. Returns (outcome, samples).

        Reports the first sample, because only then does anything that is said reach Orbit.
        """
        try:
            heard, frame = bytearray(), bytearray()
            checked = last = time.monotonic()
            while not processes.closing.is_set():
                if time.monotonic() - checked >= CHECK_SECONDS:
                    if self.mic_status() != (device, ""):
                        return "changed", None
                    checked = time.monotonic()
                if not select.select([recorder.stdout], [], [], 0.3)[0]:
                    if time.monotonic() - last >= (STALLED if heard or frame else SLOW_START):
                        return "stalled", None
                    continue
                piece = os.read(recorder.stdout.fileno(), 1024 - len(frame))
                if not piece:
                    raise RuntimeError("the microphone stopped")
                last = time.monotonic()
                if not heard and not frame:
                    self.mic_open = recorder
                    self.events.put((turn, "live", None))
                frame.extend(piece)
                if len(frame) < 1024:
                    continue
                samples = array.array("h", frame)
                self.mic_level = min(1.0, (sum(x * x for x in samples) / 512) ** 0.5 / 3100)
                heard.extend(frame)
                detector.stdin.write(frame)
                frame.clear()
                if not select.select([detector.stdout], [], [], 2)[0]:
                    raise RuntimeError("the speech detector stopped")
                mark = detector.stdout.read(1)
                if not mark:
                    raise RuntimeError("the speech detector stopped")
                if mark == b"V" and not self.spoke:
                    self.spoke = time.monotonic()
                if not self.spoke:
                    del heard[:-BEFORE]  # Silence is not kept, so listening can go on for hours.
                elif len(heard) > BEFORE + TURN_SECONDS * audio.RATE * 2:
                    return "long", None
                if mark == b"E":
                    return "speech", bytes(heard)
            raise RuntimeError("closing")
        finally:
            self.mic_level = 0.0
            end(recorder, detector)

    def auto_event(self, key, data):
        """Handles a result during a conversation. False means pump() should treat it as usual."""
        if key == "live":
            self.show("recording", self.note[0] if self.note else "I’m listening", "")
        elif key == "segment":
            outcome, pcm = data
            if outcome == "changed":
                self.stop_auto(
                    "The microphone changed", "So I switched it off. Start again when you are ready.", "error"
                )
            elif outcome == "stalled":
                self.stop_auto(*SILENT)
            elif outcome == "long":
                self.listen_next(
                    ("That was too long", f"I can listen for {TURN_SECONDS} seconds at a time.\n{SHORTER}")
                )
            else:
                self.show("hearing", "Transcribing", "")
                hear = self.speech_engine.transcriber()
                self.work("heard", lambda: hear(pcm))
        elif key == "heard":
            text = " ".join(data.split())
            action = safety.farewell_action(text, self.history) if self.turns and len(text) <= MAX_QUESTION else None
            asked = bool(self.turns) and self.turns[-1].answer.rstrip().endswith("?")
            if action == "stop" or (not action and stops(text, asked)):
                self.stop_auto()
            elif self.hesitating(text):
                self.listen_next()
            elif not audio.valid_words(text) or (not action and noise(text)):
                self.listen_next(("I didn’t catch that", "Please say it again, a little louder.\nI’m listening."))
            elif len(text) > MAX_QUESTION:
                self.listen_next(("That was too long", SHORTER))
            else:
                self.words = text
                self.show("review", "You asked", text)
                self.ask()
        elif key == "played":
            self.failures = 0
            return False
        elif key == "fail":
            # A revoked audio job is not a voice outage. Do not recover by redisplaying its text.
            if data in ("voiced", "played") and self.stale_reply():
                return True
            self.auto_failed(data)
        else:
            return False
        return True

    def auto_failed(self, what):
        """One failure is shown, and Orbit listens again. The microphone itself failing ends it at once."""
        if what in ("armed", "segment"):
            self.stop_auto(*BROKEN)
            return
        if what in ("voiced", "played") and self.sentences is None:
            return  # The voice and the player both report the same failure. It was counted.
        self.failures += 1
        if what == "answer":
            self.turns[-1].answer = ""
        if self.failures >= MOST_FAILURES:
            self.stop_auto(
                "That failed three times", "So I stopped. The microphone is off.\nYou can try again.", "error"
            )
        elif what in ("voiced", "played"):
            self.voice_failed()  # The text still arrives, and reply_ready() goes on from there.
        else:
            self.hush()
            sorry = {"note": "The note was not saved", "heard": "I didn’t catch that"}
            self.listen_next((sorry.get(what, "That answer failed"), "Please try again. I’m listening."))

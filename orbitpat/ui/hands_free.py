"""Auto: hands-free turns with Hermes."""

import array
import os
import re
import select
import subprocess as sp
import time

from .. import SCREEN_NAME, audio, processes
from .common import AUTO_SESSION_SECONDS, AUTO_TURN_SECONDS, MAX_QUESTION

STOP_WORDS = r"\b(?:stop|stopped|end conversation|end chat|end auto|quit listening)\b"


class HandsFree:
    def show_auto(self):
        self.text(self.hint, "Mic live" if self.state == "recording" else "Mic off")
        if self.state == "hearing" and self.view[0] == "Getting ready":
            self.text(self.status, "Preparing mic")
        self.advise("Listening again in a moment…" if self.state == "done" else "Say “Stop listening” to finish")
        self.dock("Stop Auto")

    def toggle_auto(self):
        if self.auto:
            self.stop_auto()
            return
        if self.checking or self.state not in ("idle", "error", "done"):
            return
        if self.mode != "hermes":
            self.show(
                "idle",
                "Start Auto needs Hermes",
                "Choose the Hermes tab for hands-free chat.",
            )
            return
        if not self.speech or self.muted():
            self.show("error", "Choose a voice", "Select a voice and unmute the speakers before starting Auto.")
            return
        self.auto = True
        self.auto_started = time.monotonic()
        self.listen_next()

    def stop_auto(self, reason="Auto stopped", detail="The mic is off. Start Auto again or hold to talk."):
        if not self.auto:
            return
        self.auto = False
        writing = self.writing
        self.hush()
        if self.auto_handle is not None:
            self.root.after_cancel(self.auto_handle)
            self.auto_handle = None
        # Keep the loaded model, unless it is busy with an answer nobody wants any more.
        model = None if writing else self.hermes.process
        processes.kill_all(keep=(model, self.speech_engine.speaker.process))
        self.mic_level = 0.0
        self.source = self.words = ""
        self.wav = b""
        self.show("idle", reason, detail)

    def on_blur(self):
        self.held = False  # The end of a held key goes to the other window, or to a menu.
        if self.auto:
            self.stop_auto("Auto paused", f"{SCREEN_NAME} lost focus. The mic is off.")
        else:
            self.release()

    def listen_next(self):
        self.auto_handle = None
        if not self.auto:
            return
        if self.root.focus_displayof() is None:
            self.stop_auto("Auto paused", f"Select {SCREEN_NAME} to start again.")
            return
        if time.monotonic() - self.auto_started >= AUTO_SESSION_SECONDS:
            self.stop_auto("Session complete", "Five minutes elapsed. Start Auto again to continue.")
            return
        if self.muted():
            self.stop_auto("Speakers muted", "Unmute the output before you restart Auto.")
            return
        device, message = self.mic_status()
        if message:
            self.stop_auto("Check the microphone", message)
            return
        self.turn += 1
        self.source, self.words, self.wav = "auto", "", b""
        self.show("hearing", "Getting ready", "")
        try:
            detector = self.speech_engine.start_detector()
        except OSError:
            self.stop_auto("Audio unavailable", "Check audio and try again.")
            return

        def ready():
            if not select.select([detector.stdout], [], [], 8)[0] or detector.stdout.read(1) != b"R":
                raise RuntimeError("the speech detector did not start")
            return detector, device

        self.work("armed", ready)

    def start_capture(self, detector, device):
        if not self.auto or self.muted() or self.mic_status() != (device, ""):
            self.stop_auto("Check audio", "The audio device changed. Start Auto again.")
            return
        try:
            recorder = processes.start([*audio.CAPTURE, "--device=" + device], stdout=sp.PIPE, bufsize=0)
        except OSError:
            self.stop_auto("Mic unavailable", "Check the input in Audio Settings.")
            return
        self.mic, self.started = recorder, time.monotonic()
        self.show("recording", "I’m listening.", "")
        self.work("segment", lambda: self._listen(recorder, detector))

    def _listen(self, recorder, detector):
        """Records until the speaker pauses. Returns (outcome, samples)."""
        heard, frame, first = bytearray(), bytearray(), None
        start = time.monotonic()
        try:
            while not processes.closing.is_set():
                if time.monotonic() - start >= AUTO_TURN_SECONDS:
                    return "timeout", None
                if not select.select([recorder.stdout], [], [], 0.3)[0]:
                    continue
                piece = os.read(recorder.stdout.fileno(), 1024 - len(frame))
                if not piece:
                    raise RuntimeError("the microphone stopped")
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
                if mark == b"V" and first is None:
                    first = max(0, len(heard) - 25600)  # Keep 0.8 s before the first word.
                if first is not None and len(heard) - first > 13 * audio.RATE * 2:
                    return "long", None
                if mark == b"E":
                    return "speech", bytes(heard[first or 0 :])
            raise RuntimeError("closing")
        finally:
            self.mic_level = 0.0
            for process in (recorder, detector):
                if process.poll() is None:
                    process.kill()
                process.wait()
                processes.children.discard(process)
                if process.stdin:
                    process.stdin.close()
                process.stdout.close()

    def auto_event(self, key, data):
        """Handles a result during Auto. False means pump() should treat it as usual."""
        if key == "armed":
            self.start_capture(*data)
        elif key == "segment":
            outcome, pcm = data
            if outcome == "timeout":
                self.stop_auto("Auto paused", "No complete question in 20 seconds. The mic is off.")
            elif outcome == "long":
                self.stop_auto("Try a shorter question", "That turn was too long. Nothing was sent.")
            else:
                self.show("hearing", "Transcribing", "")
                self.work("heard", lambda: self.speech_engine.hear(pcm))
        elif key == "heard":
            text = " ".join(data.split())
            if re.search(STOP_WORDS, re.sub("[^a-z ]", "", text.lower())):
                self.stop_auto()
            elif not audio.valid_words(text) or len(text) > MAX_QUESTION:
                self.stop_auto("No clear question", "Nothing was sent. Try again or use push-to-talk.")
            else:
                self.words = text
                self.show("review", "You asked", text)
                self.ask()
        elif key == "played":
            self.show("done", "Hermes", self.response)
            self.auto_handle = self.root.after(650, self.listen_next)
        elif key == "fail" and data == "note":
            self.stop_auto("The note was not saved", f"Check the vault folder: {self.vault_name()}")
        elif key == "fail":
            self.stop_auto("Auto paused", "Check audio or try again with push-to-talk.")
        else:
            return False
        return True

"""The sound test, the microphone test and the way to the first question. Nothing here reaches a model.

It starts by itself the first time Orbit opens, and from the settings after that.
"""

import textwrap
import time

from .. import SCREEN_NAME, audio, processes
from ..config import start_file
from .common import RESTING
from .words import Moment

SOUND, MICROPHONE, QUESTION = range(3)  # The steps.
HEARD_ME = f"{SCREEN_NAME} is ready."
READ_THIS = "“What is the capital of China?”"
OTHER_OUTPUT = "Choose another output in the sound settings of your device."


class AudioCheck:
    def is_new(self):
        """Whether nobody has used Orbit here yet: there is no config file and no conversation."""
        file = self.config.file
        return bool(file) and not file.exists() and not self.transcript.path.exists()

    def audio_check(self, first=False):
        if self.auto or self.checking or self.state not in RESTING:
            return
        self.saved_view = (self.state, *self.view, self.words, self.wav, self.source)
        self.checking, self.first = True, first
        self.words, self.wav, self.source = "", b"", "check"
        self.check_speakers()

    def not_new(self):
        """Keeps in mind that Orbit has been used, also when the chat is cleared or was never saved."""
        if self.config.file:
            try:
                start_file(self.config.file)
            except OSError as error:
                processes.note(f"config file not started: {error}")

    def end_check(self):
        """Back to what was on screen before. It does not start by itself again."""
        self.hush()  # Also the test sentence, or the microphone could open while it is still heard.
        self.release()
        self.checking = False
        state, title, body, self.words, self.wav, self.source = self.saved_view
        self.saved_view = None
        self.not_new()
        self.get_ready()
        self.show(state, title, body)

    def leave_check(self):
        first = self.first
        self.end_check()
        if not first:
            self.open_settings(title="Test sound and microphone")

    def check_speakers(self):
        self.step = SOUND
        if self.muted():
            advice = "Unmute them in the sound settings of your device.\nThen play the test again."
            self.show("error", "The speakers are muted", advice)
            return
        hello = f"Hello, I’m {SCREEN_NAME}" if self.first else "Let’s test the sound"
        self.show("talking", hello, f"First a short test. I say: “{HEARD_ME}”")
        name = self.voice_name
        self.work("test_voice", lambda: self.speech_engine.voice(HEARD_ME, name))

    def check_event(self, key, data):
        """What the sound test brings. Returns whether that was all there is to do."""
        if key == "test_voice":
            self.levels, self.voice_start = audio.envelope(data), time.monotonic()
            self.show("playing", *self.view)
            self.player = audio.Player()
            self.player.add(data)
            self.player.finish()
            self.work("test_played", self.player.run)
        elif key == "test_played":
            advice = f"I said: “{HEARD_ME}” If you heard nothing, turn up the volume,\nor choose another output in the "
            self.show("idle", "Did you hear me?", advice + "sound settings of your device.")
        elif key == "fail" and data in ("test_voice", "test_played"):
            self.show("error", "The sound test did not work", OTHER_OUTPUT)
        else:
            return False
        return True

    def check_microphone(self):
        self.step = MICROPHONE
        self.show("idle", "Let’s test the microphone", "")

    def check_heard(self, words):
        self.step = QUESTION
        self.get_ready()  # Not earlier: until here, the voice and the recogniser were loading.
        self.show("idle", "It works. I heard you say:", words)

    def check_action(self):
        """The main button."""
        if self.step == MICROPHONE:
            self.record()
        elif self.step == QUESTION:
            self.end_check()
            self.clear()
            self.action()
        elif self.state == "error":
            self.check_speakers()
        else:
            self.check_microphone()

    def check_secondary(self):
        if self.step == SOUND and self.state == "error":
            self.check_microphone()
        elif self.step == SOUND:
            self.check_speakers()
        else:
            self.check_microphone()

    def check_buttons(self):
        """The texts of the main button and of the other one."""
        if self.state == "recording":
            return ("Let go when done",)
        if self.state not in RESTING:
            return ()
        if self.step == SOUND:
            return ("Play it again", "Go on") if self.state == "error" else ("Yes, go on", "Play it again")
        if self.step == MICROPHONE:
            return ("Hold to talk",)
        talks = self.mode == "hermes" and self.speech and not self.push_to_talk
        return "Start talking" if talks else "Hold to talk", "Test again"

    def check_moment(self):
        (title, body), key, step = self.view, self.keys["A"], self.step
        if self.state == "recording":
            if self.mic_state() == "starting":
                return Moment(
                    "One moment",
                    lead="The microphone is starting. Then read this out loud:",
                    quote=READ_THIS,
                    step=step,
                )
            return Moment(
                "I’m listening", lead=f"Read this out loud, then let go of {key}:", quote=READ_THIS, step=step
            )
        if self.state == "hearing":
            return Moment("One moment", text="I’m turning your words into text.", step=step)
        if self.state == "idle" and step == MICROPHONE:
            return Moment(title, lead=f"Hold {key}, read this out loud, then let go:", quote=READ_THIS, step=step)
        if step == QUESTION:
            text = "That was only a test, so I won’t answer it.\nNow ask me something you want to know."
            return Moment(title, quote=f"“{textwrap.shorten(body, 80, placeholder=' …')}”", text=text, step=step)
        return Moment(title, text=body, step=step)

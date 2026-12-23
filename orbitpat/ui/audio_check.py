"""The sound test, the microphone test and the way to the first question. Nothing here reaches a model.

It starts by itself the first time Orbit opens, and from the settings after that.
"""

import textwrap
import time

from .. import SCREEN_NAME, audio, processes
from ..config import start_file
from ..lines import LINES, STEPS
from .common import RESTING
from .words import STEPS as SHOWN
from .words import Moment

SOUND, MICROPHONE, PERSONALITY, QUESTION = range(4)  # The steps. PERSONALITY only at the first start.
HEARD_YOU = "It works. I heard you say:"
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
        if self.first and self.hermes.personality != self.config.personality:
            # Only a choice that was made is written down. After show(), which would take a failure's message away.
            self.keep("personality", self.hermes.personality)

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
        self.step = PERSONALITY if self.first else QUESTION
        self.get_ready()  # Not earlier: until here, the voice and the recogniser were loading.
        self.show("idle", "How should I talk with you?" if self.first else HEARD_YOU, words)

    def check_action(self):
        """The main button."""
        if self.step == MICROPHONE:
            self.record()
        elif self.step == PERSONALITY:
            self.step = QUESTION
            self.show("idle", HEARD_YOU, self.view[1])
        elif self.step == QUESTION:
            self.end_check()
            self.clear()
            self.action()
        elif self.state == "error":
            self.check_speakers()
        else:
            self.check_microphone()

    def check_secondary(self):
        if self.step == PERSONALITY:
            self.choose_personality((STEPS.index(self.hermes.personality) + 1) % len(STEPS))
        elif self.step == SOUND and self.state == "error":
            self.check_microphone()
        elif self.step == SOUND:
            self.check_speakers()
        else:
            self.check_microphone()

    def choose_personality(self, stop):
        """By the button, or by a press or a tap on a stop of the track."""
        self.hermes.personality = STEPS[stop]
        self.refresh()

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
        if self.step == PERSONALITY:
            return "Go on", "Change"
        talks = self.mode == "hermes" and self.speech and not self.push_to_talk
        return "Start talking" if talks else "Hold to talk", "Test again"

    def check_moment(self):
        (title, body), key = self.view, self.keys["A"]
        # The sound test from Settings has no step to choose the personality in.
        names = SHOWN if self.first else tuple(name for i, name in enumerate(SHOWN) if i != PERSONALITY)
        step = names.index(SHOWN[self.step])
        shown = dict(step=step, steps=names)
        if self.state == "recording":
            if self.mic_state() == "starting":
                return Moment(
                    "One moment",
                    lead="The microphone is starting. Then read this out loud:",
                    quote=READ_THIS,
                    **shown,
                )
            return Moment("I’m listening", lead=f"Read this out loud, then let go of {key}:", quote=READ_THIS, **shown)
        if self.state == "hearing":
            return Moment("One moment", text="I’m turning your words into text.", **shown)
        if self.state == "idle" and self.step == MICROPHONE:
            return Moment(title, lead=f"Hold {key}, read this out loud, then let go:", quote=READ_THIS, **shown)
        if self.step == PERSONALITY:
            chosen = STEPS.index(self.hermes.personality)
            return Moment(
                title,
                lead="I heard you. Ask me “How are you?” and I’ll say:",
                quote=f"“{LINES['how are you'][chosen]}”",
                choices=tuple(name.title() for name in STEPS),
                chosen=chosen,
                **shown,
            )
        if self.step == QUESTION:
            text = "That was only a test, so I won’t answer it.\nNow ask me something you want to know."
            return Moment(title, quote=f"“{textwrap.shorten(body, 80, placeholder=' …')}”", text=text, **shown)
        return Moment(title, text=body, **shown)

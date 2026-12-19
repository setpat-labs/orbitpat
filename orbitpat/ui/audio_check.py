"""The audio check, which never reaches a model."""

from .. import SCREEN_NAME
from .common import RESTING


class AudioCheck:
    def audio_check(self):
        if self.auto or (self.state not in RESTING and not self.checking):
            return
        self.hush()  # Also the test sentence, or the microphone could open while it is still heard.
        if self.checking:
            self.release()
            self.checking = False
            state, title, body, self.words, self.wav, self.source = self.saved_view
            self.saved_view = None
            self.show(state, title, body)
            return
        self.saved_view = (self.state, *self.view, self.words, self.wav, self.source)
        self.checking = True
        self.words, self.wav, self.source = "", b"", "check"
        advice = (
            f"Choose Play test to hear {SCREEN_NAME}. Then hold the button and say\n“What is the capital of China?” "
            "It is only a test, so I won’t answer it."
        )
        self.show("idle", "Let’s test the sound", self.mic_status()[1] or advice)

    def check_speakers(self):
        if self.state not in ("idle", "error"):
            return
        if self.muted():
            advice = (
                "They are muted or missing. Choose and unmute them in the sound settings of your device, "
                "then choose Play test again."
            )
            self.show("error", "Check the speakers", advice)
            return
        phrase, name = f"{SCREEN_NAME} is ready.", self.voice_name
        self.show("talking", "Listen", f"I say: “{phrase}”")
        self.work("test_voice", lambda: self.speech_engine.voice(phrase, name))

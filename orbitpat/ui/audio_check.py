"""The audio check, which never reaches a model."""

from .. import SCREEN_NAME
from .common import RESTING


class AudioCheck:
    def audio_check(self):
        if self.auto or self.state not in RESTING:
            return
        self.turn += 1
        if self.checking:
            self.checking = False
            state, title, body, self.words, self.wav, self.source = self.saved_view
            self.saved_view = None
            self.show(state, title, body)
            return
        self.saved_view = (self.state, *self.view, self.words, self.wav, self.source)
        self.checking = True
        self.words, self.wav, self.source = "", b"", "check"
        advice = (
            f"Choose Play test to hear {SCREEN_NAME}. Then hold the mic button and say “What is the capital of China?” "
            "No model gets these words."
        )
        self.show("idle", "Check audio", self.mic_status()[1] or advice)

    def check_speakers(self):
        if self.state not in ("idle", "error"):
            return
        if self.muted():
            advice = (
                "The output is muted or unavailable. Select and unmute the speakers in Audio Settings, "
                "then choose Play test again."
            )
            self.show("error", "Check the speakers", advice)
            return
        phrase, name = f"{SCREEN_NAME} is ready.", self.voice_name
        self.show("talking", "Preparing the test", f"The microphone stays off. Listen for “{phrase}”")
        self.work("test_voice", lambda: self.speech_engine.voice(phrase, name))

    def show_check(self):
        self.text(self.badge, "Audio check")
        if self.state in ("idle", "error"):
            self.text(self.status, "Audio check")
            self.dock("Hold to test mic", "Play test")
            self.advise("Speakers muted  •  Unmute to hear the test" if self.muted() else "")

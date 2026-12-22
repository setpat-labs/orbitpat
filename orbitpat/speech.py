"""Speech to text (Silero VAD, Whisper or Parakeet) and text to speech (Piper voices), all sandboxed.

Both directions run through sherpa-onnx. The Piper program itself is not used.
"""

import base64
import subprocess as sp
import threading
from functools import partial
from pathlib import Path

from . import processes, sandbox
from .config import PARAKEET_MEMORY_GB, VOICES, native_access, setup_runtime
from .warm import WarmModel

# Both voices are recognised reliably with these words. Check that again before changing them.
HERMES_SAMPLES = ("Our spaceship is called Apollo. What is its name?", "What did we call our spaceship?")
MOON_SAMPLE = "How many moons orbit the planet Mars?"
WORKERS = Path(__file__).resolve().parent / "workers"
# The C library overwrites memory when the recogniser gives it back, so no copy of a recording waits there.
WIPE = {"MALLOC_PERTURB_": "85"}
HEAR_SECONDS = 45  # For one recording, from sending it to the text.
UNLOAD_AFTER = 300  # Seconds without use until the voice or the recogniser leaves memory.


class Voice(WarmModel):
    shares_memory = True


class Recogniser(WarmModel):
    shares_memory = True


NAMES = {"whisper": "Whisper base.en", "parakeet": "Parakeet"}
# Times in a row the chosen recogniser may fail, while loading or on a recording, before Whisper takes over
# until the restart. Each failed try costs its loading time, so there are few.
MOST_MISSES = 3


class Speech:
    def __init__(self, config):
        self.config = config
        self.misses = 0
        self.answered = None  # The recogniser that last did the work: a recording, or stepping in for a failure.
        self.speaker = Voice(UNLOAD_AFTER, data_dir=config.data_dir, setup="speech")
        self.listener = Recogniser(UNLOAD_AFTER, data_dir=config.data_dir, setup="speech")
        self.recording = object()

    def stop(self):
        self.speaker.stop()
        self.listener.stop()

    def _command(self, *paths, environment=None):
        venv, python = setup_runtime(self.config.speech_dir, "speech")
        box = sandbox.command([venv, WORKERS, *paths], threads=self.config.threads, environment=environment)
        return [*box, str(venv.resolve() / python.relative_to(venv))]

    def transcriber(self):
        """Bind the work to this recording before it is handed to another thread."""
        recording = self.recording
        return partial(self.hear, wanted=lambda: self.recording is recording)

    def cancel_hearing(self):
        """Cancel queued work first, then interrupt an active request. An idle recogniser stays loaded."""
        self.recording = object()
        if self.listener.answering and (process := self.listener.process):
            process.kill()

    def hear(self, pcm=b"", *, wanted=lambda: True):
        """Text of 16 kHz mono samples, or an empty string when nobody spoke.

        The recogniser stays loaded. Without any samples, this only loads it.
        """
        if pcm and len(pcm) < 9600:
            raise ValueError("recording too short")
        name, folder = self.hearing()
        try:
            text = self._recognise(name, folder, pcm, wanted)
        except (RuntimeError, OSError) as error:
            if name == "whisper" or processes.closing.is_set() or not wanted():
                raise
            # The chosen recogniser is damaged, was ended for memory, or hangs. The question is not lost.
            self.misses += 1
            processes.note(f"recogniser: {name} failed ({type(error).__name__}: {error}), using whisper")
            name, text = "whisper", self._recognise("whisper", self.config.whisper_dir, pcm, wanted)
            self.answered = name
        else:
            if pcm and name != "whisper":
                self.misses = 0  # It recognised a real recording. Loading alone proves nothing.
            if pcm or not self.misses:  # After a failure, loading again is not yet doing the work.
                self.answered = name
        return text

    def hearing(self):
        """(name, folder) of the recogniser that the next question goes to."""
        if self.misses >= MOST_MISSES:
            return "whisper", self.config.whisper_dir
        return self.config.hearing()

    def hears_with(self):
        """The recogniser that did the work last, for the Menu and the measurement, or the one that will.

        Says so when it is not the chosen one, and how to get the better one.
        """
        name, chosen = self.answered or self.hearing()[0], self.config.recogniser
        if self.config.little_memory:
            return f"{NAMES[name]} (Parakeet needs {PARAKEET_MEMORY_GB} GB of memory)"
        if name == chosen:
            return NAMES[name]
        return f"{NAMES[name]} ({'Parakeet did not work' if self.misses else 'run ./install.sh for Parakeet'})"

    def _recognise(self, name, folder, pcm, wanted):
        command = lambda: self._hear_command(name, folder.resolve())  # noqa: E731
        reply = self.listener.request(name, command, {"bytes": len(pcm)}, HEAR_SECONDS, data=pcm, wanted=wanted)
        return reply["answer"].strip()

    def _hear_command(self, name, folder):
        processes.note(f"recogniser: starting {name}")
        vad = self.config.vad_model.resolve()
        return self._command(folder, vad, environment=WIPE) + [str(WORKERS / "asr.py"), name, str(folder), str(vad)]

    def get_ready(self):
        """Loads the recogniser while the user is still speaking. Returns at once."""
        hear = self.transcriber()

        def load():
            try:
                hear()
            except Exception as error:  # The question itself will report what is wrong.
                processes.note(f"recogniser not loaded: {type(error).__name__}: {error}")

        threading.Thread(target=load, daemon=True).start()

    def voice(self, text, name):
        """WAV bytes of `text` in the given voice, which stays loaded. Without any words, only loads it."""
        reply = self.speaker.request(name, lambda: self._voice_command(name), {"text": text}, 45)
        return base64.b64decode(reply["answer"])

    def _voice_command(self, name):
        folder = self.config.voice_dir(name).resolve()
        model = folder / (VOICES[name][0] + ".onnx")
        espeak = self.config.espeak_dir.resolve()
        return self._command(folder, espeak) + [str(WORKERS / "tts.py"), str(model), str(espeak)]

    def start_detector(self, *, _adopt=None):
        """A process that reads samples and reports when the speaker has paused."""
        self.get_ready()
        with native_access(self.config.data_dir, setup="speech"):
            vad = self.config.vad_model.resolve()
            cmd = self._command(vad) + ["-u", str(WORKERS / "endpoint.py"), str(vad)]
            return processes.start(cmd, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0, _adopt=_adopt)

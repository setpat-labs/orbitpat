"""Speech to text (Silero VAD, Whisper) and text to speech (Piper voices), all sandboxed.

Both directions run through sherpa-onnx. The Piper program itself is not used.
"""

import base64
import subprocess as sp
import threading
from pathlib import Path

from . import processes, sandbox
from .config import VOICES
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


class Speech:
    def __init__(self, config):
        self.config = config
        self.speaker = Voice(UNLOAD_AFTER)
        self.listener = Recogniser(UNLOAD_AFTER)

    def stop(self):
        self.speaker.stop()
        self.listener.stop()

    def _command(self, *paths, environment=None):
        venv = self.config.data_dir / "speech"
        box = sandbox.command([venv, WORKERS, *paths], threads=self.config.threads, environment=environment)
        return [*box, str(venv.resolve() / "bin/python")]

    def hear(self, pcm=b""):
        """Text of 16 kHz mono samples, or an empty string when nobody spoke.

        The recogniser stays loaded. Without any samples, this only loads it.
        """
        if pcm and len(pcm) < 9600:
            raise ValueError("recording too short")
        reply = self.listener.request("whisper", self._hear_command, {"bytes": len(pcm)}, HEAR_SECONDS, data=pcm)
        return reply["answer"].strip()

    def _hear_command(self):
        whisper, vad = self.config.whisper_dir.resolve(), self.config.vad_model.resolve()
        return self._command(whisper, vad, environment=WIPE) + [str(WORKERS / "asr.py"), str(whisper), str(vad)]

    def get_ready(self):
        """Loads the recogniser while the user is still speaking. Returns at once."""

        def load():
            try:
                self.hear()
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

    def start_detector(self):
        """A process that reads samples and reports when the speaker has paused."""
        self.get_ready()
        vad = self.config.vad_model.resolve()
        cmd = self._command(vad) + ["-u", str(WORKERS / "endpoint.py"), str(vad)]
        return processes.start(cmd, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)

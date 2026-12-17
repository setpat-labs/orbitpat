"""Speech to text (Silero VAD, Whisper) and text to speech (Piper voices), all sandboxed.

Both directions run through sherpa-onnx. The Piper program itself is not used.
"""

import base64
import subprocess as sp
from pathlib import Path

from . import processes, sandbox
from .config import VOICES
from .warm import WarmModel

# Both voices are recognised reliably with these words. Check that again before changing them.
HERMES_SAMPLES = ("Our spaceship is called Apollo. What is its name?", "What did we call our spaceship?")
MOON_SAMPLE = "How many moons orbit the planet Mars?"
WORKERS = Path(__file__).resolve().parent / "workers"
UNLOAD_AFTER = 300  # Seconds without a sentence until the voice leaves memory.


class Voice(WarmModel):
    shares_memory = True


class Speech:
    def __init__(self, config):
        self.config = config
        self.speaker = Voice(UNLOAD_AFTER)

    def stop(self):
        self.speaker.stop()

    def _command(self, *paths):
        venv = self.config.data_dir / "speech"
        box = sandbox.command([venv, WORKERS, *paths], threads=self.config.threads)
        return [*box, str(venv.resolve() / "bin/python")]

    def hear(self, pcm):
        """Text of 16 kHz mono samples, or an empty string when nobody spoke."""
        if len(pcm) < 9600:
            raise ValueError("recording too short")
        whisper, vad = self.config.whisper_dir.resolve(), self.config.vad_model.resolve()
        cmd = self._command(whisper, vad) + [str(WORKERS / "asr.py"), str(whisper), str(vad)]
        return processes.run(cmd, pcm).decode().strip()

    def voice(self, text, name):
        """WAV bytes of `text` in the given voice, which stays loaded. Without any words, only loads it."""
        reply = self.speaker.request(name, lambda: self._voice_command(name), {"text": text}, 45)
        wav = base64.b64decode(reply["answer"])
        if text and not wav:
            raise RuntimeError("nothing to say")
        return wav

    def _voice_command(self, name):
        folder = self.config.voice_dir(name).resolve()
        model = folder / (VOICES[name][0] + ".onnx")
        espeak = self.config.espeak_dir.resolve()
        return self._command(folder, espeak) + [str(WORKERS / "tts.py"), str(model), str(espeak)]

    def start_detector(self):
        """A process that reads samples and reports when the speaker has paused."""
        vad = self.config.vad_model.resolve()
        cmd = self._command(vad) + ["-u", str(WORKERS / "endpoint.py"), str(vad)]
        return processes.start(cmd, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)

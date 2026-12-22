"""Microphone and speakers through PulseAudio/PipeWire, and small WAV helpers."""

import array
import io
import os
import queue
import re
import subprocess as sp
import threading
import wave

from .processes import children, closing, run, start

RATE = 16000
FRAMES = 30  # Steps of envelope() per second.
LONGEST_CLIP = 65  # Seconds. A player that needs longer for one is stuck.
CAPTURE = ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=60"]
NOISE_CAPTIONS = {
    "blankaudio", "silence", "noaudio", "inaudible", "nospeech",
    "backgroundnoise", "muffledspeaking", "muffledconversation",
}  # fmt: skip


def _pactl(*args, timeout):
    env = dict(os.environ, LC_ALL="C")
    return sp.check_output(["pactl", *args], env=env, timeout=timeout, stderr=sp.DEVNULL).decode().strip()


def mic_status():
    """(device, "") when the default microphone is usable, else (None, what to do)."""
    try:
        name = _pactl("get-default-source", timeout=0.7)
        if not name or name.endswith(".monitor"):
            return None, "Select a microphone in Audio Settings."
        if _pactl("get-source-mute", name, timeout=0.7).endswith("yes"):
            return None, "Unmute the microphone in Audio Settings."
        return name, ""
    except (OSError, sp.SubprocessError):
        return None, "Check the default input in Audio Settings."


def mic_trouble(message):
    """What to show for a message of mic_status(): a title, and what to do."""
    if message.startswith("Unmute"):
        return "The microphone is muted", "Unmute it in the sound settings of your device.\nThen try again here."
    advice = "Open the sound settings of your device and\nchoose a microphone. Then try again here."
    return "I can’t find a microphone", advice


def muted():
    try:
        return "yes" in _pactl("get-sink-mute", "@DEFAULT_SINK@", timeout=1)
    except (OSError, sp.SubprocessError):
        return True


def _open(wav):
    """The command that plays this clip, and its samples."""
    with wave.open(io.BytesIO(wav), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected 16-bit mono speech")
        cmd = ["paplay", "--raw", "--format=s16le", "--channels=1", f"--rate={w.getframerate()}"]
        return cmd, w.readframes(w.getnframes())


def join(wavs):
    """One clip of several from the same voice."""
    out = io.BytesIO()
    with wave.open(out, "wb") as joined:
        for i, wav in enumerate(wavs):
            with wave.open(io.BytesIO(wav), "rb") as w:
                if i == 0:
                    joined.setparams(w.getparams())
                joined.writeframes(w.readframes(w.getnframes()))
    return out.getvalue()


class Player:
    """Plays clips in order while more are being made, all in one stream: no gaps and no overlaps."""

    def __init__(self):
        self.clips = queue.Queue()
        self.process = None
        self.stopped = False
        self.allowed = lambda: True

    def add(self, wav):
        self.clips.put(wav)

    def finish(self):
        """No more clips will come."""
        self.clips.put(None)

    def stop(self):
        """Silence at once. run() then raises an error."""
        self.stopped = True
        self.finish()
        if self.process:
            self.process.kill()

    def run(self):
        """Returns when every clip has been heard."""
        try:
            while (wav := self.clips.get()) is not None:
                cmd, samples = _open(wav)
                if self.process is None:
                    # A small buffer, so that a short first sentence does not wait for the next one.
                    start(
                        [*cmd, "--latency-msec=200"], stdin=sp.PIPE,
                        _adopt=lambda process: setattr(self, "process", process),
                    )
                if self.stopped or closing.is_set():
                    raise RuntimeError("stopped")
                self._limited(lambda pipe, samples=samples: self._write(pipe, samples))
            if self.process:
                self._limited(lambda pipe: (pipe.close(), self.process.wait()))
            if self.stopped or self.process is None or self.process.returncode:
                raise RuntimeError("the sound stopped")
        finally:
            self._close()

    def _write(self, pipe, samples):
        # The pipe can queue audio independently of synthesis and the UI.
        if self.stopped or not self.allowed():
            raise RuntimeError("stopped")
        pipe.write(samples)
        pipe.flush()

    def _limited(self, action):
        """Ends a player that is stuck, so that the window does not wait for it forever."""
        limit = threading.Timer(LONGEST_CLIP, self.process.kill)
        limit.daemon = True
        limit.start()
        try:
            action(self.process.stdin)
        finally:
            limit.cancel()

    def _close(self):
        process = self.process
        if process is None:
            return
        if process.poll() is None:
            process.kill()
        process.wait()
        children.discard(process)
        try:
            process.stdin.close()
        except OSError:
            pass  # Samples that a stopped player did not take.


def to_pcm(wav):
    """WAV bytes to the 16 kHz mono samples the speech models expect."""
    cmd = ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-"]
    return run(cmd, wav)


def envelope(wav):
    """Loudness per 1/30 s, from 0 to 1, for the speaking animation."""
    with wave.open(io.BytesIO(wav), "rb") as f:
        rate = f.getframerate()
        raw = array.array("h", f.readframes(f.getnframes()))
    step = round(rate / FRAMES)

    def energy(block):
        return min(1.0, (sum(float(v) * v for v in block) / max(1, len(block))) ** 0.5 / 5000) ** 0.68

    return [energy(raw[i : i + step]) for i in range(0, len(raw), step)]


def valid_words(words):
    """Reject captions for noise or silence. Keep real questions with punctuation."""
    clean = re.sub(r"\[[^\]]*\]|\([^)]*\)|<[^>]*>", " ", words)
    return bool(re.search(r"[a-zA-Z0-9]", clean)) and re.sub("[^a-z]", "", clean.lower()) not in NOISE_CAPTIONS

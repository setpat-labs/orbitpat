"""Microphone and speakers through PulseAudio/PipeWire, and small WAV helpers."""

import array
import io
import os
import re
import subprocess as sp
import wave

from .processes import run

RATE = 16000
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


def muted():
    try:
        return "yes" in _pactl("get-sink-mute", "@DEFAULT_SINK@", timeout=1)
    except (OSError, sp.SubprocessError):
        return True


def play(wav):
    with wave.open(io.BytesIO(wav), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected 16-bit mono speech")
        cmd = ["paplay", "--raw", "--format=s16le", "--channels=1", f"--rate={w.getframerate()}"]
        run(cmd, w.readframes(w.getnframes()), 65)


def to_pcm(wav):
    """WAV bytes to the 16 kHz mono samples the speech models expect."""
    cmd = ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-"]
    return run(cmd, wav)


def envelope(wav):
    """Loudness per 1/30 s, from 0 to 1, for the speaking animation."""
    with wave.open(io.BytesIO(wav), "rb") as f:
        rate = f.getframerate()
        raw = array.array("h", f.readframes(f.getnframes()))
    step = round(rate / 30)

    def energy(block):
        return min(1.0, (sum(float(v) * v for v in block) / max(1, len(block))) ** 0.5 / 5000) ** 0.68

    return [energy(raw[i : i + step]) for i in range(0, len(raw), step)]


def valid_words(words):
    """Reject captions for noise or silence. Keep real questions with punctuation."""
    clean = re.sub(r"\[[^\]]*\]|\([^)]*\)|<[^>]*>", " ", words)
    return bool(re.search(r"[a-zA-Z0-9]", clean)) and re.sub("[^a-z]", "", clean.lower()) not in NOISE_CAPTIONS

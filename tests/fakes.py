"""Stand-ins for the sound system, shared by the tests."""

import io
import os
import subprocess as sp
import sys
import wave
from pathlib import Path
from unittest import mock

from orbitpat import processes, ui

# Writes down what it plays. It ends with its input, or when it is killed.
PAPLAY = """#!{python}
import os, sys
with open({folder!r} + "/" + str(os.getpid()) + ".sound", "ab", buffering=0) as sound:
    while block := os.read(0, 65536):
        sound.write(block)
"""


def fake_paplay(test, folder):
    """Puts a `paplay` in front of the real one. Returns a function that gives the samples of each call to it."""
    _program(test, folder, "paplay", PAPLAY)
    return lambda: [sound.read_bytes() for sound in Path(folder).glob("*.sound")]


# A microphone that does what the file "mic" says: "speech" is a moment of silence, a second of sound, and
# silence again,
# "held speech" keeps sending sound after the initial silence,
# "noise" is sound without end, "gone" is a device that has disappeared, "stalled" is one that sends nothing,
# "late" is one that needs a second for its first sample.
# Anything else is silence.
PAREC = """#!{python}
import os, sys, time
loud, quiet, spoken, started = bytes([0, 40]) * 512, bytes(1024), 0, False
while True:
    with open({folder!r} + "/mic") as file:
        mode = file.read()
    if mode == "gone":
        sys.exit(1)
    if mode == "late" and not started:
        time.sleep(1)
    started = True
    if mode == "stalled":
        time.sleep(0.01)
        continue
    spoken = spoken + 1 if mode in ("speech", "held speech") else 0
    audible = mode == "noise" or (spoken > 100 and (mode == "held speech" or spoken <= 130))
    os.write(1, loud if audible else quiet)
    time.sleep(0.001)
"""
# Speaks the language of workers/endpoint.py: sound is speech, and three silent blocks after it are a pause.
DETECTOR = """import os, sys
os.write(1, b"R")
spoke = quiet = 0
while len(block := sys.stdin.buffer.read(1024)) == 1024:
    loud = any(block)
    spoke, quiet = spoke or loud, 0 if loud else quiet + 1
    if spoke and quiet == 3:
        os.write(1, b"E")
        break
    os.write(1, b"V" if loud else b".")
"""


def _program(test, folder, name, text):
    program = Path(folder) / name
    program.write_text(text.format(python=sys.executable, folder=str(folder)))
    program.chmod(0o755)
    path = mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"})
    path.start()
    test.addCleanup(path.stop)


def fake_mic(test, folder, app):
    """A `parec` and a speech detector for a conversation. Returns a function that sets what the microphone hears."""
    mode = Path(folder) / "mic"
    mode.write_text("silence")
    _program(test, folder, "parec", PAREC)
    command = [sys.executable, "-u", "-c", DETECTOR]
    app.speech_engine.start_detector = lambda **options: processes.start(
        command, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0, **options
    )
    return mode.write_text


def open_window(settings):
    """The window as on a computer with a keyboard, a microphone and no gamepad, whatever this machine has."""
    with mock.patch("orbitpat.ui.app.names", return_value={"A": "Enter", "B": "Esc"}):
        app = ui.App(settings)
    app.muted = lambda: False
    app.mic_status = lambda: ("microphone", "")
    return app


def clip(samples):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(samples)
    return out.getvalue()

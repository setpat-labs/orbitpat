"""Stand-ins for the sound system, shared by the tests."""

import io
import os
import sys
import wave
from pathlib import Path
from unittest import mock

# Writes down what it plays. It ends with its input, or when it is killed.
PAPLAY = """#!{python}
import os, sys
with open({folder!r} + "/" + str(os.getpid()) + ".sound", "ab", buffering=0) as sound:
    while block := os.read(0, 65536):
        sound.write(block)
"""


def fake_paplay(test, folder):
    """Puts a `paplay` in front of the real one. Returns a function that gives the samples of each call to it."""
    program = Path(folder) / "paplay"
    program.write_text(PAPLAY.format(python=sys.executable, folder=str(folder)))
    program.chmod(0o755)
    path = mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"})
    path.start()
    test.addCleanup(path.stop)
    return lambda: [sound.read_bytes() for sound in Path(folder).glob("*.sound")]


def clip(samples):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(samples)
    return out.getvalue()

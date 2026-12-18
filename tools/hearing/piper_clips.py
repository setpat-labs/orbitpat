"""Speaks every test sentence with the installed voices. Run on the device, with the app's settings.

    PYTHONPATH=<checkout> python3 tools/hearing/piper_clips.py <output folder> [more Piper voices]

More voices, such as en_GB-cori-medium, must lie in the data folder under voices/, each with its
.onnx and .onnx.json. They are for the measurement only.
"""

import sys
from pathlib import Path

from orbitpat import config
from orbitpat.speech import Speech


def read(name):
    return (Path(__file__).parent / name).read_text(encoding="utf-8").splitlines()


out = Path(sys.argv[1])
for name in sys.argv[2:]:
    config.VOICES[name.split("-")[1]] = (name, "")
settings = config.load()
speech = Speech(settings)
try:
    # extra.txt goes on where sentences.txt ends, so the numbers of the sentences never change.
    lines = [line for name in ("sentences.txt", "extra.txt") for line in read(name)]
    for voice in settings.installed_voices():
        (out / voice).mkdir(parents=True, exist_ok=True)
        for number, line in enumerate(lines):
            (out / voice / f"{number:02}.wav").write_bytes(speech.voice(line, voice))
finally:
    speech.stop()

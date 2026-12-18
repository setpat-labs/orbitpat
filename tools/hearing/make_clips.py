"""Builds the test clips: 16 kHz mono WAV files and manifest.tsv (clip, set, voice, words).

    python3 make_clips.py --piper DIR --libri DIR --out DIR

Needs numpy, scipy and soundfile. Nothing it reads or writes belongs in the repository:
--piper   output of piper_clips.py (synthetic voices)
--libri   unpacked LibriSpeech test-clean (people reading aloud, CC BY 4.0)

Sets: clean (half a second of quiet before the words), noise (a room: echo and hiss), immediate (the
first word starts with the first sample), human and human-noise from LibriSpeech, and from extra.txt
command (a word or two) and long (one turn of about 25 seconds).
"""

import argparse
from pathlib import Path

import numpy as np
import soundfile
from scipy.signal import fftconvolve, resample_poly

RATE = 16000
HUMAN_SPEAKERS, HUMAN_EACH = 30, 2
random = np.random.default_rng(19)


def load(path):
    samples, rate = soundfile.read(path, dtype="float32", always_2d=True)
    return to_rate(samples.mean(axis=1), rate)


def to_rate(samples, rate):
    return samples if rate == RATE else resample_poly(samples, RATE, rate).astype("float32")


def trim(samples):
    """Only the words: from the first to the last 10 ms that is louder than a hundredth of the peak."""
    frames = np.abs(samples[: len(samples) // 160 * 160]).reshape(-1, 160).max(axis=1)
    loud = np.flatnonzero(frames > 0.01 * np.abs(samples).max())
    return samples[loud[0] * 160 : (loud[-1] + 1) * 160]


def quiet(seconds):
    return (random.standard_normal(int(seconds * RATE)) * 0.0005).astype("float32")  # a microphone's hiss


def room(samples, snr=10):
    """An echo that fades in 0.3 s, and pink noise 10 dB below the speech."""
    length = int(0.3 * RATE)
    echo = random.standard_normal(length) * np.exp(-6.9 * np.arange(length) / length) * 0.05
    echo[0] = 1
    wet = fftconvolve(samples, echo)[: len(samples)]
    spectrum = np.fft.rfft(random.standard_normal(len(wet)))
    pink = np.fft.irfft(spectrum / np.sqrt(np.arange(1, len(spectrum) + 1)), len(wet))
    speech_power = np.mean(trim(wet) ** 2)
    pink *= np.sqrt(speech_power / 10 ** (snr / 10) / np.mean(pink**2))
    return (wet + pink).astype("float32")


def main():
    parser = argparse.ArgumentParser()
    for name in ("piper", "libri", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = []

    def save(name, kind, voice, words, samples):
        samples = samples * min(1.0, 0.9 / np.abs(samples).max())
        soundfile.write(args.out / f"{name}.wav", samples, RATE, subtype="PCM_16")
        manifest.append(f"{name}\t{kind}\t{voice}\t{words}\n")

    lines = (Path(__file__).parent / "sentences.txt").read_text(encoding="utf-8").splitlines()
    spoken = {v.name: [load(path) for path in sorted(v.glob("*.wav"))] for v in sorted(args.piper.iterdir())}

    voices = sorted(spoken)
    for number, line in enumerate(lines):
        for index, voice in enumerate(voices):
            words = trim(spoken[voice][number])
            padded = np.concatenate([quiet(0.5), words, quiet(0.5)])
            save(f"{voice}-{number:02}-clean", "clean", voice, line, padded)
            # Two voices per sentence for each harder version, a different pair every time.
            if (index + number) % len(voices) < 2:
                save(f"{voice}-{number:02}-noise", "noise", voice, line, room(padded))
            if (index + number + 3) % len(voices) < 2:
                save(f"{voice}-{number:02}-immediate", "immediate", voice, line, np.concatenate([words, quiet(0.5)]))

    texts = {}
    for file in args.libri.rglob("*.trans.txt"):
        for row in file.read_text(encoding="utf-8").splitlines():
            key, _, words = row.partition(" ")
            texts[key] = words.lower()
    speakers = sorted({path.parent.parent for path in args.libri.rglob("*.flac")})[:HUMAN_SPEAKERS]
    for speaker in speakers:
        # The shortest recordings of three seconds or more are nearest to a spoken question.
        sized = sorted((soundfile.info(path).duration, path) for path in speaker.rglob("*.flac"))
        for _, path in [item for item in sized if item[0] >= 3][:HUMAN_EACH]:
            samples = load(path)
            save(f"human-{path.stem}", "human", speaker.name, texts[path.stem], samples)
            save(f"human-{path.stem}-noise", "human-noise", speaker.name, texts[path.stem], room(samples))
    # Last, so that adding a line to extra.txt leaves every clip above as it was.
    extra = (Path(__file__).parent / "extra.txt").read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(extra, len(lines)):
        for voice in voices:
            kind = "long" if len(line) > 100 else "command"
            padded = np.concatenate([quiet(0.5), trim(spoken[voice][number]), quiet(0.5)])
            save(f"{voice}-{number:02}-{kind}", kind, voice, line, padded)
    (args.out / "manifest.tsv").write_text("".join(manifest), encoding="utf-8")
    print(len(manifest), "clips")


if __name__ == "__main__":
    main()

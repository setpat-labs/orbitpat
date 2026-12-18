"""Runs in the sandbox. Keeps the recogniser loaded between questions.

Reads one JSON object per line, {"bytes": n}, followed by n bytes: 16 kHz samples. Answers each with
one line, {"answer": ...}: the recognised English text, or nothing when nobody spoke.

A recording is what somebody said. It is overwritten as soon as it has been recognised, so that it
does not wait in this process until the next question. Samples come as plain bytes for that reason:
text in JSON cannot be overwritten in Python.
"""

import itertools
import json
import re
import sys

THREADS = 3
# Seconds of silence put before the samples. Whisper often misses a first word that starts at once.
LEAD = 0.3
LOOP = 4  # One word this often in a row is taken for a loop: Whisper sometimes repeats instead of listening.
NUMBERS = frozenset("zero oh one two three four five six seven eight nine ten nought double triple".split())


def _runs(text):
    """The words of `text` as they stand, grouped while the same word repeats."""
    same = lambda word: re.sub("[^a-z0-9']", "", word.lower()) or word  # noqa: E731
    return [list(run) for _, run in itertools.groupby(text.split(), same)]


def _loop(run):
    """Whether these equal words are a loop. A digit said again and again is a code or a phone number."""
    word = re.sub("[^a-z0-9]", "", run[0].lower())
    return len(run) >= LOOP and not (word.isdigit() or word in NUMBERS)


def runaway(text):
    """True when one word comes four times in a row."""
    return any(_loop(run) for run in _runs(text))


def settle(text):
    """`text` with every loop cut to three of its word. Whoever said "stop" many times still said it."""
    return " ".join(word for run in _runs(text) for word in ([*run[:2], run[-1]] if _loop(run) else run))


def careful(recognise):
    """The text of recognise(lead): with silence in front, and for a loop once more without it.

    Whisper also makes a loop of words that really were repeated, so a loop is never thrown away.
    If both tries loop, or the second hears nothing, the one that kept more words is returned, settled.
    """
    first = recognise(LEAD)
    if not runaway(first):
        return first
    second = recognise(0)
    if second and not runaway(second):
        return second
    return max(settle(first), settle(second), key=lambda text: len(text.split()))


def serve(hear, requests, reply):
    """Answers every request with hear(samples), until the requests end. `requests` must not buffer.

    The samples are overwritten with zeros after each answer, also when hearing fails.
    """
    while line := requests.readline():
        samples = bytearray(json.loads(line)["bytes"])
        view, filled = memoryview(samples), 0
        try:
            while filled < len(samples):
                count = requests.readinto(view[filled:])
                if not count:
                    return
                filled += count
            answer = hear(samples)
        finally:
            view[:] = bytes(len(samples))
            view.release()
        reply(json.dumps({"answer": answer}))


def load(name, folder):
    """The recogniser called `name`, from the files in `folder`."""
    import sherpa_onnx

    if name == "parakeet":
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=folder + "/encoder.int8.onnx",
            decoder=folder + "/decoder.int8.onnx",
            joiner=folder + "/joiner.int8.onnx",
            tokens=folder + "/tokens.txt",
            model_type="nemo_transducer",
            num_threads=THREADS,
        )
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=folder + "/base.en-encoder.int8.onnx",
        decoder=folder + "/base.en-decoder.int8.onnx",
        tokens=folder + "/base.en-tokens.txt",
        language="en",
        num_threads=THREADS,
    )


def main():
    import numpy as np
    import sherpa_onnx

    name, folder, vad = sys.argv[1:4]
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = vad
    config.silero_vad.threshold = 0.4
    config.silero_vad.min_speech_duration = 0.15
    config.sample_rate = 16000
    config.num_threads = 1
    if not config.validate():
        raise RuntimeError("invalid speech detector")
    recognizer = load(name, folder)

    def spoken(audio):
        # A detector of its own for every recording: it keeps the samples it was given, and they go with it.
        detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)
        padded = np.pad(audio, (0, (-len(audio)) % 512))
        try:
            for i in range(0, len(padded), 512):
                detector.accept_waveform(padded[i : i + 512])
            detector.flush()
            return not detector.empty()
        finally:
            padded.fill(0)

    def hear(samples):
        audio = np.frombuffer(samples, dtype="<i2").astype("float32")

        def recognise(lead):
            padded = np.pad(audio, (int(lead * 16000), 0))
            try:
                stream = recognizer.create_stream()
                stream.accept_waveform(16000, padded)
                recognizer.decode_stream(stream)
                return stream.result.text.strip()
            finally:
                padded.fill(0)

        try:
            audio /= 32768.0
            if not spoken(audio):
                return ""  # No speech: skip the recogniser. Whisper tends to invent words for silence.
            # Only Whisper loops. Parakeet wrote every repeat it was given, so its text is left as it is.
            return careful(recognise) if name == "whisper" else recognise(LEAD)
        finally:
            audio.fill(0)

    serve(hear, open(sys.stdin.fileno(), "rb", buffering=0), lambda line: print(line, flush=True))


if __name__ == "__main__":
    main()

"""Runs in the sandbox. Keeps the recogniser loaded between questions.

Reads one JSON object per line, {"audio": ...}: 16 kHz samples in base64. Answers each with one
line, {"answer": ...}: the recognised English text, or nothing when nobody spoke.
"""

import base64
import json
import re
import sys

THREADS = 3
# Seconds of silence put before the samples. Whisper often misses a first word that starts at once.
LEAD = 0.3


def runaway(text):
    """True when one word comes four times in a row: Whisper sometimes loops instead of listening."""
    words = re.sub(r"[^a-z' ]", "", text.lower()).split()
    return any(len(set(words[i : i + 4])) == 1 for i in range(len(words) - 3))


def careful(recognise):
    """The text of recognise(lead). A loop is tried again without the silence, then given up."""
    for lead in (LEAD, 0):
        text = recognise(lead)
        if not runaway(text):
            return text
    return ""


def serve(hear, requests, reply):
    """Answers every request line with hear(samples), until the requests end."""
    for line in requests:
        reply(json.dumps({"answer": hear(base64.b64decode(json.loads(line)["audio"]))}))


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
    detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=20)
    recognizer = load(name, folder)

    def spoken(audio):
        detector.reset()
        padded = np.pad(audio, (0, (-len(audio)) % 512))
        for i in range(0, len(padded), 512):
            detector.accept_waveform(padded[i : i + 512])
        detector.flush()
        return not detector.empty()

    def hear(samples):
        audio = np.frombuffer(samples, dtype="<i2").astype("float32") / 32768.0
        if not spoken(audio):
            return ""  # No speech: skip the recogniser. Whisper tends to invent words for silence.

        def recognise(lead):
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, np.pad(audio, (int(lead * 16000), 0)))
            recognizer.decode_stream(stream)
            return stream.result.text.strip()

        return careful(recognise)

    serve(hear, sys.stdin, lambda line: print(line, flush=True))


if __name__ == "__main__":
    main()

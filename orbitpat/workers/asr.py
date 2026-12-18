"""Runs in the sandbox. Keeps the recogniser loaded between questions.

Reads one JSON object per line, {"bytes": n}, followed by n bytes: 16 kHz samples. Answers each with
one line, {"answer": ...}: the recognised English text, or nothing when nobody spoke.

A recording is what somebody said. It is overwritten as soon as it has been recognised, so that it
does not wait in this process until the next question. Samples come as plain bytes for that reason:
text in JSON cannot be overwritten in Python.
"""

import json
import sys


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


def main():
    import numpy as np
    import sherpa_onnx

    whisper, vad = sys.argv[1:3]
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = vad
    config.silero_vad.threshold = 0.4
    config.silero_vad.min_speech_duration = 0.15
    config.sample_rate = 16000
    config.num_threads = 1
    if not config.validate():
        raise RuntimeError("invalid speech detector")
    recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=whisper + "/base.en-encoder.int8.onnx",
        decoder=whisper + "/base.en-decoder.int8.onnx",
        tokens=whisper + "/base.en-tokens.txt",
        language="en",
        num_threads=3,
    )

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
        try:
            audio /= 32768.0
            if not spoken(audio):
                return ""  # No speech: skip Whisper, which tends to invent words for silence.
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, audio)
            recognizer.decode_stream(stream)
            return stream.result.text.strip()
        finally:
            audio.fill(0)

    serve(hear, open(sys.stdin.fileno(), "rb", buffering=0), lambda line: print(line, flush=True))


if __name__ == "__main__":
    main()

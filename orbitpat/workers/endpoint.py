"""Runs in the sandbox. Finds the pause at the end of a spoken question.

Writes R when ready, then one byte per 1024 bytes read: "." silence, "V" speech, "E" finished.
"""

import sys

import numpy as np
import sherpa_onnx

config = sherpa_onnx.VadModelConfig()
config.silero_vad.model = sys.argv[1]
config.silero_vad.threshold = 0.45
config.silero_vad.min_speech_duration = 0.2
config.silero_vad.min_silence_duration = 0.9
config.silero_vad.max_speech_duration = 30  # The window ends a turn before that.
config.sample_rate = 16000
config.num_threads = 1
if not config.validate():
    raise RuntimeError("invalid speech detector")
detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=40)


def mark(byte):
    sys.stdout.buffer.write(byte)
    sys.stdout.buffer.flush()


mark(b"R")
while True:
    data = sys.stdin.buffer.read(1024)
    if len(data) != 1024:
        break
    detector.accept_waveform(np.frombuffer(data, dtype="<i2").astype("float32") / 32768.0)
    if not detector.empty():
        mark(b"E")
        break
    mark(b"V" if detector.is_speech_detected() else b".")

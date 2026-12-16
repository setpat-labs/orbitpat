"""Runs in the sandbox. Raw 16 kHz samples on stdin, recognised English text on stdout."""

import sys

import numpy as np
import sherpa_onnx

whisper, vad = sys.argv[1:3]
audio = np.frombuffer(sys.stdin.buffer.read(), dtype="<i2").astype("float32") / 32768.0
config = sherpa_onnx.VadModelConfig()
config.silero_vad.model = vad
config.silero_vad.threshold = 0.4
config.silero_vad.min_speech_duration = 0.15
config.sample_rate = 16000
config.num_threads = 1
if not config.validate():
    raise RuntimeError("invalid speech detector")
detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=20)
padded = np.pad(audio, (0, (-len(audio)) % 512))
for i in range(0, len(padded), 512):
    detector.accept_waveform(padded[i : i + 512])
detector.flush()
if detector.empty():
    sys.exit(0)  # No speech: skip Whisper, which tends to invent words for silence.
recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
    encoder=whisper + "/base.en-encoder.int8.onnx",
    decoder=whisper + "/base.en-decoder.int8.onnx",
    tokens=whisper + "/base.en-tokens.txt",
    language="en",
    num_threads=3,
)
stream = recognizer.create_stream()
stream.accept_waveform(16000, audio)
recognizer.decode_stream(stream)
print(stream.result.text.strip())

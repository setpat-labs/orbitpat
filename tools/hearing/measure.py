"""Recognises every test clip with one model and writes what it heard and how long it took.

    <speech python> measure.py CLIPS MODEL FOLDER VAD OUT.jsonl [app]

Run it on the device, with the Python of the speech packages. One line per clip, then one with the
loading time and the memory of this process. Clips of the set "immediate" run twice: as they are,
and with 0.3 s of silence in front. With "app", every clip runs once, the way the app's worker
treats it (PYTHONPATH must lead to the checkout). HEARING_EVERY=4 takes only every fourth clip,
which is enough for the times.
"""

import json
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

THREADS = 3  # as the app


def whisper(folder, name):
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=f"{folder}/{name}-encoder.int8.onnx",
        decoder=f"{folder}/{name}-decoder.int8.onnx",
        tokens=f"{folder}/{name}-tokens.txt",
        language="en",
        num_threads=THREADS,
    )


def moonshine(folder, name):
    return sherpa_onnx.OfflineRecognizer.from_moonshine(
        preprocessor=f"{folder}/preprocess.onnx",
        encoder=f"{folder}/encode.int8.onnx",
        uncached_decoder=f"{folder}/uncached_decode.int8.onnx",
        cached_decoder=f"{folder}/cached_decode.int8.onnx",
        tokens=f"{folder}/tokens.txt",
        num_threads=THREADS,
    )


def parakeet(folder, name):
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=f"{folder}/encoder.int8.onnx",
        decoder=f"{folder}/decoder.int8.onnx",
        joiner=f"{folder}/joiner.int8.onnx",
        tokens=f"{folder}/tokens.txt",
        model_type="nemo_transducer",
        num_threads=THREADS,
    )


def canary(folder, name):
    return sherpa_onnx.OfflineRecognizer.from_nemo_canary(
        encoder=f"{folder}/encoder.int8.onnx",
        decoder=f"{folder}/decoder.int8.onnx",
        tokens=f"{folder}/tokens.txt",
        num_threads=THREADS,
    )


LOADERS = {
    "base.en": whisper,
    "small.en": whisper,
    "distil-small.en": whisper,
    "moonshine-tiny": moonshine,
    "moonshine-base": moonshine,
    "parakeet-v2": parakeet,
    "canary-180m": canary,
}


def memory(field):
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(field + ":"):
            return round(int(line.split()[1]) / 1024)


def speech_detector(model):
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = model
    config.silero_vad.threshold = 0.4
    config.silero_vad.min_speech_duration = 0.15
    config.sample_rate = 16000
    config.num_threads = 1
    return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=20)


def main():
    clips, name, folder, vad, out = sys.argv[1:6]
    app = sys.argv[6:] == ["app"]
    if app:
        from orbitpat.workers import asr
    start = time.monotonic()
    recognizer = LOADERS[name](folder, name)
    detector = speech_detector(vad)
    loading, loaded = time.monotonic() - start, memory("VmRSS")
    rows = [line.split("\t") for line in (Path(clips) / "manifest.tsv").read_text(encoding="utf-8").splitlines()]
    with open(out, "w", encoding="utf-8") as report:
        for clip, kind, _voice, _words in rows[:: int(os.environ.get("HEARING_EVERY", 1))]:
            with wave.open(f"{clips}/{clip}.wav", "rb") as file:
                audio = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype("float32") / 32768.0
            for pad in (0,) if app or kind != "immediate" else (0, 0.3):
                start = time.monotonic()
                detector.reset()
                padded = np.pad(audio, (0, (-len(audio)) % 512))
                for i in range(0, len(padded), 512):
                    detector.accept_waveform(padded[i : i + 512])
                detector.flush()

                def recognise(lead, audio=audio):
                    stream = recognizer.create_stream()
                    stream.accept_waveform(16000, np.pad(audio, (int(lead * 16000), 0)))
                    recognizer.decode_stream(stream)
                    return stream.result.text.strip()

                text = ""
                if not detector.empty():
                    text = asr.careful(recognise) if app else recognise(pad)
                while not detector.empty():
                    detector.pop()
                row = {"clip": clip, "pad": pad, "seconds": round(time.monotonic() - start, 3), "text": text}
                row["length"] = round(len(audio) / 16000, 2)
                report.write(json.dumps(row) + "\n")
                report.flush()
        summary = {
            "model": name + (", as the app" if app else ""),
            "load_seconds": round(loading, 2),
            "loaded_mb": loaded,
            "peak_mb": memory("VmHWM"),
        }
        report.write(json.dumps(summary) + "\n")


if __name__ == "__main__":
    main()

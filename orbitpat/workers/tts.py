"""Runs in the sandbox. Keeps one voice loaded between sentences.

Reads one JSON object per line, {"text": ...}, and answers each with one line, {"answer": ...}: a WAV
file in base64, or nothing if the text has no words.

espeak-ng turns the text into phonemes and sherpa-onnx runs the Piper voice on them. Two steps
prepare the voice in the sandbox's temporary folder, so the downloaded file stays untouched:

* sherpa-onnx reads a few facts about the voice from ONNX metadata that Piper files do not carry.
* sherpa-onnx takes one code point per phoneme, but these voices were trained with joined vowels
  such as "aɪ" and never heard a lone "a". Each joined vowel gets a private-use code point.
"""

import base64
import ctypes
import io
import json
import re
import sys
import unicodedata
import wave
from pathlib import Path

PRIVATE_USE = 0xE000
PAUSES = ",;:"
STOPS = ".!?"


def field(number, payload):
    """One length-delimited protobuf field. Payloads here are short, the model is not parsed."""
    size, length = len(payload), b""
    while size > 0x7F:
        length += bytes([size & 0x7F | 0x80])
        size >>= 7
    return bytes([number << 3 | 2]) + length + bytes([size]) + payload


def metadata(values):
    """ONNX metadata_props (field 14). Protobuf allows repeated fields to be appended at the end."""
    entries = (field(1, key.encode()) + field(2, str(value).encode()) for key, value in values.items())
    return b"".join(field(14, entry) for entry in entries)


def phoneme_table(id_map):
    """({phoneme: code point}, text of tokens.txt) for a Piper phoneme_id_map."""
    points, lines = {}, []
    for phoneme, ids in id_map.items():
        if phoneme == "\n":
            continue
        point = ord(phoneme) if len(phoneme) == 1 else PRIVATE_USE + len(points)
        points[phoneme] = point
        lines.append(f"{chr(point)} {ids[0]}\n")
    return points, "".join(lines)


def to_points(phonemes, points):
    """Code points of a phoneme string. The longest known phoneme wins; unknown ones are skipped."""
    longest, found, i = max(map(len, points)), [], 0
    while i < len(phonemes):
        for size in range(longest, 0, -1):
            part = phonemes[i : i + size]
            if len(part) == size and part in points:
                found.append(points[part])
                i += size
                break
        else:
            i += 1
    return found


def sentences(text, phonemize):
    """Phonemes per sentence. Punctuation is put back because the voices use it for intonation."""
    done, current = [], ""
    text = re.sub(r"(?<=\b[Cc]all )(112|911|999)\b", lambda number: " ".join(number[0]), text)  # Digit by digit.
    # Punctuation counts only before a space or the end, so "3.5" and "10,000" stay whole.
    for clause, mark in re.findall(r"(.+?)(?:([,;:.!?])[.!?]*(?=[\s\"')\]]|$)|$)", " ".join(text.split())):
        sounds = phonemize(clause.strip())
        if not sounds:
            continue
        # The voices hardly ever saw ";" or ":" in training. A comma gives the same short pause.
        current += (" " if current else "") + sounds + ("," if mark and mark in PAUSES else mark)
        if mark in STOPS and mark:
            done.append(current)
            current = ""
    return done + ([current + "."] if current else [])


def espeak(folder, voice):
    """A function that turns text into IPA with espeak-ng."""
    library = ctypes.CDLL(str(folder / "libespeak-ng.so"))
    library.espeak_TextToPhonemes.restype = ctypes.c_char_p
    library.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]
    synchronous, utf8, ipa = 2, 1, 2
    if library.espeak_Initialize(synchronous, 0, str(folder / "espeak-ng-data").encode(), 0) < 0:
        raise RuntimeError("espeak-ng did not start")
    if library.espeak_SetVoiceByName(voice.encode()) != 0:
        raise RuntimeError(f"espeak-ng has no voice {voice}")

    def phonemize(text):
        pointer, parts = ctypes.c_char_p(text.encode()), []
        while pointer.value:
            part = library.espeak_TextToPhonemes(ctypes.byref(pointer), utf8, ipa)
            parts.append((part or b"").decode())
        joined = re.sub(r"\([a-z-]+\)", "", " ".join(parts))  # "(en)" marks a language switch
        return unicodedata.normalize("NFD", " ".join(joined.split()))

    return phonemize


def main():
    import numpy as np
    import sherpa_onnx

    model, espeak_dir = Path(sys.argv[1]), Path(sys.argv[2])
    config = json.loads(Path(f"{model}.json").read_text(encoding="utf-8"))
    facts = {
        "model_type": "vits",
        "comment": "piper",
        "language": config["language"]["name_english"],
        "voice": config["espeak"]["voice"],
        "has_espeak": 1,
        "n_speakers": config["num_speakers"],
        "sample_rate": config["audio"]["sample_rate"],
    }
    points, tokens = phoneme_table(config["phoneme_id_map"])
    ready, table = Path("/tmp/voice.onnx"), Path("/tmp/tokens.txt")
    ready.write_bytes(model.read_bytes() + metadata(facts))
    table.write_text(tokens, encoding="utf-8")

    phonemize = espeak(espeak_dir, config["espeak"]["voice"])
    style = config["inference"]
    vits = sherpa_onnx.OfflineTtsVitsModelConfig(
        model=str(ready),
        tokens=str(table),
        noise_scale=style["noise_scale"],
        noise_scale_w=style["noise_w"],
        length_scale=style["length_scale"],
    )
    tts = sherpa_onnx.OfflineTts(
        sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=4))
    )

    def speak(text):
        request = sherpa_onnx.GenerationConfig()
        request.phoneme_codepoints = [p for p in (to_points(s, points) for s in sentences(text, phonemize)) if p]
        if not request.phoneme_codepoints:
            return b""
        audio = tts.generate("", request)
        samples = np.clip(np.asarray(audio.samples), -1, 1)
        if not len(samples):
            raise RuntimeError("no speech was made")
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(audio.sample_rate)
            w.writeframes((samples * 32767).astype("<i2").tobytes())
        return out.getvalue()

    for line in sys.stdin:
        wav = speak(json.loads(line)["text"])
        print(json.dumps({"answer": base64.b64encode(wav).decode()}), flush=True)


if __name__ == "__main__":
    main()

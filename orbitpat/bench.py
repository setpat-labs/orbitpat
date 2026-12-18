"""Measures each model on this device: loading, speed, the wait for a spoken answer, and a small fixed
quiz. Saves the numbers.

The quiz is too small to rank models that are close. It shows when a setting makes one clearly worse.
"""

import json
import platform
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from . import __version__, bench_parts, config, models
from .sentences import clean, cut
from .speech import Speech

# Question, and a pattern the lower-case answer must contain.
QUIZ = (
    ("What is the capital of Australia?", r"canberra"),
    ("What is the capital of China?", r"beijing"),
    ("How many moons does Mars have?", r"\b(two|2)\b"),
    ("Which planet is the largest in our solar system?", r"jupiter"),
    ("What is the chemical symbol for gold?", r"\bau\b"),
    ("Who wrote the play Romeo and Juliet?", r"shakespeare"),
    ("In which year did the first person walk on the Moon?", r"\b1969\b"),
    ("At what temperature in degrees Celsius does water boil at sea level?", r"\b(100|(one |a )?hundred)\b"),
    ("How many legs does a spider have?", r"\b(eight|8)\b"),
    ("Which is the longest bone in the human body?", r"\b(femur|thigh ?bone)\b"),
    ("What is the square root of 144?", r"\b(twelve|12)\b"),
    ("What is 17 plus 26?", r"\b(forty[- ]three|43)\b"),
    ("What is 15 percent of 80?", r"\b(twelve|12)\b"),
    ("If today is Wednesday, what day is it in three days?", r"\bsaturday\b"),
    ("Reply with only the word yes.", r"^\W*yes\W*$"),
    ("Spell the word planet backwards.", r"t\W*e\W*n\W*a\W*l\W*p"),
    ("Name three primary colours, separated by commas, and nothing else.", r"^\w+, ?\w+,? ?(and )?\w+\W*$"),
)
STYLE = " Reply briefly, in at most two short sentences."  # The window adds the same words.


def correct(answer, pattern):
    return bool(re.search(pattern, answer.strip().lower()))


def ask_aloud(backend, slot, question, voice):
    """(reply, seconds until it was complete, seconds until its first sentence was ready to play).

    Like in the window, voice(sentence) already works while the model writes the rest.
    """
    began, draft, spoken = time.monotonic(), "", None

    def speak(sentence):
        voice(sentence)
        return time.monotonic() - began

    with ThreadPoolExecutor(max_workers=1) as speaker:

        def on_part(text):
            nonlocal draft, spoken
            draft += text
            if spoken is None and (ready := cut(clean(draft))):
                spoken = speaker.submit(speak, ready[0])

        reply = backend.details(slot, question, on_part=on_part)
        total = time.monotonic() - began
        if spoken is None and (ready := cut(clean(reply["answer"]), finished=True)):
            spoken = speaker.submit(speak, ready[0])
        return reply, total, spoken.result() if spoken else None


def measure(backend, slot, voice):
    """Numbers for one model. The first answer, right after loading, counts only towards `first_answer`."""
    began = time.monotonic()
    load = backend.details(slot, "Say hello.")["load"]
    first_answer, answers, waits, words, speeds, totals = time.monotonic() - began, [], [], [], [], []
    paces = []  # Words per second. A token is often only a piece of a word.
    for question, pattern in QUIZ:
        reply, total, first_word = ask_aloud(backend, slot, question + STYLE, voice)
        totals.append(total)
        if first_word is not None:
            words.append(first_word)
        timings = reply["timings"]
        waits.append(timings["prompt_ms"] / 1000)
        if timings["predicted_n"] > 4:  # One or two tokens are too few to time.
            speeds.append(timings["predicted_per_second"])
            paces.append(len(reply["answer"].split()) * speeds[-1] / timings["predicted_n"])
        answer = " ".join(reply["answer"].split())
        answers.append({"question": question, "answer": answer, "correct": correct(answer, pattern)})
    return {
        "load_seconds": round(load, 2),
        "first_answer_seconds": round(first_answer, 2),
        "first_token_seconds": round(statistics.median(waits), 2),
        "first_word_seconds": round(statistics.median(words), 2) if words else None,
        "tokens_per_second": round(statistics.median(speeds), 1) if speeds else None,
        "words_per_second": round(statistics.median(paces), 1) if paces else None,
        "answer_seconds": round(statistics.median(totals), 2),
        "correct": sum(a["correct"] for a in answers),
        "questions": len(answers),
        "answers": answers,
    }


def run(settings, show=print):
    backend, speech, name = models.LlamaBackend(settings), Speech(settings), settings.installed_voices()[0]
    place = f"graphics chip, {settings.gpu_layers} layers" if settings.gpu else "processor only"
    show(f"Running on the {place}, {settings.threads} threads. This takes a few minutes.")
    if settings.speech_python.is_file():
        try:
            speech.hear()  # Loads it, which is when a recogniser that cannot load gives way to Whisper.
        except (RuntimeError, OSError):
            pass
        show(f"Hears with {speech.hears_with()}.")
    show(f"{'Model':<22}{'load':>8}{'1st token':>11}{'tokens/s':>10}{'answer':>9}{'1st word':>10}{'correct':>9}")
    results = {}
    try:
        for slot in config.TIERS:
            if not settings.model_path(slot).is_file():
                show(f"{slot:<22}not installed")
                continue
            speech.voice("", name)  # Loads it.
            r = results[slot] = measure(backend, slot, lambda text: speech.voice(text, name))
            show(
                f"{slot + ' ' + settings.label(slot):<22}{r['load_seconds']:>6.1f} s{r['first_token_seconds']:>9.2f} s"
                f"{r['tokens_per_second'] or 0:>10.1f}{r['answer_seconds']:>7.1f} s"
                f"{r['first_word_seconds'] or 0:>8.1f} s"
                f"{r['correct']:>6}/{r['questions']}"
            )
    finally:
        backend.stop()
        speech.stop()
    if not results:
        raise RuntimeError("no model is installed")
    report = {
        "orbitpat": __version__,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "system": f"{platform.system()} {platform.release()} {platform.machine()}",
        "threads": settings.threads,
        "recogniser": speech.hears_with(),
        "gpu_layers": settings.gpu_layers if settings.gpu else 0,
        "models": results,
        **bench_parts.measure(settings, [question for question, _ in QUIZ], ask_aloud, show),
    }
    folder = settings.data_dir / "bench"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime("%Y%m%d-%H%M%S.json")
    path.write_text(json.dumps(report, indent=2) + "\n")
    show(f"Saved to {path}")
    return report

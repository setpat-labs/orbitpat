"""Measures what --bench's model table leaves out: Hermes, the look-ups, and speech in both directions.

Each part is asked several times. `first` is the first time, which for Hermes includes loading the
model. `typical` is the median of the others.
"""

import dataclasses
import statistics
import tempfile
import time
from pathlib import Path

from . import agent, audio, processes
from .notes import Notes
from .speech import Speech
from .wiki import Wiki

REPEATS = 5
CLIP_SECONDS = 5
# Takes longer than the clip to say, so the clip is speech from start to end.
SPOKEN = (
    "How tall is the highest mountain in the world, in which country does it stand, and who were the first to climb it?"
)
SENTENCE = "The highest mountain in the world is Mount Everest, which is about 8,849 metres tall."
FACTS = (
    "Who was Marie Curie?",
    "How tall is Mount Everest?",
    "What is the capital of Australia?",
    "When did the Titanic sink?",
    "Who was Isaac Newton?",
    "What is photosynthesis?",
)
NOTES = 500
THINGS = ("bicycle", "passport", "umbrella", "telescope", "guitar", "toolbox")


def timed(work, inputs):
    """Seconds that work(item) takes for each item. A part that finds or says nothing was not measured."""
    runs = []
    for item in inputs:
        began = time.monotonic()
        if not work(item):
            raise RuntimeError("no result")
        runs.append(time.monotonic() - began)
    return runs


def hermes(settings, tier, questions):
    """One conversation, so later questions carry the earlier turns along, as in the window."""
    session, history = agent.Hermes(settings), []

    def ask(words):
        answer = session.reply(words, history, tier)
        history.extend(({"role": "user", "content": words}, {"role": "assistant", "content": answer}))
        return answer

    try:
        return timed(ask, questions)
    finally:
        session.stop()


def hear(settings):
    speech, voice = Speech(settings), settings.installed_voices()[0]
    size = CLIP_SECONDS * audio.RATE * 2  # 16-bit samples
    clip = audio.to_pcm(speech.voice(SPOKEN, voice))[:size].ljust(size, b"\0")
    return timed(speech.hear, [clip] * (REPEATS + 1))


def speak(settings):
    speech, voice = Speech(settings), settings.installed_voices()[0]
    return timed(lambda text: speech.voice(text, voice), [SENTENCE] * (REPEATS + 1))


def wikipedia(settings):
    return timed(Wiki(dataclasses.replace(settings, wikipedia=True)).find, FACTS)


def notes(settings):
    """Searches made-up notes in a temporary folder, never the user's own. `first` includes indexing them."""
    # On the same disk as the real index: /tmp is often in memory.
    with tempfile.TemporaryDirectory(dir=settings.data_dir, prefix="bench-notes-") as folder:
        vault = Path(folder) / "vault"
        vault.mkdir()
        for i in range(NOTES):
            thing = THINGS[i] if i < len(THINGS) else f"box {i}"
            text = f"# Storage\n\nThe {thing} is on shelf {i} in the cellar.\n\n# Plans\n\nCall Ana about visit {i}.\n"
            (vault / f"Note {i}.md").write_text(text, encoding="utf-8")
        store = Notes(dataclasses.replace(settings, data_dir=Path(folder), vault=vault, notes=True))

        def find(thing):
            deadline = time.monotonic() + 30
            while not (found := store.find(f"Where is the {thing}?")) and time.monotonic() < deadline:
                time.sleep(0.01)  # The index is still being made.
            return found

        try:
            began = time.monotonic()
            for thing in THINGS:
                find(thing)
            return [time.monotonic() - began, *timed(find, THINGS)]
        finally:
            store.stop()


def parts(settings, questions):
    """(name, is it installed, how to measure it) for every part."""
    python = settings.speech_python.is_file()
    for tier, slot in agent.TIERS.items():
        there = settings.hermes_home.is_dir() and settings.model_path(slot).is_file()
        yield f"Hermes, {slot}", there, lambda tier=tier: hermes(settings, tier, questions)
    yield f"speech to text, {CLIP_SECONDS} s", python, lambda: hear(settings)
    yield "text to speech, 1 line", python, lambda: speak(settings)
    yield "Wikipedia search", bool(Wiki(settings).file()), lambda: wikipedia(settings)
    yield f"search in {NOTES} notes", True, lambda: notes(settings)


def measure(settings, questions, show):
    """The numbers of every installed part. One that fails is named and does not lose the others."""
    show(f"{'Part':<26}{'first':>9}{'typical':>11}")
    results = {}
    for name, installed, work in parts(settings, questions[: REPEATS + 1]):
        if not installed:
            show(f"{name:<26}not installed")
            continue
        try:
            first, *others = work()
        except Exception as error:
            processes.note(f"bench: {name}: {type(error).__name__}: {error}")
            show(f"{name:<26}failed: {error or type(error).__name__}")
            continue
        typical = statistics.median(others)
        results[name] = {
            "first_seconds": round(first, 2),
            "typical_seconds": round(typical, 3),
            "runs": [round(seconds, 3) for seconds in others],
        }
        show(f"{name:<26}{first:>7.1f} s{typical:>9.2f} s")
    return results

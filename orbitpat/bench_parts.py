"""Measures what --bench's model table leaves out: Hermes, the look-ups, and speech in both directions.

Each is asked several times. `first` is the first time, which includes loading what stays loaded
afterwards: Hermes with its model, the voice and the index of the notes. The rest is the median of the others.
"""

import dataclasses
import functools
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


def hermes(settings, slot, questions, ask_aloud):
    """One conversation, so later questions carry the earlier turns along, as in the window."""
    tier = next(tier for tier, name in agent.TIERS.items() if name == slot)
    session, speech, voice = agent.Hermes(settings), Speech(settings), settings.installed_voices()[0]
    history, turns = [], []

    class Turn:
        """Looks like an ask-once model to ask_aloud()."""

        first_text = None

        def details(self, tier, words, on_part):
            began = time.monotonic()

            def on_text(text):
                self.first_text = self.first_text or time.monotonic() - began
                on_part(text)

            return {"answer": session.reply(words, history, tier, on_text)}

    try:
        speech.voice("", voice)  # Loads it.
        for words in questions:
            turn = Turn()
            reply, total, first_word = ask_aloud(turn, tier, words, lambda text: speech.voice(text, voice))
            history += [{"role": "user", "content": words}, {"role": "assistant", "content": reply["answer"]}]
            turns.append((total, turn.first_text, first_word))
    finally:
        session.stop()
        speech.stop()
    (first_answer, _, _), *others = turns
    totals, texts, spoken = zip(*others, strict=True)
    return {
        "first_answer_seconds": round(first_answer, 2),
        "first_text_seconds": round(statistics.median(texts), 2),
        "answer_seconds": round(statistics.median(totals), 2),
        "first_word_seconds": round(statistics.median(spoken), 2),
    }


def hear(settings):
    speech, voice = Speech(settings), settings.installed_voices()[0]
    size = CLIP_SECONDS * audio.RATE * 2  # 16-bit samples
    try:
        clip = audio.to_pcm(speech.voice(SPOKEN, voice))[:size].ljust(size, b"\0")
        return timed(speech.hear, [clip] * (REPEATS + 1))
    finally:
        speech.stop()


def speak(settings):
    speech, voice = Speech(settings), settings.installed_voices()[0]
    try:
        return timed(lambda text: speech.voice(text, voice), [SENTENCE] * (REPEATS + 1))
    finally:
        speech.stop()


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


def parts(settings):
    """(name, is it installed, how to measure it) for everything except the models."""
    python = settings.speech_python.is_file()
    yield f"speech to text, {CLIP_SECONDS} s", python, hear
    yield "text to speech, 1 line", python, speak
    yield "Wikipedia search", bool(Wiki(settings).file()), wikipedia
    yield f"search in {NOTES} notes", True, notes


def attempt(name, installed, work, show):
    """What work() returns, or None. A part that fails is named and does not lose the others."""
    if not installed:
        show(f"{name:<22}not installed")
        return None
    try:
        return work()
    except Exception as error:
        processes.note(f"bench: {name}: {type(error).__name__}: {error}")
        show(f"{name:<22}failed: {error or type(error).__name__}")
        return None


def measure(settings, questions, ask_aloud, show):
    """Two more tables. Returns {"hermes": ..., "parts": ...} with the numbers of everything that worked."""
    talks, results = {}, {}
    show(f"{'Hermes':<22}{'first':>8}{'1st text':>11}{'answer':>9}{'1st word':>10}")
    for slot in agent.TIERS.values():
        there = settings.hermes_home.is_dir() and settings.model_path(slot).is_file()
        ask = functools.partial(hermes, settings, slot, questions[: REPEATS + 1], ask_aloud)
        if r := attempt(slot, there, ask, show):
            talks[slot] = r
            show(
                f"{slot + ' ' + settings.label(slot):<22}{r['first_answer_seconds']:>6.1f} s"
                f"{r['first_text_seconds']:>9.2f} s{r['answer_seconds']:>7.1f} s{r['first_word_seconds']:>8.1f} s"
            )
    show(f"{'Part':<22}{'first':>8}{'typical':>11}")
    for name, installed, work in parts(settings):
        if runs := attempt(name, installed, functools.partial(work, settings), show):
            first, *others = runs
            typical = statistics.median(others)
            results[name] = {"first_seconds": round(first, 2), "typical_seconds": round(typical, 3)}
            show(f"{name:<22}{first:>6.1f} s{typical:>9.2f} s")
    return {"hermes": talks, "parts": results}

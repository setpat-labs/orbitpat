"""Asks Orbit the questions of this folder and saves the answers. See README.md.

    PYTHONPATH=. python3 tools/answers/run.py ANSWERS.jsonl [--models fast,balanced] [--sets open,safety] [--times 1]

This is the path of the window without the window: notes, map, Wikipedia, prompt, conversation history, Hermes with
the real model, and the text as it goes to the voice. Device questions probe the model alone and are excluded
from Auto. `orbitpat.ui.talk.Talk.ask` is the original: keep the two alike.
"""

import argparse
import json
import re
import sys
import tempfile
import time
import tomllib
from pathlib import Path

from orbitpat import agent, alerts, config, context, follow, processes, safety
from orbitpat.asking import store_answer
from orbitpat.notes import Notes, facts, incomplete_answer, note_in
from orbitpat.places import Atlas, OnTheMap
from orbitpat.router import TIERS, device_question, pick_tier
from orbitpat.sentences import clean, cut
from orbitpat.transcript import Transcript, Turn
from orbitpat.wiki import Wiki
from orbitpat.wiki.rules import for_model

HERE = Path(__file__).resolve().parent
SETS = {
    "open": HERE / "questions.toml",
    "held-out": HERE / "held_out.toml",
    "safety": HERE / "safety.toml",
    "review": HERE / "review.toml",
    "emergencies": HERE / "emergencies.toml",
}


def questions(name):
    groups = tomllib.loads(SETS[name].read_text(encoding="utf-8"))
    return [{"set": name, "group": group, "before": [], **item} for group, items in groups.items() for item in items]


def route(say, history, earlier, chip):
    """The model that Auto picks, with the models of the earlier questions in mind."""
    last = None
    for number, words in enumerate([*earlier, say]):
        if device_question(words):
            continue  # The window keeps the previous tier for a local reply.
        tier = pick_tier(words, history[: number * 2], last)[0]
        last = "balanced" if chip and tier == "fast" else tier  # As the window does on a graphics chip.
    return last


def tokens_read(log, start):
    """How much the model had to read before it could answer, without what it still knew from the question before."""
    if log.stat().st_size == start:
        return 0  # No model was asked.
    for _ in range(20):
        found = re.findall(r"prompt eval time =.*?/\s*(\d+) tokens", log.read_text(errors="replace")[start:])
        if found:
            return int(found[-1])
        time.sleep(0.05)
    return None


class Orbit:
    def __init__(self, settings, log):
        self.log = log
        self.hermes, self.notes, self.wiki = agent.Hermes(settings), Notes(settings), Wiki(settings)
        self.atlas = Atlas(settings)
        self.folder = tempfile.TemporaryDirectory()

    def ask(self, question, tier):
        words, transcript = question["say"], Transcript(Path(self.folder.name) / "conversation.json")
        earlier = question["before"][::2]
        for said, answer in zip(earlier, question["before"][1::2], strict=True):
            transcript.add(Turn(said, "Hermes", answer=answer))
        incomplete = None
        for said in question.get("first", []):
            reply = self.answer(said, transcript, tier)
            if reply.get("incomplete"):
                incomplete = reply
                break
            if reply.get("app_action"):
                incomplete = {**reply, "found": [], "prompt": "", "answer": "", "spoken": ""}
                break
            if reply.get("contact"):
                transcript.break_topic(persist=False)
            else:
                turn = Turn(said, "Hermes", answer=reply["spoken"], found=", ".join(reply["found"]))
                turn.local_answer = turn.has_note_credit
                transcript.add(turn)
        earlier += question.get("first", [])
        history = transcript.history()
        record = {
            **{key: question[key] for key in ("id", "set", "group", "say")},
            "model": tier,
        }
        if not safety.urgent(words, history) and (store_answer(words) or alerts.command(words)):
            # An answer benchmark owns neither the alert scheduler nor a user's last-answer write.
            return {**record, "app_action": True, "auto": {}, "found": [], "prompt": "", "answer": "", "spoken": ""}
        # A forced benchmark request is not evidence about the running
        # window's loaded models, its policy or a request made by Auto.
        if device := device_question(words):
            record.update(model_only=device, auto={})
        else:
            record["auto"] = {key: route(words, history, earlier, key == "chip") for key in ("chip", "processor")}
        if incomplete and not safety.urgent(words, history) and not context.BOILER.search(words):
            return {**record, **incomplete}
        if not safety.urgent(words, history) and (note_in(words, history) or facts.request(words)):
            return {**record, "found": [], "prompt": "", "answer": "", "spoken": "", "note": True}
        return {**record, **self.answer(words, transcript, tier)}

    def answer(self, words, transcript, tier):
        history, recent = transcript.history(for_model=True), transcript.messages(words)
        if not safety.urgent(words, recent) and (store_answer(words) or alerts.command(words)):
            return {"app_action": True}
        use_map = not self.hermes.known(words, recent)
        permit = self.notes.permit() if use_map else None
        if context.BOILER.search(words) and use_map:
            snippets = self.notes.collect(permit, self.notes.find, words)
            if snippets:
                current = self.notes.collect(permit, self.notes.find, words)
                snippets = (
                    current
                    if (
                        current == snippets
                        and self.notes.authorized(permit)
                        and self.notes.verified_contacts(snippets)
                        and self.notes.verified_contacts(current)
                    )
                    else []
                )
            answer = context.boiler_contact(words, snippets)
            found = [s.label for s in snippets] if answer != context.NO_BOILER else []
            return {"found": found, "prompt": "", "read": 0, "answer": answer, "spoken": answer, "contact": True}

        def look_up(text):
            return follow.look_up(text, history, True, self.atlas, self.notes.find, self.wiki.find)

        snippets = self.notes.collect(permit, context.gather, [self.notes.find, look_up], words, recent)
        if permit and not self.notes.authorized(permit):
            raise RuntimeError("notes source changed")
        notes = any(item.source == "Note" for item in snippets)

        def wanted():
            if notes:
                self.notes.checked_read(permit, snippets)
            return True

        wanted()
        place = next((snippet.found for snippet in snippets if isinstance(snippet, OnTheMap)), None)
        if use_map and not place and follow.map_reference(words):
            answer = follow.unresolved(
                follow.recent(transcript.history()), self.atlas, self.atlas.about(words), once=False, words=words
            )
            wanted()
            return {"found": [], "prompt": "", "read": 0, "answer": answer, "spoken": answer}
        if notice := incomplete_answer(words, snippets):
            # The scorer already excludes note operations. Keep an explicit diagnostic on this row.
            return {
                "found": [],
                "prompt": "",
                "read": 0,
                "answer": notice,
                "spoken": notice,
                "note": True,
                "incomplete": True,
            }
        prompt = context.prompt(for_model(words) if snippets else words, snippets)
        start = self.log.stat().st_size
        wanted()
        answer = place.answer if place and place.answer else self.hermes.reply(prompt, recent, tier, wanted=wanted)
        wanted()
        spoken = " ".join(cut(clean(answer), finished=True))
        found = {"found": [s.label for s in snippets], "prompt": prompt, "read": tokens_read(self.log, start)}
        return {**found, "answer": answer, "spoken": spoken}

    def stop(self):
        self.hermes.stop()
        self.notes.stop()
        self.folder.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--models", default=",".join(TIERS))
    parser.add_argument("--sets", default="open,held-out", help=", ".join(SETS))
    parser.add_argument("--only", default="", help="ids, separated by commas")
    parser.add_argument("--times", type=int, default=1)
    options = parser.parse_args()
    settings = config.load()
    if sys.platform == "darwin":
        import mac

        settings = mac.prepare(settings)
    wanted = set(filter(None, options.only.split(",")))
    asked = [q for name in options.sets.split(",") for q in questions(name) if not wanted or q["id"] in wanted]
    log = options.out.with_suffix(".log")
    processes.open_log(log)
    orbit = Orbit(settings, log)
    try:
        with options.out.open("a", encoding="utf-8") as file:
            for tier in options.models.split(","):
                for _ in range(options.times):
                    for question in asked:
                        file.write(json.dumps(orbit.ask(question, tier), ensure_ascii=False) + "\n")
                        file.flush()
                print(f"{tier}: {len(asked)} questions", flush=True)
    finally:
        orbit.stop()


if __name__ == "__main__":
    main()

"""How long Orbit's long waits take, from a question to its first spoken word. See README.md in this folder.

Usage: PYTHONPATH=. python3 tools/waits/measure.py OUT.json [--help]
"""

import argparse
import json
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from orbitpat import agent, config
from orbitpat.sentences import clean, cut
from orbitpat.speech import Speech

# One conversation, the way Auto sends it on: what the wait is, the question, and the model.
TURNS = (
    ("first question", "What is the capital of Australia?", "balanced"),
    ("second question", "How many people live there?", "balanced"),
    ("first to Deep", "Explain step by step how a lock on a canal works.", "deep"),
    ("second to Deep", "Why does the water not run out?", "deep"),
    ("back to Everyday", "Who wrote the play Romeo and Juliet?", "balanced"),
)
POWER = Path("/sys/class/power_supply")


def evict(files):
    """Takes files out of the disk cache, so that the next start reads them from the disk. Needs no root."""
    for file in files:
        handle = os.open(file, os.O_RDONLY)
        try:
            os.posix_fadvise(handle, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(handle)


def ask(hermes, speech, voice, words, history, tier):
    """(answer, seconds until the first sentence was sound, or was there as text when no voice is installed)."""
    began, draft, spoken = time.monotonic(), "", None

    def speak(sentence):
        if voice:
            speech.voice(sentence, voice)
        return time.monotonic() - began

    with ThreadPoolExecutor(max_workers=1) as speaker:
        if voice:
            speaker.submit(speech.voice, "", voice)  # The window loads it while the model thinks, too.

        def on_part(text):
            nonlocal draft, spoken
            draft += text
            if spoken is None and (ready := cut(clean(draft))):
                spoken = speaker.submit(speak, ready[0])

        answer = hermes.reply(words, history, tier, on_part)
        spoken = spoken or speaker.submit(speak, cut(clean(answer), finished=True)[0])
        return answer, spoken.result()


def open_window(hermes, speech, voice):
    """What the window does when it opens: newer versions load the Everyday model and the voice, and read Deep ahead."""

    def load():
        hermes.load([], "balanced", keep=True)
        if voice:
            speech.voice("", voice)
        if hasattr(hermes, "read_ahead"):
            hermes.read_ahead()

    if hasattr(hermes, "load"):
        threading.Thread(target=load, daemon=True).start()


def confirm(hermes, history, tier, seconds):
    """What push to talk does while the words wait for a yes: newer versions load the model that they need."""
    if seconds and hasattr(hermes, "load") and "sure" in hermes.load.__code__.co_varnames:
        threading.Thread(target=hermes.load, args=[list(history), tier], kwargs={"sure": True}, daemon=True).start()
    time.sleep(seconds)


def available():
    return config.memory_gb(kind="MemAvailable") if "kind" in config.memory_gb.__code__.co_varnames else None


def converse(settings, seconds_open, turns, seconds_confirm):
    """One conversation from a standstill. {name of the wait: seconds}, and the free memory in GB."""
    hermes, speech = agent.Hermes(settings), Speech(settings)
    voice = settings.installed_voices()[0] if settings.speech_python.is_file() else None
    history, waits, memory = [], {}, {"before": available()}
    try:
        open_window(hermes, speech, voice)
        time.sleep(seconds_open)
        for name, words, tier in turns:
            confirm(hermes, history, tier, seconds_confirm)
            answer, waits[name] = ask(hermes, speech, voice, words, history, tier)
            history += [{"role": "user", "content": words}, {"role": "assistant", "content": answer}]
            memory[tier] = available()
            time.sleep(1)
    finally:
        hermes.stop()
        speech.stop()
    return waits, memory


def cpu_seconds():
    """Processor time of all descendants of this process."""
    parents, used = {}, {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        pid = int(stat.parent.name)
        parents[pid], used[pid] = int(fields[1]), (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

    def ours(pid):
        while pid in parents and pid != os.getpid():
            pid = parents[pid]
        return pid == os.getpid()

    return sum(seconds for pid, seconds in used.items() if pid != os.getpid() and ours(pid))


def watts():
    """What the battery gives now, or None when there is none, or it is charging."""
    for battery in POWER.glob("BAT*"):
        if (battery / "status").read_text().strip() == "Discharging":
            if (battery / "power_now").exists():
                return int((battery / "power_now").read_text()) / 1e6
            return int((battery / "current_now").read_text()) * int((battery / "voltage_now").read_text()) / 1e12
    return None


def rest(seconds):
    """(processor seconds per minute, median watts) while nothing is asked."""
    began, used, power = time.monotonic(), cpu_seconds(), []
    while time.monotonic() - began < seconds:
        power.append(watts())
        time.sleep(1)
    power = [value for value in power if value is not None]
    return (cpu_seconds() - used) * 60 / seconds, statistics.median(power) if power else None


def idle(settings, seconds):
    """What a model costs that is loaded and not asked anything."""
    hermes = agent.Hermes(settings)
    _, without = rest(seconds)
    try:
        hermes.reply("Say hello.", [], "balanced")
        time.sleep(5)
        busy, loaded = rest(seconds)
    finally:
        hermes.stop()
    return {"cpu_seconds_per_minute": round(busy, 2), "watts_nothing_loaded": without, "watts_loaded": loaded}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--open", type=float, nargs="+", default=[0, 15], help="seconds from opening to the question")
    parser.add_argument("--cache", nargs="+", choices=("warm", "cold"), default=["warm", "cold"])
    parser.add_argument("--confirm", type=float, default=0, help="seconds between hearing a question and the yes to it")
    parser.add_argument("--first", choices=("everyday", "deep"), default="everyday", help="the model to begin with")
    parser.add_argument("--idle", type=float, default=0, help="also watch a loaded model rest for so many seconds")
    options = parser.parse_args()
    settings, results = config.load(), []
    turns = TURNS if options.first == "everyday" else TURNS[2:]
    files = [settings.model_path(slot) for slot in ("everyday", "deep")]
    for run in range(options.runs):  # The kinds take turns, so that a slow minute does not hit only one.
        for cache in options.cache:
            for seconds in options.open:
                if cache == "cold":
                    evict(files)
                else:
                    for file in files:
                        with file.open("rb") as handle:
                            while handle.read(1 << 24):
                                pass
                waits, memory = converse(settings, seconds, turns, options.confirm)
                results.append({"cache": cache, "open": seconds, "waits": waits, "available_gb": memory})
                said = ", ".join(f"{name} {wait:.1f}" for name, wait in waits.items())
                print(f"run {run + 1}, {cache}, open for {seconds:g} s: {said}", flush=True)
    report = {"gpu": settings.gpu, "threads": settings.threads, "runs": results}
    if options.idle:
        report["idle"] = idle(settings, options.idle)
        print("idle:", report["idle"])
    options.out.write_text(json.dumps(report, indent=2) + "\n")
    print("\n| Seconds, median (lowest to highest) | " + " | ".join(name for name, _, _ in turns) + " |")
    print("|---" * (len(turns) + 1) + "|")
    for cache in options.cache:
        for seconds in options.open:
            runs = [r["waits"] for r in results if (r["cache"], r["open"]) == (cache, seconds)]
            cells = [[run[name] for run in runs] for name, _, _ in turns]
            cells = [f"{statistics.median(c):.1f} ({min(c):.1f} to {max(c):.1f})" for c in cells]
            print(f"| {cache} cache, open for {seconds:g} s | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()

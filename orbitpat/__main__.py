"""Starts the window, or checks the installation without one."""

import argparse
import os
import sys
import time

from . import APP_NAME, APP_SLUG, __version__, agent, audio, bench, config, models, processes
from .speech import HERMES_SAMPLES, MOON_SAMPLE, Speech


def say_and_hear(speech, voice, question, expected):
    """Speaks a question and transcribes it. Voices vary a little each time, so it may try again."""
    for _ in range(3):
        heard = speech.hear(audio.to_pcm(speech.voice(question, voice)))
        print("Heard:", heard, flush=True)
        if expected in heard.lower():
            return heard
    raise RuntimeError("the spoken question was not recognised")


def check(settings):
    """Speaks, transcribes and answers with every installed part. Needs no microphone."""
    speech = Speech(settings)
    voice = settings.installed_voices()[0]
    heard = say_and_hear(speech, voice, MOON_SAMPLE, "mars")
    speech.stop()
    ask = models.backend(settings).ask
    for slot in config.TIERS:
        if settings.model_path(slot).is_file():
            start = time.monotonic()
            answer = ask(slot, heard + " Answer in one sentence, naming both.")
            print(f"{settings.label(slot)}: {answer} ({time.monotonic() - start:.1f} s)", flush=True)


def check_hermes(settings):
    """Two spoken turns. The second can only be answered from the first."""
    speech, hermes = Speech(settings), agent.Hermes(settings)
    voice, history = settings.installed_voices()[0], []
    tier = next((t for t, slot in agent.TIERS.items() if settings.model_path(slot).is_file()), "fast")
    try:
        for question, expected in zip(HERMES_SAMPLES, ("apollo", "spaceship"), strict=True):
            heard = say_and_hear(speech, voice, question, expected)
            answer = hermes.reply(heard, history, tier)
            print("Hermes:", answer, flush=True)
            if "apollo" not in answer.lower():
                raise RuntimeError("the answer does not name the spaceship")
            history += [{"role": "user", "content": heard}, {"role": "assistant", "content": answer}]
    finally:
        hermes.stop()
        speech.stop()


def main(arguments=None):
    parser = argparse.ArgumentParser(prog=APP_SLUG, description=f"{APP_NAME}, an offline voice assistant.")
    parser.add_argument("--check", action="store_true", help="test speech and the ask-once models, then stop")
    parser.add_argument("--check-hermes", action="store_true", help="test a two-turn Hermes chat, then stop")
    parser.add_argument("--bench", action="store_true", help="time and quiz every ask-once model, then stop")
    parser.add_argument(
        "--log",
        metavar="FILE",
        help="write program messages and timings to a file; it can contain parts of a conversation",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    options = parser.parse_args(arguments)
    os.umask(0o077)
    try:
        settings = config.load()
        if options.log:
            processes.open_log(options.log)
    except (config.ConfigError, OSError) as error:
        print(f"{APP_NAME}: {error}", file=sys.stderr)
        return 2
    if options.check or options.check_hermes or options.bench:
        try:
            if options.check:
                check(settings)
            if options.check_hermes:
                check_hermes(settings)
            if options.bench:
                bench.run(settings)
        except Exception as error:
            print(f"Check failed: {error or type(error).__name__}", file=sys.stderr)
            if isinstance(error, FileNotFoundError):
                print("Run ./install.sh in the Orbitpat source folder to check files and programs.", file=sys.stderr)
            return 1
        print("Everything checked works.")
        return 0

    from .ui import App

    App(settings).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

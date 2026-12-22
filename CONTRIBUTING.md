# Contributing

Bug reports and small pull requests are welcome. For a larger change, open an issue first.

## Run the tests

The tests need no models, microphone or speakers. In a Debian or Ubuntu container:

```sh
docker run --rm -it --privileged -v "$PWD":/src -w /src debian:trixie-slim \
  sh -c 'sh tests/setup-debian.sh && REQUIRE_SANDBOX=1 tests/run.sh'
```

`--privileged` lets bubblewrap create its sandbox inside the container. On a Linux desktop with `xvfb` installed, `tests/run.sh` is enough. `tests/run.sh 10` repeats the suite, which helps to find timing problems. In tests, wait for a condition with a deadline, never for a fixed time.

Format and check Python with `ruff format .` and `ruff check .`.

The second CI job runs `tests/run-handheld.sh` from the checkout on every pull request and push to main. It builds the [tour's Debian image](tools/tour/Dockerfile) with Docker. To reuse an existing build offline, run `HANDHELD_IMAGE=orbitpat-tour tests/run-handheld.sh`. Append a test name such as `tests.handheld.HandheldTest.test_missing_programs_stop_before_install` to run just that case.

This is a **Debian proxy for SteamOS**. The test container has no external network, a read-only system and checkout, a temporary home and a regular user. It runs the real `install.sh`, generated command and Tk window on Xvfb. A tiny manifest, local curl stand-in and simulated audio tools replace downloads and hardware. The test checks a mapped window and Escape, then terminates it. It cannot certify SteamOS packages, a desktop menu, gamepad, real models, audio or a clean shutdown. Use the [physical release checks](RELEASING.md#2-smoke-test-on-a-steam-deck) for those.

If you change speech, models or Hermes, also run `orbitpat --check` and `orbitpat --check-hermes` on a real installation. `python3 -m tests.offline /tmp/offline.log` uses every part of it once and reports each attempt to reach a network. It needs `strace`, a screen and sound.

Every release also needs a test on a Steam Deck. [RELEASING.md](RELEASING.md) has the steps.

## Where things are

| Path | Contents |
|---|---|
| `orbitpat/ui/`, `scene.py` | The window and the picture |
| `orbitpat/speech.py`, `audio.py` | Speech models, microphone and speakers |
| `orbitpat/models.py`, `agent.py`, `router.py` | Ask-once models, Hermes, and the choice of model |
| `orbitpat/safety.py`, `safety_rules.py` | The [fixed answers](docs/safety-answers.md) for emergencies and medicine, and when they come |
| `orbitpat/sentences.py`, `orbitpat/ui/reply.py` | Speaking an answer while it is still being written |
| `orbitpat/warm.py`, `bench.py`, `bench_parts.py` | Keeping a model loaded, and measuring the models |
| `orbitpat/transcript.py`, `ui/recap.py` | The saved conversation and its summary |
| `orbitpat/notes/`, `asking.py`, `context.py` | The notes, what counts as asking for one, and how found text gets into a question |
| `orbitpat/reckon.py` | Sums, units, dates and times, answered without a model |
| `orbitpat/wiki/` | Looks up questions in an offline Wikipedia |
| `orbitpat/sandbox.py` | What a model process may see |
| `orbitpat/workers/` | Small programs that run inside the sandbox. `session.py` keeps Hermes running and exchanges the model |
| `orbitpat/install.py`, `components.toml` | The installer and its list of downloads |
| `tools/answers/`, `tools/hearing/` | Tests of how good the answers are, and how well Orbit hears |
| `tools/waits/` | Measures how long Orbit's long waits are, also for two versions side by side |
| `docs/guide.md`, `tools/tour/` | The user guide, and the script that records its pictures |
| `docs/settings.md`, `docs/privacy.md` | Installer options, settings and troubleshooting, and the privacy notes |

## Rules

- Never commit models, voices or other people's binaries.
- A new download needs an entry in `components.toml` and in `THIRD_PARTY.md`, with a fixed version and a SHA-256. Set `cleared = false` until a maintainer has checked the licence.
- Anything that handles a model or its output runs in the sandbox, without network access.
- Contributions are accepted under the MIT licence.

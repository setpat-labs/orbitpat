---
name: Release checklist
about: For maintainers. The steps and the Steam Deck smoke test for one release.
title: "chore: release vX.Y.Z"
---

The commands and the expected results are in [RELEASING.md](https://github.com/setpat-labs/orbitpat/blob/main/RELEASING.md).

**Release candidate (full SHA on `main`):**

## Prepare

- [ ] `__version__` in `orbitpat/__init__.py` is the new version
- [ ] README, settings and privacy pages, example config and third-party notes are up to date
- [ ] Release notes are written below
- [ ] The `CI` run for this SHA succeeded

## Steam Deck smoke test (required before tagging)

Use the [physical Deck procedure](https://github.com/setpat-labs/orbitpat/blob/main/RELEASING.md#2-smoke-test-on-a-steam-deck) on the candidate SHA. Tick only observed passes. List failures and every untested step below, including the reason. CI alone does not count.

- [ ] Installed as an ordinary user in Desktop Mode with the private launcher and no system changes
- [ ] Each licence was shown, and nothing was downloaded before `yes`
- [ ] Offline, `--version` matched and `--check` and `--check-hermes` passed
- [ ] The launcher opened the window offline, the sound test was audible and the microphone test displayed the spoken words
- [ ] The offline spoken sum produced twelve on screen and aloud, then the microphone listened again
- [ ] D-pad navigation, A, B, touch, changing skin and stopping at **Mic off** worked
- [ ] **Settings** shows "Hearing: Parakeet"
- [ ] With **One question, one answer** on Quick, a short press of the main button does not start a conversation
- [ ] Quick, Everyday and Deep each answered aloud
- [ ] Hermes remembered the name in a two-turn question
- [ ] Earlier chat survived restart, older turns were summarised and the spoken correction worked
- [ ] **Start talking** answered a question from the live microphone, then listened again without hearing itself
- [ ] "Stop listening" ended the conversation, and "How do I stop a nosebleed?" did not
- [ ] Where supported, Gaming Mode launched offline, accepted voice and controls, spoke the answer and exited to Steam
- [ ] Nothing was left running after the window was closed
- [ ] The test copy is uninstalled

| | Result |
|---|---|
| Test date (YYYY-MM-DD) and tested full SHA | |
| Steam Deck model and SteamOS version/build | |
| Desktop Mode install, launch, offline input, spoken reply and controls | |
| Gaming Mode result and Steam Input layout | |
| Failures and related issue numbers | |
| Untested checks and reasons (or none) | |
| Quick, time to first word | s |
| Everyday, time to first word | s |
| Deep, time to first word | s |

Do not paste the log here. It can contain parts of a conversation.

## Publish

- [ ] The release `vX.Y.Z` is created on the tested SHA
- [ ] The tag points to that SHA

## Release notes

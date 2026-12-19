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

- [ ] Installed into its own folder with `./install.sh --no-launcher`; `--version` shows the new version
- [ ] Each licence was shown, and nothing was downloaded before `yes`
- [ ] `--check` and `--check-hermes` passed
- [ ] **Settings** shows "Hears with: Parakeet"
- [ ] With **One question, one answer** on Quick, a short press of the main button does not start a conversation
- [ ] Quick, Everyday and Deep each answered aloud
- [ ] Hermes remembered the name in a two-turn question
- [ ] **Start talking** answered a question from the live microphone, then listened again without hearing itself
- [ ] "Stop listening" ended the conversation, and "How do I stop a nosebleed?" did not
- [ ] Nothing was left running after the window was closed
- [ ] The test copy is uninstalled

| | Result |
|---|---|
| Steam Deck model and SteamOS version | |
| Quick, time to first word | s |
| Everyday, time to first word | s |
| Deep, time to first word | s |

Do not paste the log here. It can contain parts of a conversation.

## Publish

- [ ] The release `vX.Y.Z` is created on the tested SHA
- [ ] The tag points to that SHA

## Release notes

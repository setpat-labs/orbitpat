# Releasing

For maintainers. CI runs on a virtual screen in a container. It cannot cover real Steam Deck hardware, a live microphone and speakers, or the sandbox under SteamOS, so **every release needs the smoke test below before it is tagged**.

Open a [release checklist issue](https://github.com/setpat-labs/orbitpat/issues/new?template=release_checklist.md) and tick the steps there as you go.

## 1. Prepare

- [ ] In a pull request, set `__version__` in `orbitpat/__init__.py` to the new `X.Y.Z`. It is the only place that holds the version: `pyproject.toml` has tool settings only.
- [ ] Check that `README.md`, `docs/settings.md`, `docs/privacy.md`, `config.example.toml` and `THIRD_PARTY.md` match what changed since the last release.
- [ ] Write the release notes in the checklist issue: what changed, and anything a user must do after updating.
- [ ] Merge the pull request. Note the full SHA of the resulting commit on `main`. This is the release candidate.
- [ ] Check that the `CI` run for exactly that SHA succeeded:

```sh
gh run list -R setpat-labs/orbitpat --workflow CI --branch main --commit SHA
```

## 2. Smoke test on a Steam Deck

On a physical Deck, switch to **Desktop Mode** and open Konsole as the regular user. Leave SteamOS read-only. Check the [requirements](docs/settings.md#requirements), select the built-in microphone and speakers, and unmute both. Start online with about 15 GB free. Record the date, Deck model, SteamOS version/build and full commit in the release checklist. Mark each check **pass**, **fail** or **untested** with the reason. The [Debian proxy](CONTRIBUTING.md#run-the-tests) cannot pass a hardware check.

### Install

- [ ] Use a shell without `ORBITPAT_*` overrides. Replace `SHA` below. Stop on any error and verify the printed commit. Save the temporary folder path so you can set `rc` again after changing modes.

```sh
rc=$(mktemp -d "$HOME/orbitpat-rc.XXXXXXXX")
echo "$rc"
git clone https://github.com/setpat-labs/orbitpat.git "$rc/source"
git -C "$rc/source" checkout --detach SHA
git -C "$rc/source" rev-parse HEAD
cat > "$rc/run" <<'SH'
#!/bin/sh
set -eu
HOME=$(dirname "$(realpath "$0")")
export HOME XDG_DATA_HOME="$HOME/.local/share" XDG_CONFIG_HOME="$HOME/.config" XDG_CACHE_HOME="$HOME/.cache"
cd "$HOME/source"
if [ "${1:-}" = install ]; then
    shift
    exec ./install.sh "$@"
fi
exec "$HOME/.local/bin/orbitpat" "$@"
SH
chmod +x "$rc/run"
```

- [ ] Run `"$rc/run" install`. The wrapper runs `./install.sh` with its own home, including notes, data, settings and launcher. Review each licence and link before typing `yes`. Expect a command under `$rc/.local/bin` and a private desktop entry under `$rc/.local/share/applications`. This intentionally leaves the normal application menu alone. If a dependency is missing, record the diagnostic and stop. Do not unlock SteamOS or use sudo.
- [ ] Disconnect Wi-Fi, Ethernet and any tether. Confirm the Deck is offline and keep it offline through launch and speech. Run `"$rc/run" --version` and verify the candidate version. Run `"$rc/run" --check` and `"$rc/run" --check-hermes`. Each ends with "Everything checked works." Neither tests the microphone.

### Offline launch and controls

- [ ] Run `"$rc/run" --log "$rc/test.log"`. A usable window opens. Hear "Orbit is ready." Choose **Yes, go on**, hold **A** on **Hold to talk**, read the displayed sentence aloud and release. Verify that the displayed words match. This first recording is only a test.
- [ ] Press **A** on **Start talking**. Wait for **Mic live**, ask "What is seven plus five?" and pause. Expect twelve on screen and clearly spoken through the speakers. Verify it returns to listening without transcribing itself. Press **B** once to stop. Expect **Mic off** and the window still open.
- [ ] Move the focus ring with the D-pad to **Settings**, open with **A**, navigate rows, change **Skin** and change it back. Check that controls fit the screen and respond to touch. **B** goes back. Verify **Hearing** shows Parakeet after the microphone test. Record any fallback exactly as shown.

### Ask once

- [ ] In **Settings → Advanced**, set **One question, one answer** to **Quick**. Return to the main screen. The button says **Hold to talk**, and one short press does not start a conversation.
- [ ] In **Quick**, **Everyday** and **Deep**, hold **Hold to talk**, ask the same short question, release, and choose **Ask Orbit**. Each one answers on screen and aloud. A wrong fact from a small model is not a failure. No answer, no sound or an unrelated answer is.

### Hermes

- [ ] Set **One question, one answer** to **Off**. Switch on **Push to talk** in **Settings**. Hold **Hold to talk**, say "Our spaceship is called Apollo. What is its name?" and choose **Ask Orbit**. Then hold **Hold to reply**, say "What did we call our spaceship?" and choose **Ask Orbit**. The second answer names Apollo. Switch **Push to talk** off.
- [ ] At rest, press **B** when **Close** is offered. Relaunch with the same log command. Find both exchanges in **Earlier chat**. Return and start talking. Ask "What were we talking about before?" The answer mentions the spaceship.
- [ ] Ask at least nine questions, stop listening and wait half a minute. Check for older exchanges under `summary` in `$rc/.local/share/orbitpat/conversation.json`. Check that the next question is answered without a new long wait.
- [ ] Start talking again, wait for **Mic live**, ask a question and pause. Hermes answers aloud without a button press, then listens again. It does not take the end of its own answer for a question.
- [ ] Say nothing for a minute. It still listens, and shows "Mic live". Ask "How do I stop a nosebleed?" It answers.
- [ ] Ask "How do I make copy?" and then say "No, I said coffee." The turn changes to "How do I make coffee?", marked "Corrected", and the answer is about coffee. `conversation.json` has no "copy".
- [ ] Say "stop listening". The conversation ends and the window shows **Mic off**.
- [ ] Start again and press Escape once. The conversation ends and the window stays open.

### Finish

- [ ] Close the window at rest. For each single question, subtract the timestamp after the clock on the `thinking` line from the corresponding one on the first `playing` line. Record seconds to first playback for Quick, Everyday and Deep.

```sh
grep -E '^[0-9:]{8} [0-9.]+  (asking|thinking|playing)' "$rc/test.log"
```

- [ ] **Gaming Mode, where supported.** Add the absolute path to `$rc/run` as a temporary non-Steam game in Desktop Mode. Set the start directory to the candidate folder. Use Steam Input with A → Enter, B → Escape and D-pad → arrows. Switch to Gaming Mode, confirm the Deck is still offline, launch the shortcut and repeat the spoken sum and control checks. Expect a readable window, working microphone, audible reply, stop and clean exit back to Steam. Record the mapping and outcome separately. If unavailable, mark untested and explain why. Return to Desktop Mode, remove only the temporary shortcut and restore `rc` to the saved path.
- [ ] Check that no candidate workers remain. This prints nothing:

```sh
pgrep -fa "$rc/"
```

- [ ] Run `"$rc/run" install --uninstall`. Verify the private command and entry disappeared and the data remains. Delete only the saved candidate folder in Dolphin and restore the original network state.

For related observations use the existing threads for [waits #124](https://github.com/setpat-labs/orbitpat/issues/124), [maps #117](https://github.com/setpat-labs/orbitpat/issues/117), [prompts and lookups #90](https://github.com/setpat-labs/orbitpat/issues/90), [UI and controls #87](https://github.com/setpat-labs/orbitpat/issues/87), [skins #12](https://github.com/setpat-labs/orbitpat/issues/12) and [notes #9](https://github.com/setpat-labs/orbitpat/issues/9). Record only what you exercised on this SHA.

Put only the times and results in the issue, not the log: it can contain parts of a conversation.

If a step fails, do not tag. Fix it in a pull request and repeat the smoke test on the new SHA.

## 3. Publish

- [ ] Save the notes as `notes.md` and create the release on the tested SHA. This also creates the tag:

```sh
gh release create vX.Y.Z -R setpat-labs/orbitpat --target SHA --title "Orbitpat X.Y.Z" --notes-file notes.md
```

- [ ] Check that the tag points to the tested SHA:

```sh
git fetch origin --tags
git rev-list -n 1 vX.Y.Z
```

Never move a published tag. If a release is broken, publish a new patch version.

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

Use Desktop Mode, with the speakers unmuted and about 15 GB of free storage. The candidate gets its own folder, as in [A separate test copy](docs/settings.md#a-separate-test-copy), so an existing installation stays as it is.

### Install

- [ ] Get the candidate, with its own config file and data folder. Replace `SHA`, and use the same terminal for the whole test:

```sh
mkdir ~/orbitpat-rc
git clone https://github.com/setpat-labs/orbitpat.git ~/orbitpat-rc/source
cd ~/orbitpat-rc/source
git checkout --detach SHA
echo 'data_dir = "~/orbitpat-rc/data"' > ~/orbitpat-rc/config.toml
export ORBITPAT_CONFIG=~/orbitpat-rc/config.toml
env | grep '^ORBITPAT_'        # only ORBITPAT_CONFIG, because other variables win over the file
python3 -m orbitpat --version  # the new version
```

- [ ] Run `./install.sh --no-launcher`, without `--accept-licenses`. Before each download it shows the licence and a link, and waits for `yes`. It ends with "Installed without a command or menu entry."
- [ ] Run `python3 -m orbitpat --check` and `python3 -m orbitpat --check-hermes`. Each ends with "Everything checked works."

### Ask once

- [ ] Start the window with a log: `python3 -m orbitpat --log ~/orbitpat-rc/test.log`
- [ ] Open the **Menu**. It shows "Hears with: Parakeet". Anything in brackets after "Whisper base.en" means that Parakeet was not installed or did not load.
- [ ] Choose the **Quick** tab. The main button says **Hold to talk**, and one short press of it does not start a conversation.
- [ ] In **Quick**, **Everyday** and **Deep**, hold **Hold to talk**, ask the same short question, release, and choose **Ask Orbit**. Each one answers on screen and aloud. A wrong fact from a small model is not a failure. No answer, no sound or an unrelated answer is.

### Hermes

- [ ] In the **Hermes** tab, choose **Push to talk** in the **Menu**. Hold **Hold to talk**, say "Our spaceship is called Apollo. What is its name?" and choose **Ask Hermes**. Then hold **Hold to reply**, say "What did we call our spaceship?" and choose **Ask Hermes**. The second answer names Apollo. Choose **Push to talk** again to switch it off.
- [ ] Choose **Exit** and start the window again. Both exchanges are still there. Ask "What were we talking about before?" The answer mentions the spaceship.
- [ ] Ask at least nine questions, and wait half a minute after the last answer. `conversation.json` in the data folder then has a sentence for each of the oldest ones under `summary`, and the next answer is as fast as before.
- [ ] Choose **Start conversation**, wait for "Listening", ask a question and pause. Hermes answers aloud without a button press, then listens again. It does not take the end of its own answer for a question.
- [ ] Say nothing for a minute. It still listens, and shows "Mic live". Ask "How do I stop a nosebleed?" It answers.
- [ ] Ask "How do I make copy?" and then say "No, I said coffee." The turn changes to "How do I make coffee?", marked "Corrected", and the answer is about coffee. `conversation.json` has no "copy".
- [ ] Say "stop listening". The window shows "Conversation ended" and "Mic idle".
- [ ] Start again and press Escape once. The conversation ends and the window stays open.

### Finish

- [ ] Choose **Exit**, then note the time to first word for Quick, Everyday and Deep. It is the second number on the `playing` line minus the one on the `thinking` line before it, in seconds:

```sh
grep -E '^[0-9:]{8} [0-9.]+  (asking|thinking|playing)' ~/orbitpat-rc/test.log
```

- [ ] Check that nothing is still running. This prints nothing:

```sh
pgrep -fa orbitpat-rc/data
```

- [ ] Uninstall the candidate. With `--no-launcher`, everything is in this one folder:

```sh
cd ~
unset ORBITPAT_CONFIG
rm -rf ~/orbitpat-rc
```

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

# Orbitpat

An offline voice assistant for a Linux handheld, made for Steam Deck. Hold a button, ask a question, and hear the answer. Speech recognition, the language models and the voices all run on the device.

![The Orbit window after a sample question to Hermes: a smiling planet on the left, and on the right a panel with the question, the reply “You called it Apollo” and the Next sample button](docs/screenshot.png)

Orbitpat (Orbit on screen) has two ways to answer:

- **Hermes** is an agent, [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research. It holds a conversation, remembers the last four exchanges, and picks a small or large model for each question. It has no tools here: it can talk, but it cannot open files or run commands.
- **Ask once** sends one question to one model and forgets it. Quick, Everyday and Deep are three sizes of Qwen3.5. A fourth tab, Creative, appears if you choose a model for it.

Small models make things up. In our own test the smallest one said that Mars has no moons. Check anything that matters.

## What you need

- 64-bit x86 Linux with PulseAudio or PipeWire, and a screen of at least 1184 × 680
- 16 GB of memory for the Deep model
- About 15 GB of free storage, for a download of 10.5 GB
- Python 3.11 or newer with tkinter, plus `bubblewrap`, `curl`, `ffmpeg`, `git` and the PulseAudio tools (`pactl`, `parec`, `paplay`)

The installer checks for these and names what is missing. It never asks for root.

## Install

On a Steam Deck, do this in Desktop Mode.

```sh
git clone https://github.com/setpat-labs/orbitpat.git
cd orbitpat
./install.sh --list    # every component, its licence and its size
./install.sh
```

This repository contains only Orbitpat's own code. The installer downloads the models, voices and programs from their publishers. Before each one it shows the licence and a link, and continues only if you type `yes`. Every download has a fixed version and a SHA-256 checksum.

| Option | Effect |
|---|---|
| `--skip ID` | Leave a component out, for example `--skip qwen-deep` to save 5.7 GB, or `--skip parakeet` to save 0.7 GB and [hear with Whisper](#hearing) |
| `--with ID` | Add an optional one, such as `adi-everyday` |
| `--only ID` | Install just this one |
| `--no-launcher` | Add no `orbitpat` command, no menu entry and no icon |
| `--uninstall` | Remove the `orbitpat` command, the menu entry and the icon again |
| `--accept-licenses` | Agree to all selected licences at once, for use without a terminal |

You can stop and run it again at any time. Finished parts are kept. Keep the cloned folder, because the `orbitpat` command runs from it. After a system update that changes the Python version, run `./install.sh` again.

Then test it. Neither command needs a microphone:

```sh
~/.local/bin/orbitpat --check          # speech and the ask-once models
~/.local/bin/orbitpat --check-hermes   # a two-turn Hermes chat
```

## Use

Start Orbitpat from the application menu, or with `~/.local/bin/orbitpat`. The [user guide](docs/guide.md) shows each feature with pictures.

1. Choose **Check audio** in the **Menu** the first time, to hear a test sentence and try the microphone.
2. On the **Hermes** tab, choose **Start conversation**. One press is enough: with the D-pad it is **A**, on a keyboard Enter or Space.
3. Wait for "Listening", speak, and pause. Orbit sends your words without asking first, answers aloud, and listens again by itself. A turn can be 25 seconds long.
4. Say "stop", "that's all", "never mind" or "goodbye" to end the conversation, or press the button, **B** or Escape. A second press of B or Escape closes the window.

A conversation goes on for as long as you like, also when you say nothing for a while. If Orbit did not catch your words, or an answer fails, it says so on screen and listens again. Three failures in a row end it. It also ends, with the microphone off, when the window loses focus or the microphone changes. **Mic live** or **Mic off** below Orbit always says whether the microphone is open, and **Mic starting** that it has been opened but is not delivering yet. Orbit does not listen while it speaks, so wait for the end of an answer.

If Orbit hears a word wrong, say "No, I said coffee" or "Not copy, coffee". Your last turn becomes the corrected sentence and Hermes answers that. The wrong sentence is forgotten, with any fact Orbit took from it.

In a noisy room, choose **Push to talk** in the **Menu**. Then you hold **Hold to talk** for each question, check your words, and choose **Ask Hermes** to send them or **Discard** to drop them. Orbit remembers this choice. **Quick**, **Everyday** and **Deep** always work this way: one question, one answer.

**Model** picks the model Hermes uses. Auto chooses by question, with simple rules on the device. The **Menu** holds the rest: the voice, the skin, push to talk, full screen and **Clear chat**. The voices are Joe (US) and Alba (UK), or choose text only. A conversation needs a voice, so text only uses push to talk. Orbitpat understands and speaks English only.

**Skin**, in the **Menu**, changes the look at once and remembers it in the config file. High contrast also has larger text.

![The six skins: Orbit, Night, Paper, Terminal, High contrast and Bubblegum](docs/skins.png)

## Performance on a Steam Deck

Measured on a Steam Deck LCD (Jupiter, 16 GB) with SteamOS 3.9.8, plugged in, from Orbitpat at commit `121800b`. Each number is the median of three runs of `orbitpat --bench`. The times start when your words are sent to the model.

| Seconds, on the graphics chip | Quick | Everyday | Deep |
|---|---|---|---|
| Hermes: the voice starts | 0.4 | 1.6 | 2.2 |
| Hermes: the whole text is there | 0.3 | 1.4 | 2.0 |
| Ask once: the voice starts | 0.4 | 1.3 | 1.9 |
| Ask once: the whole text is there | 0.3 | 1.3 | 2.3 |
| Words written per second | 37 | 13.5 | 8.7 |
| First question, while the model loads: Hermes | 13 | 16 | 22 |
| First question, while the model loads: ask once | 5 | 6 | 11 |

On the processor only, the whole text takes 0.5, 3.2 and 6.7 seconds with ask once, and 0.4, 2.6 and 4.5 seconds with Hermes.

| Before the model | Seconds |
|---|---|
| Recognise five seconds of speech with Parakeet (measured on 18 December) | 0.5 |
| The same with Whisper | 1.0 |
| Look up a question in Wikipedia (`wiki-simple`) | 0.2 |
| Search 500 notes | 0.01 |

**Before and after.** Until 17 December 2026, a follow-up question to Hermes on the Everyday model took 28 seconds: Orbitpat ran on the processor and loaded the model again for every question. Today the text is there after 1.4 seconds, and Orbit starts to speak after 1.6. On the processor only, the text takes 2.6 seconds.

These are short questions with short answers, on one device. [docs/benchmarks.md](docs/benchmarks.md) has the method, every single run, and how to measure your own device.

## Settings

Copy [config.example.toml](config.example.toml) to `~/.config/orbitpat/config.toml`. It lists every setting with its default. Each one also has an environment variable, which wins over the file:

```sh
ORBITPAT_VOICE=alba ORBITPAT_THREADS=6 ~/.local/bin/orbitpat
```

### Hearing

Orbit turns your speech into text with Parakeet. In our test on a Steam Deck, 13 of 100 sentences had a mistake with it, against 27 with Whisper base.en, which Orbit used until 18 December 2026. A short sentence takes 0.3 seconds, against 0.4. Only the first question after a pause of five minutes is slower, by about two seconds if it is short, because Parakeet takes 2.6 seconds to load. Parakeet is a download of 661 MB and holds about 1.1 GB of memory while it is loaded, 1.5 GB after a long turn, against 0.4 and 0.7 GB.

Whisper is installed too, and Orbit hears with it when Parakeet is not there or cannot load. That needs no setting and gives no error. The **Menu** shows which one hears, and what to do for the other:

| Menu | Meaning |
|---|---|
| Hears with: Parakeet | Nothing to do |
| Hears with: Whisper base.en (run ./install.sh for Parakeet) | You updated Orbitpat, or left Parakeet out with `--skip parakeet`. Run `./install.sh` in the cloned folder. It downloads only what is missing |
| Hears with: Whisper base.en (Parakeet did not work) | Parakeet failed three times and Whisper took over until the next start. Run `./install.sh` again, which checks every file |
| Hears with: Whisper base.en (Parakeet needs 6 GB of memory) | The computer has less than 6 GB of memory in all, so Orbit keeps the smaller one. `recogniser = "parakeet"` uses Parakeet anyway |
| Hears with: Whisper base.en | You chose it |

To stay with Whisper, set `recogniser = "whisper"` in `config.toml`, above any `[models]` or `[labels]` table, or start with `ORBITPAT_RECOGNISER=whisper`. The limit of 6 GB is a calculation, not a measurement: the Everyday model is a file of 2.7 GB and Parakeet adds up to 1.5 GB. On the Steam Deck with 16 GB, 5.9 GB stayed available with Parakeet next to the Deep model. [docs/benchmarks.md](docs/benchmarks.md#how-well-it-hears) has the test and all seven models.

### Notes

Orbitpat can remember things in a vault: a folder of Markdown files that [Obsidian](https://obsidian.md) can open too.

- Say "remember that my locker is number 42", "take a note: call Ana" or "note the gate code is 7". The text goes into today's note. No model is involved, so this works in every tab.
- Each question to Hermes is first looked up in the notes. At most three short pieces that match go along with it, and the notes they came from are named below the answer. Ask once does not use notes.
- Lasting facts that you tell Hermes about yourself, such as your name, go into the note `About me` without being asked. Below the name **orbit.** you see what was remembered, with **Undo**. Ask "what do you know about me?", or say "forget that I like tea". What you ask Orbit to remember about yourself counts too. To switch this off, use **Remember facts about me** in the **Menu**, or set `remember = false`.

The vault is `~/Documents/Orbitpat Vault`, made when you save the first note. To use a vault you already have, set `vault` to its folder. Orbitpat reads all of it, but writes only in the folder `Orbitpat` inside it. The **Model** menu shows the vault and has a switch that lasts until you close the window. Set `notes = false` to keep notes off.

### Wikipedia

Small models get facts wrong. Orbitpat can look them up in a Wikipedia stored on the device. The installer offers the small one. Add a larger one yourself if you have the space. The installer shows the size and the free space first, and stops if there is not enough.

| Component | Contents | Size |
|---|---|---|
| `wiki-simple`, installed by default | Introductions from Simple English Wikipedia | 0.5 GB |
| `--only wiki-intros` | The introduction of every article in English Wikipedia | 14.4 GB |
| `--only wiki-full` | English Wikipedia without pictures. Also finds words deep inside an article | 52.7 GB |

Questions such as "who was", "when did", "how tall is" and "tell me about" are looked up, in every tab. Chat, sums and questions about you are not. Say "look up …" to search for anything, or "look it up" to Hermes for the question you just asked. The introduction of the article that fits, sometimes two, goes along with the question, cut to a few sentences. The articles that the model was given are named below the answer. If none fits, the model answers on its own. The model can still get it wrong, so check anything that matters.

![An answer about the release date of the Steam Deck. Below it stands “Looked at: Wikipedia (CC BY-SA 4.0)” with the title of the article](docs/wikipedia.png)

Set `wikipedia = false` to switch it off, or use `--skip wiki-simple --skip libzim` to leave it out. With several files in `~/.local/share/orbitpat/wikipedia`, the largest is used. Any other Wikipedia `.zim` file from [Kiwix](https://library.kiwix.org) works there too. Kiwix removes old versions after a few months. If a download is no longer there, update Orbitpat or put a newer file in that folder.

### Models

Any GGUF model that llama.cpp can run will work. To use the Creative tab, put a model in `~/.local/share/orbitpat/models` and set `creative` to its file name. Check that model's licence yourself.

### The graphics chip

On a Steam Deck the models run on the graphics chip, through Vulkan. It reads questions about six times as fast as the processor and writes answers almost three times as fast. Auto then answers short questions with Everyday instead of Quick, which is wrong more often.

The installer adds two builds of llama.cpp, one for the graphics chip and one for the processor. Orbitpat uses the processor when it finds no usable Vulkan driver, when the chip fails to start a model, or when you set `gpu_layers = 0`. Only the Steam Deck's chip has been tested. NVIDIA chips are not used, because their driver needs more than the sandbox shows.

With the graphics chip, model processes can reach that chip, but still no network and none of your files.

If you installed Orbitpat before this was the default, run `./install.sh` again.

### Measure the models

```sh
~/.local/bin/orbitpat --bench
```

For each model this prints the loading time, the wait for the first token, the speed, the wait until the voice can start, and the score in a quiz of 17 short questions. Two more tables give the same for Hermes, and the time for recognising speech, making a voice clip, and searching Wikipedia and notes. The notes are made up for the test, so your own are not read. The numbers and all answers are saved in `~/.local/share/orbitpat/bench`. Compare two settings by running it twice, for example with `ORBITPAT_GPU_LAYERS=0`. [Our numbers from a Steam Deck](docs/benchmarks.md) show what to expect.

### A separate test copy

Everything can live in one folder, apart from any other installation. Write a config file with its own `data_dir`, and name that file each time:

```sh
mkdir -p ~/orbitpat-test
echo 'data_dir = "~/orbitpat-test/data"' > ~/orbitpat-test/config.toml
export ORBITPAT_CONFIG=~/orbitpat-test/config.toml
./install.sh --no-launcher
python3 -m orbitpat
```

Run the last two commands from the Orbitpat folder.

### When something fails

Start with `--log FILE` to collect the messages of every program and the time of each step, for example `orbitpat --log ~/orbitpat.log`. No log is written without it. Read the file before you share it, because it can contain parts of a conversation.

## Privacy

Once installed, Orbitpat works without a network connection and sends nothing anywhere.

**No network after install, tested on every change.** [One test](tests/test_offline.py) uses the window, Hermes, the ask-once models, the notes, Wikipedia and speech on a system without any network, with small stand-ins for the models. It fails if any program involved even tries to reach one. Another check allows network code only in the installer and in the two small programs that talk to a model inside its sandbox.

- The speech and language models, Hermes and the voices run inside [bubblewrap](https://github.com/containers/bubblewrap) sandboxes with **no network access**. They cannot see your files either, only their own program files, read-only.
- The parts outside the sandbox are the window, the tools that record and play sound, and `ffmpeg` for the sample questions. Orbitpat's code there opens no connections.
- Recordings stay in memory and are never written to a file. The recogniser overwrites its copy as soon as it has turned a recording into text. The conversation with Hermes is saved on the device, in `~/.local/share/orbitpat/conversation.json`, until you choose **Clear chat**. See [Go on later](docs/guide.md#go-on-later). Lasting facts about you go into a note, in your own words. See [Notes](#notes), also for how to switch that off. Nothing else that you say is written to disk, unless you ask for a log with `--log` or tell Orbitpat to remember something.
- Notes are read and written by a separate sandboxed program without network access. The models get only the few pieces that match a question. The search index in `~/.local/share/orbitpat/notes` contains a copy of the text of your notes.
- Hermes' home folder is hidden from Hermes while it runs. Anything it writes goes to a temporary folder that disappears with the process.

Three things to know:

- The **installer** does use the network. It contacts GitHub, Hugging Face, PyPI and Kiwix, and Hermes' own installer contacts the services it needs.
- Hermes Agent includes optional usage metrics. Inside Orbitpat they have no network to use. If you start the `hermes` command from Orbitpat's data folder yourself, you are outside the sandbox and Hermes' own settings apply.
- If your default speaker or microphone is a network device, your sound system sends audio to it.

## Remove

```sh
./install.sh --uninstall
rm -rf ~/.local/share/orbitpat ~/.config/orbitpat
```

The first line removes the `orbitpat` command, the menu entry and the icon. The second deletes the models and your settings. Your notes stay in `~/Documents/Orbitpat Vault`.

## Third-party parts

None of these are in this repository. [THIRD_PARTY.md](THIRD_PARTY.md) has the full credits and notes.

| Part | Used for | Licence |
|---|---|---|
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) | The agent | [MIT](https://github.com/NousResearch/hermes-agent/blob/3158e0779add50282a6fa69e16e4eb2a26a9a623/LICENSE) |
| [Qwen3.5](https://huggingface.co/Qwen) 0.8B, 4B and 9B | Language models | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.5-4B/blob/main/LICENSE) |
| [ADI Qwen3.5 4B](https://huggingface.co/AdvancedDataIntelligence/adi-qwen3.5-4b-glm5.2-general-GGUF) (optional) | Language model | [Apache-2.0](https://huggingface.co/AdvancedDataIntelligence/adi-qwen3.5-4b-glm5.2-general-GGUF) |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | Runs the models | [MIT](https://github.com/ggml-org/llama.cpp/blob/b13361/LICENSE) |
| [Colibri](https://github.com/JustVugg/colibri) | Fallback for the ask-once models | [Apache-2.0](https://github.com/JustVugg/colibri/blob/3f367b9bd0b426db1856948c0df94219e1b1a0b7/LICENSE) |
| [Whisper base.en](https://github.com/openai/whisper) | Speech to text when Parakeet is not there | [MIT](https://github.com/openai/whisper/blob/main/LICENSE) |
| [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) by NVIDIA | Speech to text | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| [Silero VAD](https://github.com/snakers4/silero-vad) | Finds speech and pauses | [MIT](https://github.com/snakers4/silero-vad/blob/master/LICENSE) |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) and [NumPy](https://numpy.org) | Run the speech models | [Apache-2.0](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.4/LICENSE), [BSD-3-Clause](https://github.com/numpy/numpy/blob/v2.5.5/LICENSE.txt) |
| [espeak-ng](https://github.com/espeak-ng/espeak-ng) | Text to phonemes | [GPL-3.0](https://github.com/espeak-ng/espeak-ng/blob/1.52.0/COPYING) |
| [libzim](https://github.com/openzim/python-libzim) | Reads the offline Wikipedia | [GPL-3.0-or-later](https://github.com/openzim/python-libzim/blob/v4.1.0/LICENSE) |
| [Wikipedia](https://www.wikipedia.org), packaged by [Kiwix](https://kiwix.org) | Facts | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| [Joe voice](https://github.com/OHF-Voice/voice-datasets) | Speaks (default) | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| [Alba voice](https://datashare.ed.ac.uk/handle/10283/3270) | Speaks | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

## Licence

Orbitpat's code is under the [MIT licence](LICENSE). The parts above keep their own.

Steam Deck is a trademark of Valve Corporation. This project is not affiliated with or endorsed by Valve.

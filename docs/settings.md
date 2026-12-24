# Settings

Requirements, installer options, settings and troubleshooting. The [user guide](guide.md) shows how to use each feature.

- [Requirements](#requirements)
- [Installer](#installer)
- [Config file](#config-file)
- [Models](#models)
- [The graphics chip](#the-graphics-chip)
- [Hearing](#hearing)
- [Notes](#notes)
- [Map](#map)
- [Wikipedia](#wikipedia)
- [A separate test copy](#a-separate-test-copy)
- [When something fails](#when-something-fails)
- [Remove](#remove)

## Requirements

- 64-bit x86 Linux with PulseAudio or PipeWire, and a screen of at least 1184 × 680
- 16 GB of memory for the Deep model
- About 15 GB of free storage, for a download of 10.5 GB
- Python 3.11 or newer with tkinter, plus `bubblewrap`, `curl`, `ffmpeg`, `git` and the PulseAudio tools (`pactl`, `parec`, `paplay`)

The installer checks for the programs and names what is missing. It refuses to run as root and never asks for your password.

One part can still use `sudo`: Hermes' own installer. If the system library `libatomic.so.1` is missing, it tries to install the package with `sudo -n`. That never asks for a password, and works only if `sudo` needs none at that moment. Otherwise the setup of Hermes stops and shows the command that installs the package. After that, run `./install.sh` again.

### ARM64 Linux (not supported)

The installer lists ARM64 downloads, but their reviews are pending and ARM64 has not been tested on any device. Use a 64-bit x86 system. See the [builds awaiting review](../THIRD_PARTY.md#linux-builds).

## Installer

The repository contains only Orbitpat's own code. `./install.sh` downloads the models, voices and programs from their publishers. Before each one it shows the licence and a link, and continues only if you type `yes`. Every download has a fixed version and a SHA-256 checksum.

| Option | Effect |
|---|---|
| `--list` | Show every component, its licence and its size, and install nothing |
| `--skip ID` | Leave a component out, for example `--skip qwen-deep` to save 5.7 GB, or `--skip parakeet` to save 0.7 GB and [hear with Whisper](#hearing) |
| `--with ID` | Add an optional one, such as `adi-everyday` |
| `--only ID` | Install just this one |
| `--no-launcher` | Add no `orbitpat` command, no menu entry and no icon |
| `--uninstall` | Remove the `orbitpat` command, the menu entry and the icon again |
| `--accept-licenses` | Agree to all selected licences at once, for use without a terminal |

You can stop and run it again at any time. Finished parts are kept. Keep the cloned folder, because the `orbitpat` command runs from it. Run `./install.sh` again after an update of Orbitpat, and after a system update that changes the Python version.

Two commands test the installation. Neither needs a microphone:

```sh
~/.local/bin/orbitpat --check          # speech and the ask-once models
~/.local/bin/orbitpat --check-hermes   # a two-turn Hermes chat
```

## Config file

Copy [config.example.toml](../config.example.toml) to `~/.config/orbitpat/config.toml`. It lists every setting with its default. All except the names in `[labels]` also have an environment variable, which wins over the file:

```sh
ORBITPAT_VOICE=alba ORBITPAT_THREADS=6 ~/.local/bin/orbitpat
```

The skin, **Push to talk**, **Remember facts about me** and **Full screen** in **Settings** are saved in this file too. The other choices there last until you close the window. If there is no such file, Orbitpat makes one with a single comment line when you finish or skip the first start, so that the first start does not come back.

## Models

Orbitpat has two ways to answer:

- **A conversation** goes to Hermes. It is an agent, [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research, and remembers what you said. Auto picks the model for each question, with simple rules on the device. Hermes has no tools here: it can talk, but it cannot open files or run commands.
- **One question, one answer** sends a question to one model and forgets it. **Quick**, **Everyday** and **Deep** are three sizes of Qwen3.5. Both choices are in **Settings** under **Advanced**.

The guide says [which one is good for what](guide.md#choose-a-model). Small models make things up. In our own test the smallest one said that Mars has no moons.

Any GGUF model that llama.cpp can run will work. A fourth choice, **Creative**, appears there if you choose a model for it: put the file in `~/.local/share/orbitpat/models` and set `creative` to its name. Check that model's licence yourself.

To measure the models on your device, run `~/.local/bin/orbitpat --bench`. The guide [explains the result](guide.md#faster-answers), and [our numbers](benchmarks.md) show what to expect.

## The graphics chip

On a Steam Deck the models run on the graphics chip, through Vulkan. With Everyday and Deep, that is [roughly two to three times as fast](benchmarks.md#graphics-chip) as the processor. Auto then answers short questions with Everyday instead of Quick, which is wrong more often.

The installer adds two builds of llama.cpp, one for the graphics chip and one for the processor. Orbitpat uses the processor when it finds no usable Vulkan driver, when the chip fails to start a model, or when you set `gpu_layers = 0`. Only the Steam Deck's chip has been tested. NVIDIA chips are not used, because their driver needs more than the sandbox shows.

## Hearing

Orbit turns your speech into text with Parakeet. It makes about half as many mistakes as Whisper base.en and is faster once it is loaded, but needs about 0.7 GB more memory. After a pause of five minutes it has to load again, which takes 2.6 seconds. [How well it hears](benchmarks.md#how-well-it-hears) has the test.

Whisper is installed too, and Orbit hears with it when Parakeet is not there or cannot load. That needs no setting and gives no error. The line **Hearing** in **Settings** shows which one hears:

| Hearing | Meaning |
|---|---|
| Parakeet | Nothing to do |
| Whisper base.en (run ./install.sh for Parakeet) | You updated Orbitpat, or left Parakeet out with `--skip parakeet`. Run `./install.sh` in the cloned folder. It downloads only what is missing |
| Whisper base.en (Parakeet did not work) | Parakeet failed three times and Whisper took over until the next start. Run `./install.sh` again, which checks every file |
| Whisper base.en (Parakeet needs 6 GB of memory) | The computer has less than 6 GB of memory in all, so Orbit keeps the smaller one. `recogniser = "parakeet"` uses Parakeet anyway |
| Whisper base.en | You chose it |

To stay with Whisper, set `recogniser = "whisper"` in `config.toml`, above any `[models]` or `[labels]` table, or start with `ORBITPAT_RECOGNISER=whisper`. The limit of 6 GB is a calculation, not a measurement: the Everyday model is a file of 2.7 GB and Parakeet adds up to 1.5 GB.

## Notes

The guide shows how to [save notes](guide.md#notes) and what Orbit [remembers about you](guide.md#facts-about-you).

- Notes are Markdown files in a folder, the vault. [Obsidian](https://obsidian.md) can open it too. It is `~/Documents/Orbitpat Vault`, made when you save the first note.
- To use a vault you already have, set `vault` to its folder. Orbitpat reads all of it, but writes only in the folder `Orbitpat` inside it.
- What you ask Orbit to remember goes into today's note. No model is involved, so this works with one question, one answer too.
- Each question in a conversation is first looked up in the notes. At most three short pieces that match go along with it. One question, one answer does not use notes.
- `notes = false` keeps notes off. The switch in **Settings** under **Advanced** lasts until you close the window.
- `remember = false` stops Orbit from keeping facts about you without being asked. So does **Remember facts about me** in **Settings**.

## Map

The map of the world is one file of 2.5 MB, installed by default. The guide shows [how to ask](guide.md#places). Use `--skip map-data` to leave it out, or delete `~/.local/share/orbitpat/map` later. Then Orbit answers without a map.

## Wikipedia

The installer offers a small Wikipedia. Add a larger one yourself if you have the space. The installer shows the size and the free space first, and stops if there is not enough.

| Component | Contents | Size |
|---|---|---|
| `wiki-simple`, installed by default | Introductions from Simple English Wikipedia | 0.5 GB |
| `./install.sh --only wiki-intros` | The introduction of every article in English Wikipedia | 14.4 GB |
| `./install.sh --only wiki-full` | English Wikipedia without pictures. Also finds words deep inside an article | 52.7 GB |

The guide shows [how to ask](guide.md#wikipedia). Chat, sums and questions about you are not looked up. The introduction of the article that fits, sometimes two, goes along with the question, cut to a few sentences. So do the rows of its fact box that answer the question, such as a height or a population. People of your own life, such as "my son Noah", are not looked up.

Set `wikipedia = false` to switch it off, or use `--skip wiki-simple --skip libzim` to leave it out. With several files in `~/.local/share/orbitpat/wikipedia`, the largest is used. Any other Wikipedia `.zim` file from [Kiwix](https://library.kiwix.org) works there too. Kiwix removes old versions after a few months. If a download is no longer there, update Orbitpat or put a newer file in that folder.

## Emergencies and medicine

In an emergency, and when you ask how much medicine to take, Orbit does not ask a model. It gives a fixed answer and tells you to call for help, because it cannot call anybody itself. [This page](safety-answers.md) has every answer with its source. No medical professional has checked them, and Orbit does not recognise every emergency. There is no setting for this.

### Retrying speech or Hermes setup

Run `./install.sh` again after an interruption. If a setup process is still running, wait for it to finish first. Each attempt uses its own folder under `data_dir`. The app switches to the completed folder without moving it, since installed scripts use absolute paths. Existing installations still work in their original folders.

Previous attempts can take up disk space. The installer leaves them in place because a worker or installer may still be using them. To reclaim space, first stop the app and all setup processes. Keep the folders named in `.speech-current` and `.hermes-current`. Only remove unused `.speech-build-*` and `.hermes-build-*` folders.

If a selector path is itself a directory, move it out of the data folder before rerunning the component installer. Keep the moved directory and its contents.

### Retrying an archive installation

Rerun the same installer command. A Colibri or eSpeak NG repair publishes its archive files and verified companion files together. When the archive files are still valid, the installer stages from the installed copy. It can reuse verified companion files, adjacent partials and downloads held by checksum. A hard stop before publication leaves the old tree live. A hard stop after publication leaves the complete staged tree live. Either can leave a hidden staging directory such as `.colibri-stage-…` with prepared or formerly live files and verified inputs under `downloads`. Retry checks the published files and leaves abandoned staging in place. To reclaim space, stop Orbitpat and all installers, verify the live installation, and move only staging directories you can identify as abandoned to a backup location outside the data folder.

Native archives with an older or incomplete `.installed` inventory need a verified archive once. For llama.cpp (CPU and Vulkan), libzim, Colibri and eSpeak NG, the installer compares untracked entries with the extracted files, including permissions and link targets. It keeps additions and rebuilds the inventory when overlapping entries match. A valid inventory allows repair of damaged managed files and removal of unchanged archive entries that a new release retires. If a retired file has been edited, move it to a backup before retrying. Personal files inside retired directories are kept. Copies can have new inodes, so a preserved file may no longer share changes with a hard link outside the component. The inventory checksum detects accidental edits. It cannot authenticate a store modified by another person.

An older digest alone cannot distinguish a modified program from a personal file with the same name. This can also happen when a new release adds a file. If the installer reports a conflict and you have the original verified archive, first retry with its matching version to rebuild the inventory. Otherwise, stop the app and move the conflicting file or the entire old component folder to a backup outside the data folder. Retry and compare the backup before restoring personal files. Keep the backup until you have checked the new installation.

An unreadable notice `.part` file can stay in place during repair from a verified cache. The installer uses a hard link to preserve its contents and permissions. If the component folder is read-only, restore write access before retrying. If the filesystem refuses hard links, move that partial to a backup outside the data folder and retry.

## A separate test copy

Everything can live in one folder, apart from any other installation. Write a config file with its own `data_dir`, and name that file each time:

```sh
mkdir -p ~/orbitpat-test
echo 'data_dir = "~/orbitpat-test/data"' > ~/orbitpat-test/config.toml
export ORBITPAT_CONFIG=~/orbitpat-test/config.toml
./install.sh --no-launcher
python3 -m orbitpat
```

Run the last two commands from the Orbitpat folder.

## When something fails

Start with `--log FILE` to collect the messages of every program and the time of each step, for example `~/.local/bin/orbitpat --log ~/orbitpat.log`. No log is written without it. Read the file before you share it, because it can contain parts of a conversation.

## Remove

```sh
./install.sh --uninstall
rm -rf ~/.local/share/orbitpat ~/.config/orbitpat
```

The first line removes the `orbitpat` command, the menu entry and the icon. The second deletes the models, Hermes, the saved conversation and your settings. If you set your own `data_dir`, the second line does not touch it. The models, Hermes and the saved conversation are in that folder. Delete the whole folder only if nothing else is in it, such as your notes or other files. Your notes stay in `~/Documents/Orbitpat Vault`.

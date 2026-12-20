# Privacy

Once installed, Orbitpat works without a network connection and sends nothing anywhere.

## No network after install

- The speech and language models, Hermes and the voices run inside [bubblewrap](https://github.com/containers/bubblewrap) sandboxes with **no network access**. They cannot see your files either, only their own program files, read-only.
- The parts outside the sandbox are the window, the tools that record and play sound, and `ffmpeg` for the sample questions. Orbitpat's code there opens no connections.
- With the graphics chip, model processes can reach that chip, but still no network and none of your files.

This is tested on every change. [One test](../tests/test_offline.py) uses the window, Hermes, the ask-once models, the notes, Wikipedia and speech on a system without any network, with small stand-ins for the models. It fails if any program involved even tries to reach one. Another check allows network code only in the installer and in the four small programs that talk to a model, or stand in for one, inside its sandbox.

## What is stored on the device

- **Recordings** stay in memory and are never written to a file. The recogniser overwrites its copy as soon as it has turned a recording into text.
- **The conversation with Hermes** is saved in `~/.local/share/orbitpat/conversation.json` until you choose **Clear chat**. See [Go on later](guide.md#go-on-later).
- **Lasting facts about you** go into a note, in your own words. [Notes](settings.md#notes) says how to switch that off.
- **Notes** are read and written by a separate sandboxed program without network access. The models get only the few pieces that match a question. The search index in `~/.local/share/orbitpat/notes` contains a copy of the text of your notes.
- **Hermes' home folder** is hidden from Hermes while it runs. Anything it writes goes to a temporary folder that disappears with the process.

Nothing else that you say is written to disk, unless you ask for a log with `--log` or tell Orbitpat to remember something.

## Three things to know

- The **installer** does use the network. It contacts GitHub, Hugging Face, PyPI and Kiwix, and Hermes' own installer contacts the services it needs.
- Hermes Agent includes optional usage metrics. Inside Orbitpat they have no network to use. If you start the `hermes` command from Orbitpat's data folder yourself, you are outside the sandbox and Hermes' own settings apply.
- If your default speaker or microphone is a network device, your sound system sends audio to it.

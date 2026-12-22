# Orbitpat

A voice assistant made for Steam Deck. You talk to it like a person, and it answers aloud.

Everything runs on your own device. Once installed, it works without internet, and nothing you say leaves the device. It is free and open source.

**Status:** Orbitpat has been tested only on the maintainer's own Steam Deck, in Desktop Mode. Other handhelds and PCs, Gaming Mode and touch input are untested.

![The Orbit window: a smiling planet, below it “Press A once, then just talk” with three example questions, and the button Start talking](docs/screenshot.png)

## What it does

- **Holds a conversation.** Press one button and talk. After each answer it listens again.
- **Takes notes.** Say "Remember that my locker is number 42", and ask for it later.
- **Remembers you.** It keeps facts you mention, such as your name. You can undo that or switch it off.
- **Looks things up** in a copy of Wikipedia stored on the device.
- **Shows places on a map** when you ask where something is, or how far apart two towns are.
- **Changes its look.** There are six skins.

Timers and reminders are in progress and not ready yet.

## Install

You need:

- a Steam Deck, or another Linux computer with a 64-bit x86 processor (untested)
- 16 GB of memory
- about 15 GB of free storage

On a Steam Deck, switch to Desktop Mode first. Then open a terminal:

```sh
git clone https://github.com/setpat-labs/orbitpat.git
cd orbitpat
./install.sh
```

The installer shows the licence of each part and asks before downloading it. If your system lacks a program, it tells you which one. Keep the folder, because Orbitpat runs from it.

## Use

Open Orbitpat from the application menu and choose **Start talking**. Wait for "I'm listening", speak, and pause. Say "stop" to finish. On screen, its name is Orbit.

The AI models are small and get things wrong, so check anything that matters. Orbit does not recognise every emergency, and it is no replacement for an emergency call or medical advice. Orbitpat understands and speaks English only.

## Read more

- [User guide](docs/guide.md): every feature, with pictures
- [Settings](docs/settings.md): options, larger Wikipedias, troubleshooting, removing it
- [Privacy](docs/privacy.md): what is stored, and how the network is kept out
- [Benchmarks](docs/benchmarks.md): speed and accuracy on a Steam Deck
- [Third-party parts](THIRD_PARTY.md): the models and programs it uses, with credits and licences
- [Changelog](CHANGELOG.md): what changed since the last release
- [Contributing](CONTRIBUTING.md)

## Licence

Orbitpat's code is under the [MIT licence](LICENSE). The parts it downloads keep [their own licences](THIRD_PARTY.md).

Steam Deck is a trademark of Valve Corporation. This project is not affiliated with or endorsed by Valve.

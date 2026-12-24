# Orbitpat

A voice assistant that runs on your Steam Deck. You talk, and it answers out loud. On screen, its name is Orbit.

- **Offline:** once installed, it works without internet, and nothing you say leaves the device.
- **Free:** open source, with no account and no subscription.
- **Needs** a Steam Deck in Desktop Mode and about 15 GB of free storage. Another 64-bit x86 Linux computer with 16 GB of memory may work, but is untested.

![The Orbit window: a smiling planet, below it “Press A once, then just talk” with three example questions, and the button Start talking](docs/screenshot.png)

## Before you try it

- There is no finished release yet. Version 0.1.0 under Releases is an early one.
- It has been tested on one Steam Deck (LCD), in Desktop Mode. Gaming Mode and touch input are untested.
- The AI models are small and make mistakes. Check anything that matters.
- It does not recognise every emergency, and it is no replacement for an emergency call or medical advice.
- It understands and speaks English only.

## What you can say

| You say | Orbit answers |
|---|---|
| “How far is Madrid from Lisbon?” | “In a straight line, Madrid in Spain is about 500 kilometres from Lisbon. Any real route is longer.” |
| “Remember that my locker is number 42.” | “I saved that in today’s note.” |
| “When was Minecraft released?” | “Minecraft was released on November 18, 2011.” |
| “What is 18 percent of 250?” | “That is 45.” |

For Minecraft, a model reads a copy of Wikipedia on the device, so the words can differ. Places come with a map:

![Orbit answers how far Madrid is from Lisbon, next to a small map with both cities and a line between them](docs/guide/map.png)

After each answer, Orbit listens again until you say “stop”. It also remembers facts you mention about yourself, which you can undo or switch off. Timers and reminders do not work yet.

## Install

The download is 10.5 GB, about half an hour at 50 Mbit/s. Two of the parts also fetch packages of their own.

In Desktop Mode, open Konsole and run:

```sh
git clone https://github.com/setpat-labs/orbitpat.git
cd orbitpat
./install.sh
```

1. The installer first checks for free space and missing programs. It names what is missing and stops.
2. It shows the licence of each of its 17 parts, and downloads the part when you type `yes`. To accept all at once, use `./install.sh --accept-licenses`.
3. Open Orbitpat from the application menu. After a short sound test, choose **Start talking**.

If it stops, run `./install.sh` again. Keep the folder, because Orbitpat runs from it.

To remove it, run this in the same folder, then delete the folder. The first line removes the menu entry, the second the models, Hermes, the saved conversation and the settings. Your notes stay in `~/Documents/Orbitpat Vault`.

```sh
./install.sh --uninstall
rm -rf ~/.local/share/orbitpat ~/.config/orbitpat
```

## Read more

- [User guide](docs/guide.md): every feature, with pictures
- [Settings](docs/settings.md): requirements, options, troubleshooting
- [Privacy](docs/privacy.md): what is stored, and how the network is kept out
- [Benchmarks](docs/benchmarks.md): speed on a Steam Deck, and how often answers are right
- [Emergencies and medicine](docs/safety-answers.md): the fixed answers
- [Third-party parts](THIRD_PARTY.md), [changelog](CHANGELOG.md) and [contributing](CONTRIBUTING.md)

## Licence

Orbitpat's code is under the [MIT licence](LICENSE). The parts it downloads keep [their own licences](THIRD_PARTY.md).

Steam Deck is a trademark of Valve Corporation. This project is not affiliated with or endorsed by Valve.

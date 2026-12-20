# How long the waits are

Measures the time from a question to its first spoken word, in one conversation that starts with nothing loaded:
the first question, the second, two that go to Deep, and the first that goes back. The tool chooses the model for
each as the window does with Auto, and the table names it: without a graphics chip, short questions go to Quick. The
models, Hermes, the sandbox and the voice are the real ones. Nobody speaks, and nothing is played.

Close Orbitpat first, and wait until nothing else is busy. Nothing is written into the data folder.

```sh
PYTHONPATH=. python3 tools/waits/measure.py ~/waits.json --idle 60
```

- `--runs 5`: conversations of each kind. The table has the median, the lowest and the highest.
- `--open 0 15`: seconds between opening the window and the first question. Newer versions load a model
  meanwhile.
- `--cache warm cold`: with the model files in the disk cache, and without them. Needs no root.
- `--confirm 3`: seconds between recognising a question and sending it, as with push to talk. The wait counts from
  sending it.
- `--first deep`: begins with the first question for Deep, while another model may still be loading.
- `--idle 60`: also what a loaded model costs while nobody asks: processor time, and on battery the power in watts.

The file also has the free memory before, with Everyday and with Deep. Without an installed voice, the time is
until the first sentence is there as text.

To compare two versions, for example on a Steam Deck on battery:

```sh
RUNS=5 tools/waits/compare.sh ~/waits ~/orbitpat-before ~/orbitpat-after --idle 60
```

The two take turns, and the one that begins changes, because a device that has been busy for a while is slower.
It uses the installation that `ORBITPAT_CONFIG` or the default settings name. Allow about half an hour.

This asks Hermes directly. It does not open the microphone, search the notes or explain a wait aloud, as the window
does.

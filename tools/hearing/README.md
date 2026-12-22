# How well Orbit hears

A repeatable test for speech-to-text models: word error rate, time per sentence and memory, on the
device that will run them. [docs/benchmarks.md](../../docs/benchmarks.md) has the results for a Steam Deck.

Nothing this makes or downloads belongs in the repository. Keep it in a folder outside the checkout.

## The clips

`sentences.txt` holds 48 short things people say to Orbit: questions, follow-ups, names, numbers and
things to remember. `extra.txt` adds short commands and one long turn. The clips are:

| Set | What | Clips |
|---|---|---|
| clean | every sentence in six synthetic voices, half a second of quiet before and after | 288 |
| noise | two voices per sentence in a room: an echo, and pink noise 10 dB below the speech | 96 |
| immediate | two voices per sentence, the first word starts with the first sample | 96 |
| human | 60 short recordings of 30 people reading aloud, from LibriSpeech test-clean | 60 |
| human-noise | the same recordings in the room | 60 |
| command | six words or two from `extra.txt`, such as "Stop." and "Goodbye.", in six voices | 36 |
| long | one turn of 19 to 24 seconds from `extra.txt`, in six voices | 6 |

Synthetic voices are easier to understand than people, and people who read a book aloud speak more
clearly than someone who asks a question. Read the numbers as a comparison between models, not as
what you will get.

1. On the device, speak the sentences with the installed voices. More Piper voices can be put in
   `<data folder>/voices/` for this and named after the folder; the results used `en_GB-cori-medium`,
   `en_US-kristin-medium`, `en_US-norman-medium` and `en_US-john-medium` from
   [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices), next to Joe and Alba.

   ```sh
   PYTHONPATH=. python3 tools/hearing/piper_clips.py ~/hearing/piper en_GB-cori-medium en_US-kristin-medium
   ```

2. Get [LibriSpeech test-clean](https://www.openslr.org/12) (CC BY 4.0, 346 MB) and unpack it.
3. On any computer with `numpy`, `scipy` and `soundfile`:

   ```sh
   python3 tools/hearing/make_clips.py --piper ~/hearing/piper --libri ~/hearing/LibriSpeech/test-clean --out ~/hearing/clips
   ```

## Measure

On the device, with the Python of the speech packages, one model at a time. `measure.py` names the
models it can load and the files each one needs. Load a language model first if you want the memory
to be as tight as in real use.

```sh
python=$(python3 -c 'from orbitpat.config import load; print(load().speech_python)')
vad=~/.local/share/orbitpat/vad/silero_vad.onnx
OMP_NUM_THREADS=4 "$python" tools/hearing/measure.py ~/hearing/clips base.en ~/.local/share/orbitpat/whisper $vad ~/hearing/base.en.jsonl
python3 tools/hearing/score.py ~/hearing/clips ~/hearing/*.jsonl
```

Add `app` as the last argument of `measure.py`, with `PYTHONPATH=.`, to treat every clip the way the
app's worker does: silence in front, and a second try when the text loops.

`score.py` prints one row per model. Before it counts, both texts lose capitals and punctuation and
numbers become digits, so no model is marked down for writing "15" instead of "fifteen".

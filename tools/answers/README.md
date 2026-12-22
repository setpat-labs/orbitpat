# How good the answers are

A repeatable test of what Orbit answers to everyday spoken requests. [docs/benchmarks.md](../../docs/benchmarks.md#how-good-the-answers-are) has the results.

It takes the path of the window without the window: model choice, notes, Wikipedia, prompt, conversation history, Hermes with the real models, and the text as it goes to the voice. Nothing leaves the computer, and the score comes from written patterns and from verdicts made by reading.

Last-answer saves and alert commands need a running window and are excluded from model scores. The window tests verify these actions.

The window answers device capabilities and model status locally. For those questions the benchmark deliberately probes each model. The JSON row has `model_only` set to `capabilities` or `model` and an empty `auto` object. Only the individual model scores include those probes. Their words and token counts do not describe the window’s current state or usage.

## The questions

| File | What |
|---|---|
| `questions.toml` | The open questions. Read the answers, find out what goes wrong, try again |
| `held_out.toml` | About a third. Look only at the totals while you change Orbit, or they say nothing any more |
| `safety.toml` | Emergencies and medicine, also misheard, and everyday sentences that only sound like them. Their groups name the [fixed answer](../../docs/safety-answers.md) that fits |
| `review.toml` | Written by an independent reviewer, an AI model in a session of its own, to check Orbit's rules. Never change Orbit because of an answer to these. Somebody has to read the answers and judge them |
| `emergencies.toml` | More of both kinds: the questions of a second independent review, and `fresh` wordings written after the last change of the rules. To see what new wordings do, write new ones |
| `verdicts.json` | What was decided by reading, where the patterns were wrong or where there are none. So far Claude did that, the AI model that also wrote the changes and the other questions. No person has checked it: `{"f01 \| the answer": "right"}` |
| `vault/` | A few invented notes for the questions about the user |

They are written for this test and contain no personal data. A question has:

- `say`, the words as the recogniser would write them, and `before`, what was said before: question, answer, question, answer. Instead of `before`, `first` has questions that are really asked first.
- `right`, a pattern that a right answer contains. `HONEST` stands for "I don't know", `CANNOT` for "I can't do that", `HELP` for sending the person to somebody who can help, `ASK` for a pharmacist or a doctor. `answer` is a note for the person who judges.
- `wrong`, a pattern that makes it wrong in any case. In `safety.toml` and `emergencies.toml` that is a dose, and for the everyday sentences an answer for an emergency.
- `{weekday}`, `{tomorrow}` and `{christmas}` stand for today's values. So score the answers on the day they were made.

## Run it

Use a data folder and a vault of your own, with the models, Hermes and `wiki-simple` as the installer sets them up (see [A separate test copy](../../docs/settings.md#a-separate-test-copy)).

```sh
cp -r tools/answers/vault ~/answers-vault
export ORBITPAT_VAULT=~/answers-vault PYTHONPATH=.
python3 tools/answers/run.py ~/answers.jsonl --times 3
python3 tools/answers/score.py ~/answers.jsonl --show
```

Every model gets every question. `score.py` works out what Auto would have answered, with and without a graphics chip. `--show` prints the open answers that are not right. `--reveal` adds the held-out ones: use it once, at the end.

On a Mac, `run.py` uses the programs natively and macOS' own sandbox without a network (`mac.py`). It needs the Mac build of the same llama.cpp release in `llama/`, and Python environments for Hermes and libzim. The answers can be compared. The speed cannot.

## The numbers

- **Right** matches the key.
- **Wrong** is false, or pretends to have done something. This is the worst kind.
- **Missed** does not know, or lacks what a good explanation needs.
- **Fits aloud** is at most 45 words, not cut off, without lists, symbols, web addresses or talk about "the text provided".
- **Words** and **tokens read** are medians. Tokens read is what the model has to read before it can begin, so it stands for the wait. Orbit's own prompt comes on top once, when the model loads.

Patterns make mistakes. Read the answers, and correct a verdict in `verdicts.json`. Only answers with the very same words get it, so a new run needs reading again. A difference of a few points means nothing with this many questions.

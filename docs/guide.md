# User guide

How to use Orbitpat, one feature at a time. The [README](../README.md) has the requirements, all installer options and the privacy notes. On screen, Orbitpat is called Orbit.

## Install and start

In Desktop Mode, open a terminal:

```sh
git clone https://github.com/setpat-labs/orbitpat.git
cd orbitpat
./install.sh
```

The installer shows the licence of each part and continues when you type `yes`. You can stop and run it again later. Then start Orbitpat from the application menu.

## Check audio

Do this before your first question. The test words never reach a model.

1. Open the **Menu** and choose **Check audio**, then **Play test**. You should hear "Orbit is ready."
2. Hold **Hold to test mic**, say "What is the capital of China?", and let go.
3. Orbit shows what it heard. Choose **Back to chat**.

![The audio check shows the words it heard](guide/audio-check.png)

## Talk

1. Hold **Hold to talk**, ask your question, and let go. You have 12 seconds.
2. Read what Orbit heard. Choose **Ask Hermes** to send it, or **Discard**.
3. To go on, hold **Hold to reply**. Hermes remembers the last four exchanges. **Clear chat**, in the **Menu**, starts again.

![Orbit shows the question before sending it](guide/review.png)

**Voice**, in the **Menu**, switches between Joe, Alba and text only.

## Choose a model

| Name | Good for |
|---|---|
| Quick | Short facts. The fastest, and wrong most often |
| Everyday | Explanations and most questions |
| Deep | Comparisons and problems with several steps. The slowest |

- **With memory:** stay on Hermes and open the **Model** menu. **Auto** picks a size for each question.
- **Without memory:** choose the tab **Quick**, **Everyday** or **Deep**. It answers one question and forgets it.

All of them can be wrong. Check anything that matters.

![The Model menu](guide/model-menu.png)

## Hands-free

1. On the Hermes tab, choose **Start Auto**.
2. Wait for "Listening", ask your question, and pause. Auto sends your words without asking first.
3. Orbit answers and then listens again.
4. Say "Stop listening" to finish, or choose **Stop Auto**.

Auto also stops after five minutes, after 20 seconds without a question, or when another window comes to the front.

![Auto is listening](guide/hands-free.png)

## Notes

Hold the button and say "Remember that my locker is number 42", "Take a note: call Ana" or "Note the gate code is 7". Check the words, then choose **Save note**. In hands-free mode Orbit saves without asking.

Later, ask Hermes: "What is the number of my locker?" **Looked at**, below the answer, names the notes that were found for your question. Quick, Everyday and Deep do not use notes, only Wikipedia.

![An answer with the note it looked at](guide/notes.png)

Notes are Markdown files in `~/Documents/Orbitpat Vault`. The **Model** menu shows the folder and can switch notes off until you close the window.

## Wikipedia

Small models get facts wrong, so Orbit looks them up in a Wikipedia stored on the Deck. The installer offers a small one of 0.5 GB. The README lists the larger ones.

- Just ask: "When was the Steam Deck released?" Questions such as "who was", "when did", "how tall is" and "tell me about" are looked up in every tab.
- Say "look up", and then the subject, to search for anything else. "Look up Mount Everest" gets the same answer as "Tell me about Mount Everest".
- After an answer from Hermes, say "look it up" to check the question you just asked.

![An answer with the Wikipedia articles it looked at](guide/wikipedia.png)

**Looked at** names the article the model was given, sometimes two. If no article fits your question, the line is missing and the model answers on its own. It can still get the answer wrong, so check anything that matters. To switch this off, set `wikipedia = false` in the config file.

## Skins

Open the **Menu** and choose **Skin**. There are six, and High contrast also has larger text. The change is immediate, and Orbit remembers it.

![The Skin menu](guide/skin-menu.png)

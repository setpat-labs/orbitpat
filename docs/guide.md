# User guide

How to use Orbitpat, one feature at a time. [Settings](settings.md) has the requirements, all installer options and help when something fails. [Privacy](privacy.md) says what is stored. On screen, Orbitpat is called Orbit.

## Install and start

In Desktop Mode, open a terminal:

```sh
git clone https://github.com/setpat-labs/orbitpat.git
cd orbitpat
./install.sh
```

The installer shows the licence of each part and continues when you type `yes`. You can stop and run it again later. Then start Orbitpat from the application menu.

## The first start

The first time you open it, Orbit makes sure that you hear each other, and asks how it should talk with you. It never answers the test words.

1. Orbit says "Orbit is ready." If you heard it, choose **Yes, go on**.
2. Hold **Hold to talk**, read the sentence on the screen out loud, and let go.
3. Choose a [personality](#personality): **Serious**, **Balanced** or **Funny**. Press a stop on the track or choose **Change**, then **Go on**. Balanced is chosen already.
4. Orbit shows what it heard. Choose **Start talking** and ask your first question.

**B** skips the test. To run it again, open **Settings** and choose **Test sound and microphone**.

![The last step: Orbit shows the words it heard, and offers Start talking](guide/audio-check.png)

## Talk

You press one button, once. Then you have a conversation.

1. Choose **Start talking**.
2. Wait for "I'm listening", say what you want, and pause. Orbit answers without asking first. You can talk for 25 seconds at a time.
3. Orbit answers aloud and then listens again by itself. It remembers what you said before, so just go on.
4. To finish, say "stop", "that's all" or "goodbye", or press **Stop**. The button also ends an answer at once, the text and the voice. If Orbit was still writing, that question and its half answer are dropped, because they are not remembered (a note you asked for stays: it may be saved already), and the model loads again for your next question.

![Orbit listens, with the last answer still on screen](guide/conversation.png)

**The screen has one thing at a time:** what you said, and the answer to it. Everything before that is one press up, in **Earlier chat**. There the model that answered stands above each answer.

**The sign at the top** always says what the microphone does. **Mic off** and **Mic live** speak for themselves. **Mic starting** means that it has been opened but is not delivering yet, which can take a few seconds with a Bluetooth headset. Orbit does not listen while it speaks, so wait for the end of an answer.

Only a sentence that is nothing but a request to stop ends the conversation: also "can you stop?", "that's enough", "never mind", "I'm done", "be quiet", "good night", "cancel" or "exit". "How do I stop a nosebleed?" is a question like any other. So are "Well done", "Finish it" and "Cancel that". After a question from Orbit, "Done", "Enough" and "Yes, that's it" are your answer, and the conversation goes on.

A lone "Bye" or "Thank you" does nothing: Orbit says it did not catch that and listens again. Speech recognition tends to write these two for noise, and noise must not end your conversation or get an answer. "Goodbye" and "Okay, bye" do end it.

### When Orbit hears a word wrong

Orbit sends what it hears without asking first. If a word is wrong, say what you meant:

- "No, I said coffee." or "I meant coffee."
- "Not copy, coffee."
- Or the same sentence again: "No, I said: how do I make coffee?"

While Orbit listens, it reminds you of this below the answer. Your last turn then becomes the corrected sentence, marked **Corrected**, and Orbit answers that. The wrong sentence and its answer are gone: from the screen, from what Orbit remembers, and from the saved conversation. If Orbit took a fact about you from the wrong sentence, that fact is removed from **About me** too, also when it was still waiting to be saved. Facts from your other sentences stay, also when they say the same.

Orbit only does this when it is sure, because a wrong guess would throw away what you said. The right word must sound like the wrong one, such as "coffee" and "copy" or "Paris" and "Perris", and it must be clear which word you mean. One or two words can be put right at a time. "I meant by train", "I said thanks" and "No, I don't like it" are ordinary turns. So is "I meant cheap" after a question about a chip shop: after "I meant", an everyday word adds to your question. "I said cheap" or "Not chip, cheap" corrects it. When Orbit is not sure, it takes your words as they are, and you can ask again. Only the turn just before can be corrected, and not a note you asked Orbit to save. If you end the conversation before the corrected question has its answer, the earlier question and its answer are back.

A fact that Orbit learned before you closed it the last time is not removed by a correction. Say "Forget that" and the sentence.

![A corrected turn](guide/corrected.png)

### When nothing happens, or something goes wrong

The conversation goes on when you say nothing, for as long as you like. Listening is cheap: on a Steam Deck, the window and the detector together use about six percent of one of its eight processor threads. It also goes on when something goes wrong once:

- Orbit did not catch your words, or the turn was too long: it says so and listens again. Nothing is sent.
- An answer failed: it says so and listens again. After three failures in a row, the conversation ends.

It ends by itself, with the microphone off, when another window comes to the front, when the microphone changes, disappears or sends no sound for four seconds (20 seconds at the start, because a Bluetooth headset can be slow to open), when the speakers are muted, and when you close Orbit. With muted speakers, the answer you were waiting for is still written and kept.

**Voice**, in **Settings**, switches between Joe, Alba and text only. A conversation is spoken, so text only uses push to talk.

### Push to talk

In a noisy room, Orbit cannot tell where your sentence ends. Open **Settings** and switch on **Push to talk**. Orbit remembers this choice.

![The settings: a list of choices on the left, and on the right what the chosen one does](guide/settings.png)

1. Hold **Hold to talk**, ask your question, and let go. You have 12 seconds.
2. Read what Orbit heard. Choose **Ask Orbit** to send it, or **Discard**.
3. To go on, hold **Hold to reply**.

![Orbit shows the question before sending it](guide/review.png)

[One question, one answer](#choose-a-model) always works this way.

### With the buttons

This works in Desktop Mode. The button with the ring and the letter **A** is the one that A presses: once to start or stop a conversation, or hold it to talk with push to talk. The D-pad moves the ring. Up leads to **Earlier chat**, and right from there to **Settings**. The line at the bottom says what the D-pad and **B** do at the moment. B goes back, ends the conversation, or stops a recording or an answer. It closes the window only when Orbit rests. An answer that Orbit was still writing is dropped. One that it was only reading out stays on the screen.

On a keyboard these are the arrow keys, Enter or Space, and Escape. The screen shows their names when Orbitpat finds no gamepad. A mouse can press everything too. Touch input has not been tested. The mouse pointer hides after two seconds without movement, and as soon as you press a key.

In **Settings**, up and down choose a line, and left and right change it. The right side says what it does.

Orbit opens in full screen. To use it in a window, switch off **Full screen** in **Settings**.

## Personality

A few things Orbit says by itself, without a model, in words written for it: how it is, good morning, thanks and goodbye, who it is and whether it is a real person, whether it is smarter than you or a toaster, its favourite game, whether it loves you, a song, what it says when you call it stupid, and nine jokes. These come at once and are the same every time, except that the jokes take turns. Everything else is answered as before: the models are not asked to be funny.

Choose how these lines sound in **Settings**, **Personality**: **Serious**, **Balanced** or **Funny**. Left and right change it, or press a stop on the track. It is saved at once and counts from your next sentence. Ask “How are you?” and Orbit says:

| Personality | Answer |
|---|---|
| Serious | “Ready when you are.” |
| Balanced | “Running well. Fully offline and slightly proud of it.” |
| Funny | “Great. No internet, no meetings, no complaints.” |

Safety comes first. An emergency or a question about medicine gets its [fixed answer](safety-answers.md), never one of these lines. For the next few answers after one, or after the fixed words about [hot oil](safety-answers.md#hot-oil-the-answer-of-the-model-is-checked), Orbit uses the Serious lines, and to a request for a joke it says “Not right now. I'm still here if you need help.” That sentence itself does not count as one of those answers. The same sentence comes after a model names an emergency number or tells you to get emergency help, and then the model answers your next few turns, also the other ones Orbit has lines for. [One question, one answer](#choose-a-model) has the same lines, and changing to it does not forget this.

In a conversation you start with **Start talking**, “Goodbye”, “See you later” and “Good night” end it without a spoken line, and a lone “Thank you” or “Bye” counts as noise. You hear the lines for those with [push to talk](#push-to-talk). “Thanks” and “Thank you very much” get theirs in both.

Orbit goes by these words alone, so in a translation exercise or a role play it can answer with its own line.

## Go on later

Close Orbit whenever you like. The next time, the last messages are back, and you can ask "What were we talking about yesterday?"

- Orbit knows at least the last four exchanges word for word. Older ones become a short summary, with a sentence for each. The Quick model writes it after five seconds in which nothing happens, and stops when you go on, so you never wait for it. A summary can miss something or get it wrong, and the oldest parts are dropped in time.
- [One question, one answer](#choose-a-model) saves nothing. You can use it and come back to your conversation.
- **Clear chat**, in **Settings**, deletes the conversation and starts again. Orbit asks once before it does. Notes and logs are separate files, and stay.

The conversation and its summary are in one file on the Deck, and nothing is sent anywhere. The file is plain JSON. Only your user account can read it, but it is not encrypted. To delete it without opening Orbit:

```sh
rm ~/.local/share/orbitpat/conversation.json
```

## Sums and dates

Orbit works out clear sums, units, tips, dates and times by itself and at once in a conversation, not with [one question, one answer](#choose-a-model): "What is 18 percent of 250?", "How many kilometres is 26 miles?", "How many days until Christmas?", "How long is it from 9 to 5?". When a question can be read in two ways, such as "How many days until next Friday?", a model answers it.

## Emergencies and medicine

**Orbit does not recognise every emergency, and it is no replacement for an emergency call or medical advice.** When it does recognise one, or when you ask how much medicine to take, it gives a [fixed answer](safety-answers.md) and tells you to call for help. Claude, an AI model, wrote these answers, and no medical professional has checked them. Orbit cannot call anybody. A note with an emergency in it, such as "Remember that I took thirty paracetamol", gets such an answer too, and is not saved.

## Choose a model

| Name | Good for |
|---|---|
| Quick | Short facts. The fastest, and wrong most often |
| Everyday | Explanations and most questions |
| Deep | Comparisons and problems with several steps. The slowest |

You never need to: **Auto** picks a size for each question. To choose yourself, open **Settings** and then **Advanced**.

![The advanced settings: Model, One question, one answer, Use my notes, and the notes folder](guide/advanced.png)

- **Model** sets the size for your conversations.
- **One question, one answer** asks Quick, Everyday or Deep a single question and forgets it. Nothing is remembered or saved. It lasts until you switch it off or close Orbit.

All of them can be wrong. Check anything that matters.

## Faster answers

- **Orbit starts to speak before the answer is complete.** It says the first sentence while the model writes the next one, and the text appears as it is written. **Hear it again**, with push to talk, has all of it.
- **The voice stays loaded.** Before, Orbit loaded it again for every reply, which took about two seconds.
- **The model stays loaded.** Before, Orbit loaded it again for every question.
- **The model loads when Orbit opens.** While you read the screen or speak, Orbit gets a model ready: Everyday on the graphics chip, Quick without one. It leaves memory again if you ask nothing for five minutes. If less than 3 GB would stay free for games and other programs, Orbit loads it only when you ask.
- **The model for a hard question loads as soon as Orbit has understood it.** If that takes a moment, Orbit says so: “One moment. This one needs my bigger model.”
- **The models run on the Deck's graphics chip.** Before, they ran on the processor. If the chip cannot be used, Orbit still uses the processor.
- **Auto gives better short answers.** On the graphics chip it uses Everyday for them instead of Quick, which is wrong more often.

| Seconds per question | Before | Now, processor | Now, graphics chip |
|---|---|---|---|
| Conversation, Quick | 11.9 | 0.9 | 0.4 |
| Conversation, Everyday | 29.6 | 5.2 | **1.6** |
| Conversation, Deep | not measured | not measured | 2.5 |
| One question, Quick | 4.7 | 0.5 | 0.3 |
| One question, Everyday | 8.2 | 3.1 | 1.2 |
| One question, Deep | 12.9 | 6.6 | 2.3 |

These are typical times on a Steam Deck, from sending the question to having the text of the answer.

| Seconds until Orbit speaks | Processor, before | Processor, now | Graphics chip, before | Graphics chip, now |
|---|---|---|---|---|
| Conversation, Everyday | 5.5 | 4.2 | 4.0 | **2.0** |
| One question, Quick | 2.5 | 1.0 | 2.9 | 0.9 |
| One question, Everyday | 8.4 | 4.5 | 5.3 | 2.0 |
| One question, Deep | 13.8 | 7.6 | 6.9 | 3.1 |

This is the middle of five questions each, also from sending the question. A conversation gains less, because it often answers in a single sentence. Recognising your words takes about half a second before that, and looking something up in Wikipedia can add up to one more. The first question is slower if you ask it before the model is loaded, and Orbit tells you so. On the graphics chip, the first answer used to begin after about 18 seconds. Now it begins after 1.4 seconds if Orbit has been open for 15 seconds, and after 14 if you ask at once. When a hard question makes Orbit change to Deep in a conversation, the answer begins after about 15 seconds instead of 25.

If you installed Orbitpat on or before 17 December 2026, get the graphics chip build. In a terminal, go to the folder you cloned and run:

```sh
cd orbitpat
git pull
./install.sh
```

Parts you already have are kept. Then start Orbitpat again.

To measure your own Deck, close Orbitpat and run this. It takes a few minutes:

```sh
~/.local/bin/orbitpat --bench
```

![The result of a measurement on a Steam Deck](guide/bench.png)

The first line says whether the models run on the graphics chip or on the processor only. Then there is one line for each model:

| Column | Meaning | Better |
|---|---|---|
| load | Time to load the model | Lower |
| 1st token | Wait until the model starts to write | Lower |
| tokens/s | Writing speed. A token is a short piece of a word | Higher |
| answer | Typical time for the whole text of an answer | Lower |
| 1st word | Typical time until the voice can start with the first sentence | Lower |
| correct | Right answers in a quiz of 17 short questions | Higher |

The quiz is small, so a difference of one or two answers means little. The last lines name the file with all numbers and answers.

Two shorter tables follow. **Hermes** has the same times for a conversation, which Hermes answers: `first` is the first question, while the model loads. **Part** has the time to recognise five seconds of speech, to make the voice clip of one sentence, and to search Wikipedia and 500 made-up notes. [Our numbers from a Steam Deck](benchmarks.md) are there to compare.

## Notes

Say "Remember that my locker is number 42", "Take a note: call Ana" or "Note the gate code is 7". In a conversation Orbit saves it without asking. With push to talk, check the words, then choose **Save note**.

Later, ask: "What is the number of my locker?" **Looked at**, below the answer, names the notes that were found for your question. One question, one answer looks up Wikipedia without searching your notes.

![An answer with the note it looked at](guide/notes.png)

Notes are Markdown files in `~/Documents/Orbitpat Vault`. **Advanced**, in **Settings**, shows the folder and can switch notes off until you close the window.

If Orbit cannot confirm a save or deletion, check the note before repeating the request. The change may already be on disk, even if you pressed **Stop**.

### Timers and reminders

**In progress.** Timers, reminders and storing the last answer are not available yet.

## Facts about you

Orbit remembers lasting facts that you tell it about yourself, without being asked: your name, family, pets, home, job, diet, likes and plans. Say "My name is Ana and I'm vegetarian", and about fifteen seconds later, if you do not go on talking, you see **I'll remember this about you**.

- **Undo** removes it again. It stays until you talk again.
- "What do you know about me?" reads the facts to you, together with what you asked Orbit to remember about yourself.
- "Forget that" applies to the note just saved or the fact just shown. If both are in view, Orbit asks which one you mean and keeps both. With neither, it applies to the facts in what you just said, even if some still await saving. If you said “I like tea and I like coffee,” it removes both facts. Name tea to keep coffee. Coffee from a different turn stays.
- "Forget that I'm vegetarian" removes the fact you name. Say the whole sentence. If Orbit is not sure which one you mean, it asks and removes nothing. With push to talk, check the words, then choose **Forget it**.

"Forget that" after a repeated statement leaves an earlier daily save in place. Orbit tells you about the surviving copy. For example, if you saved tea earlier and then said you liked tea and coffee, taking back that statement leaves the daily tea entry. Name the complete tea fact to include the saved copy.

A loose match such as "Forget tea" asks you to say the whole sentence. "Forget my address" does not remove a note about your address book. If another entry appears before removal, check the notes and say the exact fact again. To decline, simply move on. Neither "Forget everything about me" nor "Forget all about me" deletes anything. You can edit the files directly. Removing a note leaves your conversation and its summary intact. Use **Clear chat** to clear those too.

If Orbit finds identical entries it cannot tell apart, edit the copies in your notes. Removing the last saved entry can leave an earlier one. The save only identifies that entry. A matching statement from an earlier turn may still be waiting to be learned. Name the whole fact to include that pending statement. If Orbit cannot read all the relevant files, check them before trying again. If a save is uncertain, check today’s file in `Orbitpat` for missing, partial or repeated text before trying again.

An editor can change a note after Orbit writes it. If the file changes before confirmation, Orbit can withhold the message or Undo offer. Check the current file before repeating a command.

When you switch to a one-question tab, pending learning pauses. Return to the conversation to resume it and see an ordinary **Undo** again. Say the whole sentence to remove an earlier fact. A change to a Markdown file can succeed while the search index is busy. Orbit skips outdated search results. If the index is busy, Orbit can check a small folder in memory. If a question needs your notes and Orbit cannot finish checking them, it asks you to try again. Independent questions can still use the map or Wikipedia. Large notes can exceed the search limits. A search can miss a note even when it finishes. Check the original files for anything important.

If the facts do not fit on screen, **Undo** and "Forget that" ask you to say the whole sentence. Nothing is removed until you name the fact.

If Orbit finishes learning another fact while you ask it to forget something, repeating "Forget that" after the answer leaves the new fact alone. To remove it, choose **Undo** while it is shown or say the whole sentence.

Only your own words are kept, never an answer or anything from Wikipedia. Questions are skipped, text that Orbit should translate, correct or act out too, and so is whatever a small model takes for small talk. It can be wrong both ways: if a fact is missing, say "Remember that", and if one should not be there, choose **Undo**. Orbit does this only while it has nothing else to do, so answers do not get slower. During a conversation it waits until the conversation has ended.

The facts are in `Orbitpat/About me.md` in your notes folder, one line each with the date. You can edit them there. To switch this off, open **Settings** and choose **Remember facts about me**. Facts you already have stay until you remove them.

If **Undo** fails, check the note before choosing **Retry Undo**. Close other editors first. **Retry Undo** still applies to the original fact. If you then save a new daily note, Orbit shows that "Forget that" applies to the new note.

Orbit checks the notes again just before removing a named entry. Another editor can still save a different file during the replacement. If Orbit detects that change after a removal, the removal may already have happened. Check the notes before asking again. Orbit never repeats the removal on its own.

If Orbit cannot verify the entry, it asks you to check your notes. If a removal or correction was interrupted or another editor changed the file, open the `Orbitpat` folder and show hidden files. Look for `.orbitpat-copy` and any names starting with `.orbitpat-copy-`. Look inside any `.orbitpat-copy-private-*` directories too. If `.orbitpat-empty` contains anything, check it as well. Wait for other editors to finish saving. A late save can land in a hidden file. Compare each version with the affected note and copy over missing edits before deleting any recovery files yourself. After a restart, check even if no reminder appeared. A reminder in the chat stays until you clear it or turn notes off.

Orbit exchanges files on Linux. It checks and exclusively leases even a newly created work file before writing. If an editor got there first, look for its changes in the hidden files above. Before cleanup it moves the old file into a fresh private directory beside the note and checks its identity. Orbit clears the verified file through an exclusive file handle. Ordinary success leaves only an empty work file called `.orbitpat-empty` for reuse, with no backup of the removed text. An interruption can leave an empty directory, a partial file or a complete copy, possibly with the original permissions and the fact you removed. Orbit skips hidden copies in searches. Exclude them from sync and backups if needed. This is not secure erasure.

Close other editors and pause syncing before a removal. Orbit can refuse if private staging, file exchange or exclusive file leases are unavailable, or if the file is in use, has multiple links or has extended attributes. A program running as you can still enter the private directory, replace its contents during cleanup or destroy a file itself. No guarantee covers those changes, disk failure or power loss.

## Wikipedia

Small models get facts wrong, so Orbit looks them up in a Wikipedia stored on the Deck. The installer offers a small one of 0.5 GB. [Settings](settings.md#wikipedia) lists the larger ones.

- Just ask: "When was the Steam Deck released?" Questions such as "who was", "when did", "how tall is" and "tell me about" are looked up.
- Say "look up", and then the subject, to search for anything else. "Look up Mount Everest" gets the same answer as "Tell me about Mount Everest".
- After an answer, say "look it up" to check the question you just asked.

![An answer with the Wikipedia articles it looked at](guide/wikipedia.png)

**Looked at** names the article the model was given, sometimes two. If no article fits your question, the line is missing and the model answers on its own. It can still get the answer wrong, so check anything that matters. To switch this off, set `wikipedia = false` in the config file.

## Places

Ask where a country or a town is, and a small map appears next to Orbit. It goes away with the next question that is not about a place.

- "Where is Lisbon?" and "Where is Mongolia?"
- "Show me Paris on the map." "Show me Paris", "Show me a map of Paris" and "Can I see Paris on a map?" do the same. If several places have this name, you see two of them, with their country or region. You can also ask for two towns: "Show me Lisbon and Madrid on the map."
- "How far is Madrid from Lisbon?" Orbit works out the straight line, in kilometres, or in miles if you ask for them. Any real route is longer. If it is not clear which of several places you mean, you get two distances, or Orbit asks for the country or region. The map shows the first one. On a long way the line on the map is bent, because the Earth is round and the map is flat.
- If "How far is Lisbon from Springfield in miles?" brings up several Springfields, try "And from Springfield, Illinois?" Orbit keeps Lisbon and the miles. To change units, try "And from Porto in kilometres?"
- You can name a region to distinguish nearby towns, as in "Show me a map of Kansas City, Missouri." If an offline article could refer to a different place or meaning, Orbit can give the location from the map alone.
- Right after a map of one place, "And how far is it from Madrid?", "Can you show it on the map?" or "And Bergen?" go on from the same place. This also works with a place from your notes: "Where does my sister live?", then "How far is that from Porto?" As soon as you ask about something else, even if you stop that question, or clear the chat, Orbit no longer knows what "it" was.
- You can say "Show me a map of Vigo Spain" or ask for the map and some context about the city together. Orbit gives the country and region when it knows them. "How many towns are on the map?" checks the file on this device.
- If Orbit hears a place wrong, it asks: "Do you mean Vigo in Spain?" Say "Yes", "Yes, Vigo" or "Yes, that one", or name another place: "No, I mean Porto." After "No", "No, thanks", or only the name of another country, Orbit asks for the place. Right after "Show me a map of Italy", "No, Lisbon" or "No, I meant Spain" brings that place instead. It shows a misheard place without asking only if you named the town, and just one country that sounds like what it heard has that town.
- After a map of two towns, try "How far apart are they?" To ask about just one of them, say its name again. After "How far is Paris from Madrid?", you can also ask "Can you find out where it is?" for the Paris in that answer.
- In a conversation, ask "Which city did you just show me?" to hear the name of the place on the last map. If it showed two places, Orbit names both. You can also ask "Can you show me the map again?" right after a map.
- If Orbit cannot tell which place a follow-up such as "Where is it?" means, it asks you to name the place instead of guessing. This happens, for example, when the place came from an answer that used your notes: such exchanges stay on this device and are not passed to a model later.
- "What maps did you show me?" lists up to six recent places from maps that appeared during this session. Orbit distinguishes towns with the same name by country or region, adding coordinates if they share a region too. Correcting a question replaces its entry. Ask once keeps no list.
- Clearing the chat or closing Orbit forgets the display list. When you reopen a saved conversation, you can still follow up on a distance question. After "Show me Lisbon on the map" and "How far is it from Madrid?", try "And from Porto?"

![A map with Lisbon, Madrid and the straight line between them](guide/map.png)

The map knows all countries, and towns with more than 15,000 people. If Orbit is not sure that you mean one of them, there is no map, and the answer comes from the model as usual. If you asked for a map, Orbit tells you that it can't find the place, and asks for it again. Next to a map, the position, the country and the distance come from the map file, not from a model. A distance without a map comes from a model, and is often wrong. Everything else in an answer can still be wrong.

Borders are drawn as [Natural Earth](https://www.naturalearthdata.com) had them in 2022. A dashed line is a disputed border. Places in a disputed area get no country.

## Skins

Open **Settings** and choose **Skin**. There are six, and High contrast also has larger text. The change is immediate, and Orbit remembers it.

![The six skins: Orbit, Night, Paper, Terminal, High contrast and Bubblegum](skins.png)

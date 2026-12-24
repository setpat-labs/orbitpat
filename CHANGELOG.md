# Changelog

All notable changes to Orbitpat. Nothing below is released yet.

Orbitpat has been tested only on the maintainer's own Steam Deck, in Desktop Mode. It understands and speaks English only. Steam Deck is a trademark of Valve Corporation; this project is not affiliated with or endorsed by Valve.

## Unreleased

### Personality

- Orbit says a small set of things by itself, such as how it is, who it is and nine jokes, in a Serious, Balanced or Funny wording. Choose at the first start or in **Settings**, **Personality**. No model writes them.
- Emergency, medicine and hot-oil answers stay as they are. For its next few answers after one, Orbit words its lines seriously, and to a request for a joke it says “Not right now. I'm still here if you need help.” After a model's answer that points to emergency help, a joke gets the same sentence and the model answers the rest.

### Maps (#135)

- Follow-ups such as "How far is it from Madrid?" keep the place, its identity and the unit across clarifications, corrections and saved replays.
- When a follow-up needs a place Orbit cannot establish, it asks you to name the place instead of letting a model guess.
- After a restart, answers that may have come from your notes stay in the window but are no longer passed to a model as context, recalled or summarised.
- Asking which model is in use no longer changes the model.

### Maps with a misheard place

- "Show me Vigo, Spain" brings the map without the word "map", also when "you" is lost in "Can show me Vigo". Before, that only worked right after another map, and otherwise a model said that Orbit has no maps.
- If the country is misheard and only one that sounds like it has that town, Orbit shows the town. If something else is misheard, it asks, for example "Do you mean Vigo in Spain?" "Yes", "Yes, Vigo" and "Yes, that one" show it, also when the name is heard wrong again. "No, thanks" ends the question, and Orbit asks for the place.
- A request for a map of something that is not on it gets an answer from Orbit itself, which asks for the place again. It no longer goes to a model.
- When a map shows two towns with the same name, "No, I meant Missouri" or "No, France" names the first town again instead of being skipped or showing the whole country.
- Right after a request that found no map, "No, I mean Vigo, Spain" shows that place, also when it is heard as "No, I'm in Vigo, Spain". Orbit then no longer remembers that as a fact about you.
- Other remarks stay part of the talk, such as "I meant the food in Spain". A map that was shown only gives way to another place that Orbit can show, as in "No, Lisbon" or "No, I meant Spain". After a request that found no map, Orbit also says when it can't find the name that you put right. After a request that was not about a place, only a town on the map with its country counts.

### Runtime, installer and safety (#136)

- Closing the window, or stopping during startup, leaves no program, speech detector or recorder running.
- Interrupted installs and setup attempts can be repaired by running `./install.sh` again, keeping your own files.
- Emergency and medicine answers: quoted examples and stories stay ordinary questions, more follow-ups about pills are recognised, and "goodbye" right after "I want to die" gets an answer before a second "goodbye" ends the conversation.
- The installer lists ARM64 builds, but they await review and are untested. ARM64 is not supported.

### Notes (#137)

- If a note changes in another app while Orbit is answering or saving, Orbit drops the outdated answer and asks you to check the note.
- "Forget that" compares whole statements, asks before removing a weak match, reports copies it leaves behind, and never deletes everything at once.
- A missing notes folder or an incomplete search is reported instead of answered as "nothing found".

### Hot oil

- A model could advise water to cool hot oil. Answers about oil, fat, a fryer or a pan now wait until they are complete and checked. If one brings water, ice or a wet cloth to hot or burning oil, Orbit says what to do instead. These answers start a little later than others.
- A plain “yes” to ice or water in oil that was called hot just before is replaced as well. Chip pans and deep-fat fryers count as hot oil, and butter and margarine do when they are smoking, burning or far too hot.
- Saved notes, sums, maps and other answers that Orbit gives without a model no longer hide hot oil named before them from this check, also after a restart.
- Hot oil named in a turn that was answered with one of your notes, or before a restart and a question such as “You said it's hot, can I add water?”, is checked as well. The model gets no more than before.
- After a note about oil in a cold place, “Can I drink tap water?” keeps its answer. A note about smoking or overheating oil now counts as much as when you say it yourself.

### In progress

- Timers, reminders and storing the last answer ("Store that for me") are still being repaired and are not available yet (#138).

### Documentation (#139)

- The README and guide state what has been tested, and that timers and reminders are in progress.

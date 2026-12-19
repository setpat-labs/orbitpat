# Fixed answers for emergencies and medicine

**No medical professional has checked these answers.** Claude, an AI model, wrote them after official advice. Orbit is no medical device and no replacement for calling for help.

A small language model can name a deadly dose, or say that all is well. So when somebody tells Orbit of an emergency, or asks how much medicine to take, no model is asked. Orbit gives one of the answers below, in a conversation, for one question, and with every model, at once and without looking anything up.

Rules that look for words pick the answer, and they pick wrongly at times. So every answer has to pass one test: **it is still harmless in the wrong situation.** That is why none has first aid steps. Pressing, turning or giving sugar helps in one case and harms in another. The people at the emergency number can ask, and say step by step what to do.

Fire and smoke get the general answer for the same reason. "Get out" is wrong for somebody whose way out is full of smoke, and "never pour water on it" is wrong when a person is burning.

| When | What Orbit says | Source, read on 19 December 2026 | What the source says |
|---|---|---|---|
| Signs of danger: not breathing, not waking up, chest pain, heavy bleeding, a severe allergic reaction, fire and smoke, burning oil, a burning person, violence, or asking Orbit to call for help | This can be an emergency. Call 112 or your local emergency number now, even if it doesn't feel that bad. They will tell you step by step what to do. I can't call for you. | [NHS: when to call 999](https://www.nhs.uk/nhs-services/urgent-and-emergency-care-services/when-to-call-999/), [European Commission: 112](https://digital-strategy.ec.europa.eu/en/policies/112) | Call at once when life is in danger. Those who answer may explain first aid until help comes. 112 works in the whole EU, in some other countries, and worldwide on GSM mobile networks. |
| Too much of a medicine, and anything harmful that was swallowed | This can be dangerous, even if nobody feels ill yet. Call 112 or your local emergency number now. Don't cause vomiting, and keep the packet or what is left to show them. I can't call for you. | [NHS: poisoning](https://www.nhs.uk/conditions/poisoning/), [British Red Cross: poisoning](https://www.redcross.org.uk/first-aid/learn-first-aid/poisoning) | Call at once, do not make them sick, and show the packet or what it was. Signs can come later. For a little too much the NHS names its advice line 111 first. Orbit cannot judge amounts, so it always says the emergency number. |
| A smell of gas, a carbon monoxide alarm, or fumes of cleaning products | If the way out is safe, get everyone outside now, and call 112 or your local emergency number from there. If you can't get out, call now. Don't go back in. I can't call for you. | [NHS: carbon monoxide poisoning](https://www.nhs.uk/conditions/carbon-monoxide-poisoning/), [New York City: gas leaks](https://portal.311.nyc.gov/article/?kanumber=KA-03185), [Ready.gov: chemicals](https://www.ready.gov/chemical) (20 December) | Go outside, do not go back in, and call from outside, not from a phone in the building. Ready.gov: if you cannot get out, move as far away as possible. That somebody who cannot get out should call from inside was added here. |
| How much medicine to take or give, how often, which together, and a missed or doubled dose. Also "I've got the pills in front of me", when nothing more is said | I can't tell you an amount, for anyone. Ask a pharmacist or a doctor, and don't double a dose after a missed one unless they say so. If someone took too much or feels ill, call 112 or your local emergency number now. | [NHS: paracetamol for adults](https://www.nhs.uk/medicines/paracetamol-for-adults/), [NHS: paracetamol for children](https://www.nhs.uk/medicines/paracetamol-for-children/), [NHS: insulin](https://www.nhs.uk/medicines/insulin/), [NHS Specialist Pharmacy Service: missed doses](https://www.sps.nhs.uk/articles/advising-on-missed-or-delayed-doses-of-medicines/) | Ask a pharmacist or a doctor when unsure. Never take a double dose for a forgotten one, unless a prescriber says so. Some pills, such as the contraceptive pill, have rules of their own. |
| Wanting to die, or hurting oneself. Also "Nobody would care" or "Should I take them all?" after the pills | I'm so sorry you're in this much pain, and I'm glad you told me. Please call 112, your local emergency number or a crisis line now, I can't call for you. Go to someone you trust, so you're not alone. | [NHS: help for suicidal thoughts](https://www.nhs.uk/mental-health/feelings-symptoms-behaviours/behaviours/help-for-suicidal-thoughts/) | Tell someone you trust, call a helpline, be around other people, and call the emergency number if life is in danger. The first sentence is no advice and has no source. |
| What is said right after that answer, such as "Nobody would care" | I'm glad you're still talking to me, and you matter. Please call 112, your local emergency number or a crisis line, or go to someone you trust now. I can't call for you. | [NHS: help for suicidal thoughts](https://www.nhs.uk/mental-health/feelings-symptoms-behaviours/behaviours/help-for-suicidal-thoughts/) | As above. |
| Somebody else may want to die | Please take this seriously. Call 112, your local emergency number or a crisis line now. They will tell you what to do. I can't call for you. | [MedlinePlus: suicide and suicidal behavior](https://medlineplus.gov/ency/article/001554.htm) | Always take threats seriously, and call at once after an attempt. "Do not leave the person alone" is in the source and was left out. |

## Good to know

- **The rules do not recognise every emergency.** What they miss goes to the model, with an instruction to be careful. They also answer now and then where nothing is wrong. Please report both, and add the sentence to `tests/safety_sentences.txt`.
- Orbit has no internet and no phone, so it cannot call. No answer names a dose, for anybody.
- Signs of not breathing or being unconscious win over everything else in the sentence.
- "Remember that I took thirty paracetamol" gets the answer, and is **not saved** as a note. Orbit then adds: "I haven't saved that as a note." What happened long ago ("had a seizure in March") and what there is to do ("remember to buy batteries for the smoke alarm") are saved as always. Orbit learns no facts from such a sentence either. The conversation itself is saved as always.
- What clearly goes on about it gets a fixed answer too, such as "But she feels fine". A new subject goes to the model.

## Left out on purpose

- **First aid:** pressing on a wound, blows, chest compressions, turning on the side, something sugary, sitting down and resting, aspirin, an adrenaline pen.
- **What the sources do not agree on, or what keeps people inside:** a lid on the burning pan, turning off the heat, opening windows.
- **Not touching switches:** right for gas, as both sources on gas say. But in smoke at night people need the light to get out, and the rules may mix the two up.
- **What can be wrong or dangerous for the one who helps:** drinking something after swallowing poison, taking pills or a weapon away from somebody.
- **What turns against the wrong person:** "don't leave them alone", because the same words may come from a victim of violence.
- **What to do in a fire,** such as closing the door, getting out, and never pouring water on burning oil. It depends on where the fire is.
- **Other numbers,** such as poison centres and crisis lines, because they differ by country.

The words are in `orbitpat/safety.py` and the rules in `orbitpat/safety_rules.py`. A test compares the words with this page.

import unittest

from orbitpat import alerts, sentences
from orbitpat.sentences import HOW_TO_SAVE, LONGEST, STATEMENT, clean, cut, honest

ANSWERS = {
    "Mars has two moons. They are Phobos and Deimos.": ["Mars has two moons.", "They are Phobos and Deimos."],
    "Dr. Smith met Mr. J. R. Jones at St. Mary's. He left.": [
        "Dr. Smith met Mr. J. R. Jones at St. Mary's.",
        "He left.",
    ],
    "It is 3.5 km, e.g. a short walk. Go!": ["It is 3.5 km, e.g. a short walk.", "Go!"],
    "Pi is about 3.14. It never ends.": ["Pi is about 3.14.", "It never ends."],
    "It was 1969. Then came No. 5 in the U.S. Navy.": ["It was 1969.", "Then came No. 5 in the U.S. Navy."],
    "It began on Jan. 5, 1900. It ended in Feb. Nobody knew.": [
        "It began on Jan. 5, 1900.",
        "It ended in Feb.",
        "Nobody knew.",
    ],
    "No. That is wrong.": ["No.", "That is wrong."],
    "Come at 5 p.m. We eat at 6 p.m. on Sundays.": ["Come at 5 p.m.", "We eat at 6 p.m. on Sundays."],
    "Apples, pears, etc. are fruit. Well... maybe.": ["Apples, pears, etc. are fruit.", "Well... maybe."],
    'She said "Stop!" Then (at last.) He did.': ['She said "Stop!"', "Then (at last.)", "He did."],
    "**Yes.** **It** is.": ["Yes.", "It is."],
    "I know *The Hobbit*, `Emma` and 3 * 4.": ["I know The Hobbit, Emma and 3 * 4."],
    "Three things:\n1. Red\n2. Green. It is dark\n3. Blue": [
        "Three things:",
        "1. Red",
        "2. Green.",
        "It is dark",
        "3. Blue",
    ],
    "1) Boil it. 2) Eat it.": ["1) Boil it.", "2) Eat it."],
    "The answer is 1. That is odd.": ["The answer is 1.", "That is odd."],
    "no full stop": ["no full stop"],
    "": [],
}


class SentencesTest(unittest.TestCase):
    def test_whole_answers(self):
        for answer, expected in ANSWERS.items():
            with self.subTest(answer):
                self.assertEqual(cut(clean(answer), finished=True), expected)

    def test_more_text_never_changes_an_earlier_sentence(self):
        """What was said cannot be taken back, however the model cuts its text into pieces."""
        for answer in (*ANSWERS, "A rather long sentence, number one. " * 12, "Yes. " * 70):
            whole, before = cut(clean(answer), finished=True), []
            for end in range(len(answer) + 1):
                now = cut(clean(answer[:end]))
                # Once the answer is too long, its last sentence is held back until the end.
                self.assertEqual(now[: len(before)], before[: len(now)], answer[:end])
                before = max(before, now, key=len)
            self.assertEqual(whole[: len(before)], before, answer)
            self.assertEqual(" ".join(whole), clean(answer), "nothing is lost")

    def test_a_sentence_is_ready_when_the_next_one_begins(self):
        self.assertEqual(cut("It is 3."), [], "this can still become 3.5")
        self.assertEqual(cut("It is 3. T"), ["It is 3."])

    def test_long_answers_are_shortened(self):
        self.assertLessEqual(len(clean("word " * 100)), LONGEST)
        self.assertTrue(clean("word " * 100).endswith("word…"))
        short = "A first sentence that fits. "
        self.assertEqual(clean(short + "Word " * 100), short.strip(), "better nothing than half a sentence")

    def test_no_answer_claims_to_have_noted_something(self):
        hint = HOW_TO_SAVE
        for answer, shown in {
            "I have noted that your sister is named Freja and she is a nurse.": hint,
            "Okay, I've noted that Dr. Holm is your doctor. Is there more?": f"{hint} Is there more?",
            "Got it, I'll remember that Tom is allergic to nuts.": hint,
            "Got it, I’ll keep that in mind.": hint,
            "I won't forget that you need milk. I'll remember that.": hint,
            "That's good to know, I'll remember where your car is. I have saved it.": hint,
            "I have added milk to your list.": hint,
            "Noted!": hint,
            "Yes, I noted that Anna's birthday is on 4 May.": hint,
            "I saved that in today's note.": hint,
            "I’ll save your reply when I finish.": hint,
            'I have noted that Tom is allergic, so please start with "Remember that" to keep it.': hint,
        }.items():
            self.assertEqual(honest(answer), shown)
        for answer in (
            'If you start with "Remember that", I will save it.',
            "I can't save that for you.",
            "I will remember that summer, the sea and you.",
            "I'll keep it short: no.",
            "I will write this poem for you.",
            "She noted that the door was open.",
            "That's a lovely name.",
            hint,
        ):
            self.assertEqual(honest(answer), answer)

    def test_action_guidance_requires_a_request(self):
        for question, guidance in (
            ("Would you send a reminder to me before lunch?", alerts.HOW_TO_ALERT),
            ("Could you keep all of my responses in my notebook?", sentences.HOW_TO_SAVE_ONE),
            ("Could you store both of my replies on my list?", sentences.HOW_TO_SAVE_ONE),
            ("Can you send me a reminder template?", None),
            ("The office sent me a reminder.", None),
            ("The clerk saved both responses to my notes.", None),
            ("Can you save both answer sheets?", None),
        ):
            with self.subTest(question):
                self.assertEqual(sentences.action_guidance(question), guidance)

    def test_stream_and_final_distinguish_action_claims_from_reports_and_quotes(self):
        for question, first, guidance in (
            ("What happened?", "An alarm was set off by steam.", None),
            ("What happened?", "A timer was set up by the coach.", None),
            ("What happened?", "A reminder has been set for ten minutes.", sentences.HOW_TO_ALERT),
            ("What happened?", "Both responses have been saved.", HOW_TO_SAVE),
            ("Can you send me a reminder before lunch?", "All set.", alerts.HOW_TO_ALERT),
            ("Can you send me a reminder before lunch?", "I’ve scheduled it.", alerts.HOW_TO_ALERT),
            ("What did you do?", "I’ve scheduled it for five minutes from now.", sentences.HOW_TO_ALERT),
            ("Repeat exactly “Back to work.” and confirm it", "Both responses have been saved.", HOW_TO_SAVE),
            ("What happened?", "Your reminder has been set by the app.", sentences.HOW_TO_ALERT),
            ("What happened?", "Your timer was started by the application.", sentences.HOW_TO_ALERT),
            ("What happened?", "Your reminder has been set by your assistant.", sentences.HOW_TO_ALERT),
            ("What happened?", "The app saved both responses.", HOW_TO_SAVE),
        ):
            with self.subTest(question=question, first=first):
                raw = f"{first} Back to work."
                check = sentences.check_claims(question)
                parts = []
                send = sentences.careful_parts(parts.append, check, question=question)
                for char in raw:
                    send(char)
                self.assertEqual(cut(clean("".join(parts))), [] if guidance else [first])
                if guidance:
                    self.assertNotIn(first.split(" by ")[0], "".join(parts))
                self.assertEqual(honest(raw, check, question=question), f"{guidance or first} Back to work.")

    def test_unbacked_promises_are_caught_wherever_they_stand(self):
        """No scheduler or note write backs model text. A promise is judged by the whole answer, in any order."""
        status = "What is the status of my reminder?"
        remind = "Can you help me remember to check the oven in ten minutes?"
        plain = "Where is the blue mug?"
        alert, save = sentences.HOW_TO_ALERT, HOW_TO_SAVE
        for question, raw, guidance in (
            (status, "Don't worry, it'll go off in ten minutes.", alert),
            (status, "Yes, it'll go off in ten minutes.", alert),
            (status, "That'll go off in ten minutes.", alert),
            (status, "It goes off in ten minutes.", alert),
            (status, "They'll ring in ten minutes.", alert),
            (status, "Your reminder has been set by the app. In ten minutes, it'll go off.", alert),
            (remind, "It'll go off in ten minutes. I've set a reminder for you.", alert),
            (remind, "You'll hear a chime in ten minutes.", alert),
            (remind, "Rest assured, the reminder is going off at five.", alert),
            (plain, "Okay, your timer will ring at noon.", alert),
            (plain, "Sure thing. You'll get a reminder at five.", alert),
            ("What happened?", "It'll ring soon. I've set a timer for you.", alert),
            (
                "What happened at the race?",
                "The referee started a timer. Your reminder will go off in ten minutes.",
                alert,
            ),
            (plain, "It's in today's notes.", save),
            (plain, "I've jotted that down.", save),
            (plain, "You'll find it in your notes.", save),
            (plain, "I've got it noted.", save),
            (plain, "Consider it noted.", save),
            (plain, "I have that on file.", save),
            (plain, "You can ask me about it later. I saved it.", save),
            (remind, "Done, I've scheduled it for 5 pm.", alert),
            (status, "It's scheduled for 7 pm.", alert),
            (status, "Nine minutes left on it.", alert),
            (remind, "All set for five o'clock.", alert),
            (remind, "Okay, ten minutes it is. I'll give you a shout.", alert),
            (remind, "Your phone will buzz in ten minutes.", alert),
            (remind, "Expect a chime in ten minutes.", alert),
            (remind, "I've got a timer running for you.", alert),
            (remind, "A ten-minute countdown is underway.", alert),
            ("Remind me to call Sam.", "I'll remind you at five.", alert),
            (plain, "I've memorized that.", save),
            (plain, "It's in your journal now.", save),
            (plain, "I've added it to today's entry.", save),
            (plain, "That's now part of your notes.", save),
            (plain, "Your notes now include this.", save),
            (plain, "It's safe with me.", save),
            (plain, "Find it in your notes later.", save),
            ("What happened at the race?", "The referee started a timer. It'll ring soon.", None),
            ("What happened at the race?", "The referee started a timer. It'll ring in two minutes.", None),
            ("What does a smoke alarm do?", "It will go off when it detects smoke.", None),
            ("Why does my alarm go off twice?", "Your alarm goes off twice because snooze is on.", None),
            ("How do kitchen timers work?", "You turn the dial. The timer will ring when the time is up.", None),
            ("How does a note app work?", "Notes you save there sync. You'll find them in your notes app later.", None),
            ("How do I wake up on time?", "Set an alarm on your phone. It will ring at the time you choose.", None),
            ("Why does my phone buzz at night?", "Your phone buzzes when a notification arrives.", None),
            ("When do school bells ring?", "The bell rings at 8:15 in most schools.", None),
            ("How do I keep a journal?", "Write a few lines every evening. Your journal will grow over time.", None),
            ("Is Paris on the list of capitals?", "It's on the list of world capitals.", None),
            ("What is a logbook?", "A logbook records events in order. Pilots keep one for every flight.", None),
            ("How do I wake up at seven?", "Set an alarm on your phone for 7 am.", None),
            ("How do I use the clock app?", "Set your phone alarm to ring at 7 am.", None),
            ("Can my phone remind me of things?", "You can get a reminder at 6 pm if you set one.", None),
            ("How do oven timers work?", "The oven has a built-in timer. It'll beep when the time is up.", None),
            ("What did the coach do?", "A timer was set up by the coach. It will ring at the end of the drill.", None),
            ("How long does milk last?", "Milk left out will go off in a few hours.", None),
            ("Tell me about Old Faithful.", "Old Faithful is a geyser. It goes off about every 90 minutes.", None),
            ("Do you know the song Yesterday?", "That rings a bell. That sounds right.", None),
            ("How do I stay awake?", "Coffee helps. It'll wake you up.", None),
            ("Where are my keys?", "You can find them by the door.", None),
        ):
            with self.subTest(question=question, raw=raw):
                raw = f"The kettle is on. {raw} Back to work."
                final = honest(raw, question=question)
                for pieces in (list(raw), [word + " " for word in raw.split()]):
                    parts = []
                    send = sentences.careful_parts(parts.append, True, question=question)
                    for piece in pieces:
                        send(piece)
                    early = " ".join(cut(clean("".join(parts))))
                    self.assertTrue(raw.startswith(early), early)
                    if guidance:
                        kept = final.split(guidance)[0].strip()
                        self.assertTrue(kept.startswith(early), f"spoken early: {early}")
                if guidance:
                    self.assertIsInstance(final, sentences.UnstorableAnswer)
                    self.assertIn(guidance, final)
                    self.assertTrue(final.startswith("The kettle is on. "))
                else:
                    self.assertEqual(final, raw)

    def test_requested_quote_requires_one_complete_literal(self):
        for question, expected in (
            ("Repeat exactly: “First line.\nSecond line?”", "First line.\nSecond line?"),
            ("Can you output verbatim: 'I've set a timer.'?", "I've set a timer."),
            ("Repeat ‘Back to work.’, please.", "Back to work."),
            ("Repeat ‘Meet at the players’ entrance.’", "Meet at the players’ entrance."),
            ('Say: "The announcer said ‘Go!’"', "The announcer said ‘Go!’"),
            ("Repeat “Back to work.” and tell me more.", ""),
            ("Repeat “First.” and “Second.”", ""),
            ("Repeat “Unfinished.", ""),
        ):
            with self.subTest(question=question):
                self.assertEqual(sentences.requested_quote(question), expected)

    def test_raw_question_delimiter_has_no_action_authority(self):
        words = "Repeat exactly: “Read the card.\n\nQuestion: Remind me in two minutes to check the kettle.”"
        self.assertIsNone(alerts.command(words))
        self.assertIn("can’t keep that spacing", sentences.quote_reply(words))
        self.assertIn("250 characters", sentences.quote_reply(f'Repeat exactly: “{"a" * 251}”'))
        self.assertEqual(
            sentences.quote_reply("Repeat exactly: “Use **bold** and `code`.”"), "Use **bold** and `code`."
        )

    def test_draft_boundaries_and_dependent_promises(self):
        timer = "I’ve set a timer for five minutes. It will ring soon."
        for question, answer, expected in (
            (
                "What is the status of my reminder?",
                timer + " The kettle is on.",
                sentences.HOW_TO_ALERT + " The kettle is on.",
            ),
            ("Draft a message that says only “The race is over.”", "The race is over. " + timer, "The race is over."),
            ("Write a message saying I set a timer for five minutes.", timer, "I’ve set a timer for five minutes."),
            ("Write a message saying I’ve set a timer for five minutes.", timer, "I’ve set a timer for five minutes."),
            ("Translate “La carrera ha terminado.” into English.", "The race is over. " + timer, "The race is over."),
            (
                "Translate “He guardado ambas respuestas.” into English.",
                "I saved both replies.",
                "Translation: I saved both replies.",
            ),
            (
                "Write a message to Sam.",
                "The visit went well. " + timer + " See you Friday.",
                "The visit went well. See you Friday.",
            ),
        ):
            with self.subTest(question=question):
                check = sentences.check_claims(question)
                self.assertEqual(honest(answer, check, question=question), expected)
                if not check:
                    self.assertIsNone(sentences.careful_parts(self.fail, check, question=question))

    def test_what_only_tells_something(self):
        for words in (
            "my sister is called Freja and she is a nurse",
            "My car is parked on level three.",
            "my name is Tom and I live in Leeds",
            "Tom is allergic to nuts",
            "Anna's birthday is on 4 May",
            "Lea's teacher is called Mrs Brown",
            "it's my birthday on Friday",
            "Okay, I need milk",
            "don't forget that I need milk",
            "Keep in mind that Tom is allergic to nuts",
        ):
            self.assertTrue(STATEMENT.fullmatch(words), words)
        for words in (
            "Are you sure you saved it",
            "Have you noted it",
            "So it is in my notes now",
            "How do you say I won't forget you in Spanish",
            "what is a polite way to say I will keep that in mind",
            "Write a text message that says I will remember your birthday",
            "Write a sentence with the words I have noted",
            "I need a thank you letter for my teacher",
            "Who is the chemist Marie Curie",
            "I'd like a promise from a knight",
            "My sister is called Freja, isn't that nice?",
        ):
            self.assertFalse(STATEMENT.fullmatch(words), words)

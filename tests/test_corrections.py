"""Which words correct a mishearing, and what the previous sentence becomes."""

import random
import unittest

from orbitpat.corrections import alike, corrected

# The previous sentence, what the user says next, and what the sentence becomes.
CORRECTIONS = (
    ("How do I make copy?", "No, I said coffee.", "How do I make coffee?"),
    ("How do I make copy?", "I meant coffee", "How do I make coffee?"),
    ("How do I make copy?", "Not copy, coffee.", "How do I make coffee?"),
    ("How do I make copy?", "No, not copy. Coffee!", "How do I make coffee?"),
    ("How do I make copy?", "No, not copy but coffee.", "How do I make coffee?"),
    ("How do I make copy?", "I said coffee, not copy.", "How do I make coffee?"),
    ("How do I make copy?", "not copy coffee", "How do I make coffee?"),
    ("How do I make copy?", "No, I said how do I make coffee", "How do I make coffee?"),
    ("How do I make copy?", "Sorry, I meant: How do I make coffee?", "How do I make coffee?"),
    ("My name is Anna.", "No, I said Ana.", "My name is Ana."),
    ("My name is Ana.", "I said my name is Anna.", "My name is Anna."),
    ("my sister lives in Perris", "I meant Paris.", "My sister lives in Paris"),
    ("My sister lives in Perris.", "Not Perris. Paris.", "My sister lives in Paris."),
    ("What is the whether in Oslo?", "I said weather.", "What is the weather in Oslo?"),
    ("Tell me about new work.", "No, I said New York.", "Tell me about New York."),
    ("Is the see cold, or the lake?", "Not see, sea.", "Is the sea cold, or the lake?"),
    ("I told Tom about the trip.", "I said Tim.", "I told Tim about the trip."),
    ("I said hello to Tom today.", "I said hello to Tim today.", "I said hello to Tim today."),
    ("Where is the station?", "I said where is the stadium.", "Where is the stadium?"),
    ("How do I make copy for the office?", "No, I said coffee.", "How do I make coffee for the office?"),
    ("How much flower goes into the bread?", "I meant flour.", "How much flour goes into the bread?"),
    ("Are there fifty people?", "No, I said fifteen.", "Are there fifteen people?"),
    ("Is Austria far from here?", "I meant Australia.", "Is Australia far from here?"),
    ("Who was the first night of the round table?", "I said knight.", "Who was the first knight of the round table?"),
    ("How do I right a letter?", "Not right, write.", "How do I write a letter?"),
    ("What does the male cost to France?", "I meant mail.", "What does the mail cost to France?"),
    ("Tell me about the dessert in Chile.", "I said desert.", "Tell me about the desert in Chile."),
    ("How long is the ship?", "No, I said sheep.", "How long is the sheep?"),
    ("Is the class half full?", "I said glass.", "Is the glass half full?"),
    ("Who won the prize war?", "I meant price.", "Who won the price war?"),
    ("What is the weather in Homburg?", "I said Hamburg.", "What is the weather in Hamburg?"),
    ("Can I roam around Rome?", "Not roam, room.", "Can I room around Rome?"),  # The wrong word is named.
    # Pieces without a word, such as a dash for a pause, are not counted as words.
    ("How do I make copy?", "No, I said - coffee.", "How do I make coffee?"),
    ("How do I make copy?", "I said coffee -", "How do I make coffee?"),
    ("How do I make copy?", "Not copy, - coffee", "How do I make coffee?"),
    ("Where is the copy shop?", "I said coffee - shop.", "Where is the coffee shop?"),
    ("How do I make copy?", "No, I said how do I make - coffee.", "How do I make coffee?"),
    ("How do I make copy?", "I said how do I - make coffee", "How do I make coffee?"),
    ("How do I make copy?", "I said how do I make … coffee.", "How do I make coffee?"),
    ("Is Tom - my brother - coming?", "I said Tim.", "Is Tim my brother coming?"),
    ("Is Tom coming?", "I said 'Tim'.", "Is Tim coming?"),
    # An everyday word after "I said" still corrects. After "I meant" it does not, see below.
    ("How do I walk from home?", "No, I said work.", "How do I work from home?"),
    ("What is a good bag for travel?", "Not bag, big.", "What is a good big for travel?"),
    ("My daughter is called Kathy.", "No, I said Cassie.", "My daughter is called Cassie."),
    ("How old is New Deli?", "I said New Delhi.", "How old is New Delhi?"),
    ("I have a pan pal in Peru.", "Not pan, pen.", "I have a pen pal in Peru."),
)
# What the independent review of the first version found: each was taken for a correction, and must not be.
REVIEW = (
    ("How far is Paris from Berlin?", "I meant by train."),
    ("What is the weather in Thailand?", "I said thanks."),
    ("Do I really need a visa for Japan?", "Not really, but thanks."),
    ("Can you tell me what is on TV today?", "No, not today, maybe tomorrow."),
    ("Who wrote Hamlet?", "I said hello."),
    ("How do I cook rice?", "I meant brown rice."),
    ("My wife says we should move to Oslo.", "I said maybe."),
    ("I told Tom I would call him.", "I said tomorrow."),
    ("Can I trust the news?", "No, I meant in general."),
    ("Tell me about my day tomorrow.", "I meant today."),
    ("Is this bad?", "Not bad, thanks."),
    ("Tell me about Mars and Venus.", "Not Mars, only Venus."),
    ("I have a cat.", "No, I said hat."),  # "Have" and "cat" are as close as each other.
    ("How far is Paris from Berlin?", "I meant in kilometres."),
    ("What is the capital of France?", "I meant the capital of Spain."),
    ("What is the capital of France?", "I meant Spain."),
    ("What is the capital of France?", "I meant Germany."),
    ("Tell me a joke about cats.", "I said please."),
    ("Should I buy the red car or the blue car?", "I meant cheaper."),
    ("How do I cook rice?", "I meant quickly."),
    ("What should I cook tonight?", "I said something quick."),
    ("Is it going to rain in Hamburg?", "I meant Saturday."),
    ("Is it going to snow on Sunday?", "I meant Saturday."),
    ("What time does the pharmacy close?", "I meant the post office."),
    ("Remind me what we said about Peter.", "I meant Paul."),
    ("How long do I boil an egg?", "I meant soft."),
    ("How long do I boil an egg?", "I meant a soft egg."),
    ("Play something relaxing.", "I meant really relaxing."),
    ("What is two plus two?", "I said two plus three."),
    ("I like tea.", "Not tea, coffee."),
    ("Do you like dogs?", "Not dogs, cats."),
    ("Is the shop open?", "Not now, later."),
    ("Is the shop open now?", "Not now, later."),
    ("I want to go out now or later.", "Not now, later."),
    ("How are you?", "Not bad, thanks."),
    ("Is this too bad for you?", "Not bad, good."),
    ("Tell me about Mars.", "Not Mars, Venus."),
    ("What do you think of my plan?", "I meant what I said."),
    ("What is the price of gold?", "I meant silver."),
    ("What is the price of gold?", "I meant sold."),
    ("Where can I park my car?", "I said my bike."),
    ("Should I go to the doctor?", "I meant dentist."),
    ("How do I get to the centre?", "I meant on foot."),
    ("Who is the president?", "I meant of France."),
    ("How old is the pope?", "I meant the old pope."),
)
# From the second review: everyday words that sound like a word of the question, but add to it.
EVERYDAY = (
    ("Do you love music?", "I meant live."),
    ("What is a good bag for travel?", "I meant big."),
    ("How do I fix a boat or a canoe?", "I meant both."),
    ("What should I do this week?", "I meant work."),
    ("What is a good chip shop?", "I meant cheap."),
    ("What is the best road bike?", "I meant red."),
    ("Is it fine to run every day?", "I meant fun."),
    ("Is the bed too hard?", "I meant bad."),
    ("What is a good hat for the sun?", "I meant hot."),
    ("How do I get to the hall?", "I meant whole."),
    ("Is the sheep far away?", "I meant cheap."),
)
ORDINARY = (
    ("Shall I cook pasta?", "No, I don't like it."),
    ("Shall I cook pasta?", "No."),
    ("Shall I cook pasta?", "No, I said no."),
    ("What time is it?", "No, I said hello."),
    ("Which car is faster?", "I meant the red one."),
    ("Tell me a story.", "I said hello to her yesterday and she did not answer."),
    ("Should I drink tea or coffee?", "Not coffee, tea."),
    ("Should I drink tea or coffee?", "Tea, not coffee."),
    ("Can I roam around Rome?", "I said room."),  # "Roam" or "Rome": not sure.
    ("How do I make coffee?", "I said coffee."),  # Nothing to put right.
    ("How do I make coffee?", "Not tea, coffee."),
    ("How do I make coffee?", "I'm not sure, maybe with milk."),
    ("How do I make coffee?", "Why not?"),
    ("How do I make coffee?", "What did I say?"),
    ("Copy that, and copy this.", "Not copy, coffee."),
    ("Is it really true?", "Not really sure."),
    ("Is it really true?", "Not really."),
    ("", "No, I said coffee."),
    ("Can we go to the lake?", "I said why."),
    ("How is the weather?", "I said hi."),
    ("Do you know a good film?", "I meant a new one."),
    ("Do you know a good film?", "I meant a funny film."),
    ("What can I cook with eggs?", "I meant without meat."),
    ("What can I cook with eggs?", "I meant for dinner."),
    ("Tell me about Berlin.", "I meant its history."),
    ("Tell me about Berlin.", "I meant Dublin."),
    ("How tall is Mount Everest?", "I meant in feet."),
    ("How tall is Mount Everest?", "I said in metres, please."),
    ("When does the train leave?", "I meant the bus."),
    ("When does the train leave?", "I meant tomorrow morning."),
    ("When does the train leave?", "No, I meant the last one."),
    ("Who painted the Mona Lisa?", "I meant the other one."),
    ("Who painted the Mona Lisa?", "I said thank you."),
    ("What is a good name for a dog?", "I meant a cat."),
    ("What is a good name for a dog?", "I meant a big dog."),
    ("Is it cold outside?", "I meant right now."),
    ("Is it cold outside?", "Not cold, just windy."),
    ("Is it cold outside?", "No, not really."),
    ("Is it cold outside?", "Not yet, I think."),
    ("Do you like music?", "Not that kind, no."),
    ("Do you like music?", "I said I do."),
    ("Are you sure about that?", "I said so."),
    ("Are you sure about that?", "I meant it."),
    ("Are you sure about that?", "I meant what I said."),
    ("Should I take the job in Munich?", "I said I would think about it."),
    ("Should I take the job in Munich?", "I meant the other job."),
    ("Should I take the job in Munich?", "Not Munich, the one in Vienna."),
    ("How many days are in March?", "I meant May."),
    ("How many days are in March?", "I meant this year."),
    ("Tell me about my sister's birthday.", "I meant my brother."),
    ("Tell me about my sister's birthday.", "I said my mother's."),
    ("What should I read next?", "I meant something short."),
    ("What should I read next?", "I said a novel, not a poem."),
    ("What should I read next?", "Not a novel, a short story."),
    ("Is the light too bright?", "I meant the screen."),
    ("Is the light too bright?", "I said right."),  # "Light" or "bright": not sure.
    ("How much is a ticket to Rome?", "I meant by plane."),
    ("How much is a ticket to Rome?", "I meant one way."),
    ("How much is a ticket to Rome?", "I said two tickets."),
    ("Play the next song.", "I meant the one before."),
    ("Play the next song.", "Not this one, the next."),
    ("My brother lives in Leeds.", "I said he moved."),
    ("My brother lives in Leeds.", "I meant my older brother."),
    ("I walk to work every day.", "I said almost every day."),
    ("I walk to work every day.", "I meant on weekdays."),
    ("We are moving to Oslo in March.", "I said maybe in April."),
    ("We are moving to Oslo in March.", "Not in March, in May."),
    ("What does a fox eat?", "I meant a baby fox."),
    ("What does a fox eat?", "I said in winter."),
    ("Can you count to ten?", "I meant backwards."),
    ("Can you count to ten?", "I said to twenty."),
    ("Thank you for the answer.", "I meant it."),
    ("That was a good one.", "No, I meant the first joke."),
    ("That was a good one.", "I said it was good."),
)


class CorrectionsTest(unittest.TestCase):
    def test_a_misheard_word_is_put_right(self):
        for before, words, after in CORRECTIONS:
            self.assertEqual(corrected(before, words), after, f"{before} + {words}")

    def test_what_the_review_found_stays_an_ordinary_turn(self):
        for before, words in REVIEW:
            self.assertIsNone(corrected(before, words), f"{before} + {words}")

    def test_everyday_words_that_only_sound_alike_add_to_the_question(self):
        for before, words in EVERYDAY:
            self.assertIsNone(corrected(before, words), f"{before} + {words}")

    def test_no_words_at_all_can_make_it_fail(self):
        pieces = (
            "no, No. I said meant not Not but and coffee copy - — ... 'tea' \"tea\" tea, (tea) the Tom Tim's don't ’"
        )
        pieces = [
            *pieces.split(),
            "I said",
            "I meant",
            "and not",
            "?",
            "!",
            "x",
            "42",
            "é",
            "office",
            "copy.",
            ";",
            ":",
        ]
        sentences = ["How do I make copy?", "copy", "", "?", "I said copy to Tom - today.", "- - -", "Copy copy copy."]
        sentences += ["Tom and Tim's copy — 42 office!", "a b"]
        chance = random.Random(7)  # noqa: S311 - the same made-up sentences every time
        for _ in range(20000):
            few = chance.random() < 0.5  # Half of them are short and close to a real correction.
            choice = ["coffee", "copy", "-", "—", "...", "shop", "Tim", "office,"] if few else pieces
            words = " ".join(chance.choice(choice) for _ in range(chance.randint(1, 3 if few else 9)))
            words = chance.choice(("", "", "No, I said ", "I meant ", "Not copy, ", "not ")) + words
            before = chance.choice(sentences)
            try:
                after = corrected(before, words)
            except Exception as error:
                self.fail(f"{type(error).__name__} for {before!r} + {words!r}")
            self.assertTrue(after is None or after.strip(), f"{before!r} + {words!r}")

    def test_an_ordinary_turn_stays_one(self):
        self.assertGreaterEqual(len(ORDINARY), 58)
        for before, words in ORDINARY:
            self.assertIsNone(corrected(before, words), f"{before} + {words}")

    def test_words_must_sound_alike_and_not_only_begin_alike(self):
        for one, other in (("copy", "coffee"), ("perris", "paris"), ("whether", "weather"), ("work", "york")):
            self.assertGreaterEqual(alike(one, other), 0.7, one)
        for one, other in (
            ("my", "maybe"),
            ("tom", "tomorrow"),
            ("have", "hat"),
            ("why", "we"),
            ("gold", "sold"),
            ("cat", "hat"),
        ):
            self.assertLess(alike(one, other), 0.7, one)

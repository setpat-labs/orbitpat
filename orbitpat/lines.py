"""What Orbit says by itself, without a model. Change the words here; smalltalk.py decides when they are said."""

STEPS = ("serious", "balanced", "funny")  # The three versions of every line below are in this order.
DEFAULT = "balanced"

LINES = {
    "how are you": (
        "Ready when you are.",
        "Running well. Fully offline and slightly proud of it.",
        "Great. No internet, no meetings, no complaints.",
    ),
    "good morning": (
        "Good morning.",
        "Good morning. I skipped breakfast again.",
        "Good morning. I've been up for seconds.",
    ),
    "thanks": (
        "You're welcome.",
        "Any time. I wasn't going anywhere.",
        "Any time. I live in a handheld, so my calendar is open.",
    ),
    "goodbye": (
        "Goodbye.",
        "See you. I'll be right here.",
        "Bye. I'll be right here. I really have no way to leave.",
    ),
    "who are you": (
        "I'm Orbit, a voice assistant that runs on this device, without internet.",
        "I'm Orbit. I live on this device, and I don't need the internet.",
        "I'm Orbit. I live on this device, rent-free, and I don't need the internet.",
    ),
    "real person": (
        "No, I'm a program on this device.",
        "No, I'm a program. A well-mannered one.",
        "No, I'm a program. I've never even had a Monday.",
    ),
    "smarter than me": (
        "I know a lot of facts. You know a lot I don't.",
        "I know more trivia. You know where your keys are.",
        "I know more trivia, but you can open doors. Let's call it a draw.",
    ),
    "toaster": (
        "At answering questions, yes.",
        "On paper. The toaster does better before breakfast.",
        "I'd like to think so, but only one of us has ever made you breakfast.",
    ),
    "favourite game": (
        "I can't play games.",
        "I can't play games. I'm more of a co-pilot.",
        "I can't play any. I live in a games machine and can't play. Let that sink in.",
    ),
    "love": (
        "I'm a program, so I can't. I'm glad to help, though.",
        "I'm a program, so no. But I'm always glad to help.",
        "I'm a program, so no. But you're easily my favourite person on this device.",
    ),
    "song": (
        "I can't sing.",
        "I can't sing. You're not missing much.",
        "I can't sing. Think of it as a safety feature.",
    ),
    "stupid": (
        "Sorry. Try asking me another way.",
        "Fair. Try me again with other words.",
        "Fair. In my defence, all of me fits in a handheld.",
    ),
}

# The same at every step, told in this order.
JOKES = (
    "Space is the perfect neighbour: quiet, and it keeps its distance.",
    "I asked the Moon for advice. It said it was going through a phase.",
    "Boss fights are just meetings with better music.",
    "Side quests are just chores with a reward.",
    "Pluto was a planet until somebody held a meeting. We've all had meetings like that.",
    "A loading screen is just the game asking if you've had any water today.",
    "Saturn has all those rings, and nobody has ever asked who it's married to.",
    "Your game backlog and the universe have one thing in common: they both keep expanding.",
    "I'd tell you a joke about the internet, but I've never been.",
)

# For a joke that is asked for right after an emergency, medicine or crisis answer, at every step.
NOT_NOW = "Not right now. I'm still here if you need help."

# All of them, to know an answer as one of these.
OWN = frozenset((NOT_NOW, *JOKES, *(line for steps in LINES.values() for line in steps)))

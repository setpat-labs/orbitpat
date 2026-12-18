"""What happens in each clip of the tour. Add a function here for a new feature."""

import os
import subprocess as sp

from orbitpat import processes

try:
    from orbitpat.skins import SKINS
except ImportError:
    SKINS = {}  # An older version. Its skins scene cannot run, the others can.


def xterm(t, place, *command):
    env = dict(os.environ, PS1="$ ", ORBITPAT_DATA_DIR=f"/tmp/tour-{os.getpid()}")
    look = ["-fa", "Noto Sans Mono", "-fs", "14", "-bg", "#10293f", "-fg", "#d7e9f9", "-geometry", place]
    terminal = t.helper = sp.Popen(["xterm", *look, "-e", *command], env=env)
    t.wait(lambda: sp.run(["xdotool", "search", "--class", "xterm"], stdout=sp.DEVNULL).returncode == 0, "a terminal")
    return terminal


def install(t):
    """The real installer, downloading its smallest part into a new folder."""
    xterm(t, "104x25+40+20", "bash", "--norc")
    sp.run(["xdotool", "mousemove", "640", "420"], check=True)
    t.pause(1)

    def enter(text):
        typing = sp.Popen(["xdotool", "type", "--delay", "45", text + "\n"])
        t.wait(lambda: typing.poll() is not None, "typing")
        t.pause(1)

    t.say("Orbitpat installs from a terminal, in Desktop Mode. First, look at what it will download.")
    enter("./install.sh --list | head -20")
    t.shot("list")
    t.say("Every part is listed with its licence, its source and its size.")
    enter("clear; ./install.sh --only silero-vad")
    t.shot("licence")
    t.say("The installer asks before each part. Type yes to agree. Here we install only the smallest one.")
    enter("yes")
    t.pause(3)
    t.shot("installed")
    t.say("The full installation needs about thirteen gigabytes. You can stop, and continue later.")


def first_start(t):
    app = t.open()
    t.shot("window")
    t.say("This is Orbit. Everything you see here runs on the device, without a network connection.")
    t.point(app.tabs["hermes"])
    t.say("Hermes is for conversations. It remembers your chat until you clear it.")
    t.point(app.tabs["everyday"])
    t.say("Quick, Everyday and Deep each answer a single question, and then forget it.")
    t.click(app.menu_button)
    t.choose(app.menu, 0)
    t.shot("voice-menu")
    t.say("In the menu, under Voice, choose Joe, Alba, or text only.")
    t.choose(app.voice_menu, 0)
    t.point(app.left)
    t.say("And this button starts a conversation.")


def audio_check(t):
    app = t.open()
    t.say("Before your first question, choose Check audio in the menu.")
    t.click(app.menu_button)
    t.choose(app.menu, 4)
    t.shot("start")
    t.click(app.right)
    t.wait(lambda: app.state == "playing", "the test sentence", cut=True)
    t.caption("Orbit: Orbit is ready.", 1.5)
    t.shot("speakers")
    t.wait(lambda: app.state == "idle", "the end of the test sentence")
    t.say("You should hear that. Now hold the button, and say something.")
    t.ask("What is the capital of China?", app.left)
    t.wait(lambda: app.state == "idle", "the words", cut=True)
    t.shot("microphone")
    t.say("Orbit shows what it heard. These test words never reach a model.")
    t.click(app.back_button)


def listening(t):
    """Waits until the microphone is open again. Orbit does not listen while it speaks."""
    t.wait(lambda: t.app.state == "recording", "the microphone", cut=True)
    t.pause(0.5)


def talk(t):
    app = t.open()
    t.say("Talking with Hermes is now a real conversation. You press the button once.")
    t.click(app.left)
    listening(t)
    t.shot("listening")
    t.say("Wait until Orbit says it is listening. Then say what you want, and pause.")
    t.ask("Explain in one sentence why the sky is blue.")
    t.reply("reply")
    listening(t)
    t.shot("again")
    t.say("Orbit sends your words, answers, and listens again by itself. So you just go on.")
    t.ask("Can you say that in five words?")
    t.reply("follow-up")
    listening(t)
    t.say("It keeps listening for as long as you like. To finish, say stop, or press the button again.")
    t.ask("Okay, stop.")
    t.wait(lambda: not app.auto, "the end of the conversation", cut=True)
    t.shot("ended")
    t.say("In a noisy room, you can switch back to push to talk in the menu.")


def corrections(t):
    """The mishearing is staged: the visitor really says "copy"."""
    app = t.open()
    t.say("Orbit sends what it hears without asking first. So what happens when it hears a word wrong?")
    t.click(app.left)
    listening(t)
    t.ask("How do I make copy?")
    t.reply("misheard")
    listening(t)
    t.say("Here it heard copy, but I wanted coffee. I just say what I meant.")
    t.ask("No, I said coffee.")
    t.reply("corrected")
    listening(t)
    t.shot("again")
    t.say("The wrong sentence is gone from the conversation, and Hermes answers the right one.")
    t.say("A fact that Orbit learned from the wrong sentence is removed as well. Everything else stays.")
    t.ask("That's all, thanks.")
    t.wait(lambda: not app.auto, "the end of the conversation", cut=True)
    t.say("An ordinary answer that starts with no is not a correction.")


def push_to_talk(t):
    app = t.open()
    t.say("In a noisy room, open the menu and choose Push to talk. Orbit remembers that.")
    t.click(app.menu_button)
    t.shot("menu")
    t.choose(app.menu, 3)
    t.say("Now hold the button, ask your question, and let go.")
    t.ask("How many moons orbit the planet Mars?", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.shot("review")
    t.say("Read what Orbit heard. Then choose Ask Hermes, or Discard.")
    t.click(app.left)
    t.reply("reply")


def restart(t):
    app = t.open(push=True)
    t.say("Orbit now remembers your conversation, even after you close it.")
    t.ask("My dog is called Biscuit, and she is afraid of thunder. How can I help her?", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.click(app.left)
    t.reply("before")
    t.say("Now we close Orbit, and start it again.")
    app.close()
    processes.closing.clear()
    app = t.open(push=True)
    t.shot("restarted")
    t.say("The conversation is back. Ask about it.")
    t.ask("What were we talking about yesterday?", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.click(app.left)
    t.reply("answer")
    t.click(app.menu_button)
    t.shot("clear-chat")
    t.say("The conversation is saved in one file on this device. Clear chat, in the menu, deletes it.")
    t.choose(app.menu, app.menu.index("end"))
    t.shot("cleared")


def models(t):
    app = t.open()
    t.click(app.route_button)
    t.shot("model-menu")
    t.say("With Hermes, the Model menu picks the size. Auto decides for each question.")
    t.choose(app.policy_menu, 0)
    t.click(app.tabs["quick"])
    t.say("These tabs ask one model, once. Quick is the smallest.")
    t.ask("How many moons orbit the planet Mars?", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.click(app.left)
    t.reply("quick")
    t.click(app.tabs["everyday"])
    t.shot("everyday")
    t.say("Everyday is the middle size.")
    t.click(app.tabs["deep"])
    t.shot("deep")
    t.say("Deep is the largest and slowest. All of them can be wrong, so check what matters.")


def skins(t):
    app = t.open()
    t.click(app.menu_button)
    t.choose(app.menu, 1)
    t.shot("menu")
    t.say("Skin, in the menu, changes how Orbit looks. There are six skins.")
    lines = {
        "paper": "Paper is light, for bright rooms.",
        "terminal": "Terminal is green on black.",
        "contrast": "High contrast has larger text, and is the easiest to read.",
        "bubblegum": "And Bubblegum is just for fun.",
    }
    for name, line in lines.items():
        if not app.skin_menu.winfo_ismapped():
            t.click(app.menu_button)
            t.choose(app.menu, 1)
        t.choose(app.skin_menu, list(SKINS).index(name))
        t.shot(name)
        t.say(line)
    t.say("The change is immediate, and Orbit remembers it.")


def notes(t):
    app = t.open(push=True)
    t.say("Orbit can remember things. Just say remember that, and then your note.")
    t.ask("Remember that my locker is number 42.", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.shot("save")
    t.say("Check the words, and choose Save note.")
    t.click(app.left)
    t.reply("saved")
    t.click(app.menu_button)
    t.choose(app.menu, app.menu.index("end"))
    t.say("Even in a new chat, Hermes looks in your notes before it answers.")
    t.ask("What is the number of my locker?", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.click(app.left)
    t.reply("answer")
    t.shot("looked-at")
    t.pause(1)


def notes_vault(t):
    app = t.open()
    if not app.notes.vault.exists():  # The notes scene may have made it.
        app.notes.save("My locker is number 42.")
    show = 'cd ~/Documents; find "Orbitpat Vault" -name "*.md"; echo; find . -name "*.md" -exec cat {} +; sleep 60'
    terminal = xterm(t, "76x14+200+180", "sh", "-c", show)
    t.pause(1)
    t.shot("folder")
    t.say("Notes are plain Markdown files in your Documents folder. Obsidian can open them too.")
    terminal.kill()
    t.click(app.route_button)
    t.shot("menu")
    t.say("The Model menu shows where they are. Here you can also stop Orbit from using them.")
    t.choose(app.policy_menu, 5)
    t.say("That lasts until you close the window.")


def about_me(t):
    app = t.open(push=True)

    def talk(words, title):
        t.ask(words, app.left)
        t.wait(lambda: app.state == "review", "the words", cut=True)
        t.shot(title + "-words")
        t.click(app.left)
        t.reply(title)

    t.say("Orbit can remember you, without being asked. Just mention something about yourself.")
    talk("My name is Anna, and I am a vegetarian.", "told")
    t.wait(lambda: app.remembered, "the facts", cut=True)
    t.shot("remembered")
    t.say("A moment later, it shows what it remembered. With Undo, you can take that back.")
    t.point(app.undo_button)
    t.say("Only your own words are kept. Questions, answers and Wikipedia never are.")
    talk("What do you know about me?", "asked")
    t.say("To remove a fact, say forget that, or name the fact.")
    talk("Forget that I am a vegetarian.", "forgotten")
    show = 'cd ~/Documents/Orbitpat*/Orbitpat; echo "About me.md"; echo; cat "About me.md"; sleep 60'
    terminal = xterm(t, "60x10+300+250", "sh", "-c", show)
    t.pause(1)
    t.shot("note")
    t.say("The facts are in a plain note on the Deck. You can read and edit it.")
    terminal.kill()
    t.click(app.menu_button)
    t.shot("menu")
    t.say("To switch this off, open the menu, and choose Remember facts about me.")
    t.choose(app.menu, 2)


def wikipedia(t):
    app = t.open(push=True)
    t.say("Orbit can look up facts in a Wikipedia stored on the Deck. Just ask.")
    t.ask("When was the Steam Deck released?", app.left)
    t.wait(lambda: app.state == "review", "the words", cut=True)
    t.click(app.left)
    t.reply("answer")
    t.shot("credit")
    t.say("The line below the answer names the articles it looked at.")
    t.say("To search for anything else, say look up, and then the subject.")


SCENES = {
    "install": install,
    "first-start": first_start,
    "audio-check": audio_check,
    "talk": talk,
    "restart": restart,
    "models": models,
    "corrections": corrections,
    "push-to-talk": push_to_talk,
    "skins": skins,
    "notes": notes,
    "notes-vault": notes_vault,
    "about-me": about_me,
    "wikipedia": wikipedia,
}

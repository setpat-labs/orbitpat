"""What can be chosen: the rows of the settings pages, and what each choice does."""

from pathlib import Path

from .. import processes
from ..config import VOICES, save_setting, save_skin
from ..lines import LINES, STEPS
from ..router import TIERS
from ..skins import SKINS
from .common import RESTING
from .page import Row
from .remember import UNDO_CHANGED, UNDO_PROMPT

FOR_NOW = "This lasts until you close me."
ABOUT = {
    "quick": "The fastest, and wrong most often.",
    "everyday": "The middle: good for most questions.",
    "deep": "Slow and thorough.",
    "creative": "The model you chose yourself.",
}


def switch(on):
    return "On" if on else "Off"


class Settings:
    def set_mode(self, mode):
        if self.checking or self.auto or self.state not in RESTING:
            return
        if self.mode != mode:
            self.mode = mode
            self.begin(same_chat=True)
        if self.state == "idle":
            self.clear()
        self.refresh()

    def reset_chat(self):
        if self.state not in RESTING or self.auto or self.checking:
            return
        self.not_new()  # The chat was the other sign of it.
        try:
            self.transcript.clear()
        except OSError as error:
            processes.note(f"saved chat not deleted: {error}")
            self.begin()
            self.show("error", "The saved chat was not deleted", f"Delete it yourself: {self.transcript.path}")
            return
        self.begin()

    def begin(self, *, same_chat=False):
        """Opens a tab. Hermes goes on with its conversation, the others start with an empty panel."""
        self.last_tier = self.turn_tier = None
        self.fixed = self.taken = None
        self.chart = self.chart_of = None
        self.route_reason = self.response = ""
        if self.reading:
            self.stop_reading()
        self.turns = list(self.transcript.turns) if self.mode == "hermes" else []
        self.chats += 1
        self.hermes.forget()
        self.leave_memory(same_chat=same_chat)
        self.clear()
        self.get_ready()

    # The pages

    def open_settings(self, name="settings", row=0, title=""):
        """Everything that is not needed for a conversation, on a page of its own."""
        if self.auto or self.checking or self.state not in RESTING:
            return
        if self.reading:
            self.stop_reading()
        if not self.page:
            self.voice_before = self.voice_name if self.speech else None
        self.page = name
        self.row = next(i for i, found in enumerate(self.rows()) if found.title == title) if title else row
        self.repaint()

    def close_settings(self):
        self.page = ""
        self.repaint()
        # An answer that is still on screen is said again in the new voice.
        changed = self.speech and self.voice_name != self.voice_before
        if changed and self.state == "done" and self.response:
            self.speak("Changing voice")

    def leave_page(self):
        """Back to the settings from a page inside them, else to Orbit."""
        inner = {"advanced": "Advanced", "clear": "Clear chat"}.get(self.page)
        if not inner:
            self.close_settings()
            return
        self.open_settings(title=inner)

    def then(self, action):
        """Closes the page first, and does it on the main screen."""

        def run():
            self.voice_before = self.voice_name  # Saying the last answer again would be in its way.
            self.close_settings()
            action()

        return run

    def choose_row(self, row, act=False, way=1):
        self.row = max(0, min(len(self.rows()) - 1, row))
        self.refresh()
        if act:
            self.act(self.rows()[self.row], way)

    def act(self, row, way=1):
        if row.off:
            return
        if row.step:
            row.step(way)
        elif row.press and way > 0:
            row.press()

    def move_row(self, dx, dy):
        """The D-pad on a page: up and down choose a row, left and right change it."""
        if dy:
            self.choose_row(self.row + dy)
        else:
            row = self.rows()[self.row]
            if row.step:
                self.act(row, dx)

    def rows(self):
        return getattr(self, f"_{self.page}_rows")()

    def _settings_rows(self):
        key, learns, hears = self.keys["A"], self.learning(), self.speech_engine.hears_with()
        hearer, _, why = hears.partition(" (")
        voices = [*self.voices, None]
        names = [f"{name.title()} ({VOICES[name][1]})" for name in self.voices] + ["Text only"]
        voice = voices.index(self.voice_name) if self.speech else len(voices) - 1
        skins = list(SKINS)
        push = self.push_to_talk or not self.speech
        facts = ("Remember facts about me", ("On:", "I keep what you tell me about yourself in your notes."))
        facts += (("Off:", "I only keep what you ask me to."),)
        step = STEPS.index(self.hermes.personality)
        return (
            Row(
                "Voice",
                names[voice],
                ("Voice", "How I sound.", ("Text only:", f"I only write. You hold {key} for each question."), FOR_NOW),
                step=lambda way: self.select_voice(voices[(voice + way) % len(voices)]),
            ),
            Row(
                "Personality",
                STEPS[step].title(),
                (
                    "Personality: " + STEPS[step].title(),
                    "How I word the few things I say by myself, such as a greeting or a joke.",
                    ("Ask “How are you?” and I say:", f"“{LINES['how are you'][step]}”"),
                ),
                step=lambda way: self.select_personality(step + way),
                stops=STEPS,
                pick=self.select_personality,
            ),
            Row(
                "Skin",
                self.cv.skin.title,
                ("Skin: " + self.cv.skin.title, "How I look.", "High contrast has the largest text."),
                step=lambda way: self.select_skin(skins[(skins.index(self.skin_name) + way) % len(skins)]),
            ),
            Row(
                "Push to talk",
                switch(push),
                (
                    "Push to talk",
                    ("Off:", f"press {key} once, and we talk back and forth."),
                    ("On:", f"hold {key} for each question. Better in a noisy room."),
                    *([] if self.speech else ["Text only always works this way."]),
                ),
                step=lambda way: self.toggle_push(),
                off=not self.speech,
            ),
            Row(
                "Remember facts about me",
                switch(learns),
                facts if self.notes.on else (facts[0], "This needs your notes. Switch on Use my notes in Advanced."),
                step=lambda way: self.toggle_learning(),
                off=not self.notes.on,
            ),
            Row(
                "Full screen",
                switch(self.fullscreen),
                ("Full screen", ("On:", "I fill the screen."), ("Off:", "I open in a window.")),
                step=lambda way: self.toggle_fullscreen(),
            ),
            Row(
                "Hearing",
                hearer,
                ("Hearing", f"{hearer} turns your speech into text.", *[f"({why}"] * bool(why)),
            ),
            Row(
                "Test sound and microphone",
                help=("Test sound and microphone", "Find out whether you hear me, and I hear you."),
                press=self.then(self.audio_check),
            ),
            Row(
                "Hear an example",
                help=("Hear an example", "A recorded voice asks me something, and I answer."),
                press=self.then(self.sample_start),
            ),
            Row(
                "Clear chat",
                help=("Clear chat", "Deletes everything we talked about. I ask once before I do it."),
                press=lambda: self.open_settings("clear"),
            ),
            Row(
                "Advanced",
                help=("Advanced", "The choice of AI model, and your notes.", "You don’t need this to talk with me."),
                press=lambda: self.open_settings("advanced"),
            ),
        )

    def _advanced_rows(self):
        able, tiers, modes = self.can_select(), ["auto", *TIERS], ["hermes", *self.slots]
        policy = "Auto" if self.policy == "auto" else self.tier_names(self.policy)[0]
        if not able:
            model = ("Model", "This is for a conversation. Switch One question, one answer off first.")
        elif self.policy == "auto":
            others = "Quick (fastest, wrong most often), Everyday, Deep (slow, thorough)."
            model = ("Model: Auto", "Picks one for each question. Best for almost everybody.", ("Others:", others))
        else:
            name, size = self.tier_names(self.policy)
            model = (f"Model: {name}", f"{size} answers every question.", ABOUT[TIERS[self.policy]], FOR_NOW)
        once = "Off" if self.mode == "hermes" else self.mode.title()
        about = ("One question, one answer", "One model answers and forgets the question. Our chat stays.")
        about += (f"{self.config.label(self.mode)}. {ABOUT[self.mode]}",) if once != "Off" else ()
        return (
            Row(
                "Model",
                policy if able else "Not now",
                model,
                "Best left on Auto.",
                step=lambda way: self.set_policy(tiers[(tiers.index(self.policy) + way) % len(tiers)]),
                off=not able,
            ),
            Row(
                "One question, one answer",
                once,
                about,
                "One model answers, then forgets.",
                step=lambda way: self.set_mode(modes[(modes.index(self.mode) + way) % len(modes)]),
            ),
            Row(
                "Use my notes",
                switch(self.notes.on),
                (
                    "Use my notes",
                    ("On:", "I look in your notes before I answer in a conversation."),
                    ("Off:", "I leave them alone."),
                    FOR_NOW if able else "Switch One question, one answer off to change this.",
                ),
                "Looks there before answering.",
                step=lambda way: self.toggle_notes(),
                off=not able,
            ),
            Row(
                "Notes folder",
                self.vault_name(),
                ("Notes folder", "Your notes are plain text files in", self.vault_name()),
            ),
        )

    def _clear_rows(self):
        help = ("Delete our chat?", "Everything we talked about goes, also from this device.", "Your notes stay.")
        return (
            Row("No, keep it", help=help, press=self.leave_page),
            Row("Yes, delete our chat", help=help, press=self.then(self.reset_chat)),
        )

    def select_voice(self, name):
        if self.auto or self.state not in RESTING:
            return
        self.speech = name is not None
        if name:
            self.voice_name = name
        self.refresh()

    def select_skin(self, name):
        """Changes the skin at once and remembers it."""
        if self.auto or self.state not in RESTING or name == self.skin_name:
            return
        self._paint(name)
        self.refresh()
        if self.config.file:
            try:
                save_skin(self.config.file, name)
            except (OSError, ValueError) as error:
                processes.note(f"skin not saved: {error}")
                self.advise("Skin changed for now. The config file could not be saved.")

    def select_personality(self, stop):
        """A stop of the track, and no further than its ends. The next sentence goes by it."""
        name = STEPS[max(0, min(len(STEPS) - 1, stop))]
        if name != self.hermes.personality:
            self.hermes.personality = name
            self.keep("personality", name)

    def toggle_learning(self):
        """Remembering without being asked. It is about privacy, so the choice outlives the window."""
        if self.auto or self.state not in RESTING:
            return
        self.learns = not self.learns
        if not self.learns:
            self.leave_memory(same_chat=True, keep_save=True)
        self.keep("remember", self.learns)

    def toggle_push(self):
        """Hold the button for each question, as in the other tabs, instead of a conversation."""
        if self.auto or self.state not in RESTING:
            return
        self.push_to_talk = not self.push_to_talk
        self.keep("push_to_talk", self.push_to_talk)

    def toggle_fullscreen(self):
        """The window asks the desktop for it, so it tells what was chosen before the desktop has done it."""
        if self.auto or self.state not in RESTING:
            return
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)
        self.keep("fullscreen", self.fullscreen)

    def keep(self, key, value):
        """Shows a changed switch and saves it, so that it outlives the window."""
        self.refresh()
        if self.config.file:
            try:
                save_setting(self.config.file, key, value)
            except (OSError, ValueError) as error:
                processes.note(f"setting not saved: {error}")
                self.advise("Changed for now. The config file could not be saved.")

    def can_select(self):
        return self.mode == "hermes" and not self.auto and not self.checking and self.state in RESTING

    def set_policy(self, value):
        if self.can_select() and value in ("auto", *TIERS):
            self.policy = value
            self.refresh()

    def tier_names(self, tier):
        slot = TIERS[tier]
        return slot.title(), self.config.label(slot)

    def toggle_notes(self):
        if self.can_select():
            # Interrupt worker I/O before waiting for a learner holding the saving lock.
            self.notes.switch(not self.notes.on)
            if not self.notes.on:
                self.leave_memory()
                if self.state == "error" and (self.view == UNDO_PROMPT or self.view[0] == UNDO_CHANGED):
                    self.clear()
            self.refresh()

    def vault_name(self):
        path = str(self.notes.vault)
        home = str(Path.home())
        return "~" + path[len(home) :] if path.startswith(home + "/") else path

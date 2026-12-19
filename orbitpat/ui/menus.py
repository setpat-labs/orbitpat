"""Settings, as a menu. Advanced has the models and the notes."""

import tkinter as tk
from pathlib import Path

from .. import processes
from ..config import VOICES, save_setting, save_skin
from ..router import TIERS
from ..scene import BASE
from ..skins import SKINS
from .common import RESTING


class Menus:
    def set_mode(self, mode):
        if self.checking or self.auto or self.state not in RESTING:
            return
        if self.mode != mode:
            self.mode = mode
            self.begin()
        if self.state == "idle":
            self.clear()
        self.refresh()

    def reset_chat(self):
        if self.state not in RESTING or self.auto or self.checking:
            return
        try:
            self.transcript.clear()
        except OSError as error:
            processes.note(f"saved chat not deleted: {error}")
            self.begin()
            self.show("error", "The saved chat was not deleted", f"Delete it yourself: {self.transcript.path}")
            return
        self.begin()

    def begin(self):
        """Opens a tab. Hermes goes on with its conversation, the others start with an empty panel."""
        self.last_tier = self.turn_tier = None
        self.route_reason = self.response = ""
        self.just_saved = ()
        if self.reading:
            self.stop_reading()
        self.turns = list(self.transcript.turns) if self.mode == "hermes" else []
        self.hermes.stop()
        self.leave_memory()
        self.clear()

    def _menu(self, parent=None):
        skin = self.cv.skin
        colours = dict(bg=skin.menu, fg=skin.text, activebackground=skin.accent, activeforeground=skin.bg)
        look = dict(tearoff=0, bd=1, relief="flat", activeborderwidth=0, disabledforeground=skin.dim)
        return tk.Menu(parent or self.root, font=self.cv.font(BASE), **look, **colours)

    def _entry(self, kind, parent, text, chosen=False, **options):
        """Adds an entry that is high enough for a finger. An empty picture sets the height."""
        if chosen:
            options["accelerator"] = "✓"  # in a column of its own
        parent.add(kind, label=text, image=self.spacer, compound="left", **options)

    def _open(self, old, menu, button):
        """Opens below the button, clear of the pointer, or letting go of the button would close it again."""
        if old:
            old.destroy()
        menu.update_idletasks()  # The width is only known once the menu is laid out.
        right, bottom = map(round, self.cv.at(*button.frame[2:]))
        x = max(0, self.cv.winfo_rootx() + right - menu.winfo_reqwidth())
        menu.tk_popup(x, self.cv.winfo_rooty() + bottom + 8)
        self.held = False  # The menu gets the end of a held key.

    def open_menu(self):
        """Everything that is not needed for a conversation."""
        if self.auto or self.state not in RESTING:
            return
        old, menu = self.menu, self._menu()
        self.menu, self.voice_menu, self.skin_menu = menu, self._menu(menu), self._menu(menu)
        for name in self.voices:
            title, chosen = f"{name.title()}   /   {VOICES[name][1]}", self.speech and name == self.voice_name
            self._entry("command", self.voice_menu, title, chosen, command=lambda name=name: self.select_voice(name))
        if not self.checking:
            choose = lambda: self.select_voice(None)  # noqa: E731
            self._entry("command", self.voice_menu, "Text only", not self.speech, command=choose)
        for name, skin in SKINS.items():
            choose = lambda name=name: self.select_skin(name)  # noqa: E731
            self._entry("command", self.skin_menu, skin.title, name == self.skin_name, command=choose)
        voice = self.voice_name.title() if self.speech else "Text only"
        self.policy_menu, self.once_menu = self._menu(menu), self._menu(menu)
        self._entry("cascade", menu, f"Voice: {voice}", menu=self.voice_menu)
        self._entry("cascade", menu, f"Skin: {self.cv.skin.title}", menu=self.skin_menu)
        self._entry("command", menu, f"Hears with: {self.speech_engine.hears_with()}", state="disabled")
        chat_only = "disabled" if self.checking else "normal"
        able = "normal" if self.notes.on else "disabled"
        title = "Remember facts about me"
        self._entry("command", menu, title, self.learning(), command=self.toggle_learning, state=able)
        # For noisy rooms. A conversation needs a voice, so text only has push to talk anyway.
        self._entry("command", menu, "Push to talk", self.push_to_talk or not self.speech, command=self.toggle_push)
        self._entry("command", menu, "Test sound and microphone", command=self.audio_check, state=chat_only)
        self._entry("command", menu, "Hear an example", command=self.sample_start, state=chat_only)
        window = "Leave full screen" if self.root.attributes("-fullscreen") else "Full screen"
        self._entry("command", menu, window, command=self.toggle_fullscreen)
        menu.add_separator()
        self._entry("command", menu, "Clear chat", command=self.reset_chat, state=chat_only)
        menu.add_separator()
        self._fill_advanced()
        self._entry("cascade", menu, "Advanced", menu=self.policy_menu)
        self._open(old, menu, self.menu_button)

    def select_voice(self, name):
        if self.auto or self.state not in RESTING:
            return
        self.speech = name is not None
        if name:
            self.voice_name = name
        if self.state == "done" and self.speech and self.response:
            self.speak("Changing voice")
        else:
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

    def toggle_learning(self):
        """Remembering without being asked. It is about privacy, so the choice outlives the window."""
        if self.auto or self.state not in RESTING:
            return
        self.learns = not self.learns
        if not self.learns:
            self.leave_memory()
        self.keep("remember", self.learns)

    def toggle_push(self):
        """Hold the button for each question, as in the other tabs, instead of a conversation."""
        if self.auto or self.state not in RESTING:
            return
        self.push_to_talk = not self.push_to_talk
        self.keep("push_to_talk", self.push_to_talk)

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

    def _fill_advanced(self):
        menu, model = self.policy_menu, "normal" if self.can_select() else "disabled"
        for key in ("auto", *TIERS):
            title = (
                "Model: Auto   /   By question" if key == "auto" else "Model: " + "   /   ".join(self.tier_names(key))
            )
            choose = lambda key=key: self.set_policy(key)  # noqa: E731
            self._entry("command", menu, title, key == self.policy, command=choose, state=model)
        menu.add_separator()
        for mode in ("hermes", *self.slots):
            choose = lambda mode=mode: self.set_mode(mode)  # noqa: E731
            title = "Off" if mode == "hermes" else mode.title()
            self._entry("command", self.once_menu, title, mode == self.mode, command=choose)
        chosen = "Off" if self.mode == "hermes" else self.mode.title()
        self._entry("cascade", menu, f"One question, one answer: {chosen}", menu=self.once_menu)
        menu.add_separator()
        self._entry("command", menu, "Use my notes", self.notes.on, command=self.toggle_notes, state=model)
        self._entry("command", menu, self.vault_name(), state="disabled")

    def toggle_notes(self):
        if self.can_select():
            self.notes.switch(not self.notes.on)
            self.refresh()

    def vault_name(self):
        path = str(self.notes.vault)
        home = str(Path.home())
        return "~" + path[len(home) :] if path.startswith(home + "/") else path

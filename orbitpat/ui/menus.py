"""The tabs, and the menus for the voice, the Hermes model and the skin."""

import tkinter as tk
from pathlib import Path

from .. import processes
from ..config import VOICES, save_skin
from ..router import TIERS, pick_tier
from ..skins import SKINS
from .common import RESTING


class Menus:
    def set_mode(self, mode):
        if self.checking or self.auto or self.state not in RESTING:
            return
        if self.mode != mode:
            self.reset_chat()
        self.mode = mode
        if self.state == "idle":
            self.clear()
        self.refresh()

    def reset_chat(self):
        if self.state not in RESTING or self.auto or self.checking:
            return
        self.last_tier = self.turn_tier = None
        self.route_reason = self.response = ""
        self.history.clear()
        self.hermes.stop()
        self.clear()

    def _menu(self):
        skin = self.cv.skin
        colours = dict(bg=skin.menu, fg=skin.text, activebackground=skin.accent, activeforeground=skin.bg)
        return tk.Menu(self.root, tearoff=0, font=skin.font(18), disabledforeground=skin.dim, **colours)

    @staticmethod
    def _ticked(chosen, text):
        return ("✓  " if chosen else "    ") + text

    def choose_voice(self):
        if self.auto or self.state not in RESTING:
            return
        if self.voice_menu:
            self.voice_menu.destroy()
        menu = self.voice_menu = self._menu()
        for name in self.voices:
            title = self._ticked(self.speech and name == self.voice_name, f"{name.title()}   /   {VOICES[name][1]}")
            menu.add_command(label=title, command=lambda name=name: self.select_voice(name))
        if not self.checking:
            title = self._ticked(not self.speech, "Text only")
            menu.add_command(label=title, command=lambda: self.select_voice(None))
        menu.tk_popup(self.root.winfo_rootx() + 745, self.root.winfo_rooty() + 77)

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

    def choose_skin(self):
        if self.auto or self.state not in RESTING:
            return
        if self.skin_menu:
            self.skin_menu.destroy()
        menu = self.skin_menu = self._menu()
        for name, skin in SKINS.items():
            title = self._ticked(name == self.skin_name, skin.title)
            menu.add_command(label=title, command=lambda name=name: self.select_skin(name))
        # Opens upwards, clear of the pointer, or letting go of the button would close it again.
        # The height is only known once the menu is laid out.
        menu.update_idletasks()
        top = self.root.winfo_rooty() + 627 - menu.winfo_reqheight()
        menu.tk_popup(self.root.winfo_rootx() + 500, top)

    def select_skin(self, name):
        """Changes the skin at once and remembers it."""
        if self.auto or self.state not in RESTING or name == self.skin_name:
            return
        title, body = (self.cv.itemcget(item, "text") for item in (self.heading, self.body))
        self._paint(name)
        self.show(self.state, title, body)
        if self.config.file:
            try:
                save_skin(self.config.file, name)
            except (OSError, ValueError) as error:
                processes.note(f"skin not saved: {error}")
                self.text(self.topline, "Skin changed for now. The config file could not be saved.")

    def can_select(self):
        return self.mode == "hermes" and not self.auto and not self.checking and self.state in RESTING

    def set_policy(self, value):
        if self.can_select() and value in ("auto", *TIERS):
            self.policy = value
            self.refresh()

    def tier_names(self, tier):
        slot = TIERS[tier]
        return slot.title(), self.config.label(slot)

    def choose_policy(self):
        if not self.can_select():
            return
        if self.policy_menu:
            self.policy_menu.destroy()
        menu = self.policy_menu = self._menu()
        for key in ("auto", *TIERS):
            title = "Auto   /   By question" if key == "auto" else "   /   ".join(self.tier_names(key))
            menu.add_command(
                label=self._ticked(key == self.policy, title), command=lambda key=key: self.set_policy(key)
            )
        menu.add_separator()
        menu.add_command(label=self._ticked(self.notes.on, "Use my notes"), command=self.toggle_notes)
        menu.add_command(label="    " + self.vault_name(), state="disabled")
        menu.tk_popup(self.root.winfo_rootx() + 872, self.root.winfo_rooty() + 232)

    def toggle_notes(self):
        if self.can_select():
            self.notes.switch(not self.notes.on)
            self.refresh()

    def vault_name(self):
        path = str(self.notes.vault)
        home = str(Path.home())
        return "~" + path[len(home) :] if path.startswith(home + "/") else path

    def show_route(self):
        visible = self.mode == "hermes" and not self.checking
        self.route_button.show(visible)
        if not visible:
            return
        choice = "Auto" if self.policy == "auto" else self.tier_names(self.policy)[0]
        self.route_button.set(f"Model: {choice} ▾", False, not self.can_select())
        title = "HERMES   /   ON DEVICE"
        if self.state == "review":
            preview = pick_tier(self.words, self.history, self.last_tier, self.policy)[0]
            title = "NEXT   /   " + ("YOUR NOTES" if self.note() else "   •   ".join(self.tier_names(preview)).upper())
        elif self.state in ("thinking", "talking", "playing", "done") and self.turn_tier:
            title = "HERMES   /   " + "   •   ".join(self.tier_names(self.turn_tier)).upper()
            if self.state == "thinking" and not self.auto:
                self.text(self.topline, self.route_reason + "   •   Local only")
        elif self.auto:
            title = "AUTO   /   HERMES   •   " + self.voice_name.upper()
        if self.source == "sample":
            title = "SAMPLE   /   " + title.split("/")[-1].strip()
        self.text(self.badge, title, room=415)  # up to the model menu

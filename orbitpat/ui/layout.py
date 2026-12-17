"""Where everything is in the window, and what each state shows."""

import textwrap

from .. import SCREEN_NAME, processes
from ..scene import Scene, fit, label
from ..skins import SKINS
from .common import RESTING, Button

SPEAKERS_MUTED = "Speakers muted  •  Unmute to hear replies"
STATUS = {
    "idle": "Ready for launch",
    "recording": "Listening",
    "hearing": "Transcribing",
    "review": "Check your words",
    "thinking": "Thinking locally",
    "talking": "Making speech",
    "playing": "Speaking",
    "done": "Reply ready",
    "error": "Standing by",
}


class Layout:
    def _paint(self, name):
        """Draws everything from nothing in a skin."""
        skin = self.cv.skin = SKINS[name]
        self.skin_name = name
        self.root.config(bg=skin.margin)
        self.cv.config(bg=skin.bg, cursor="")
        self.cv.delete("all")
        self.cv.rooms = {}  # How wide each text may get, see scene.fit.
        self.scene = Scene(self.cv, self.scene.phase if self.scene else 0.0)
        self._build()

    def _build(self):
        cv, skin = self.cv, self.cv.skin
        label(cv, 40, 47, SCREEN_NAME.lower() + ".", 33, skin.accent, True, room=133)
        cv.create_line(38, 93, 1144, 93, fill=skin.line, width=1)
        cv.create_line(38, 624, 1144, 624, fill=skin.line)
        label(cv, 37, 651, "OFFLINE VOICE ASSISTANT", 13, skin.dim, True, room=440)
        self.footnote = label(cv, 1150, 651, "", 14, skin.dim, anchor="e", room=390)

        self.skin_button = Button(cv, 500, 631, 240, 42, "Skin", self.choose_skin, size=14)

        self.tabs = {}
        places = [(500, 150, "hermes")] + [(676 + 118 * i, 112, slot) for i, slot in enumerate(self.slots)]
        for x, width, mode in places:
            action = lambda mode=mode: self.set_mode(mode)  # noqa: E731
            self.tabs[mode] = Button(cv, x, 128, width, 46, mode.title(), action, size=14)
        self.group_hermes = label(cv, 500, 111, "MEMORY  •  AUTO", 12, skin.dim, True, room=156)
        self.group_once = label(cv, 676, 111, "ASK ONCE  •  ONE MODEL  •  NO MEMORY", 12, skin.dim, True, room=468)
        self.auto_hint = label(cv, 277, 82, "", 12, skin.dim, False, "center", room=200)

        self.auto_button = Button(cv, 185, 26, 185, 45, "Start Auto", self.toggle_auto)
        self.checker = Button(cv, 393, 26, 151, 45, "Check audio", self.audio_check, size=15)
        self.reset = Button(cv, 558, 26, 168, 45, "Clear chat", self.reset_chat, size=15)
        self.speaker = Button(cv, 744, 26, 170, 45, "Voice", self.choose_voice, size=15)
        self.full = Button(cv, 927, 26, 119, 45, "Full screen", self.toggle_fullscreen, size=14)
        Button(cv, 1059, 26, 86, 45, "Exit", self.close)
        self.route_button = Button(cv, 931, 185, 210, 44, "Model: Auto ▾", self.choose_policy, size=15)

        self.badge = label(cv, 500, 208, "", 16, skin.accent, True, room=644)
        self.heading = label(cv, 500, 253, "", 29, skin.text, True, room=644)
        self.body = label(cv, 500, 293, "", 22, skin.body, False, "nw", width=628)
        self.status = label(cv, 256, 528, "", 22, skin.text, True, "center", room=430)
        self.hint = label(cv, 256, 564, "", 15, skin.dim, False, "center", room=430)
        self.topline = label(cv, 500, 489, "", 15, skin.dim, room=644)
        self.left = Button(cv, 500, 525, 294, 66, "Hold to talk", self.action, True, 20)
        self.right = Button(cv, 808, 525, 302, 66, "Try a sample", self.secondary, False, 19)

    def _bind(self):
        root = self.root
        root.bind("<Escape>", lambda event: self.stop_auto() if self.auto else self.close())
        root.bind("<ButtonRelease-1>", lambda event: self.release())
        root.bind("<FocusOut>", lambda event: self.on_blur())
        root.bind("<Unmap>", lambda event: self.on_blur() if event.widget == root else None)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def text(self, item, value, room=None):
        self.cv.itemconfig(item, text=value)
        fit(self.cv, item, room)

    def show(self, state, title, body):
        self.state = state
        processes.note(f"{state}: {title}")
        self.text(self.heading, title)
        for size in range(22, 12, -1):
            self.cv.itemconfig(self.body, text=body, font=self.cv.skin.font(size))
            if self.cv.bbox(self.body)[3] < 467:
                break
        self.refresh()

    def speaker_name(self):
        """Who is answering: Hermes itself, or the app on behalf of a single model."""
        return "Hermes" if self.mode == "hermes" else SCREEN_NAME

    def refresh(self):
        hermes, state = self.mode == "hermes", self.state
        muted = self.speech and state in ("idle", "error", "review") and self.muted()
        if hermes:
            origin, name = "", "HERMES"
        else:
            origin, name = "ASK ONCE     /     ", self.config.label(self.mode).upper()
        place = "SYNTHETIC AUDIO" if self.source == "sample" else "ON DEVICE"
        self.text(self.badge, f"{origin}{name}     /     {place}")
        self.text(self.auto_hint, "" if hermes or self.auto or self.checking else "Auto works in Hermes")
        if self.checking:
            note = "Test words stay out of chat"
        else:
            note = "Recent turns in memory" if hermes else "Ask once  •  No memory"
        self.text(self.footnote, "English  •  " + note)

        self.checker.set("Back to chat" if self.checking else "Check audio", self.checking, state not in RESTING)
        self.reset.set("Clear chat", False, self.checking)
        for mode, tab in self.tabs.items():
            tab.set(mode.title(), not self.checking and mode == self.mode, self.checking)
        voice = f"Voice: {self.voice_name.title()} ▾" if self.speech else "Text only ▾"
        self.speaker.set(voice, False, self.auto or state not in RESTING)
        self.skin_button.set(f"Skin: {self.cv.skin.title} ▾", False, self.auto or state not in RESTING)
        ready = hermes and not self.checking and state in ("idle", "error", "done")
        self.auto_button.set("Stop Auto" if self.auto else "Start Auto", self.auto, not self.auto and not ready)
        window = "Window" if self.root.attributes("-fullscreen") else "Full screen"
        self.full.set(window)
        self.text(self.hint, "Mic level   •   12 s limit" if state == "recording" else "Mic idle")
        self.text(self.status, STATUS[state])

        if state in ("idle", "error"):
            self.left.set("Hold to talk", True)
            self.right.set("Try a sample")
            advice = "Keep private details out of prompts. Review before sending."
            self.text(self.topline, SPEAKERS_MUTED if muted else advice)
        elif state == "recording":
            self.left.set("Release to finish", True)
            self.right.set("Recording", False, True)
        elif state == "review":
            self.left.set("Save note" if self.note() else "Ask " + self.speaker_name(), True)
            self.right.set("Discard")
            self.text(self.topline, SPEAKERS_MUTED if muted else "If any words are wrong, discard and try again.")
        elif state == "done":
            if not hermes:
                again = "New question"
            else:
                again = "Next sample" if self.source == "sample" and len(self.history) == 2 else "Hold to reply"
            self.left.set(again, True)
            self.right.set("Play reply" if self.wav else "Read on screen", False, not self.wav)
            if self.was_muted and self.wav:
                advice = "Speakers muted  •  Unmute to hear the reply"
            elif hermes:
                advice = "Hermes remembers up to four exchanges. Clear chat to reset."
            else:
                advice = "Check important answers before using them."
            self.text(self.topline, advice)
        else:
            self.left.set("Working…", False, True)
            self.right.set("Local only", False, True)
            self.text(self.topline, "One model in memory. No remote AI service.")

        if self.checking:
            self.show_check()
        if self.auto:
            self.show_auto(window)
        if self.found and state in ("talking", "playing", "done"):
            self.text(self.topline, textwrap.fill("Looked at: " + self.found, 76, max_lines=2, placeholder="…"))
        self.show_route()

    def clear(self):
        self.turn += 1
        self.words = self.source = self.found = ""
        self.wav = b""
        if self.mode == "hermes":
            body = (
                "Model Auto picks a local model for each question. Choose Start Auto for hands-free chat, "
                "or hold to talk and review your words."
            )
        else:
            body = (
                "One question, one short answer from this model. No memory and no Hermes. "
                "Hold to speak, or try a sample about Mars."
            )
        self.show("idle", "Where shall we go?", body)

    def toggle_fullscreen(self):
        if not self.auto and self.state in RESTING:
            self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

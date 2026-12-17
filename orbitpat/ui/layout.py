"""Where everything is in the window, and what each state shows.

On the left is Orbit, on the right the conversation in a panel of its own. Above the panel are the
tabs, the menu and Exit. The buttons that go on with the conversation are docked inside the panel.
"""

from .. import SCREEN_NAME, processes
from ..scene import BASE, SMALL, Scene, fit, label, measure, roundbox
from ..skins import SKINS
from .chat import Chat
from .common import RESTING, STEP, Button

SPEAKERS_MUTED = "Speakers muted  •  Unmute to hear replies"
WELCOME = "Where shall we go?"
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
ABOUT = {
    "hermes": "Remembers your chat until you clear it",
    "quick": "Fastest  •  One question, no memory",
    "everyday": "Balanced  •  One question, no memory",
    "deep": "Thorough, slow  •  One question, no memory",
    "creative": "Your own model  •  One question, no memory",
}
# The grid, in steps of 8. The panel goes from LEFT to RIGHT, its contents from IN to OUT.
LEFT, RIGHT, TOP, BOTTOM = 496, 1152, 88, 656
IN, OUT = LEFT + 20, RIGHT - 20
ROW = 48  # the height of a button
DOCK = BOTTOM - 16 - 64


class Layout:
    def _paint(self, name):
        """Draws everything from nothing in a skin."""
        cv = self.cv
        skin = cv.skin = SKINS[name]
        self.skin_name = name
        self.root.config(bg=skin.margin)
        cv.config(bg=skin.bg, cursor="")
        cv.delete("all")
        for child in cv.winfo_children():
            child.destroy()
        cv.rooms = {}  # How wide each text may get, see scene.fit.
        cv.buttons, cv.tip = [], self.tip
        self.focus, self.advice = None, ""
        self.scene = Scene(cv, self.scene.phase if self.scene else 0.0)
        self._build()

    def _build(self):
        cv, skin = self.cv, self.cv.skin
        label(cv, 40, 48, SCREEN_NAME.lower() + ".", 33, skin.accent, True, room=200)
        Button(cv, RIGHT - 88, 24, 88, ROW, "Exit", self.close)
        about = "Voice, skin, audio check, full screen and clear chat"
        self.menu_button = Button(cv, RIGHT - 200, 24, 104, ROW, "Menu", self.open_menu, help=about)
        self._build_tabs(LEFT, 24, RIGHT - 216 - LEFT)

        self.status = label(cv, 256, 528, "", BASE, skin.text, True, "center", room=430)
        self.hint = label(cv, 256, 558, "", SMALL, skin.dim, False, "center", room=430)
        about = "Hands-free: speak, pause, and hear the answer"
        self.auto_button = Button(cv, 156, 592, 200, ROW, "Start Auto", self.toggle_auto, help=about)

        self._build_memory()
        roundbox(cv, LEFT, TOP, RIGHT - LEFT, BOTTOM - TOP, skin.radius, skin.surface, outline=skin.line, width=2)
        self.badge = label(cv, IN, 120, "", SMALL, skin.dim, room=OUT - IN - 200)
        about = "The size of the model, and your notes"
        self.route_button = Button(cv, OUT - 184, 96, 184, ROW, "Model", self.choose_policy, help=about)
        self.back_button = Button(cv, OUT - 184, 96, 184, ROW, "Back to chat", self.audio_check)
        cv.create_line(LEFT + 2, 152, RIGHT - 2, 152, fill=skin.line)
        self.chat = Chat(cv, IN, 154, OUT - IN, DOCK - 36 - 154)
        self.topline = label(cv, IN, DOCK - 18, "", SMALL, skin.dim, room=OUT - IN)
        self.left = Button(cv, IN, DOCK, 400, 64, "Hold to talk", self.action, True)
        self.right = Button(cv, IN + 408, DOCK, OUT - IN - 408, 64, "Try a sample", self.secondary)

    def _build_tabs(self, x, y, width):
        """One row that is as wide as given. Each tab gets the room its name needs."""
        cv, skin, names = self.cv, self.cv.skin, ["hermes", *self.slots]
        for size in range(BASE, 6, -1):
            needs = [measure(cv, name.title(), size, True) + 24 for name in names]
            if sum(needs) <= width:
                break
        roundbox(cv, x, y, width, ROW, skin.radius, skin.surface, outline=skin.line, width=2)
        spare, self.tabs = (width - sum(needs)) / len(names), {}
        for name, need in zip(names, needs, strict=True):
            action = lambda name=name: self.set_mode(name)  # noqa: E731
            options = dict(tab=True, size=size, help=ABOUT[name])
            self.tabs[name] = Button(cv, x + 2, y + 2, need + spare - 4, ROW - 4, name.title(), action, **options)
            x += need + spare

    def _bind(self):
        root = self.root
        root.bind("<Escape>", lambda event: self.stop_auto() if self.auto else self.close())
        root.bind("<ButtonPress-1>", lambda event: self.set_focus(None))
        root.bind("<ButtonRelease-1>", lambda event: self.release())
        root.bind("<FocusOut>", lambda event: self.on_blur())
        root.bind("<Unmap>", lambda event: self.on_blur() if event.widget == root else None)
        root.protocol("WM_DELETE_WINDOW", self.close)
        for key, distance in (("<Prior>", -300), ("<Next>", 300), ("<Button-4>", -STEP), ("<Button-5>", STEP)):
            root.bind(key, lambda event, distance=distance: self.chat.scroll(distance))
        root.bind("<MouseWheel>", lambda event: self.chat.scroll(-STEP if event.delta > 0 else STEP))
        self._bind_keys()

    def text(self, item, value):
        self.cv.itemconfig(item, text=value)
        fit(self.cv, item)

    def advise(self, text):
        """The line above the buttons. It stays empty unless there is something to do or to know."""
        self.advice = text
        self.text(self.topline, text)

    def tip(self, text):
        """What a button is for, while the pointer or the focus is on it."""
        self.text(self.topline, text or self.advice)

    def show(self, state, title, body):
        self.state = state
        processes.note(f"{state}: {title}")
        self.view = (title, body)
        self.mind_memory()
        self.refresh()
        self.fold_later()

    def speaker_name(self):
        """Who is answering: Hermes itself, or the app on behalf of a single model."""
        return "Hermes" if self.mode == "hermes" else SCREEN_NAME

    def conversation(self):
        """What the panel shows: every turn, and then whatever is going on now."""
        (title, body), state = self.view, self.state
        if self.checking:
            return [("notice", title, body)]
        items = []
        for turn in self.turns:
            items.append(("you", turn.words, "Sample question" if turn.sample else "", True))
            if turn.answer:
                items.append(("orbit", turn.speaker, turn.answer, turn.found))
        if state == "review":
            items.append(("you", self.words, "Sample question" if self.source == "sample" else "", False))
        elif state in ("recording", "hearing"):
            items.append(("you", "…", title, False))
        elif state == "thinking" and not self.response:
            items.append(("orbit", title, "…", ""))
        elif state in ("idle", "error") and title:
            items.append(("notice", title, body))
        return items

    def dock(self, main, second="", disabled=False):
        """The main button fills the dock when there is nothing else to choose."""
        self.left.place(IN, DOCK, 400 if second else OUT - IN, 64)
        self.left.set(main, True, disabled)
        self.right.show(bool(second))
        self.right.set(second)

    def refresh(self):
        hermes, state = self.mode == "hermes", self.state
        resting = state in RESTING and not self.auto
        muted = self.speech and state in ("idle", "error", "review") and self.muted()
        for mode, tab in self.tabs.items():
            tab.set(mode.title(), mode == self.mode, self.checking or not resting)
        self.menu_button.set("Menu", False, not resting)
        self.auto_button.show(not self.auto and not self.checking)
        self.auto_button.set("Start Auto", False, not hermes or state not in ("idle", "error", "done"))
        self.back_button.show(self.checking)
        self.back_button.set("Back to chat", False, not resting)
        self.text(self.hint, "Mic live" if state == "recording" else "Mic idle")
        self.text(self.status, STATUS[state])

        advice = SPEAKERS_MUTED if muted else ""
        if state in ("idle", "error"):
            self.dock("Hold to talk", "Try a sample")
        elif state == "recording":
            self.dock("Release to finish")
        elif state == "review":
            wish = self.wish()
            self.dock(wish.button if wish else "Ask " + self.speaker_name(), "Discard")
            advice = advice or "Wrong words? Discard them and try again."
        elif state == "done":
            again = "Next sample" if self.source == "sample" and self.second_sample() else "Hold to reply"
            self.dock(again if hermes else "New question", "Play reply" if self.wav else "")
            if self.was_muted and self.wav:
                advice = "Speakers muted  •  Unmute to hear the reply"
            elif not hermes:
                advice = "Check important answers before using them."
            elif self.transcript.failed:
                advice = "This chat could not be saved. Check the free storage."
        else:
            self.dock("Working…", disabled=True)
            if state == "thinking" and hermes and not self.auto:
                advice = self.route_reason
        self.advise(advice)
        self.show_memory()
        self.show_route()
        if self.checking:
            self.show_check()
        if self.auto:
            self.show_auto()
        self.chat.draw(self.conversation())

    def clear(self):
        """Ready for the next question. Only Hermes keeps the earlier ones."""
        self.hush()
        self.words = self.source = ""
        self.wav = b""
        if self.mode != "hermes":
            self.turns.clear()
        self.show("idle", "" if self.turns else WELCOME, "")

    def toggle_fullscreen(self):
        if not self.auto and self.state in RESTING:
            self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

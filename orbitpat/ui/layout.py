"""Where everything is in the window, and what each state shows.

Orbit is in the middle. Above it stands what the microphone does, below it the words of this moment, and
below those one main button. The bottom line says what the other keys do. All sizes are those of the
drawing, see Stage.
"""

import time

from .. import SCREEN_NAME, processes
from ..scene import SMALL, H, W, label, measure, roundbox
from ..skins import SKINS
from .chat import Chat
from .common import MIC_SECONDS, RESTING, STEP, TURN_SECONDS, Button, badge, badge_width
from .page import Page
from .remember import QUIET
from .words import Moment, Words

MIC = {"live": "Mic live", "starting": "Mic starting", "off": "Mic off"}
DOUBT = "I can be wrong. Check what matters."
WRONG_WORDS = "Wrong words? Discard them and try again."
SAVED_TARGET = "“Forget that” removes the new note"
CAPTIONS = ("", DOUBT, WRONG_WORDS)  # Everything else in the bottom line is a warning.
NOT_SAVED = "This chat could not be saved. Check the free storage."
MUTED = "The speakers are muted. Unmute them to hear me."
LISTENING = Moment(
    "I’m listening",
    text="Say what you want, then pause.\nI answer by myself. You don’t have to press anything.",
    big=True,
)
STARTING = Moment("One moment", text="The microphone is starting.\nSpeak when you see “I’m listening”.")
WORKING = Moment("One moment", text="I’m turning your words into text.")
WRONG_WORD = "Wrong word? Say “No, I said …” and the right word."
TITLES = {"settings": "Settings", "advanced": "Advanced settings", "clear": "Clear chat"}
CLOSE_AFTER = 1  # Seconds that "Close" has to be on offer before it works.
ROW = 686  # The middle of the row with the main button.
FOOT = 760  # The middle of the bottom line.


class Layout:
    def _paint(self, name):
        """Draws everything from nothing, in a skin and in the size of the window."""
        cv, skin = self.cv, SKINS[name]
        stops = ("left", "right", "undo_button", "menu_button", "chat")
        focus = next((key for key in stops if self.focus and getattr(self, key) is self.focus), "left")
        focus = "page_view" if self.page else focus
        self.skin_name, self.size = name, (cv.winfo_width(), cv.winfo_height())
        if self.size[0] < 50:  # Not on screen yet.
            self.size = (cv.winfo_reqwidth(), cv.winfo_reqheight())
        cv.skin = skin
        cv.scale_to(*self.size)
        self.root.config(bg=skin.bg)
        cv.config(bg=skin.bg)
        cv.pointer.over(False)
        cv.delete("all")
        for child in cv.winfo_children():
            child.destroy()
        cv.rooms, cv.buttons, self.focus = {}, [], None
        self.mic_shown = self.hints_shown = self.beside_text = None
        for i in range(3):
            cv.tag_bind(f"hint{i}", "<ButtonPress-1>", lambda event, i=i: self.hint_actions[self.hint_names[i]]())
        cv.tag_bind("hint3", "<ButtonPress-1>", lambda event: self.step_back())  # That of B.
        self.picture = None
        self.place_orbit()
        name = label(cv, 40, 46, SCREEN_NAME.lower() + ".", 38, skin.accent, True)
        if self.page:
            x = cv.box(name)[2] + 22
            label(cv, x, 50, TITLES[self.page], 28, skin.text, True, room=540 - x)
        self.words_view = Words(cv)
        self.topline = label(cv, 640, FOOT, "", SMALL, skin.dim, anchor="center")
        self.left = Button(cv, self.action, self.keys["A"])
        self.right = Button(cv, self.secondary, self.keys["A"])
        self.undo_button = Button(cv, self.undo, self.keys["A"])
        self.menu_button = Button(cv, self.open_settings, self.keys["A"])
        self.page_view = Page(cv, self.keys["A"], self.choose_row, self.act)
        self.chat = Chat(cv, 190, 84, 900, 552)
        if self.reading:
            self.chat.show(True)
        if self.page:
            self.page_view.draw(self.rows(), self.row)
        self.set_focus(getattr(self, focus))

    def on_size(self, event):
        """Draws everything again when the window has another size, once it stays that way."""
        if "size" in self.timers:
            self.root.after_cancel(self.timers.pop("size"))
        if (event.width, event.height) != self.size:
            self.timers["size"] = self.root.after(40, self.repaint)

    def repaint(self):
        self.timers.pop("size", None)
        self._paint(self.skin_name)
        self.refresh()

    def _bind(self):
        root = self.root
        root.bind("<ButtonRelease-1>", lambda event: self.release())
        root.bind("<FocusOut>", lambda event: self.on_blur())
        root.bind("<Unmap>", lambda event: self.on_blur() if event.widget == root else None)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.cv.bind("<Configure>", self.on_size)
        for key, distance in (("<Prior>", -300), ("<Next>", 300), ("<Button-4>", -STEP), ("<Button-5>", STEP)):
            root.bind(key, lambda event, distance=distance: self.wheel(distance))
        root.bind("<MouseWheel>", lambda event: self.wheel(-STEP if event.delta > 0 else STEP))
        self._bind_keys()

    def advise(self, text):
        """The line at the bottom."""
        notice = self.alerts.notice
        self.advice = text if not notice else notice if text in CAPTIONS else f"{text}\n{notice}"
        self.hints()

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

    # What there is to read

    def conversation(self):
        """What the earlier chat shows: every turn."""
        items = []
        for turn in self.turns:
            note = "Example" if turn.sample else "Corrected" if turn is self.fixed else ""
            items.append(("you", turn.words, note))
            if turn.answer:
                items.append(("orbit", turn.speaker, turn.answer, turn.found))
        return items

    def moment(self):
        """The words below Orbit. They follow from the state alone, so they can be asked for at any time."""
        if self.checking:
            return self.check_moment()
        (title, body), state, key = self.view, self.state, self.keys["A"]
        if state == "recording" and self.auto:
            if self.note:
                return Moment(self.note[0], text=self.note[1])
            hint = SAVED_TARGET + "." if self.retry_undo and self.saved_text else WRONG_WORD
            return self.exchange("I’m listening", hint) if self.answered() else LISTENING
        if state == "recording":
            ready = self.mic_state() != "starting"
            return Moment("I’m listening", text=f"Let go of {key} when you are done.", big=True) if ready else STARTING
        if state == "hearing":
            if title != "Getting ready":
                return Moment(title, text=body) if body else WORKING
            return self.exchange("One moment") if self.answered() and not self.note else STARTING
        if state == "review":
            return Moment(status="Is this what you said?", answer=f"“{self.words}”")
        kept = f"I’ll remember: “{self.memory_text}”" if self.remembered else ""
        if self.retry_undo:
            kept = f"Undo failed. Check your notes or retry: “{self.memory_text}”"
            if self.saved_text:
                kept = f"{SAVED_TARGET}. Undo failed for “{self.memory_text}”"
        if state == "error":
            return Moment(title, text=body, help=kept)
        if state in ("thinking", "talking", "playing", "done") and self.turns:
            names = {"thinking": "Answering" if self.response else "Thinking", "talking": "Answering"}
            names |= {"playing": "Speaking", "done": "One moment" if self.auto else "Answered"}
            return self.exchange(names[state], kept if state == "done" and not self.auto else "")
        if self.remembered:
            if self.retry_undo:
                detail = f"{SAVED_TARGET} “{self.saved_text}”" if self.saved_text else "Check your notes or try again."
                return Moment("Undo failed", quote=f"“{self.memory_text}”", text=detail)
            facts = "It is in your notes, on this device. To hear everything,\nask “What do you know about me?”"
            return Moment("I’ll remember this about you", quote=f"“{self.memory_text}”", text=facts)
        if title:
            return Moment(title, text=body)
        if self.mode != "hermes":
            text = f"{self.mode.title()} answers it and forgets it. Let go when you are done."
            return Moment(f"Hold {key} and ask one question", text=text, examples=True)
        if not self.converses():
            text = "Let go when you are done. No internet needed."
            return Moment(f"Hold {key} and talk", text=text, examples=True)
        text = "When you pause, I answer out loud. No internet needed."
        return Moment(f"Press {key} once, then just talk", text=text, examples=True)

    def exchange(self, status, help=""):
        turn = self.turns[-1]
        mark = "Example" if turn.sample else "Corrected" if turn is self.fixed else ""
        if help == WRONG_WORD and (turn.sample or "•" not in turn.speaker):
            help = ""  # Such a turn cannot be corrected.
        writing = self.writing and bool(turn.answer)
        answer = turn.answer or self.patience()
        shown = dict(heard=turn.words, mark=mark, answer=answer, writing=writing, found=turn.found)
        return Moment(status=status, help=help, **shown)

    def answered(self):
        """Whether this conversation has an answer to show while Orbit listens again."""
        return self.talked and bool(self.turns) and bool(self.turns[-1].answer)

    def patience(self):
        """What stands in the place of the answer until its first words are there."""
        if self.view[0]:
            return self.view[0] + "…"
        if not self.loading():
            return "Let me think…"
        if self.mode == "hermes" and self.turn_tier == "deep":
            return "One moment. This one needs my bigger model."
        if self.woken:
            return "One moment. I’m loading my model again."
        return "One moment. I’m still loading my model.\nAfter that I’m much quicker."

    # Everything else

    def mic_state(self):
        """What the recorder really does, whatever the screen is about."""
        if self.mic is None or self.mic.poll() is not None:
            return "off"
        return "live" if self.mic_open is self.mic else "starting"

    def show_mic(self):
        """The microphone: its words, its picture and its outline all change, not only its colour."""
        state = self.mic_state()
        if state == self.mic_shown:
            return
        self.mic_shown = state
        cv, skin = self.cv, self.cv.skin
        cv.delete("mic")
        live, width = state == "live", measure(cv, MIC[state], 24, True) + 72
        x, ink = 640 - width / 2, skin.bg if live else skin.text
        paper, edge = (skin.live,) * 2 if live else (skin.bg, skin.live if state == "starting" else skin.dim)
        options = dict(width=3, dash=(6, 4)) if state == "starting" else dict(width=2)
        roundbox(cv, x, 22, width, 48, skin.radius and 24, paper, outline=edge, tags="mic", **options)
        capsule, slash = (32, 33, 32, 43), (23, 33, 42, 57)
        strokes = [(capsule, 9, ink), (capsule, 9 if live else 4, ink if live else paper)]
        strokes += [((24, 42, 25, 51, 32, 52, 39, 51, 40, 42), 2.4, ink), ((32, 52, 32, 57), 2.4, ink)]
        if state == "off":
            strokes += [(slash, 6, paper), (slash, 2.4, ink)]
        for points, thick, colour in strokes:
            points = [v + (0 if i % 2 else x) for i, v in enumerate(points)]
            cv.line(*points, fill=colour, width=thick, capstyle="round", smooth=len(points) > 4, tags="mic")
        label(cv, x + 52, 46, MIC[state], 24, ink, True, tags="mic")

    def update_view(self):
        """Called many times a second. It only draws what has changed."""
        self.show_mic()
        moment = Moment() if self.reading or self.page else self.moment()
        self.show_map(moment)
        self.words_view.draw(moment)
        if self.state in QUIET and not (self.page or self.reading or self.auto or self.checking):
            self.note_displayed()
        self.say_beside()
        self.hints()

    def dock(self, *buttons, low=False):
        """The row of buttons in the middle, each with its text. The first one is the main button."""
        height, gap = 56 if low else 68, 28
        widths = [button.width(text, 24 if low else 26) for button, text in buttons]
        x = 640 - (sum(widths) + gap * (len(buttons) - 1)) / 2
        self.beside_at, self.beside_text = W - x + gap, None
        shown = [button for button, _ in buttons]
        for button in (self.left, self.right, self.undo_button):
            if button not in shown:
                button.hide()
        for (button, text), width in zip(buttons, widths, strict=True):
            button.place(x, ROW - height / 2 + (6 if low else 0), width, height, text, button is self.left and not low)
            x += width + gap
        if self.focus not in (*shown, self.chat, self.menu_button):
            self.set_focus(self.left)

    def beside(self):
        """The words next to the button."""
        if self.state == "recording":
            if not self.auto:
                return f"{max(0, MIC_SECONDS - int(time.monotonic() - self.started))} s left"
            if self.spoke:
                left = max(0, TURN_SECONDS - int(time.monotonic() - self.spoke))
                return f"Pause when you are done  •  {left} s left"
            return "or say “Stop”"
        return "I listen again when I’m done" if self.auto and self.state in ("talking", "playing", "done") else ""

    def say_beside(self):
        text = self.beside()
        if text != self.beside_text:
            self.beside_text = text
            self.cv.delete("beside")
            place = (self.beside_at, ROW + (6 if self.auto else 0))
            label(self.cv, *place, text, SMALL, self.cv.skin.dim, tags="beside", room=W - 40 - self.beside_at)

    def way_back(self):
        """What B and Escape do now: its name and its action."""
        if self.page:
            return "Back", self.leave_page
        if self.auto:
            return "Stop", self.stop_auto
        if self.reading:
            return "Back", self.stop_reading
        if self.checking:
            return ("Skip" if self.step == 2 else "Skip the test") if self.first else "Back", self.leave_check
        if self.state == "review":
            return "Discard", self.clear
        if self.state not in RESTING:
            return "Stop", self.stop_answer
        return "Close", self.close

    def step_back(self):
        """One step, for B and Escape. Closing has to have been on offer for a moment, or a second press,
        or one that comes just after a conversation has ended by itself, would close the window by surprise.
        Whoever goes on tapping has not seen the offer yet, so every press starts that moment again."""
        action, early = self.way_back()[1], time.monotonic() < self.close_from
        if action != self.close:
            action()
        elif not early:
            self.root.after_idle(self.close)  # Tk crashes when a click destroys the window it is in.
        self.close_from = time.monotonic() + CLOSE_AFTER

    def hints(self):
        """The bottom line: what the D-pad and B do. A finger or the pointer can press it too."""
        menu, found = self.menu_button.visible, []
        if self.page:
            found = [("ud", "Choose", lambda: self.choose_row((self.row + 1) % len(self.page_view.rows)))]
            row = self.page_view.rows[self.row]
            found += [("lr", "Change", self.page_view.action)] * bool(row.step and not row.off)
        elif self.focus is self.chat:
            found = [("ud", "Scroll", lambda: None), ("l", "Back", self.stop_reading)]
            found += [("r", "Settings", self.open_settings)] * menu
        elif self.focus is self.menu_button:
            found = [("d", "Back", lambda: self.set_focus(self.left))]
        else:
            if self.words_view.more():
                found += [("d", "More", lambda: self.wheel(STEP))]
            if self.undo_button.visible and self.focus is not self.undo_button:
                found += [("r", "Undo", self.undo)]
            if self.checking and self.right.visible:
                other = self.left if self.focus is self.right else self.right
                found += [("lr", "Choose", lambda: self.set_focus(other))]
            if self.earlier():
                found += [("u", "Earlier chat", self.read)]
            elif menu:
                found += [("u", "Settings", self.open_settings)]
        text, action = self.way_back()
        if action != self.close:
            self.close_from = time.monotonic() + CLOSE_AFTER
        self.hint_actions = {name: action for _, name, action in found}  # They can change while the names stay.
        shown = [hint[:2] for hint in found] + [text, self.advice]
        if shown == self.hints_shown:
            return
        self.hints_shown = shown
        cv, ink = self.cv, self.cv.skin.text
        cv.delete("hints")
        key = self.keys["B"]
        end = W - 40 - measure(cv, text, 24)
        start = end - badge_width(cv, key) - 12
        found = self.bottom_line(found, start - 24)
        self.hint_names = [name for _, name, _ in found]
        x = 40
        for i, (arms, name, _) in enumerate(found):
            tags = ("hints", f"hint{i}")
            wide = measure(cv, name, 24)
            cv.create_rectangle(*cv.at(x - 8, FOOT - 26, x + wide + 60, FOOT + 26), fill=cv.skin.bg, width=0, tags=tags)
            self._pad(x + 20, FOOT, arms, tags)
            label(cv, x + 52, FOOT, name, 24, ink, tags=tags)
            x += wide + 92
        tags = ("hints", "hint3")
        cv.create_rectangle(*cv.at(start - 8, FOOT - 26, W - 32, FOOT + 26), fill=cv.skin.bg, width=0, tags=tags)
        label(cv, end, FOOT, text, 24, ink, tags=tags)
        badge(cv, start, FOOT, key, cv.skin.bg, ink, tags=tags)

    def bottom_line(self, found, end):
        """Places the text between the hints, in its full size. Returns the hints that there is room for.

        A caption gives way to them. A warning does not: they go instead, first the one for the button
        that is on screen anyway.
        """
        cv, warning = self.cv, self.advice not in CAPTIONS
        wide = max((measure(cv, line, SMALL) for line in self.advice.splitlines()), default=0)
        found = list(found)
        while True:
            x = 40 + sum(measure(cv, name, 24) + 92 for _, name, _ in found)
            if wide <= end - x or not (warning and found):
                break
            found.remove(next((hint for hint in found if hint[1] == "Undo"), found[-1]))
        fits = wide <= end - x or warning
        wide = min(wide, end - x) if warning else wide
        middle = min(max(640, x + wide / 2), end - wide / 2)  # In the middle of the window if it can be.
        cv.coords(self.topline, *cv.at(middle, FOOT))
        state = "normal" if fits and (warning or not self.reading) else "hidden"
        cv.itemconfig(
            self.topline,
            text=self.advice,
            state=state,
            fill=cv.skin.text if warning else cv.skin.dim,
            font=cv.font(SMALL),
            width=max(0, end - x) * cv.k if warning else 0,
            justify="center",
        )
        if warning:
            top, bottom = cv.at(0, ROW + 36, 0, H - 10)[1::2]
            for size in range(SMALL, 15, -1):
                cv.itemconfig(self.topline, font=cv.font(size))
                bounds = cv.bbox(self.topline)
                if bounds is None or bounds[3] - bounds[1] <= bottom - top:
                    break
            if bounds:
                # Centre a short caption as usual and lift a taller notice clear of the lower edge.
                cv.move(self.topline, 0, min(0, bottom - bounds[3]))
        return found

    def _pad(self, x, y, arms, tags):
        """A D-pad. The arms that do something are filled, the others are only outlined."""
        cv, skin, a = self.cv, self.cv.skin, 6
        corner, points = [(a, 18), (a, a), (18, a)], []
        for _ in range(4):
            points += [v for dx, dy in corner for v in (x + dx, y + dy)]
            corner = [(dy, -dx) for dx, dy in corner]
        cv.create_polygon(*cv.at(*points), fill=skin.bg, outline=skin.dim, width=2 * cv.k, tags=tags)
        for arm in arms:
            dx, dy = {"u": (0, -1), "d": (0, 1), "l": (-1, 0), "r": (1, 0)}[arm]
            left, top = x + dx * 12 - a, y + dy * 12 - a
            cv.create_rectangle(*cv.at(left, top, left + 2 * a, top + 2 * a), fill=skin.text, outline="", tags=tags)

    def refresh(self):
        if self.page:
            for button in self.cv.buttons:
                button.hide()
            self.page_view.draw(self.rows(), self.row)
            self.advise("")
            self.update_view()
            return
        hermes, state = self.mode == "hermes", self.state
        resting = state in RESTING and not self.auto
        if resting and not self.checking:
            width = self.menu_button.width("Settings", 24) - 36
            self.menu_button.place(W - 40 - width, 20, width, 56, "Settings")
        else:
            self.menu_button.hide()
            if self.focus is self.menu_button:
                self.focus = None
        left, right, advice = self.left, self.right, ""
        undo = []
        if self.remembered and self.undoing is None and state in QUIET and not self.checking:
            undo = [(self.undo_button, "Retry Undo" if self.retry_undo else "Undo")]
        if self.auto:
            self.dock((left, "Stop"), low=True)
            advice = NOT_SAVED if self.transcript.failed else ""
        elif self.checking:
            self.dock(*zip((left, right), self.check_buttons(), strict=False))
        elif state in ("idle", "error"):
            again = (
                "Try again" if state == "error" else "Go on talking" if self.view[0] and not undo else "Start talking"
            )
            self.dock((left, again if self.converses() else "Hold to talk"), *undo)
            advice = DOUBT if not self.view[0] and not undo else ""
        elif state == "recording":
            self.dock((left, "Let go when done"))
        elif state == "review":
            wish = self.wish()
            self.dock((left, wish.button if wish else "Ask Orbit"), (right, "Discard"))
            advice = WRONG_WORDS
        elif state == "done":
            sample = self.source == "sample" and self.second_sample()
            again = "Next example" if sample else "Go on talking" if self.converses() else "Hold to reply"
            replay = [(right, "Hear it again")] if self.can_replay() else []
            self.dock((left, again if hermes else "New question"), *replay, *undo)
            advice = NOT_SAVED if hermes and self.transcript.failed else DOUBT
            if self.was_muted and self.wav:
                advice = MUTED
        else:
            self.dock()
        if (
            self.speech
            and not self.auto
            and not self.checking
            and state in ("idle", "error", "review")
            and self.muted()
        ):
            advice = MUTED
        if self.retry_undo and (not undo or self.auto) and not self.checking:
            advice = "Undo failed. You can retry when you finish."
        if self.note_warning and (advice in CAPTIONS or (state in QUIET and advice == MUTED)):
            advice = self.note_warning
        self.advise(advice)
        self.update_view()
        self.chat.draw(self.conversation())
        self.hints()

    def clear(self):
        """Ready for the next question. Only Hermes keeps the earlier ones."""
        self.hush()
        self.words = self.source = ""
        self.wav = b""
        if self.mode != "hermes":
            self.turns.clear()
        self.show("idle", "", "")

    # The earlier chat

    def earlier(self):
        return not self.checking and any(turn.answer for turn in self.turns)

    def read(self):
        if self.earlier():
            self.reading = True
            self.chat.show(True)
            self.set_focus(self.chat)
            self.update_view()

    def stop_reading(self, focus=None):
        self.reading = False
        self.chat.show(False)
        self.set_focus(focus or self.left)
        self.update_view()

    def wheel(self, distance):
        """The wheel and the page keys: the earlier chat if it is open, else the answer, else they open it."""
        if self.page:
            self.move_row(0, 1 if distance > 0 else -1)
        elif self.reading:
            self.chat.scroll(distance)
        elif self.words_view.scroll(distance):
            self.hints()
        elif distance < 0:
            self.read()

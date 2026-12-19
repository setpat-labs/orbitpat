"""Keys, and so the D-pad: Steam turns it into arrow keys, A into Enter and B into Escape."""

from pathlib import Path

from .common import STEP

ACTIVATE = ("<Return>", "<KP_Enter>", "<space>")
REPEAT_MS = 60  # A held key comes as quick pairs of "up" and "down". Only a longer "up" is real.
DECKS = ("Jupiter", "Galileo")  # What a Steam Deck calls itself, LCD and OLED.


def names(root=Path("/")):
    """What to call the two keys on screen: A and B with a gamepad, else those of a keyboard."""
    try:
        deck = (root / "sys/class/dmi/id/product_name").read_text().strip() in DECKS
    except OSError:
        deck = False
    if deck or any((root / "dev/input").glob("js*")):
        return {"A": "A", "B": "B"}
    return {"A": "Enter", "B": "Esc"}


class Keys:
    def _bind_keys(self):
        root = self.root
        self.held, self.key_timer = False, None
        for key in ACTIVATE:
            root.bind(key, lambda event: self.key_down())
            root.bind(key.replace("<", "<KeyRelease-"), lambda event: self.key_up())
        self.back_held, self.back_timer = False, None
        root.bind("<Escape>", lambda event: self.back_down())
        root.bind("<KeyRelease-Escape>", lambda event: self.back_up())
        for key, way in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            root.bind(f"<{key}>", lambda event, way=way: self.move(*way))

    def key_down(self):
        if self.key_timer:
            self.root.after_cancel(self.key_timer)
            self.key_timer = None
        if self.held:
            return
        self.held = True
        if self.focus is self.chat:
            self.stop_reading()  # Nothing to press there, so this only goes back.
        elif self.focus and self.focus.visible:
            self.focus.action()

    def key_up(self):
        def let_go():
            self.key_timer, self.held = None, False
            self.release()

        if not self.key_timer:
            self.key_timer = self.root.after(REPEAT_MS, let_go)

    def back_down(self):
        """One step for each press, however long B is held."""
        if self.back_timer:
            self.root.after_cancel(self.back_timer)
            self.back_timer = None
        if not self.back_held:
            self.back_held = True
            self.step_back()

    def back_up(self):
        def let_go():
            self.back_timer, self.back_held = None, False

        if not self.back_timer:
            self.back_timer = self.root.after(REPEAT_MS, let_go)

    def move(self, dx, dy):
        """Along the buttons, down to the rest of a long answer, and up to the earlier chat and Settings."""
        if self.page:
            self.move_row(dx, dy)
            return
        row = [button for button in (self.left, self.right, self.undo_button) if button.visible]
        menu = self.menu_button if self.menu_button.visible else None
        if self.focus is self.chat:
            if dy and self.chat.scroll(dy * STEP):
                return
            if dy > 0 or dx < 0:
                self.stop_reading()
            elif menu:
                self.stop_reading(menu)
        elif self.focus is menu and menu:
            if dy > 0 or dx < 0:
                self.set_focus(self.left)
        elif dy > 0:
            self.wheel(STEP)
        elif dy < 0:
            self.read() if self.earlier() else menu and self.set_focus(menu)
        elif row:
            place = row.index(self.focus) + dx if self.focus in row else 0
            if place < len(row):
                self.set_focus(row[max(0, place)])
            elif menu:
                self.set_focus(menu)

    def set_focus(self, stop):
        """Something always has the focus, so that the screen can say what A does."""
        if self.focus:
            self.focus.focus(False)
        self.focus = stop
        stop.focus(True)
        self.hints()

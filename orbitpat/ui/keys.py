"""Keys, and so the D-pad: Steam turns it into arrow keys, A into Enter and B into Escape."""

from .common import STEP

ACTIVATE = ("<Return>", "<KP_Enter>", "<space>")
REPEAT_MS = 60  # A held key comes as quick pairs of "up" and "down". Only a longer "up" is real.


class Keys:
    def _bind_keys(self):
        root = self.root
        self.held, self.key_timer = False, None
        for key in ACTIVATE:
            root.bind(key, lambda event: self.key_down())
            root.bind(key.replace("<", "<KeyRelease-"), lambda event: self.key_up())
        for key, way in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            root.bind(f"<{key}>", lambda event, way=way: self.move(*way))

    def key_down(self):
        if self.key_timer:
            self.root.after_cancel(self.key_timer)
            self.key_timer = None
        if self.held:
            return
        self.held = True
        button = self.focus if self.focus in self.stops() else self.left
        if button is not self.chat and not button.disabled:
            button.action()

    def key_up(self):
        def let_go():
            self.key_timer, self.held = None, False
            self.release()

        if not self.key_timer:
            self.key_timer = self.root.after(REPEAT_MS, let_go)

    def stops(self):
        """Everything the focus can go to now."""
        buttons = [button for button in self.cv.buttons if button.visible and not button.disabled]
        return buttons + [self.chat] * self.chat.scrolls()

    def move(self, dx, dy):
        """Moves the focus to the nearest button in that direction."""
        stops = self.stops()
        if self.focus not in stops:
            self.set_focus(self.left if self.left in stops else stops[0])
            return
        if self.focus is self.chat and dy and self.chat.scroll(dy * STEP):
            return
        x, y = self._middle(self.focus)
        near = []
        for stop in stops:
            right, down = (b - a for a, b in zip((x, y), self._middle(stop), strict=True))
            if dy and down * dy > 24:
                near.append((abs(down) + abs(right) / 2, id(stop), stop))
            elif dx and right * dx > 0 and abs(down) <= 24:
                near.append((abs(right), id(stop), stop))
        if near:
            self.set_focus(min(near)[2])

    @staticmethod
    def _middle(stop):
        left, top, right, bottom = stop.frame
        return (left + right) / 2, (top + bottom) / 2

    def set_focus(self, stop):
        if self.focus:
            self.focus.focus(False)
        self.focus = stop
        if stop:
            stop.focus(True)
        self.tip(getattr(stop, "help", ""))

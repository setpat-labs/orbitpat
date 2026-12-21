"""The mouse pointer. It hides when nobody moves it, so that it does not cover the text."""

import time

REST = 2  # Seconds without movement.


class Pointer:
    def __init__(self, root, cv):
        self.root, self.cv = root, cv
        self.hand = self.hidden = False
        self.place, self.moved = None, time.monotonic()
        # For the whole window. A binding of the root itself would miss every key that has one of its own.
        root.bind_all("<Motion>", self._motion)
        root.bind_all("<Key>", lambda event: self._set(hidden=True))

    def _motion(self, event):
        place = event.x_root, event.y_root
        if place != self.place:
            self.place, self.moved = place, time.monotonic()
            self._set(hidden=False)

    def rest(self):
        """Called many times a second."""
        if time.monotonic() - self.moved > REST:
            self._set(hidden=True)

    def over(self, button):
        """A hand over a button. A button can also appear below a hidden pointer, which stays hidden then."""
        self._set(hand=button)

    def _set(self, hidden=None, hand=None):
        before = self.hidden, self.hand
        self.hidden = self.hidden if hidden is None else hidden
        self.hand = self.hand if hand is None else hand
        if (self.hidden, self.hand) != before:  # What is inside the canvas has the pointer of the canvas.
            self.root.config(cursor="none" if self.hidden else "")
            self.cv.config(cursor="hand2" if self.hand and not self.hidden else "")

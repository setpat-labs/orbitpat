"""The conversation: turns that scroll inside their own panel."""

import struct
import tkinter as tk
import zlib
from dataclasses import dataclass

from ..scene import BASE, LARGE, SMALL, label, roundbox

GAP = 20
FADE = 32  # The height of the soft edge at the top.
MOST_TURNS = 30  # On screen. Hermes itself remembers fewer.


def gradient(colour, w, h):
    """A PNG picture that goes from the colour at the top to nothing. Only pictures can be see-through in Tk."""
    rgb = bytes.fromhex(colour[1:])
    rows = b"".join(b"\0" + (rgb + bytes([255 - 255 * y // h])) * w for y in range(h))
    chunks = ((b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0)), (b"IDAT", zlib.compress(rows)), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)) for kind, data in chunks
    )


@dataclass
class Turn:
    words: str
    speaker: str
    sample: bool = False
    answer: str = ""
    found: str = ""


class Chat:
    """Draws items: ("you", words, note, sent), ("orbit", speaker, answer, found) or ("notice", title, body)."""

    def __init__(self, cv, x, y, w, h):
        skin = cv.skin
        self.cv, self.w, self.h, self.items = cv, w, h, None
        self.focused = False
        # A canvas of its own, so that text is cut off at the edge of the panel.
        options = dict(bg=skin.surface, highlightthickness=0, yscrollincrement=1, takefocus=0)
        self.view = tk.Canvas(cv, width=w, height=h, yscrollcommand=self._moved, **options)
        self.view.skin, self.view.rooms = skin, {}
        # The name replaces the picture of the last skin. A PhotoImage could be freed in the wrong thread.
        cv.tk.call("image", "create", "photo", "fade", "-data", gradient(skin.surface, w, FADE))
        cv.create_window(x, y, window=self.view, anchor="nw")
        self.frame = (x, y, x + w, y + h)
        self.bar = cv.create_line(0, 0, 0, 0, width=4, capstyle="round", state="hidden")
        self.view.bind("<ButtonPress-1>", lambda event: setattr(self, "grip", event.y))
        self.view.bind("<B1-Motion>", self._drag)
        self.view.bind("<Configure>", lambda event: self._fade())  # Getting its size moves the view.

    def draw(self, items):
        if items == self.items:
            return  # Keeps the place of someone who is reading back.
        view, y = self.view, GAP
        # An answer that grows does not pull back someone who is reading further up.
        old = self.items or [("",)]
        grows = old[:-1] == items[:-1] and old[-1][0] == items[-1][0] == "orbit"
        place = view.canvasy(0) if grows and view.yview()[1] < 1 else None
        self.items = items
        view.delete("all")
        if len(items) == 1 and items[0][0] == "notice":
            y = self._welcome(*items[0][1:])
        else:
            for kind, *parts in items:
                y = getattr(self, "_" + kind)(y, *parts) + GAP
        view.config(scrollregion=(0, 0, self.w, max(y, self.h)))
        view.yview_moveto(1)
        if place is not None:
            view.yview_scroll(round(place - view.canvasy(0)), "units")
        self._fade()

    def _text(self, x, y, text, size, colour, bold=False, anchor="nw", width=0, **options):
        """Returns the item and where it ends."""
        item = label(self.view, x, y, text, size, colour, bold, anchor, width=width or self.w, **options)
        return item, self.view.bbox(item)[3]

    def _welcome(self, title, body):
        skin, middle, width = self.view.skin, self.w / 2, self.w - 80
        options = dict(anchor="n", width=width, justify="center")
        _, y = self._text(middle, 0, title, LARGE, skin.text, True, **options)
        if body:
            _, y = self._text(middle, y + 12, body, BASE, skin.body, **options)
        self.view.move("all", 0, max(GAP, (self.h - y) / 2))
        return y + 2 * GAP

    def _you(self, y, words, note, sent):
        """On the right, in a bubble. Words that are not sent yet have an outline in the accent colour."""
        view, skin, right = self.view, self.view.skin, self.w - 16
        if note:
            _, y = self._text(self.w, y, note, SMALL, skin.dim, anchor="ne")
            y += 4
        item, _ = self._text(right, y + 10, words, BASE, skin.text, anchor="ne", width=self.w * 0.7)
        left, top, _, bottom = view.bbox(item)
        size = (left - 16, top - 10, self.w - left + 14, bottom - top + 20)
        edge = skin.edge if sent else skin.accent
        view.tag_lower(roundbox(view, *size, min(skin.radius, 16), skin.raised, outline=edge, width=2), item)
        return bottom + 10

    def _orbit(self, y, speaker, answer, found):
        """On the left, without a bubble. The sources stand under the answer they belong to."""
        skin = self.view.skin
        _, y = self._text(0, y, speaker, SMALL, skin.accent, True)
        if answer:
            _, y = self._text(0, y + 4, answer, BASE, skin.body, width=self.w * 0.9)
        if found:
            _, y = self._text(0, y + 6, "Looked at: " + found, SMALL, skin.dim, width=self.w * 0.9, tags="found")
        return y

    def _notice(self, y, title, body):
        skin = self.view.skin
        _, y = self._text(0, y, title, BASE, skin.text, True)
        return self._text(0, y + 4, body, SMALL, skin.dim, width=self.w * 0.9)[1] if body else y

    def scrolls(self):
        return self.view.yview() != (0.0, 1.0)

    def scroll(self, distance):
        """Returns whether there was anything more to see in that direction."""
        before = self.view.canvasy(0)
        self.view.yview_scroll(round(distance), "units")
        self._fade()
        return self.view.canvasy(0) != before

    def _fade(self):
        """Softens the top edge while there is more above it. Tk calls _moved too late for this, after drawing."""
        view = self.view
        view.delete("fade")
        if view.canvasy(0) > 0:
            view.create_image(0, view.canvasy(0), image="fade", anchor="nw", tags="fade")

    def _drag(self, event):
        if self.scrolls():
            self.scroll(self.grip - event.y)
        self.grip = event.y

    def focus(self, on):
        self.focused = on
        self._moved(*self.view.yview())

    def _moved(self, first, last):
        """Shows how much there is above and below."""
        first, last, (_, top, right, bottom) = float(first), float(last), self.frame
        height = bottom - top - 16
        self.cv.coords(self.bar, right + 10, top + 8 + first * height, right + 10, top + 8 + last * height)
        skin, hidden = self.cv.skin, first <= 0 and last >= 1
        colour = skin.accent if self.focused else skin.dim
        self.cv.itemconfig(self.bar, state="hidden" if hidden else "normal", fill=colour)

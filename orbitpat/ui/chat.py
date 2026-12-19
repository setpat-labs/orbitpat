"""The earlier chat: every turn, in a panel that opens over Orbit and scrolls."""

import struct
import zlib

from ..scene import BASE, SMALL, Stage, label, roundbox

GAP = 20
FADE = 32  # The height of the soft edge at the top.
MOST_TURNS = 30  # Kept. Hermes itself remembers fewer.


def gradient(colour, w, h):
    """A PNG picture that goes from the colour at the top to nothing. Only pictures can be see-through in Tk."""
    rgb = bytes.fromhex(colour[1:])
    rows = b"".join(b"\0" + (rgb + bytes([255 - 255 * y // h])) * w for y in range(h))
    chunks = ((b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0)), (b"IDAT", zlib.compress(rows)), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)) for kind, data in chunks
    )


class Chat:
    """Draws items: ("you", words, note) or ("orbit", speaker, answer, found)."""

    def __init__(self, cv, x, y, w, h):
        skin = cv.skin
        self.cv, self.w, self.h, self.items = cv, w - 64, h - 24, None
        self.open = self.focused = False
        roundbox(cv, x, y, w, h, skin.radius, skin.surface, outline=skin.line, width=2, tags="panel", state="hidden")
        # A canvas of its own, so that text is cut off at the edge of the panel.
        self.view = view = Stage(cv, bg=skin.surface, yscrollincrement=1, yscrollcommand=self._moved).like(cv)
        # The name replaces the picture of the last skin. A PhotoImage could be freed in the wrong thread.
        shade = gradient(skin.surface, round(self.w * cv.k), round(FADE * cv.k))
        cv.tk.call("image", "create", "photo", "fade", "-data", shade)
        size = dict(width=self.w * cv.k, height=self.h * cv.k)
        cv.create_window(*cv.at(x + 28, y + 12), window=view, anchor="nw", tags="panel", state="hidden", **size)
        self.frame = (x, y, x + w, y + h)
        self.bar = cv.line(0, 0, 0, 0, width=5, capstyle="round", state="hidden")
        view.bind("<ButtonPress-1>", lambda event: setattr(self, "grip", event.y))
        view.bind("<B1-Motion>", self._drag)
        view.bind("<Configure>", lambda event: self._fade())  # Getting its size moves the view.

    def show(self, on):
        """Opens at the end, where the last answer is."""
        self.open = on
        self.cv.itemconfig("panel", state="normal" if on else "hidden")
        if on:
            self.cv.tag_raise("panel")
            self.cv.tag_raise(self.bar)
            self.cv.update_idletasks()  # It only knows its size, and so its end, once it is there.
            self.view.yview_moveto(1)
        self._moved(*self.view.yview())
        self._fade()

    def draw(self, items):
        if items == self.items:
            return  # Keeps the place of someone who is reading back.
        view, y = self.view, GAP
        # A new answer does not pull back someone who is reading further up.
        place = view.canvasy(0) if self.open and view.yview()[1] < 1 else None
        self.items = items
        view.delete("all")
        for kind, *parts in items:
            y = getattr(self, "_" + kind)(y, *parts) + GAP
        view.config(scrollregion=(0, 0, self.w * view.k, max(y, self.h) * view.k))
        view.yview_moveto(1)
        if place is not None:
            view.yview_scroll(round(place - view.canvasy(0)), "units")
        self._fade()

    def _text(self, x, y, text, size, colour, bold=False, anchor="nw", width=0, **options):
        """Returns the item and where it ends."""
        item = label(self.view, x, y, text, size, colour, bold, anchor, width=width or self.w, **options)
        return item, self.view.box(item)[3]

    def _you(self, y, words, note):
        """On the right, in a bubble."""
        view, skin, right = self.view, self.view.skin, self.w - 18
        if note:
            _, y = self._text(self.w - 2, y, note, SMALL, skin.dim, anchor="ne")
            y += 4
        item, _ = self._text(right, y + 10, words, BASE, skin.text, anchor="ne", width=self.w * 0.75)
        left, top, _, bottom = view.box(item)
        size = (left - 16, top - 10, self.w - left + 14, bottom - top + 20)
        box = roundbox(view, *size, min(skin.radius, 16), skin.raised, outline=skin.edge, width=2)
        view.tag_lower(box, item)
        return bottom + 10

    def _orbit(self, y, speaker, answer, found):
        """On the left, without a bubble. The sources stand under the answer they belong to."""
        skin = self.view.skin
        _, y = self._text(0, y, speaker, SMALL, skin.accent, True)
        _, y = self._text(0, y + 2, answer, BASE, skin.body, width=self.w * 0.92)
        if found:
            _, y = self._text(0, y + 4, "Looked at: " + found, SMALL, skin.dim, width=self.w * 0.92, tags="found")
        return y

    def scrolls(self):
        return self.view.yview() != (0.0, 1.0)

    def scroll(self, distance):
        """Returns whether there was anything more to see in that direction."""
        before = self.view.canvasy(0)
        self.view.yview_scroll(round(distance * self.view.k), "units")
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
            self.scroll((self.grip - event.y) / self.view.k)
        self.grip = event.y

    def focus(self, on):
        self.focused = on
        self._moved(*self.view.yview())

    def _moved(self, first, last):
        """Shows how much there is above and below."""
        first, last, (_, top, right, bottom) = float(first), float(last), self.frame
        height, x = bottom - top - 40, right - 16
        self.cv.coords(self.bar, *self.cv.at(x, top + 20 + first * height, x, top + 20 + last * height))
        skin, hidden = self.cv.skin, not self.open or (first <= 0 and last >= 1)
        colour = skin.accent if self.focused else skin.dim
        self.cv.itemconfig(self.bar, state="hidden" if hidden else "normal", fill=colour)

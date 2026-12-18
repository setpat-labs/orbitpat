"""The limits and the button that the parts of the window share."""

import textwrap

from ..scene import BASE, corners, fit, label, roundbox

RESTING = ("idle", "review", "done", "error")
MIC_SECONDS = 12
TURN_SECONDS = 25  # The longest turn of a conversation. The recogniser takes 30 seconds at most.
MAX_QUESTION = 500  # Characters: what fits in that time.
STEP = 70  # how far the conversation scrolls at once


def credits(snippets):
    """The titles that were looked at, by source.

    The last source comes first. That is Wikipedia, whose licence must not be cut off by long notes.
    """
    titles = {}
    for snippet in snippets:
        title = textwrap.shorten(snippet.title, width=40, placeholder="…")
        titles.setdefault(snippet.source, {})[f"“{title}”"] = None
    return ", ".join(f"{source} {', '.join(names)}" for source, names in reversed(titles.items()))


class Button:
    """A tab is a button that is part of a row: flat, and raised when it is chosen."""

    def __init__(self, cv, x, y, w, h, text, action, primary=False, help="", tab=False, size=BASE):
        self.cv, self.action, self.help, self.tab = cv, action, help, tab
        self.visible, self.focused, self.disabled = True, False, False
        self.box = roundbox(cv, x, y, w, h, cv.skin.radius, "", width=2)
        self.title = label(cv, 0, 0, text, size, None, True, "center", room=w - 20)
        self.place(x, y, w, h)
        self.set(text, primary)
        cv.buttons.append(self)
        for item in (self.box, self.title):
            cv.tag_bind(item, "<ButtonPress-1>", lambda event: action())
            cv.tag_bind(item, "<Enter>", lambda event: self._hover("hand2", self.help))
            cv.tag_bind(item, "<Leave>", lambda event: self._hover("", ""))

    def _hover(self, cursor, text):
        self.cv.config(cursor=cursor)
        self.cv.tip(text)

    def place(self, x, y, w, h):
        self.frame = (x, y, x + w, y + h)
        self.cv.coords(self.box, *corners(x, y, w, h, self.cv.skin.radius))
        self.cv.coords(self.title, x + w / 2, y + h / 2)
        size, bold, _ = self.cv.rooms[self.title]
        self.cv.rooms[self.title] = (size, bold, w - 20)

    def set(self, text, primary=False, disabled=False):
        self.primary, self.disabled = primary, disabled
        self.cv.itemconfig(self.title, text=text)
        fit(self.cv, self.title)
        self._colour()

    def _colour(self):
        skin = self.cv.skin
        if self.tab:
            fill, edge = (skin.raised, skin.edge) if self.primary else (skin.surface, "")
            ink = skin.accent if self.primary else skin.off_text if self.disabled else skin.text
        elif self.disabled:
            fill, ink, edge = skin.off, skin.off_text, skin.edge and skin.off_text
        elif self.primary:
            fill, ink, edge = skin.accent, skin.primary_text, skin.edge
        else:
            fill, ink, edge = skin.button, skin.button_text, skin.edge
        if self.focused:
            edge = skin.text if self.primary and not self.tab else skin.accent
        self.cv.itemconfig(self.box, fill=fill, outline=edge, width=4 if self.focused else 2)
        self.cv.itemconfig(self.title, fill=ink)

    def focus(self, on):
        self.focused = on
        self._colour()

    def show(self, visible):
        self.visible = visible
        for item in (self.box, self.title):
            self.cv.itemconfigure(item, state="normal" if visible else "hidden")

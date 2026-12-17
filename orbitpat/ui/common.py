"""The limits and the button that the parts of the window share."""

import textwrap

from ..scene import fit, label, roundbox

RESTING = ("idle", "review", "done", "error")
MIC_SECONDS = 12
AUTO_TURN_SECONDS = 20
AUTO_SESSION_SECONDS = 300
MAX_QUESTION = 250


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
    def __init__(self, cv, x, y, w, h, text, action, primary=False, size=16):
        self.cv = cv
        skin = cv.skin
        self.box = roundbox(cv, x, y, w, h, skin.radius, skin.button, outline=skin.edge, width=2)
        self.title = label(cv, x + w / 2, y + h / 2, text, size, skin.button_text, True, "center", room=w - 20)
        self.set(text, primary)
        for item in (self.box, self.title):
            cv.tag_bind(item, "<ButtonPress-1>", lambda event: action())
            cv.tag_bind(item, "<Enter>", lambda event: cv.config(cursor="hand2"))
            cv.tag_bind(item, "<Leave>", lambda event: cv.config(cursor=""))

    def set(self, text, primary=False, disabled=False):
        skin = self.cv.skin
        fill = skin.off if disabled else skin.accent if primary else skin.button
        colour = skin.off_text if disabled else skin.primary_text if primary else skin.button_text
        edge = skin.off_text if disabled and skin.edge else skin.edge
        self.cv.itemconfig(self.box, fill=fill, outline=edge)
        self.cv.itemconfig(self.title, text=text, fill=colour)
        fit(self.cv, self.title)

    def show(self, visible):
        for item in (self.box, self.title):
            self.cv.itemconfigure(item, state="normal" if visible else "hidden")

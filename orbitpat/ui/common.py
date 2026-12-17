"""The limits and the button that the parts of the window share."""

from ..scene import TEAL, WHITE, label, roundbox

RESTING = ("idle", "review", "done", "error")
MIC_SECONDS = 12
AUTO_TURN_SECONDS = 20
AUTO_SESSION_SECONDS = 300
MAX_QUESTION = 250


def credits(snippets):
    """The titles that were looked at, by source."""
    titles = {}
    for snippet in snippets:
        titles.setdefault(snippet.source, {})[f"“{snippet.title}”"] = None
    return ", ".join(f"{source} {', '.join(names)}" for source, names in titles.items())


class Button:
    def __init__(self, cv, x, y, w, h, text, action, primary=False, size=16):
        self.cv = cv
        self.box = roundbox(cv, x, y, w, h, 17, "#162e46")
        self.title = label(cv, x + w / 2, y + h / 2, text, size, WHITE, True, "center")
        self.set(text, primary)
        for item in (self.box, self.title):
            cv.tag_bind(item, "<ButtonPress-1>", lambda event: action())
            cv.tag_bind(item, "<Enter>", lambda event: cv.config(cursor="hand2"))
            cv.tag_bind(item, "<Leave>", lambda event: cv.config(cursor=""))

    def set(self, text, primary=False, disabled=False):
        fill = "#102238" if disabled else TEAL if primary else "#162e46"
        colour = "#658099" if disabled else "#04202c" if primary else WHITE
        self.cv.itemconfig(self.box, fill=fill)
        self.cv.itemconfig(self.title, text=text, fill=colour)

    def show(self, visible):
        for item in (self.box, self.title):
            self.cv.itemconfigure(item, state="normal" if visible else "hidden")

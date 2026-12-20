"""The limits and the button that the parts of the window share."""

import textwrap

from ..scene import BASE, label, measure, roundbox

RESTING = ("idle", "review", "done", "error")
MIC_SECONDS = 12
TURN_SECONDS = 25  # The longest turn of a conversation. The recogniser takes 30 seconds at most.
MAX_QUESTION = 500  # Characters: what fits in that time.
STEP = 70  # how far the conversation scrolls at once


def credits(snippets):
    """The titles that were looked at, by source.

    The last source comes first: the map, then Wikipedia. Long notes must not cut off their licences.
    """
    titles = {}
    for snippet in snippets:
        title = textwrap.shorten(snippet.title, width=40, placeholder="…")
        titles.setdefault(snippet.source, {})[f" “{title}”" if title else ""] = None
    return ", ".join(source + ",".join(names) for source, names in reversed(titles.items()))


def badge(cv, x, y, key, ink, paper, **options):
    """The name of a key from x on: in a circle if it is a letter, else on a key cap. Returns its width."""
    width = 36 if len(key) == 1 else measure(cv, key, 20, True) + 20
    roundbox(cv, x, y - 18, width, 36, 18 if len(key) == 1 else 8, paper, **options)
    label(cv, x + width / 2, y, key, 20, ink, True, "center", **options)
    return width


def badge_width(cv, key):
    return 36 if len(key) == 1 else measure(cv, key, 20, True) + 20


class Button:
    """The one with the focus has a thick ring and carries the name of the key that presses it."""

    def __init__(self, cv, action, key="A"):
        self.cv, self.action, self.key, self.tag = cv, action, key, f"button{len(cv.buttons)}"
        self.visible = self.primary = self.focused = False
        self.text, self.frame = "", (0, 0, 0, 0)
        cv.buttons.append(self)
        cv.tag_bind(self.tag, "<ButtonPress-1>", lambda event: self.action())
        cv.tag_bind(self.tag, "<Enter>", lambda event: cv.config(cursor="hand2"))
        cv.tag_bind(self.tag, "<Leave>", lambda event: cv.config(cursor=""))

    def width(self, text, size=BASE):
        """The room it needs, with and without the focus."""
        return measure(self.cv, text, size, True) + badge_width(self.cv, self.key) + 72

    def place(self, x, y, w, h, text, primary=False):
        change = (self.visible, self.frame, self.text, self.primary) != (True, (x, y, x + w, y + h), text, primary)
        self.visible, self.frame, self.text, self.primary = True, (x, y, x + w, y + h), text, primary
        if change:
            self._draw()

    def hide(self):
        self.visible = False
        self.cv.delete(self.tag)

    def focus(self, on):
        if self.focused != on:
            self.focused = on
            self._draw()

    def _draw(self):
        cv, skin = self.cv, self.cv.skin
        cv.delete(self.tag)
        if not self.visible:
            return
        left, top, right, bottom = self.frame
        x, y, w, h, tag = left, top, right - left, bottom - top, dict(tags=self.tag)
        fill, ink = (skin.accent, skin.primary_text) if self.primary else (skin.button, skin.button_text)
        if self.focused:
            roundbox(cv, x - 9, y - 9, w + 18, h + 18, skin.radius and skin.radius + 8, skin.text, **tag)
            roundbox(cv, x - 4, y - 4, w + 8, h + 8, skin.radius and skin.radius + 3, skin.bg, **tag)
        roundbox(cv, x, y, w, h, skin.radius, fill, outline=skin.edge or fill, width=2, **tag)
        size, sign = BASE if h > 60 else 24, badge_width(cv, self.key) + 14 if self.focused else 0
        while size > 6 and measure(cv, self.text, size, True) + sign > w - 20:
            size -= 1
        start = (left + right - measure(cv, self.text, size, True) - sign) / 2
        if sign:
            badge(cv, start, y + h / 2, self.key, *((fill, ink) if self.primary else (skin.bg, skin.text)), **tag)
        label(cv, start + sign, y + h / 2, self.text, size, ink, True, tags=(self.tag, "title"))

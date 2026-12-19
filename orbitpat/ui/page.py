"""A page of settings: rows to choose from on the left, and what the chosen one does on the right."""

from collections.abc import Callable
from dataclasses import dataclass, field

from ..scene import BASE, SMALL, label, measure, roundbox, shorten
from .common import badge, badge_width

LEFT, TOP, WIDE = 40, 96, 760  # The column of rows.
HELP_X, HELP_Y, HELP_WIDE, LIMIT = 850, 350, 390, 730
LINE = 1.36


@dataclass(frozen=True)
class Row:
    """One line. `step` changes its value, `press` starts something. A row with neither only tells."""

    title: str
    value: str = ""
    help: tuple = ()  # A heading, then paragraphs. A paragraph can be a pair: a bold start, and the rest.
    note: str = ""  # A second, smaller line.
    step: Callable | None = field(default=None, compare=False)
    press: Callable | None = field(default=None, compare=False)
    off: bool = False  # It cannot be changed now.


class Page:
    """Draws the rows. It takes part in the focus like a button does: A acts on the chosen row."""

    visible = True

    def __init__(self, cv, key, choose, act):
        self.cv, self.key, self.choose, self.act = cv, key, choose, act
        self.rows, self.chosen = (), 0
        self.shown = None

    def action(self):
        self.act(self.rows[self.chosen])

    def focus(self, on):
        """It shows the chosen row by itself."""

    def draw(self, rows, chosen):
        """Draws the page if anything on it has changed."""
        shown = [(row, bool(row.step), bool(row.press)) for row in rows], chosen
        self.rows, self.chosen = rows, chosen
        if shown == self.shown:
            return
        self.shown = shown
        self.cv.delete("page")
        pitch, height = (102, 92) if any(row.note for row in rows) else (64, 58) if len(rows) < 10 else (63, 57)
        for i, row in enumerate(rows):
            self._row(i, row, TOP + i * pitch, height, i == chosen)
        zoom = 1.0
        while self._help(rows[chosen].help, zoom) > LIMIT and zoom > 0.5:
            zoom -= 0.06

    def _row(self, i, row, y, h, chosen):
        cv, skin, middle = self.cv, self.cv.skin, y + h / 2
        tag, fill = f"row{i}", skin.raised if chosen else skin.surface
        cv.delete(tag)
        options = dict(tags=("page", tag))
        if chosen:
            roundbox(cv, LEFT - 4, y - 4, WIDE + 8, h + 8, skin.radius and skin.radius + 4, skin.text, **options)
        edge = skin.edge and (skin.line if not chosen else skin.text)
        roundbox(cv, LEFT, y, WIDE, h, skin.radius, fill, outline=edge or fill, width=2, **options)
        acts = not row.off and (row.step or row.press)
        ink, x, end = skin.dim if row.off else skin.text, LEFT + 22, LEFT + WIDE - 22
        if chosen and acts:
            badge(cv, x, middle, self.key, fill, skin.text, **options)
            x += badge_width(cv, self.key) + 14
        if row.step and not row.off:
            end -= 18
            self._arrow(end + 9, middle, 1, options)
            end -= 14
        elif row.press:
            self._arrow(end - 9, middle, 1, options)
        if row.value:
            live = row.step and not row.off
            text = shorten(cv, row.value, BASE, 400, bool(live))
            label(cv, end, middle, text, BASE, ink if live else skin.dim, bool(live), "e", **options)
            end -= measure(cv, text, BASE, bool(live)) + 18
        room = end - x - 30
        if row.note:
            part = min(1, (h - 6) / ((BASE + SMALL) * LINE * skin.scale))  # Two lines of larger text get smaller.
            up, down = (size * part * LINE * skin.scale / 2 for size in (SMALL, BASE))
            label(cv, x, middle - up, row.title, BASE * part, ink, room=room, **options)
            label(cv, x, middle + down, row.note, SMALL * part, skin.dim, room=room, **options)
        else:
            label(cv, x, middle, row.title, BASE, ink, room=room, **options)
        cv.tag_bind(tag, "<ButtonPress-1>", lambda event: self.choose(i, act=True))
        if row.step and not row.off:
            self._arrow(end - 6, middle, -1, options)
            # A finger needs more than the arrow. The last thing drawn gets the press.
            back = f"back{i}"
            cv.create_rectangle(*cv.at(end - 44, y, end + 14, y + h), fill="", outline="", tags=("page", back), width=0)
            cv.tag_bind(back, "<ButtonPress-1>", lambda event: self.choose(i, act=True, way=-1))

    def _arrow(self, x, y, way, options):
        self.cv.line(x - 4 * way, y - 8, x + 4 * way, y, x - 4 * way, y + 8, fill=self.cv.skin.text, **options)

    def _help(self, help, zoom):
        """What the chosen row does. Returns where the text ends."""
        cv, skin, y = self.cv, self.cv.skin, HELP_Y
        cv.delete("help")
        for i, paragraph in enumerate(help):
            size = (30 if i == 0 else 24) * zoom
            high = size * LINE * skin.scale
            start, rest = paragraph if isinstance(paragraph, tuple) else ("", paragraph)
            words = [(word, i == 0 or bool(start)) for word in start.split()]
            words += [(word, i == 0) for word in rest.split()]
            x, gap = 0, measure(cv, " ", size)
            for word, bold in words:
                wide = measure(cv, word, size, bold)
                if x and x + wide > HELP_WIDE:
                    x, y = 0, y + high
                ink = skin.text if bold else skin.body
                label(cv, HELP_X + x, y + high / 2, word, size, ink, bold, room=HELP_WIDE, tags=("page", "help"))
                x += wide + gap
            y += high + (6 if i == 0 else 12) * zoom
        return y

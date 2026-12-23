"""The words below Orbit: one moment of a conversation at a time. The whole of it is in chat.py."""

from dataclasses import KW_ONLY, dataclass

from ..scene import BASE, LARGE, SMALL, Stage, label, measure, roundbox, shorten, wrap

TOP, LIMIT = 364, 636  # The room between Orbit and the buttons.
MIDDLE, WIDE = 640, 1040
ROW_WIDE = 1200  # The row of the steps may be wider than a text.
LINE = 1.34  # The height of a line, as a part of the text size.
SMALLEST = 0.4
STEPS = ("Sound", "Microphone", "Personality", "First question")  # Of the first start.
EXAMPLES = (
    ("Look something up", "“How many moons does Mars have?”"),
    ("Keep a note", "“Remember that my locker is number 42.”"),
    ("Get ideas", "“Give me three ideas for a rainy Sunday.”"),
)


@dataclass(frozen=True)
class Moment:
    """What there is to read. Either a title with something below it, or what you said and the answer."""

    title: str = ""
    _: KW_ONLY
    lead: str = ""  # Between the title and the quote.
    quote: str = ""
    text: str = ""
    examples: bool = False
    big: bool = False
    status: str = ""
    heard: str = ""
    mark: str = ""  # In front of the words you said, such as "Corrected".
    answer: str = ""
    writing: bool = False
    found: str = ""
    help: str = ""
    step: int | None = None  # Of the first start, or of the sound test: a place in `steps`.
    steps: tuple = STEPS
    choices: tuple = ()  # The stops of a track, and `chosen` the one that is taken.
    chosen: int = 0


class Words:
    def __init__(self, cv, choose):
        self.cv, self.moment, self.zoom = cv, None, 1.0
        # A canvas of its own, so that a long answer is cut off at its edges and can scroll.
        self.view = Stage(cv, bg=cv.skin.bg, yscrollincrement=1).like(cv)
        self.window = cv.create_window(0, 0, window=self.view, anchor="nw", state="hidden")
        self.room = self.height = 0
        self.choose = choose  # Takes the place of the stop of a track that was pressed or tapped.
        self.last, self.moved = ("", ""), False  # The answer it showed, and whether the reader has scrolled in it.

    def draw(self, moment):
        """Draws it if anything has changed. If it needs more room than there is, everything gets smaller."""
        if moment == self.moment:
            return
        self.moment, self.zoom = moment, 1.0
        if moment.answer:
            heard, answer = self.last
            if moment.heard != heard or not moment.answer.startswith(answer):
                self.moved = False
                self.view.yview_moveto(0)
            self.last = moment.heard, moment.answer
        while True:
            self.cv.delete("words")
            self.shown_help = ""
            end = self._exchange(moment) if moment.heard or moment.answer else self._title(moment)
            if end <= LIMIT or self.zoom <= SMALLEST:
                break
            self.zoom -= 0.06
        self.cv.itemconfig(self.window, state="normal" if moment.answer else "hidden")

    def _high(self, size):
        """The height of a line, also in a skin with larger text."""
        return size * LINE * self.cv.skin.scale

    def _lines(self, y, text, size, colour, bold=False, width=WIDE, x=MIDDLE):
        """Centred lines. Returns where they end."""
        size *= self.zoom
        for line in wrap(self.cv, text, size, width, bold):
            label(self.cv, x, y + self._high(size) / 2, line, size, colour, bold, "center", tags="words")
            y += self._high(size)
        return y

    def _title(self, moment):
        skin = self.cv.skin
        y = TOP + (4 if moment.examples else 18 if moment.quote else 30)
        if moment.step is not None:
            y = self._steps(moment.step, moment.steps) + 8
        y = self._lines(y, moment.title, 52 if moment.big else LARGE, skin.text, True)
        if moment.lead:
            y = self._lines(y + 8, moment.lead, BASE, skin.body)
        if moment.quote:
            y = self._lines(y + 6, moment.quote, 34, skin.accent, True)
        if moment.choices:
            y = self._track(y + 10, moment.choices, moment.chosen)
        if moment.text:
            y = self._lines(y + 8, moment.text, BASE, skin.body)
        if moment.examples:
            top, y = y + 26, y
            for i, (title, words) in enumerate(EXAMPLES):
                x = MIDDLE + (i - 1) * 380
                end = self._lines(top, title, 24, skin.accent, True, 328, x)
                y = max(y, self._lines(end, words, 24, skin.text, width=328, x=x))
            for x in (MIDDLE - 190, MIDDLE + 190):
                self.cv.line(x, top + 2, x, y, fill=skin.line, tags="words")
        if moment.help:
            high = self._high(BASE * self.zoom) * 1.6 + 8
            self._help(LIMIT - high, high, moment.help, boxed=True)
            y += high + 8
        return y

    def _track(self, y, names, chosen):
        """A line with a stop for each name, and the chosen one filled in. Returns where it ends."""
        cv, skin, size, r = self.cv, self.cv.skin, 24 * self.zoom, 11 * self.zoom
        apart, middle = 240, y + r
        left = MIDDLE - apart * (len(names) - 1) / 2
        bottom = y + 2 * r + self._high(size) + 2
        for i in range(len(names)):  # Behind each stop, all of it takes a finger: a circle alone is too small.
            x, tag = left + i * apart, f"stop{i}"
            box = cv.at(x - apart / 2 + 4, y - 8, x + apart / 2 - 4, bottom)
            cv.create_rectangle(*box, fill=skin.bg, width=0, tags=("words", tag))
            cv.tag_bind(tag, "<ButtonPress-1>", lambda event, i=i: self.choose(i))
            cv.tag_bind(tag, "<Enter>", lambda event: cv.pointer.over(True))
            cv.tag_bind(tag, "<Leave>", lambda event: cv.pointer.over(False))
        for i in range(len(names)):  # The line in one piece for each stop, or a press on it would reach none.
            x = left + i * apart
            from_x, to_x = x - apart / 2 if i else x, x + apart / 2 if i < len(names) - 1 else x
            cv.line(from_x, middle, to_x, middle, fill=skin.dim, width=3, tags=("words", f"stop{i}"))
        for i, name in enumerate(names):
            x, now = left + i * apart, i == chosen
            paper, edge = (skin.accent, skin.accent) if now else (skin.bg, skin.dim)
            tags = ("words", f"stop{i}")
            roundbox(cv, x - r, y, 2 * r, 2 * r, r, paper, outline=edge, width=2, tags=tags)
            label(cv, x, y + 2 * r + self._high(size) / 2 + 2, name, size, skin.text if now else skin.dim, now,
                  "center", tags=tags)  # fmt: skip
        return bottom

    def _steps(self, now, names):
        """The steps: done, the one it is at, and what comes. Returns where they end."""
        cv, skin, size, r = self.cv, self.cv.skin, 24 * self.zoom, 17
        while True:  # The row has to fit: the lines between get shorter first, then the text gets smaller.
            widths = [measure(cv, name, size, i == now) + 2 * r + 10 for i, name in enumerate(names)]
            gap = min(72, (ROW_WIDE - sum(widths)) / (len(names) - 1))
            if gap >= 32 or size <= 12:
                break
            size -= 1
        y, options = TOP + 18, dict(tags="words")
        x = MIDDLE - (sum(widths) + gap * (len(names) - 1)) / 2
        for i, (name, width) in enumerate(zip(names, widths, strict=True)):
            ink, paper, middle = (skin.bg, skin.text, x + r) if i == now else (skin.dim, skin.bg, x + r)
            roundbox(
                cv, x, y - r, 2 * r, 2 * r, r, paper, outline=skin.text if i == now else skin.dim, width=2, **options
            )
            if i < now:
                cv.line(middle - 7, y, middle - 2, y + 6, middle + 7, y - 6, fill=ink, width=3, **options)
            else:
                label(cv, middle, y, str(i + 1), 20, ink, True, "center", **options)
            label(cv, x + 2 * r + 10, y, name, size, skin.text if i == now else skin.dim, i == now, **options)
            x += width
            if i < len(names) - 1:
                cv.line(x + 14, y, x + gap - 14, y, fill=skin.dim, **options)
            x += gap
        return y + max(r, self._high(size) / 2)

    def _exchange(self, moment):
        skin, y = self.cv.skin, TOP
        if moment.status:
            self._lines(y, moment.status, 24, skin.text, True)
        y += self._high(24 * self.zoom) * (1.2 if moment.help else 1.45)
        if moment.heard:
            y = self._heard(y, moment)
        small = self._high(SMALL * self.zoom)
        found = small + 4 if moment.found else 0
        # The help stands in a box if there is room for it, else on a plain line.
        for help in (self._high(BASE * self.zoom) * 1.6 + 8, small) if moment.help else (0,):
            end, fits = self._answer(y + 4, LIMIT - found - help - 4, moment)
            if fits:
                break
        if not end:
            return LIMIT + 1
        if found:
            self._found(end + 4, moment.found)
        if moment.help:
            self._help(LIMIT - help, help, moment.help, boxed=help > small)
        return LIMIT

    def _heard(self, y, moment):
        cv, skin, size = self.cv, self.cv.skin, 24 * self.zoom
        mark = measure(cv, moment.mark, 22 * self.zoom, True) + 34 if moment.mark else 0
        said = measure(cv, "You said ", size)
        words = shorten(cv, f"“{moment.heard}”", size, WIDE + 60 - mark - said, True)
        x = MIDDLE - (mark + said + measure(cv, words, size, True)) / 2
        middle = y + self._high(size) / 2
        if mark:
            box = (x, middle - 17 * self.zoom, mark - 12, 34 * self.zoom, min(skin.radius, 8))
            roundbox(cv, *box, skin.bg, outline=skin.accent, width=2, tags="words")
            label(cv, x + 11, middle, moment.mark, 22 * self.zoom, skin.text, True, tags="words")
        label(cv, x + mark, middle, "You said", size, skin.dim, tags="words")
        label(cv, x + mark + said, middle, words, size, skin.text, True, tags="words")
        return y + self._high(size)

    def _found(self, top, found):
        """One line. All of it is in the earlier chat."""
        cv, skin, size = self.cv, self.cv.skin, SMALL * self.zoom
        text = shorten(cv, "Looked at: " + found, size, WIDE - 40)
        x, y = MIDDLE - (measure(cv, text, size) + 34) / 2, top + self._high(size) / 2
        for side in (-1, 1):  # An open book.
            page = [v for dx, dy in ((0, -6), (10, -9), (10, 6), (0, 9), (0, -6)) for v in (x + 11 + side * dx, y + dy)]
            cv.line(*page, fill=skin.dim, joinstyle="round", tags="words")
        label(cv, x + 34, y, text, size, skin.dim, tags=("words", "found"))

    def _help(self, top, height, text, boxed):
        cv, skin, size = self.cv, self.cv.skin, (BASE if boxed else SMALL) * self.zoom
        self.shown_help = text = shorten(cv, text, size, WIDE)
        if boxed:
            width = measure(cv, text, size) + 52
            box = (MIDDLE - width / 2, top, width, height - 8, skin.radius)
            roundbox(cv, *box, skin.surface, outline=skin.accent, width=2, tags="words")
            height -= 8
        label(cv, MIDDLE, top + height / 2, text, size, skin.text, anchor="center", tags=("words", "help"))

    def _answer(self, top, bottom, moment):
        """Returns where it ends, or None without room for two lines, and whether all of it is in sight.

        A long answer gets a smaller size. One that is longer still scrolls.
        """
        cv, view, skin = self.cv, self.view, self.cv.skin
        room, wide = bottom - top, 1000
        for size, width in ((34, 900), (28, 980)):
            size *= self.zoom
            lines, high = wrap(cv, moment.answer, size, width), self._high(size)
            if len(lines) * high <= room:
                break
        if room < 2 * high:
            return None, False
        view.delete("all")
        for i, line in enumerate(lines):
            label(view, wide / 2, (i + 0.5) * high, line, size, skin.text, anchor="center", tags="answer")
        if moment.writing:
            x, y = wide / 2 + measure(cv, lines[-1], size) / 2 + size / 4, (len(lines) - 0.5) * high
            roundbox(view, x, y - size / 2, size * 0.4, size, 0, skin.accent, tags="caret")
        self.height = len(lines) * high
        self.room = room = min(room // high * high, self.height)  # Never half a line.
        cv.coords(self.window, *cv.at(MIDDLE - wide / 2, top))
        cv.itemconfig(self.window, width=wide * cv.k, height=room * cv.k)
        view.config(scrollregion=(0, 0, wide * cv.k, self.height * cv.k))
        return top + room, self.height <= room

    def scrolls(self):
        return bool(self.moment and self.moment.answer) and self.height > self.room + 1

    def more(self):
        """Whether there is more of the answer below."""
        return self.scrolls() and self.view.canvasy(0) < (self.height - self.room) * self.cv.k - 2

    def scroll(self, distance):
        """For the reader. Returns whether there was anything more to see in that direction."""
        before = self.view.canvasy(0)
        self._scroll(distance)
        moved = self.view.canvasy(0) != before
        self.moved |= moved
        return moved

    def _scroll(self, distance):
        if self.scrolls():
            self.view.yview_scroll(round(distance * self.cv.k), "units")

    def follow(self, part):
        """Keeps the line that is being spoken in the middle. `part` is how much has been said, from 0 to 1.

        Not once the reader has scrolled. The next answer is followed again.
        """
        if self.scrolls() and not self.moved:
            place = max(0, min(part * self.height - self.room / 2, self.height - self.room))
            self._scroll(place - self.view.canvasy(0) / self.cv.k)

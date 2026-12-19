"""Runs in the sandbox. Looks up a question from stdin in a ZIM file, prints the best articles as JSON.

libzim (GPL-3.0-or-later) is used only in this process. It reads the file and its built-in indexes.
"""

import json
import re
import sys
from html.parser import HTMLParser

ARTICLES = 2
LENGTH = 500  # A model on the Deck's processor reads only some 10 to 100 words a second.
FILLER = set(
    "a an the of in on at to for from by with and or is are was were be been do does did has have had "
    "who whose whom what what's when where which why how many much year kind type me tell about define "
    "there that this it please".split()
)
# These shape the answer but seldom appear in the article, and the search needs every word to match.
SHAPE = set(
    "tall far old long big high deep fast heavy large hot cold wrote written invented discovered painted "
    "built made born die died start started begin began end ended happen happened first name called mean "
    "eat eats live lives".split()
)

# Words of a question, and the rows of an article's fact box that answer it.
ROWS = (
    ("tall high height", "height|elevation|highest|roof|tip"),
    ("far distance", "distance|semi-major axis"),
    ("people live population inhabitants big", "population"),
    ("big large size", "area"),
    ("long", "length|duration|span"),
    ("deep", "depth"),
    ("heavy weigh", "mass|weight"),
    ("fast", "speed"),
    ("hot cold", "temp"),
    ("old born", "born|built|founded|established|completed|release"),
    ("die died", "died"),
    ("released release", "release"),
    ("built opened finished started began", "construction|built|open|completed|founded|started|date"),
    ("made", "developer|manufacturer|creator|author|director"),
    ("wrote written", "author|writer|written"),
)
# Titles such as "Jaws (movie)", and the questions that mean this one.
KINDS = (("directed starred stars film movie", "movie|film"), ("wrote written author book", "novel|book|play"),
         ("sang sings sung song band", "song|album|band|singer"), ("game developed", "game"))  # fmt: skip
BOX_LENGTH = 200
# "(923 – 955)" or "was": somebody of the past.
FORMER = re.compile(r"\([^()]*\d{3,4}[^()]*[–—-][^()]*\d{3,4}\)|^(?!.*\bis\b).*\bwas\b")
NUMBERS = re.compile(
    r"(?:how (?:many|much|tall|far|old|long|big|high|deep|fast|heavy|large|hot|cold)|when|what year)\b", re.I
)


RAISED = str.maketrans("0123456789+-−", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")


def raised(text):
    """Raised text as plain text: nothing for a footnote such as [1], and "10²²" for a power."""
    text = text.strip()
    if re.search(r"[\[\]]", text) or not re.fullmatch(r"[-+−]?\d+|st|nd|rd|th", text):
        return ""
    return text.translate(RAISED)


DONE_BY = re.compile(
    r"who (?:first )?(?:invented|discovered|wrote|directed|painted|composed|founded|created|made|built|developed)\b",
    re.I,
)


def named_in(text, known):
    """Whether a name is in the text, inside a sentence, that the title or the question did not have."""
    return any(name not in known for name in re.findall(r"(?<=[a-z,:] )[A-Z][\w.-]+", text))


class Page(HTMLParser):
    """Gives the text of an article to add(), with raised numbers as such."""

    def __init__(self):
        super().__init__()
        self.sup = None

    def handle_starttag(self, tag, attributes):
        if tag == "sup":
            self.sup = ""
        else:
            self.start(tag, attributes)

    def handle_endtag(self, tag):
        if tag == "sup":
            text, self.sup = raised(self.sup or ""), None
            self.add(text)
        else:
            self.end(tag)

    def handle_data(self, data):
        if self.sup is None:
            self.add(data)
        else:
            self.sup += data


class Box(Page):
    """Collects the rows of the fact box beside an article as (heading, label, value)."""

    SKIP = {"style", "script"}

    def __init__(self):
        super().__init__()
        self.rows, self.heading, self.cells = [], "", {}
        self.depth, self.cell, self.skipping = 0, None, 0

    def start(self, tag, attributes):
        if tag == "table":
            if self.depth or "infobox" in (dict(attributes).get("class") or "").split():
                self.depth += 1
        elif tag in self.SKIP:
            self.skipping += 1
        elif self.depth and tag == "tr":
            self.cells = {}
            if "mergedtoprow" in (dict(attributes).get("class") or ""):
                self.heading = ""  # The rows of the last heading end here.
        elif self.depth and tag in ("th", "td"):
            self.cell = tag
        elif self.cell and tag in ("br", "li", "div"):
            self.add(" ")

    def end(self, tag):
        if tag == "table" and self.depth:
            self.depth -= 1
        elif tag in self.SKIP:
            self.skipping = max(0, self.skipping - 1)
        elif tag in ("th", "td"):
            self.cell = None
        elif self.depth and tag == "tr":
            label, value = (" ".join(self.cells.get(cell, "").replace("•", " ").split()) for cell in ("th", "td"))
            if label and value:
                self.rows.append((self.heading, label, value))
            elif label:
                self.heading = label

    def add(self, data):
        if self.depth and self.cell and not self.skipping:
            self.cells[self.cell] = self.cells.get(self.cell, "") + data


def box(html, title, words, length=BOX_LENGTH):
    """The rows of the fact box of this article that answer a question with these words, as text."""
    words = [word for word in words if word not in words_of(title)]
    wanted = [pattern for asked, pattern in ROWS if set(asked.split()) & set(words)]
    wanted += [rf"\b{re.escape(stem(word))}" for word in words if len(word) > 3 and word not in FILLER | SHAPE]
    if not wanted:
        return ""
    parser = Box()
    parser.feed(html)
    found = {}
    for pattern in wanted:
        for heading, label, value in parser.rows:
            # "Height" is a heading above "Tip", but a heading such as "Population" has rows of its own kind below.
            if re.search(pattern, f"{label}\n{heading}", re.I) and "density" not in label.lower():
                name = f"{heading}, {label}" if re.search(pattern, heading, re.I) else label
                name = name.replace("Semi-major axis", "Average distance")
                value = re.sub(r"\s*\(\d{4}-\d\d-\d\d\)", " ", value).strip(" .")  # The same date for machines.
                value = whole(value)
                value = value if len(value) <= 80 else value[:79].rsplit(" ", 1)[0] + "…"
                found.setdefault(name, f"{name}: {value}.")
    text = ""
    for row in found.values():
        if len(text) + len(row) < length:
            text += (" " if text else "") + row
    return text


class Lead(Page):
    """Collects the paragraphs before the first section heading."""

    VOID = {"br", "img", "meta", "link", "hr", "wbr", "input", "source", "area", "col", "embed", "track"}
    SKIP = {"style", "script", "table", "figure", "math"}

    def __init__(self):
        super().__init__()
        self.parts, self.skipping, self.inside, self.done = [], [], False, False

    def start(self, tag, attributes):
        if tag in self.VOID:
            return
        if self.skipping:
            self.skipping.append(tag)
        elif tag in self.SKIP or re.search(r"\b(?:geo|coordinates|noprint)\b", dict(attributes).get("class") or ""):
            self.skipping = [tag]
        elif tag == "h2":
            self.done = True
        elif tag == "p":
            self.inside = True

    def end(self, tag):
        if self.skipping:
            if tag in self.skipping:
                while self.skipping.pop() != tag:
                    pass
        elif tag == "p":
            self.inside = False
            self.parts.append("\n")

    def add(self, data):
        if self.inside and not self.skipping and not self.done:
            self.parts.append(data)


def lead(html):
    parser = Lead()
    parser.feed(html)
    text = re.sub(r"\[[^\]]{0,12}\]", "", "".join(parser.parts))
    # Pronunciations and names in other scripts: noise for a voice, and many tokens for a model.
    text = re.sub(r"\([^()]*(?:[\u0250-\u1eff\u2c00-\ud7ff]|pronunciation)[^()]*\)", "", text)
    text = re.sub(r"\(\s*[;,]?\s*\)", "", text)
    return whole(re.sub(r"\s+([,.;:)])", r"\1", " ".join(text.split())))


def whole(text):
    """With "7.347 7" as one number."""
    return re.sub(r"(\.\d{3})\s(?=\d)", r"\1", text)


def words_of(text):
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", text.lower())


def stem(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def excerpt(text, keys, length=LENGTH):
    """The first sentence, then the sentences that share most words with the question, in order."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])", text)
    ranked = sorted(
        range(1, len(sentences)),
        key=lambda i: (-len(keys & {stem(w) for w in words_of(sentences[i])}), i),
    )
    chosen, used = [0], len(sentences[0])
    for i in ranked:
        if used + len(sentences[i]) + 1 <= length:
            chosen.append(i)
            used += len(sentences[i]) + 1
    short = " ".join(sentences[i] for i in sorted(chosen))
    return short if len(short) <= length else short[: length - 1].rsplit(" ", 1)[0] + "…"


class Library:
    def __init__(self, path):
        from libzim.reader import Archive
        from libzim.search import Query, Searcher
        from libzim.suggestion import SuggestionSearcher

        self.archive = Archive(path)
        self.query, self.searcher = Query, Searcher(self.archive)
        self.suggester = SuggestionSearcher(self.archive)

    def titles(self, text):
        """Paths of articles with exactly this title, ignoring case and punctuation."""
        wanted = words_of(text)
        for path in self.suggester.suggest(text).get_results(0, 5):
            if words_of(self.archive.get_entry_by_path(path).title) == wanted:
                yield path

    def matches(self, text, count=8):
        if not self.archive.has_fulltext_index:
            return []
        found = self.searcher.search(self.query().set_query(text)).get_results(0, count)
        return [hit if isinstance(hit, str) else hit.path for hit in found]

    def article(self, path):
        """(title, lead) after following redirects."""
        item = self.archive.get_entry_by_path(path).get_item()
        return item.title, lead(bytes(item.content).decode(errors="replace"))

    def box(self, path, words):
        item = self.archive.get_entry_by_path(path).get_item()
        return box(bytes(item.content).decode(errors="replace"), item.title, words)


def phrases(words):
    """Runs of words that could be a title, longest first."""
    for size in range(min(6, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            run = words[start : start + size]
            if run[0] not in FILLER - {"the"} and run[-1] not in FILLER and not set(run) <= FILLER | SHAPE:
                yield run


def search(library, question):
    words = words_of(question)
    # The first word always has a capital. Later ones that do are names, which matter most.
    names = {stem(w.lower()) for w in question.split()[1:] if w[:1].isupper()}
    # "Jaws" is a film and no "Jaw", so a name with an s needs an article with that s.
    plurals = {w.strip("?.,!") for w in question.split()[1:] if w[:1].isupper()}
    plurals = {w for w in plurals if stem(w) != w}
    important = [w for w in words if w not in FILLER]
    subject = [w for w in important if w not in SHAPE] or important
    if not subject:
        return []
    keys, topic = {stem(w) for w in important}, {stem(w) for w in subject}
    # Several capitals in a row are one name: "The Four Seasons" is not an article about the four seasons.
    called = re.findall(r"[A-Z][\w'-]*(?: [A-Z][\w'-]*)+", question.partition(" ")[2])

    now = re.match(r"who(?:'s| is) (?:the|currently|now)\b", question, re.I)
    paths, exact, seen = [], {}, set()
    kinds = [kind for asked, found in KINDS if set(asked.split()) & set(words) for kind in found.split("|")]
    for run in phrases(subject) if kinds else ():
        for kind in kinds:
            paths += list(library.titles(f"{' '.join(run)} {kind}"))[:1]
    for run in phrases(words):
        if not set(run) <= seen:
            found = list(library.titles(" ".join(run)))
            if found:
                paths += found[:1]
                exact[found[0]] = len({stem(w) for w in run} & keys) / len(keys)
                seen |= set(run)
    # Every word, then the subject, then each word with the names: "Moons of Mars" does not say "orbit".
    named = [w for w in subject if stem(w) in names]
    pairs = [" ".join([*named, w]) for w in subject if named and w not in named]
    for text in dict.fromkeys((" ".join(important), " ".join(subject), *pairs[:4])):
        paths += library.matches(text)

    scored = {}
    for rank, path in enumerate(dict.fromkeys(paths)):
        title, text = library.article(path)
        if (
            not text
            or title in scored
            or title.startswith("List of ")
            or re.search(r"\b(?:may|can|could) (?:also )?(?:refer to|mean)\b", text[:200])
        ):
            continue
        # "Who is the king of England?" is not about one who was king a thousand years ago.
        if now and path not in exact and FORMER.search(text[:250]):
            continue
        if any(stem(w.lower()) in words_of(title) and w not in f"{title} {text}" for w in plurals):
            continue
        sequel = re.search(r" (\d+|II|III|IV)$", title)
        if sequel and sequel[1].lower() not in words:
            continue
        name, _, kind = title.partition(" (")
        meant = any(kind.endswith(f"{wanted})") for wanted in kinds)
        if meant and any(stem(w) in names and w not in words for w in words_of(name)):
            continue  # "Aliens (movie)" is another one than "Alien".
        about = {stem(w) for w in words_of(name if meant else title) if w not in FILLER}
        if meant and about and about <= keys:
            exact[path] = len(about) / len(keys)
        in_title = keys & about
        if len(in_title) > 1 and about <= keys and not {"from", "to", "for", "with"} & set(words_of(title)):
            exact[path] = max(exact.get(path, 0), len(in_title) / len(keys))
        everything = {stem(w) for w in words_of(title + " " + text)}
        shared = len(keys & everything) / len(keys)
        # An article must have the question's words in its title and text, or it is about something else.
        covered = max(len(about & topic) / len(topic), exact.get(path, 0))
        # Names have to be there in any case. Without one, the title has to cover half the subject:
        # "Walk" is no answer to who walked on the moon first.
        fits = path in exact and shared >= 0.5 or shared == 1 or shared > 0.5 and in_title
        fits = fits and (names & keys <= everything if names & keys else covered >= 0.5)
        fits = fits and (path in exact or all(re.sub("^The ", "", name) in f"{title} {text}" for name in called))
        if fits:
            score = shared + len(in_title) / len(keys) + 2 * exact.get(path, 0) - 0.02 * rank
            score += len(in_title & names) / len(names) if names else 0
            scored[title] = (score, shared, about, text, path)
    best = sorted(scored.items(), key=lambda item: -item[1][0])
    chosen = best[:1]
    for title, article in best[1:]:
        shared, about = article[1:3]
        # Another article comes along only if its whole title is in the question and adds a word to it.
        # Having the words somewhere in the text is not enough: Terraria mentions the Steam Deck.
        if len(chosen) < ARTICLES and shared > 0.7 and about <= keys and about - chosen[0][1][2]:
            chosen.append((title, article))
    found = []
    for title, (_, _, _, text, path) in chosen:
        facts = library.box(path, words)
        text = f"{facts} {excerpt(text, keys, LENGTH - len(facts))}" if facts else excerpt(text, keys)
        # Asked for a name or a number, a text without one only tempts a model to say that it cannot answer.
        if DONE_BY.match(question) and not named_in(text, f"{title} {question}"):
            continue
        if not NUMBERS.match(question) or re.search(r"\d|\b(?:two|three|four|five|six|seven|eight|nine|ten)\b", text):
            found.append({"title": title, "text": text})
    return found


if __name__ == "__main__":
    folder, zim = sys.argv[1:3]
    sys.path.insert(0, folder)
    print(json.dumps(search(Library(zim), sys.stdin.read())))

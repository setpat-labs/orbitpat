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


class Lead(HTMLParser):
    """Collects the paragraphs before the first section heading."""

    VOID = {"br", "img", "meta", "link", "hr", "wbr", "input", "source", "area", "col", "embed", "track"}
    SKIP = {"style", "script", "sup", "table", "figure", "math"}

    def __init__(self):
        super().__init__()
        self.parts, self.skipping, self.inside, self.done = [], [], False, False

    def handle_starttag(self, tag, attributes):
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

    def handle_endtag(self, tag):
        if self.skipping:
            if tag in self.skipping:
                while self.skipping.pop() != tag:
                    pass
        elif tag == "p":
            self.inside = False
            self.parts.append("\n")

    def handle_data(self, data):
        if self.inside and not self.skipping and not self.done:
            self.parts.append(data)


def lead(html):
    parser = Lead()
    parser.feed(html)
    text = re.sub(r"\[[^\]]{0,12}\]", "", "".join(parser.parts))
    # Pronunciations and names in other scripts: noise for a voice, and many tokens for a model.
    text = re.sub(r"\([^()]*(?:[\u0250-\u1eff\u2c00-\ud7ff]|pronunciation)[^()]*\)", "", text)
    text = re.sub(r"\(\s*[;,]?\s*\)", "", text)
    return re.sub(r"\s+([,.;:)])", r"\1", " ".join(text.split()))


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
    important = [w for w in words if w not in FILLER]
    subject = [w for w in important if w not in SHAPE] or important
    if not subject:
        return []
    keys, topic = {stem(w) for w in important}, {stem(w) for w in subject}

    paths, exact, seen = [], {}, set()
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
        if not text or title in scored or re.search(r"\bmay (?:also )?(?:refer to|mean)\b", text[:200]):
            continue
        about = {stem(w) for w in words_of(title) if w not in FILLER}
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
        if fits:
            score = shared + len(in_title) / len(keys) + 2 * exact.get(path, 0) - 0.02 * rank
            score += len(in_title & names) / len(names) if names else 0
            scored[title] = (score, shared, about, text)
    best = sorted(scored.items(), key=lambda item: -item[1][0])
    chosen = best[:1]
    for title, (score, shared, about, text) in best[1:]:
        # Another article comes along only if its whole title is in the question and adds a word to it.
        # Having the words somewhere in the text is not enough: Terraria mentions the Steam Deck.
        if len(chosen) < ARTICLES and shared > 0.7 and about <= keys and about - chosen[0][1][2]:
            chosen.append((title, (score, shared, about, text)))
    return [{"title": title, "text": excerpt(text, keys)} for title, (*_, text) in chosen]


if __name__ == "__main__":
    folder, zim = sys.argv[1:3]
    sys.path.insert(0, folder)
    print(json.dumps(search(Library(zim), sys.stdin.read())))

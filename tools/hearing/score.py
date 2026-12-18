"""Word error rate and time per clip, from the files measure.py wrote.

    python3 score.py CLIPS RESULT.jsonl [RESULT.jsonl ...]

Before counting, both texts lose capitals and punctuation, numbers become digits and a few spellings
are made equal ("metres", "meters"), so a model is not marked down for writing "15" or "Mr.".
"""

import json
import re
import statistics
import sys
from pathlib import Path

UNITS = (
    "zero one two three four five six seven eight nine ten "
    "eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINALS = "zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split()
SAME = {
    "mr": "mister", "mrs": "missus", "dr": "doctor", "st": "saint", "okay": "ok", "meters": "metres",
    "kilometers": "kilometres", "color": "colour", "gray": "grey", "whats": "what is", "its": "it is",
    "im": "i am", "thats": "that is",
}  # fmt: skip
SETS = ("clean", "noise", "immediate", "immediate+0.3", "human", "human-noise", "command", "long")


def words(text):
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text.lower().replace("-", " ").replace("%", " percent"))
    plain, value = [], None
    for word in re.sub(r"[^a-z0-9 ]", "", text).split():
        word = SAME.get(word, word)
        if word in ORDINALS:
            word = UNITS[ORDINALS.index(word)]
        if word in UNITS or word in TENS:
            number = UNITS.index(word) if word in UNITS else 20 + 10 * TENS.index(word)
            joins = value is not None and number < 10 and value % 10 == 0 and value % 100 >= 20
            if value is not None and not joins:
                plain.append(str(value))
            value = value + number if joins else number
        elif word == "hundred" and value is not None and value < 10:
            value *= 100
            plain.append(str(value))
            value = None
        else:
            if value is not None:
                plain.append(str(value))
                value = None
            plain.extend(word.split())
    if value is not None:
        plain.append(str(value))
    return plain


def errors(said, heard):
    """The fewest words to replace, add or drop that turn `heard` into `said`."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(said, 1):
        last, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (word != other))
    return row[-1]


def main():
    clips = Path(sys.argv[1])
    lines = (clips / "manifest.tsv").read_text(encoding="utf-8").splitlines()
    manifest = {row[0]: row for row in (line.split("\t") for line in lines)}
    head = ["Model", *[f"{name} WER %" for name in SETS], "sentences wrong %", "median s", "slowest s", "load s"]
    head.append("memory MB")
    print("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
    for path in sys.argv[2:]:
        *rows, summary = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]
        wrong, total, times, bad = dict.fromkeys(SETS, 0), dict.fromkeys(SETS, 0), [], []
        for row in rows:
            kind, said = manifest[row["clip"]][1] + ("+0.3" if row["pad"] else ""), words(manifest[row["clip"]][3])
            missed = errors(said, words(row["text"]))
            wrong[kind] += missed
            total[kind] += len(said)
            if not row["pad"]:
                times.append(row["seconds"])
                bad.append(missed > 0)
        rates = [f"{100 * wrong[name] / total[name]:.1f}" if total[name] else "" for name in SETS]
        cells = [summary["model"], *rates, f"{100 * sum(bad) / len(bad):.0f}", f"{statistics.median(times):.2f}"]
        cells += [f"{max(times):.2f}", f"{summary['load_seconds']:.1f}", str(summary["peak_mb"])]
        print("| " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()

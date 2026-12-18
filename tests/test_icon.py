import re
import struct
import unittest
import zlib

from orbitpat import APP_SLUG, install

NIGHT, MINT, MOON = (8, 39, 58, 255), "#61ecd6", (255, 202, 126, 255)
CLEAR = (0, 0, 0, 0)


def pixels(data):
    """The rows of an 8-bit RGBA PNG, each pixel as (red, green, blue, alpha)."""
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
    assert (depth, colour, interlace) == (8, 6, 0), "an 8-bit RGBA picture without interlacing"
    packed, at = b"", 8
    while at < len(data):
        (length,), kind = struct.unpack(">I", data[at : at + 4]), data[at + 4 : at + 8]
        if kind == b"IDAT":
            packed += data[at + 8 : at + 8 + length]
        at += 12 + length
    raw, step, before, rows = zlib.decompress(packed), width * 4 + 1, bytes(width * 4), []
    for start in range(0, height * step, step):
        kind, row = raw[start], bytearray(raw[start + 1 : start + step])
        for i in range(len(row)):
            left, corner = (row[i - 4], before[i - 4]) if i >= 4 else (0, 0)
            up = before[i]
            guess = left + up - corner
            paeth = min((left, up, corner), key=lambda near: abs(guess - near))
            row[i] = (row[i] + (0, left, up, (left + up) // 2, paeth)[kind]) & 255
        before = bytes(row)
        rows.append([tuple(row[i : i + 4]) for i in range(0, len(row), 4)])
    return rows


class IconTest(unittest.TestCase):
    def setUp(self):
        self.drawing = (install.ICONS / f"{APP_SLUG}.svg").read_text()

    def test_drawing_is_the_planet_of_the_app_with_orbit_and_moon(self):
        self.assertIn('<rect x="4" y="4" width="248" height="248" rx="60"', self.drawing)
        self.assertIn(f'stroke="{MINT}"', self.drawing)
        for part in ("planet", "face", "orbit", "moon"):
            self.assertEqual(self.drawing.count(f'class="{part}"'), 1, part)

    def test_png_copies_show_this_drawing(self):
        for size in install.ICON_SIZES:
            with self.subTest(size):
                rows = pixels((install.ICONS / f"{APP_SLUG}-{size}.png").read_bytes())
                self.assertEqual((len(rows), len(rows[0])), (size, size))

                def at(x, y, rows=rows, size=size):
                    """The pixel at a place of the drawing, which is 256 wide."""
                    return rows[y * size // 256][x * size // 256]

                self.assertEqual(at(0, 0), CLEAR, "the square has round corners")
                self.assertEqual(at(128, 115), NIGHT, "the dark planet, between the eyes")
                self.assertEqual(at(215, 83), MOON, "the golden moon")
                self.assertEqual(at(128, 10)[3], 255, "the dark square")

    def test_small_copy_changes_only_how_thick_the_lines_are(self):
        rules = re.sub(r"/\*.*?\*/", "", (install.ICONS / "small.css").read_text(), flags=re.S)
        found = re.findall(r"\.(\w+)\s*\{([^}]*)\}", rules)
        self.assertEqual(re.sub(r"\.\w+\s*\{[^}]*\}", "", rules).strip(), "", "nothing but rules for the parts")
        self.assertTrue(found)
        for part, body in found:
            self.assertIn(f'class="{part}"', self.drawing)
            for line in filter(None, (line.strip() for line in body.split(";"))):
                name, value = (word.strip() for word in line.split(":"))
                if name == "stroke":  # Only the moon, which has no outline: one in its own colour makes it larger.
                    self.assertEqual((part, value), ("moon", "#ffca7e"))
                    self.assertIn(f'fill="{value}"', self.drawing)
                else:
                    self.assertEqual(name, "stroke-width")
                    self.assertGreater(float(value), 0)

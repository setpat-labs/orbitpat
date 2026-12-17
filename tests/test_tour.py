"""The arithmetic that keeps narration and subtitles in place when the tour cuts waiting time."""

import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = str(Path(__file__).resolve().parent.parent / "tools/tour")


class TourTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(sys, "path", [TOOLS, *sys.path]):
            import scenes
            import tour
        self.tour, self.scenes = tour, scenes

    def test_cuts_shift_what_follows(self):
        parts = self.tour.kept(100, 130, [(115, 120), (105, 110)])
        self.assertEqual(parts, [(100, 105), (110, 115), (120, 130)])
        for clock, expected in ((100, 0), (104, 4), (108, 5), (112, 7), (130, 20)):
            self.assertEqual(self.tour.time_in_clip(clock, parts), expected)

    def test_overlapping_cuts_count_once(self):
        self.assertEqual(self.tour.kept(0, 10, [(2, 8), (3, 5), (7, 9)]), [(0, 2), (9, 10)])
        self.assertEqual(self.tour.kept(0, 10, []), [(0, 10)])

    def test_subtitle_times(self):
        self.assertEqual(self.tour.Tour.stamp(3661.0425), "01:01:01,042")

    def test_scene_names_are_safe_file_names(self):
        for name, scene in self.scenes.SCENES.items():
            self.assertRegex(name, r"^[a-z-]+$")
            self.assertTrue(callable(scene))

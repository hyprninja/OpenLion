"""Packed road lines read back as they were put in. Synthetic data only."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from openlion import carin_lines  # noqa: E402

LARGEST = (1 << 31) - 1
SHAPES = [[], [(0, 0)], [(1, -2), (3, 4), (-LARGEST - 1, LARGEST)], [(k, -k) for k in range(1000)]]


class Packed(unittest.TestCase):
    def test_a_line_reads_back_the_same(self):
        for points in SHAPES:
            with self.subTest(len(points)):
                self.assertEqual(carin_lines.unpack(carin_lines.pack(points)), points)

    def test_a_point_that_does_not_fit_is_refused(self):
        for point in ((LARGEST + 1, 0), (0.5, 0)):
            with self.subTest(point), self.assertRaises(carin_lines.struct.error):
                carin_lines.pack([point])

    def test_a_list_of_lines(self):
        lines = carin_lines.Lines(SHAPES[:2])
        lines.append(SHAPES[2])
        lines[0] = SHAPES[3]
        self.assertEqual(list(lines), [SHAPES[3], SHAPES[1], SHAPES[2]])
        self.assertEqual((lines[0], lines[-1]), (SHAPES[3], SHAPES[2]))
        self.assertEqual(list(carin_lines.Lines(lines)), list(lines))       # how carin_net drops roads

    def test_lines_by_road(self):
        lines = carin_lines.LineOf()
        for road, points in enumerate(SHAPES):
            lines[road] = points
        self.assertEqual([lines[road] for road in lines], SHAPES)
        for _again in range(2):
            self.assertEqual(list(lines.values()), SHAPES)

    def test_changing_a_line_read_changes_nothing_here(self):
        lines = carin_lines.Lines([[(1, 2)]])
        lines[0].append((3, 4))
        self.assertEqual(lines[0], [(1, 2)])


if __name__ == "__main__":
    unittest.main()

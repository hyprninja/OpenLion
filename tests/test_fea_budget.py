"""Every background parcel fits the factory's buffers (osm_fea.fit_budget), even one that is
nothing but sea and an archipelago's coast.

  python -m unittest discover -s tests -p "test_*.py"
"""
import collections
import math
import os
import random
import sys
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import feawrite, osm_fea  # noqa: E402

SEA = [(-30000, -30000), (30000, -30000), (30000, 30000), (-30000, 30000)]


def sizes(feats):
    raw = feawrite.encode_parcel(feats)
    return len(raw), len(zlib.compress(raw, 9))


def island(rng, cx, cy, n, r):
    """A jagged ring of n points around (cx, cy): poorly compressible, like a real coast."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        d = r * (0.6 + 0.4 * rng.random())
        p = (int(cx + d * math.cos(a)), int(cy + d * math.sin(a)))
        if not pts or p != pts[-1]:
            pts.append(p)
    return pts


class Budget(unittest.TestCase):
    def archipelago(self, islands, points):
        rng = random.Random(7)
        parts = [island(rng, rng.randint(-25000, 25000), rng.randint(-25000, 25000), points,
                        rng.randint(200, 3000)) for _ in range(islands)]
        return [osm_fea.feature((2, 125), 2, [SEA]), osm_fea.feature((2, 110), 2, parts)]

    def test_sea_and_coast_alone_are_brought_within_budget(self):
        # Kimberley / Hauraki Gulf: 1.6 wrote these at up to 68,846 B stored (factory 57,420)
        feats = self.archipelago(400, 60)
        self.assertGreater(sizes(feats)[1], osm_fea.MAX_ZIPPED)
        stats = collections.Counter()
        out = osm_fea.fit_budget(feats, stats, 2)
        raw, zipped = sizes(out)
        self.assertLessEqual(raw, osm_fea.MAX_PARCEL)
        self.assertLessEqual(zipped, osm_fea.MAX_ZIPPED)
        self.assertEqual(stats["L2 coast coarsened"], 1)
        self.assertEqual(out[0]["parts"], [SEA])                     # sea square untouched
        land = [f for f in out if f["type"] == 110]
        self.assertEqual(len(land), 1)
        self.assertGreater(len(land[0]["parts"]), 100)               # most islands survive
        for part in land[0]["parts"]:
            self.assertGreaterEqual(len(part), 3)
            self.assertNotEqual(part[0], part[-1])
            self.assertTrue(all(a != b for a, b in zip(part, part[1:])))   # no (0,0) steps

    def test_parcel_within_budget_is_unchanged(self):
        feats = self.archipelago(20, 60)
        stats = collections.Counter()
        self.assertEqual(osm_fea.fit_budget(feats, stats, 2), feats)
        self.assertFalse(any("coarsened" in k for k in stats))


if __name__ == "__main__":
    unittest.main()

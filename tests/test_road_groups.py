"""Road records stay local: nameless and unclaimed roads aren't merged across the country."""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import osm_names  # noqa: E402

NOWHERE = ("none", 0)          # the catch-all city's key
SUBURB = 7


def graph(points):
    """One short segment (about 100 m) at each lon / lat point, in degrees."""
    xy = []
    for lon, lat in points:
        x, y = round(lon * 1e5), round(lat * 1e5)
        xy += [(x - 50, y), (x + 50, y)]
    n = len(points)
    return types.SimpleNamespace(n_segs=n, node_xy=xy, seg_shape=[()] * n,
                                 seg_a=list(range(0, 2 * n, 2)), seg_b=list(range(1, 2 * n, 2)))


def group(points, city, name):
    n = len(points)
    return osm_names.road_groups(graph(points), [city] * n, [name] * n)


class RoadGroups(unittest.TestCase):
    def test_nameless_outside_localities_is_split(self):
        # Canberra, Maralinga, Hobart and Exmouth were one road covering all of Australia
        points = [(149.1, -35.3), (131.6, -30.2), (147.3, -42.9), (114.1, -21.9)]
        self.assertEqual(sorted(group(points, NOWHERE, "").values()), [[0], [1], [2], [3]])

    def test_nameless_pieces_are_small(self):
        points = [(130 + k / 50, -30 + k / 70) for k in range(300)]
        g = graph(points)
        groups = osm_names.road_groups(g, [NOWHERE] * 300, [""] * 300)
        self.assertEqual(sorted(s for segs in groups.values() for s in segs), list(range(300)))
        for segs in groups.values():
            for axis in (0, 1):
                at = [osm_names.segment_point(g, s)[axis] for s in segs]
                self.assertLess(max(at) - min(at), osm_names.ROAD_SPREAD)

    def test_nameless_in_a_huge_locality_is_split(self):
        self.assertEqual(len(group([(120.0, -25.0), (135.0, -25.0)], SUBURB, "")), 2)

    def test_same_name_far_apart_outside_localities_is_two_roads(self):
        points = [(149.1, -35.3), (149.11, -35.3), (131.6, -30.2)]
        self.assertEqual(sorted(group(points, NOWHERE, "EMU ROAD").values()), [[0, 1], [2]])

    def test_long_named_road_outside_localities_stays_whole(self):
        points = [(130 + k / 10, -30.0) for k in range(40)]
        self.assertEqual(len(group(points, NOWHERE, "LONG HIGHWAY")), 1)

    def test_named_road_in_a_locality_stays_whole(self):
        self.assertEqual(len(group([(120.0, -25.0), (135.0, -25.0)], SUBURB, "MAIN STREET")), 1)

    def test_small_group_across_a_grid_line_stays_whole(self):
        edge = 745 * osm_names.ROAD_SPREAD / 1e5
        self.assertEqual(len(group([(edge - 0.01, -35.3), (edge + 0.01, -35.3)], NOWHERE, "")), 1)

    def test_other_names_and_places_stay_apart(self):
        g = graph([(149.1, -35.3)] * 3)
        groups = osm_names.road_groups(g, [SUBURB, SUBURB, 8], ["A STREET", "B STREET", "A STREET"])
        self.assertEqual(groups, {(SUBURB, "A STREET", 0): [0], (SUBURB, "B STREET", 0): [1],
                                  (8, "A STREET", 0): [2]})


if __name__ == "__main__":
    unittest.main()

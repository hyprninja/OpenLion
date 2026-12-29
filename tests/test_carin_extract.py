"""The tools that read an OSM extract for the VY/VZ disc. Synthetic data only."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests"), os.path.join(ROOT, "tools", "carin_research")]
import extract_lanes  # noqa: E402


class Points:
    def __init__(self, ids):
        self.ids = ids


def road(number, *ids, **tags):
    return number, dict({"highway": "residential"}, **tags), Points(ids)


def lane(number, *ids, **tags):
    return number, dict({"highway": "service", "service": "parking_aisle"}, **tags), list(ids)


class CarParkLanes(unittest.TestCase):
    def setUp(self):
        extract_lanes.NETWORK, self.network = 4, extract_lanes.NETWORK
        # a main road 1-2-3-4-5, and a one-way street 10 -> 11 -> 12 that leaves it but never returns
        self.roads = [road(1, 1, 2, 3, 4, 5, highway="primary"), road(2, 2, 10), road(3, 3, 9), road(4, 4, 8),
                      road(5, 10, 11, 12, oneway="yes")]

    def tearDown(self):
        extract_lanes.NETWORK = self.network

    def needed(self, *lanes):
        return [found[0] for found in extract_lanes.needed(list(lanes), self.roads)]

    def test_the_way_out_over_a_car_park(self):
        self.assertEqual(self.needed(lane(50, 12, 20, 21), lane(51, 21, 22, 5), lane(52, 21, 30)), [50, 51, 52])

    def test_lanes_that_join_nothing_up_are_left(self):
        self.assertEqual(self.needed(lane(60, 9, 40), lane(61, 8, 41, 5), lane(62, 12, 42)), [])

    def test_a_street_with_a_way_in_and_out_needs_no_lane(self):
        self.roads.append(road(6, 12, 5))
        self.assertEqual(self.needed(lane(50, 12, 20, 5)), [])


if __name__ == "__main__":
    unittest.main()

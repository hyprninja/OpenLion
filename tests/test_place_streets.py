"""The street a place is on, for places OpenStreetMap has no street for: a clear answer or none."""
import array
import os
import sys
import types
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import osm_import, osm_names, place_streets  # noqa: E402
from made_up_roads import collected  # noqa: E402
from test_guidance import at, road  # noqa: E402

HIGH = ("HIGH STREET", [at(-200, 0), at(200, 0)])


def addresses(*found):
    """found: (metres east, metres north, street name in capitals, as osm_addr.read() leaves it)"""
    points = [at(e, n) for e, n, _ in found]
    return types.SimpleNamespace(x=array.array("i", [x for x, _ in points]), y=array.array("i", [y for _, y in points]),
                                 street=array.array("i", range(len(found))), names=[name for _, _, name in found])


def street_at(east, north, *streets, near=()):
    return place_streets.find({"here": at(east, north)}, streets, addresses(*near)).get("here")


NEXT_DOOR = [(5, 25, "HIGH STREET")]


class Agreed(unittest.TestCase):
    """The nearest road and the nearest address name the same street."""

    def test_both_on_one_street(self):
        self.assertEqual(street_at(0, 30, HIGH, near=NEXT_DOOR), "HIGH STREET")

    def test_the_street_passes_by_between_its_bends(self):
        self.assertEqual(street_at(100, 30, ("LONG ROAD", [at(-3000, 0), at(3000, 0)]), near=[(120, 20, "LONG ROAD")]), "LONG ROAD")

    def test_the_address_may_be_spelled_differently(self):
        self.assertEqual(street_at(0, 30, HIGH, near=[(5, 25, "HIGH ST")]), "HIGH STREET")

    def test_the_nearer_of_two_streets(self):
        streets = HIGH, ("BACK LANE", [at(-200, 50), at(200, 50)])
        self.assertEqual(street_at(0, 20, *streets, near=NEXT_DOOR), "HIGH STREET")
        self.assertEqual(street_at(0, 20, *streets[::-1], near=NEXT_DOOR), "HIGH STREET")

    def test_the_nearer_of_two_addresses(self):
        self.assertEqual(street_at(0, 20, HIGH, near=[(40, 40, "STATION STREET"), *NEXT_DOOR]), "HIGH STREET")


class NoAnswer(unittest.TestCase):
    def test_no_address_near(self):
        self.assertIsNone(street_at(0, 20, HIGH))
        self.assertIsNone(street_at(0, 20, HIGH, near=[(0, 125, "HIGH STREET")]))
        self.assertEqual(street_at(0, 20, HIGH, near=[(0, 115, "HIGH STREET")]), "HIGH STREET")

    def test_metres_east_are_metres_too(self):
        """A degree east is a fifth shorter than one north here."""
        across = "HIGH STREET", [at(0, -200), at(0, 200)]
        self.assertEqual(street_at(47, 0, across, near=[(40, 0, "HIGH STREET")]), "HIGH STREET")
        self.assertIsNone(street_at(53, 0, across, near=[(40, 0, "HIGH STREET")]))

    def test_no_street_near(self):
        self.assertIsNone(street_at(0, 53, HIGH, near=[(0, 40, "HIGH STREET")]))
        self.assertEqual(street_at(0, 47, HIGH, near=[(0, 40, "HIGH STREET")]), "HIGH STREET")
        self.assertIsNone(street_at(0, 20, near=NEXT_DOOR))

    def test_the_two_disagree(self):
        self.assertIsNone(street_at(0, 20, HIGH, near=[(10, 25, "STATION STREET")]))
        self.assertIsNone(street_at(0, 30, HIGH, ("BACK LANE", [at(-200, 50), at(200, 50)]), near=NEXT_DOOR))


class Streets(unittest.TestCase):
    def test_which_roads_a_place_can_have_its_address_on(self):
        ways = [road(k, [(0, 100 * k), (200, 100 * k)], **tags) for k, tags in enumerate((
            {"name": "High Street"}, {"ref": "B400"}, {"name": "Monash Freeway", "highway": "motorway"}, {},
            {"name": "Barker Road", "highway": "trunk_link"}, {"name": "Queenscliff Sorrento", "highway": osm_import.FERRY}))]
        g, si, _ = osm_import.build_graph(collected(ways))
        self.assertEqual([(name, [round(y) for _, y in points]) for name, points in osm_names.streets(g, si)],
                         [("HIGH STREET", [at(0, 0)[1]] * 2), ("BARKER ROAD", [at(0, 400)[1]] * 2)])


class Several(unittest.TestCase):
    def test_each_place_gets_its_own_street(self):
        found = place_streets.find({1: at(0, 20), 2: at(0, 980), 3: at(0, 500)}, [HIGH, ("NORTH ROAD", [at(-200, 1000), at(200, 1000)])],
                                   addresses(*NEXT_DOOR, (5, 985, "NORTH ROAD")))
        self.assertEqual(found, {1: "HIGH STREET", 2: "NORTH ROAD"})


if __name__ == "__main__":
    unittest.main()

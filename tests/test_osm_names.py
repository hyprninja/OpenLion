"""osm_names.py and search.py: street and suburb names become search tables the unit can follow."""
import os
import struct
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import osm_names, roads, schema, search  # noqa: E402
from osm_names_region import lookup  # noqa: E402
import small_town  # noqa: E402

HEADER = bytes(0x5E)


def state(name, country=0):
    record = bytearray(152)
    record[25:25 + len(name)] = name.encode()
    struct.pack_into("<H", record, 98, country)
    return bytes(record)


def factory():
    """Just enough of a factory card: its states, one county, and empty table headers."""
    county = search.encode_county({"countyID": 0, "stateID": 1, "zoneID": 0, "start_cityID": 0, "end_cityID": 0,
                                   "cover": (0, 0, 0, 0), "trans1": 4, "name": "A", "trans2": 5, "phonetic": "",
                                   "timeinfoID": 7})
    return {"stt": search.encode_records(HEADER, [state("NEW SOUTH WALES"), state("VICTORIA")]),
            "cny": search.encode_records(HEADER, [county]),
            **{k + "_header": HEADER for k in ("str", "cty", "rd", "rt", "rl", "cl", "ct")}}


class Names(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(schema.use, schema.active())
        schema.use(schema.V521)
        cls.g = small_town.graph()
        cls.tables, cls.stats = osm_names.build(cls.g, cls.g.seg_label, small_town.areas(), factory())

    def test_streets_are_found_the_way_the_unit_looks_them_up(self):
        for city, street in (("WESTVILLE", "AVENUE 0"), ("WESTVILLE", "ROAD 3"), ("MOUNT MARTHA", "AVENUE 8"),
                             ("MOUNT MARTHA", "ROAD 3"), ("MARTHA;MOUNT", "ROAD 0"), ("3999, WESTVILLE", "ROAD 8")):
            with self.subTest(city=city, street=street):
                self.assertIsInstance(lookup(self.tables, city, street), tuple)

    def test_streets_of_the_other_suburb_and_unknown_names_are_not(self):
        self.assertIn("street not found", lookup(self.tables, "WESTVILLE", "AVENUE 8"))
        self.assertIn("not found", lookup(self.tables, "NORTHVILLE", "ROAD 0"))

    def test_a_street_through_two_suburbs_has_a_record_in_each(self):
        west = lookup(self.tables, "WESTVILLE", "ROAD 3")[1]
        east = lookup(self.tables, "MOUNT MARTHA", "ROAD 3")[1]
        self.assertNotEqual(west, east)

    def test_every_street_piece_links_to_a_record(self):
        starts = {r["offset"] - 0x5E for r in roads.iter_roads(self.tables["auz.rd"])}
        self.assertEqual(len(starts), self.stats["road records"])
        for links in self.g.seg_names:
            self.assertEqual(len(links), 1)
            self.assertIn(links[0][2], starts)

    def test_the_council_gets_its_state_and_time_zone(self):
        county, = [search.parse_county(r) for r in search.records(self.tables["auz.cny"], 106)]
        self.assertEqual((county["name"], county["stateID"], county["timeinfoID"]), ("CITY OF TOWN", 1, 7))

    def test_roads_outside_every_suburb_still_have_a_home(self):
        g = small_town.graph()
        tables, stats = osm_names.build(g, g.seg_label, small_town.areas()[:3], factory())      # no Mount Martha
        self.assertGreater(stats["segments outside any locality"], 0)
        self.assertIsInstance(lookup(tables, "UNKNOWN LOCALITY", "AVENUE 8"), tuple)


class Text(unittest.TestCase):
    def test_names_are_written_in_the_units_characters(self):
        for name, want in (("Smith Street", "SMITH STREET"), ("O’Connor Rd", "O'CONNOR RD"), (None, ""), ("", "")):
            self.assertEqual(osm_names.normalise(name), want)
        for name in ("Whangārei", "Café Lane", "東京 Street", "  Two   Spaces "):
            with self.subTest(name):
                self.assertTrue(set(osm_names.normalise(name)) <= set(search.ABC_ORDER), osm_names.normalise(name))


class SpellerTree(unittest.TestCase):
    def tree(self, names, **options):
        names = sorted(names, key=search.collate_key)
        return search.build_tree(names, 0, **options), names

    def test_every_branch_holds_the_names_that_start_that_way(self):
        tree, names = self.tree(["HAY STREET", "HAY", "HILL ROAD", "KING STREET", "1ST AVENUE", "HAY"])
        self.assertTrue(search.check_tree(tree, names))
        self.assertFalse(search.check_tree(tree, names[::-1]))

    def test_empty_and_identical_lists(self):
        for names in ([], ["A"], ["SAME"] * 50):
            tree, names = self.tree(names)
            self.assertTrue(search.check_tree(tree, names))

    def test_survives_writing_and_reading(self):
        tree, _ = self.tree(["A ROAD", "B ROAD", "B STREET"])
        raw, offsets = search.encode_trees(HEADER, [tree, tree])
        back = search.parse_trees(raw)
        self.assertEqual(list(back), offsets)
        self.assertEqual([n[1:] for n in back[offsets[1]]["nodes"]], [n[1:] for n in tree["nodes"]])


if __name__ == "__main__":
    unittest.main()

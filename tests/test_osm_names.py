"""osm_names.py and search.py: street and suburb names become search tables the unit can follow."""
import collections
import os
import struct
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import osm_names, roads, schema, search  # noqa: E402
from osm_names_region import lookup  # noqa: E402
import small_town  # noqa: E402

HEADER = bytes(0x5E)


# How the MY13 and MY15 cards number their languages (au.abc). MY12 uses 4 and 5, MY10 2 and 3, MY17 9 and 10.
ENGLISH, ENGLISH_SPOKEN = 10, 11


def state(name, country=0):
    record = bytearray(152)
    record[24], record[61] = ENGLISH, ENGLISH_SPOKEN
    record[25:25 + len(name)] = name.encode()
    struct.pack_into("<H", record, 98, country)
    return bytes(record)


def factory():
    """Just enough of a factory card: its states, one county, and empty table headers."""
    county = search.encode_county({"countyID": 0, "stateID": 1, "zoneID": 0, "start_cityID": 0, "end_cityID": 0,
                                   "cover": (0, 0, 0, 0), "trans1": 4, "name": "A", "trans2": 5, "phonetic": "",
                                   "timeinfoID": 7})
    return {"stt": search.encode_records(HEADER, [state("NEW SOUTH WALES"), state("VICTORIA")]),
            "cny": search.encode_records(HEADER, [county]), "ct_root": b"1",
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
        for s, links in enumerate(self.g.seg_names):
            west, east = (self.g.node_xy[n][0] for n in (self.g.seg_a[s], self.g.seg_b[s]))
            crosses_the_border = west < small_town.MIDDLE < east
            self.assertEqual(len({link[2] for link in links}), 2 if crosses_the_border else 1)
            self.assertLessEqual({link[2] for link in links}, starts)

    def test_a_road_counts_the_other_roads_it_meets(self):
        """The unit reserves room for a street's crossings by this number. On the factory cards it is
        the number of other road records at the street's junctions, not of junctions."""
        roads_at = collections.defaultdict(set)
        for s, links in enumerate(self.g.seg_names):
            for n in (self.g.seg_a[s], self.g.seg_b[s]):
                roads_at[n].update(link[2] for link in links)
        met = collections.defaultdict(set)
        for here in roads_at.values():
            for road in here:
                met[road] |= here - {road}
        counts = {r["offset"] - 0x5E: r["intersectionCount"] for r in roads.iter_roads(self.tables["auz.rd"])}
        self.assertEqual(counts, {road: len(others) for road, others in met.items()})
        edge_street = lookup(self.tables, "WESTVILLE", "AVENUE 0")[1]
        self.assertEqual(counts[edge_street], small_town.STREETS)       # corners count too, with only 2 arms

    def test_a_suburbs_box_holds_its_centre_and_all_its_roads(self):
        """True of every suburb centre and all but 1 in 10,000 roads on the factory cards, although
        a road can run past the suburb's border."""
        cities = {c["cityID"]: c for c in search.parse_cities(self.tables["auz.cty"])}
        for city in cities.values():
            west, south, east, north = city["cover"]
            x, y = city["centre"]
            self.assertTrue(west <= x <= east and south <= y <= north, city)
        for r in roads.iter_roads(self.tables["auz.rd"]):
            west, south, east, north = cities[r["cityID"]]["cover"]
            self.assertLessEqual(west, r["min_long"])
            self.assertGreaterEqual(east, r["min_long"] + r["delta_long"])
            self.assertLessEqual(south, r["min_lat"])
            self.assertGreaterEqual(north, r["min_lat"] + r["delta_lat"])

    def test_a_point_is_found_in_a_suburb_with_a_long_border(self):
        """Long borders are looked up in bands."""
        ring = [(k, 0) for k in range(1000)] + [(999, k) for k in range(1000)] + [(0, 999), (0, 0)]
        suburb = osm_names.Area(9, "Longville", None, [(ring, [])], 9)
        self.assertEqual([suburb.contains(*p) for p in ((500, 500), (998, 1), (1200, 500), (500, -1))], [True, True, False, False])

    def test_the_council_gets_its_state_and_time_zone(self):
        county, = [search.parse_county(r) for r in search.records(self.tables["auz.cny"], 106)]
        self.assertEqual((county["name"], county["stateID"], county["timeinfoID"]), ("CITY OF TOWN", 1, 7))

    def test_roads_outside_every_suburb_still_have_a_home(self):
        g = small_town.graph()
        tables, stats = osm_names.build(g, g.seg_label, small_town.areas()[:3], factory())      # no Mount Martha
        self.assertGreater(stats["segments outside any locality"], 0)
        self.assertIsInstance(lookup(tables, "UNKNOWN LOCALITY", "AVENUE 8"), tuple)


class CouncilsAndStates(unittest.TestCase):
    """Every city's council gives the unit its state and time zone."""
    NSW, VICTORIA = 0, 1

    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(schema.use, schema.active())
        schema.use(schema.V521)

    def councils(self, areas):
        """{city: its council's record}, on a card whose NSW and Victoria have time zones 8 and 7."""
        card = factory()
        county = search.parse_county(search.records(card["cny"], 106)[0])
        card["cny"] = search.encode_records(HEADER, [search.encode_county(c) for c in (
            county, {**county, "countyID": 1, "stateID": self.NSW, "name": "B", "timeinfoID": 8})])
        g = small_town.graph()
        tables, _ = osm_names.build(g, g.seg_label, areas, card)
        records = [search.parse_county(r) for r in search.records(tables["auz.cny"], 106)]
        self.assertEqual([c["countyID"] for c in records], list(range(len(records))))
        text = lambda o: tables["auz.str"][0x5E + o + 1:].split(b"\0", 1)[0].decode()      # noqa: E731
        return {text(c["name_offsets"][0]): records[c["countyID"]] for c in search.parse_cities(tables["auz.cty"])}

    def test_a_suburb_without_a_council_gets_one_named_after_its_state(self):
        """The ACT has no councils: Canberra used to land in the first council of the list, in NSW."""
        west, town, westville, martha = small_town.areas()
        x0, y0, x1, y1 = west.bbox
        middle = small_town.MIDDLE
        areas = [osm_names.Area(4, "Victoria", None, small_town.box(x0, y0, middle, y1), 1),
                 osm_names.Area(4, "New South Wales", None, small_town.box(middle, y0, x1, y1), 5),
                 osm_names.Area(6, "City of Town", None, small_town.box(x0, y0, middle, y1), 2), westville, martha]
        found = self.councils(areas)
        self.assertEqual([found[c][k] for c in ("WESTVILLE", "MOUNT MARTHA") for k in ("name", "stateID", "timeinfoID")],
                         ["CITY OF TOWN", self.VICTORIA, 7, "NEW SOUTH WALES", self.NSW, 8])

    def test_a_council_is_in_the_state_of_its_suburbs(self):
        """The middle of a council's border can lie in the sea, or in the next state."""
        victoria, _, westville, martha = small_town.areas()
        x0, y0, x1, y1 = victoria.bbox
        far = x1 + 100 * (x1 - x0)
        council = osm_names.Area(6, "Shire of Sea", None, [([(x0, y0), (far, y0), (far, y1), (far, y1 - 1), (far, y1 - 2),
                                                             (x1, y1), (x0, y1), (x0, y0)], [])], 2)
        found = self.councils([victoria, council, westville, martha])
        self.assertEqual({(c["name"], c["stateID"], c["timeinfoID"]) for c in found.values()},
                         {("SHIRE OF SEA", self.VICTORIA, 7)})

    def test_the_second_name_is_never_empty(self):
        """Without a pronunciation the factory repeats the name, in the same language."""
        for council in self.councils(small_town.areas()).values():
            self.assertEqual((council["trans1"], council["trans2"]), (ENGLISH, ENGLISH))
            self.assertEqual(council["phonetic"], council["name"])


class LikeTheFactoryCard(unittest.TestCase):
    """Details that differ between card years come from the card, not from MY12."""
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(schema.use, schema.active())
        schema.use(schema.V521)
        g = small_town.graph()
        # nobody has named the streets of Mount Martha
        east = [g.node_xy[g.seg_b[s]][0] > small_town.MIDDLE for s in range(g.n_segs)]
        labels = [(None, None) if e else label for e, label in zip(east, g.seg_label)]
        cls.tables, _ = osm_names.build(g, labels, small_town.areas(), factory())
        cls.strings = {o: (lang, text.decode()) for o, lang, text in roads.parse_strings(cls.tables["auz.str"])}
        cls.roads = {r["offset"] - 0x5E: r for r in roads.iter_roads(cls.tables["auz.rd"])}
        cls.trees = search.parse_trees(cls.tables["auz.rt"])
        cls.listed = [struct.unpack("<IB", r) for r in search.records(cls.tables["auz.rl"], 5)]

    def streets(self, city):
        """(language, name) of each entry in a suburb's street list, and the list's root key"""
        for record in search.records(self.tables["auz.cl"], 10):
            city_id, q, tree = struct.unpack("<IHi", record)
            offsets = next(c["name_offsets"] for c in search.parse_cities(self.tables["auz.cty"]) if c["cityID"] == city_id)
            if self.strings[offsets[q]][1] == city:
                t = self.trees[tree]
                entries = self.listed[t["listID_start"]:t["listID_end"] + 1]
                return ([(self.roads[r], *self.strings[self.roads[r]["names"][n][0]]) for r, n in entries],
                        t["nodes"][1][0].rstrip(b"\0"))
        self.fail(f"{city} is not in the suburb list")

    def test_names_are_marked_as_english_the_way_this_card_does(self):
        self.assertEqual({lang for lang, text in self.strings.values() if not text.startswith("[")}, {ENGLISH})
        county, = [search.parse_county(r) for r in search.records(self.tables["auz.cny"], 106)]
        self.assertEqual((county["trans1"], county["trans2"]), (ENGLISH, ENGLISH))

    def test_the_suburb_tree_starts_with_this_cards_mark(self):
        for tree in search.parse_trees(self.tables["auz.ct"]).values():
            self.assertEqual(tree["nodes"][1][0].rstrip(b"\0"), b"1")

    def test_a_suburb_without_street_names_lists_a_placeholder(self):
        """Factory form: '[record number]' in the no-language, under root key 2. Never an empty list."""
        entries, root = self.streets("MOUNT MARTHA")
        self.assertEqual([(lang, name) for _, lang, name in entries],
                         [(osm_names.NO_LANGUAGE, f"[{entries[0][0]['idx']}]")])
        self.assertEqual((root, entries[0][0]["roadInfo"]), (b"2", 0))

    def test_named_streets_need_no_placeholder(self):
        entries, root = self.streets("WESTVILLE")
        self.assertEqual({lang for _, lang, _ in entries}, {ENGLISH})
        self.assertEqual(root, b"1")

    def test_no_street_list_is_empty(self):
        for tree in self.trees.values():
            self.assertGreaterEqual(tree["listID_end"], tree["listID_start"])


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

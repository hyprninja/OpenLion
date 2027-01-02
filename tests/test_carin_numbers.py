"""House numbers on a VY/VZ disc: matching addresses to roads, the 0x04 units, street search.
Synthetic data only."""
import collections
import os
import struct
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from openlion import carin_build as cb, carin_net as cn, carin_numbers as nums  # noqa: E402
from openlion import carin_search as cs, carin_tile as ct, carin_write as cw, osm_addr  # noqa: E402
import test_carin_build  # noqa: E402

X, Y = test_carin_build.Network.X, test_carin_build.Network.Y
NONE = nums.NONE


def addresses(*rows):
    """rows: (street, east, north, number), 1e-5 degrees from the test spot."""
    out = osm_addr.Addresses()
    for street, east, north, number in rows:
        out.add(street, X + east, Y + north, [number])
    return out


def street(*ends, name="test street", **tags):
    return test_carin_build.Network().way(1, *ends, name=name, **tags)


def houses(first, step, north, name="TEST STREET", count=9):
    """Houses every 100 steps along a street that runs east."""
    return [(name, 100 + 100 * k, north, first + step * k) for k in range(count)]


def built(ways, *found):
    net = cn.build_net(ways)
    labels = lambda s: ("testville", "test state")
    _levels, tiles, node_levels = cb.build_levels(net, labels, test_carin_build.FakeFactory())
    for rec in tiles.values():
        rec.prepare(net, labels, node_levels)
        rec.partner_off = lambda key, rect: 0
    nums.number(net, tiles, *found)
    return net, {key: rec for key, rec in tiles.items() if key[0] == 6}


def rows(ways, *found):
    """{street: [its number records, west to east]}."""
    net, tiles = built(ways, *found)
    out = {}
    for rec in tiles.values():
        for p, row in zip(rec.pieces, rec.numbers or [None] * len(rec.pieces)):
            out.setdefault(net.name[p.seg], []).append((p.pts[0], row))
    return {name: [row for _at, row in sorted(found)] for name, found in out.items()}


class Records(unittest.TestCase):
    """Left and right are as seen from A to B, which always runs west to east."""

    def test_odd_and_even_sides(self):
        # odd numbers on the north side: on the left going east
        found = addresses(*houses(1, 2, 20), *houses(2, 2, -20))
        (row,), = rows([street((1, 0, 0), (2, 1000, 0))], found).values()
        self.assertEqual((row[0] % 2, row[1] % 2, row[4]), (1, 0, nums.EACH_SIDE_OWN))
        self.assertLessEqual(row[0], 1)
        self.assertGreaterEqual(row[2], 17)
        self.assertLessEqual(row[1], 2)
        self.assertGreaterEqual(row[3], 18)

    def test_the_way_osm_drew_the_street_makes_no_difference(self):
        found = addresses(*houses(1, 2, 20), *houses(2, 2, -20))
        east, west = ((1, 0, 0), (2, 1000, 0)), ((2, 1000, 0), (1, 0, 0))
        self.assertEqual(rows([street(*east)], found), rows([street(*west)], found))

    def test_falling_numbers_run_from_a_to_b(self):
        (row,), = rows([street((1, 0, 0), (2, 1000, 0))], addresses(*houses(41, -2, 20))).values()
        self.assertGreater(row[0], row[2])
        self.assertEqual((row[1], row[3], row[4]), (NONE, NONE, nums.EACH_SIDE_OWN))

    def test_a_court_numbered_straight_through(self):
        (row,), = rows([street((1, 0, 0), (2, 1000, 0))], addresses(*houses(1, 1, 20), *houses(18, -1, -20))).values()
        self.assertEqual(row[4], nums.CONSECUTIVE)
        self.assertTrue(row[0] <= 1 and row[2] >= 9 and row[1] >= 18 and row[3] <= 10)

    def test_two_sides_of_one_parity_are_not_each_side_its_own(self):
        # factory: 0.05% of scheme 2, 22% of scheme 1
        code = lambda side, parity: next(c for c, k in nums.mapwrite.HN_SIDE.items() if k == (side, parity))
        self.assertEqual(nums.record([(code("left", "odd"), 1, 8), (code("right", "odd"), 11, 8)]),
                         (1, 11, 9, 19, nums.CONSECUTIVE))
        self.assertEqual(nums.record([(code("left", "odd"), 1, 8), (code("right", "even"), 10, -8)]),
                         (1, 10, 9, 2, nums.EACH_SIDE_OWN))

    def test_numbers_that_clash_with_the_empty_mark_are_left_out(self):
        code = nums.mapwrite.HN_CODE["left", "odd"]
        self.assertEqual(nums.record([(code, 32765, 2)]), nums.EMPTY)
        self.assertEqual(rows([street((1, 0, 0), (2, 1000, 0))], addresses(*houses(40001, 2, 20)))["test street"], [None])

    def test_a_small_roundabout_has_no_house_numbers(self):
        # none of the original's 30,470 roads on one has: the street it is on keeps them
        square = [(500, 0), (508, -8), (516, 0), (508, 8)]
        ring = [test_carin_build.Network().way(10 + k, (10 + k, *square[k]), (10 + (k + 1) % 4, *square[(k + 1) % 4]),
                                               name="test street", junction="roundabout") for k in range(4)]
        ways = [street((1, 0, 0), (10, 500, 0)), street((12, 516, 0), (2, 1000, 0))] + ring
        net, tiles = built(ways, addresses(*houses(1, 2, 20), ("TEST STREET", 508, 12, 11)))
        numbered = collections.Counter(net.junction[p.seg] for rec in tiles.values()
                                       for p, row in zip(rec.pieces, rec.numbers) if row != nums.EMPTY)
        self.assertEqual(numbered, {0: 2})

    def test_only_the_street_of_that_name(self):
        ways = [street((1, 0, 0), (2, 1000, 0)),
                test_carin_build.Network().way(2, (2, 1000, 0), (3, 2000, 0), name="other street")]
        found = rows(ways, addresses(*houses(1, 2, 20)))
        self.assertNotEqual(found["test street"], [nums.EMPTY])
        self.assertEqual(found["other street"], [nums.EMPTY])

    def test_spaces_and_punctuation_in_a_name_make_no_difference(self):
        # the same street in OSM, and as an address file has it: some 3,400 names differ like this
        for road, address in (("O'Brien Street", "OBRIEN STREET"), ("She-Oak Avenue", "SHEOAK AVENUE"),
                              ("Frankston Flinders Road", "FRANKSTON-FLINDERS ROAD"),
                              ("Beenleigh-Redland Bay Road", "BEENLEIGH - REDLAND BAY ROAD")):
            with self.subTest(road):
                way = street((1, 0, 0), (2, 1000, 0), name=road)
                numbered = lambda name: any(row and row != nums.EMPTY for (row,) in
                                            rows([way], addresses(*houses(1, 2, 20, name=name))).values())
                self.assertTrue(numbered(address))
                self.assertTrue(numbered(road.upper()))
                self.assertFalse(numbered("OTHER STREET"))

    def test_official_numbers_fill_in_where_osm_has_none(self):
        osm, official = addresses(*houses(1, 2, 20)), addresses(*houses(2, 2, -20))
        (row,), = rows([street((1, 0, 0), (2, 1000, 0))], osm, official).values()
        self.assertNotIn(NONE, row[:4])

    def test_streets_matched_in_separate_batches(self):
        names = [f"street {k}" for k in range(40)]
        ways = [test_carin_build.Network().way(k, (2 * k, 0, 300 * k), (2 * k + 1, 1000, 300 * k), name=name)
                for k, name in enumerate(names)]
        self.assertGreater(len({nums.batch_of(nums.spelling(name)) for name in names}), 5)
        found = addresses(*(house for k, name in enumerate(names) for house in houses(1, 2, 300 * k + 15, name.upper())))
        self.assertEqual(rows(ways, found), {name: rows([way], found)[name] for name, way in zip(names, ways)})

    def test_far_along_a_straight_country_road(self):
        # 20 km without a bend: the squares between its ends count as near it too
        road = street((1, 0, 0), (2, 20000, 0), highway="primary")
        for start in (4000, 16000):
            found = rows([road], addresses(*[("TEST STREET", start + 50 * k, 30, 901 + 2 * k) for k in range(9)]))
            self.assertTrue(any(row and row != nums.EMPTY for row in found["test street"]), start)


class Search(unittest.TestCase):
    def test_range_per_parity(self):
        own, on = nums.EACH_SIDE_OWN, nums.CONSECUTIVE
        self.assertEqual(nums.search_range([(1, 2, 9, 12, own)]), (2, 12, 1, 9))
        self.assertEqual(nums.search_range([(1, 2, 9, 12, own), (21, NONE, 11, NONE, own)]), (2, 12, 1, 21))
        self.assertEqual(nums.search_range([(5, NONE, 9, NONE, on)]), (6, 8, 5, 9))
        self.assertEqual(nums.search_range([(1, 20, 9, 11, on)]), (2, 20, 1, 19))
        self.assertEqual(nums.search_range([(7, NONE, 7, NONE, own)]), (NONE, NONE, 7, 7))
        self.assertEqual(nums.search_range([nums.EMPTY]), nums.NO_RANGE)
        self.assertEqual(nums.search_range(()), nums.NO_RANGE)

    def test_street_entries_say_whether_and_which(self):
        ways = [street((1, 0, 0), (2, 1000, 0)),
                test_carin_build.Network().way(2, (2, 1000, 0), (3, 2000, 0), name="other street")]
        net, tiles = built(ways, addresses(*houses(1, 2, 20)))
        unit = cs.RecordUnit("streets", 0x0E)
        for (name, _place, _state), runs in sorted(cs.collect(net, tiles).items()):
            unit.add((name, 2, "", runs))
        raw = unit.logical(lambda key: 0x101, bytes(8))
        _s0, _n0, s1, _n1, s2, _n2 = struct.unpack_from(">6H", raw, 8)
        self.assertEqual([raw[s1 + 4 * k + 3] for k in range(2)], [0, 1])       # other street, test street
        self.assertEqual(struct.unpack_from(">4H", raw, s2 + 8), nums.NO_RANGE)
        row = next(r for rec in tiles.values() for r in rec.numbers if r != nums.EMPTY)
        self.assertEqual(struct.unpack_from(">4H", raw, s2 + 24 + 8), nums.search_range([row]))


class Units(unittest.TestCase):
    def test_tile_and_unit_point_at_each_other(self):
        ways = [street((1, 0, 0), (2, 1000, 0)),
                test_carin_build.Network().way(2, (2, 1000, 0), (3, 2000, 0), name="other street")]
        net, tiles = built(ways, addresses(*houses(1, 2, 20)))
        (key, rec), = tiles.items()
        unit = cw.HouseNumbers(rec)
        addr = {key: 0x1101, unit.key: 0x2201}.get
        raw = rec.logical(net, lambda k: addr(k, 0), bytes(8))
        self.assertEqual(struct.unpack_from(">I", raw, 0x54), (0x2201,))
        self.assertEqual(struct.unpack_from(">I", raw, 0x70), (0x01010000,))
        house = unit.logical(addr, bytes(8))
        self.assertEqual(struct.unpack_from(">HHI", house, 8), (0x10, len(rec.pieces), 0x1101))
        self.assertEqual(len(house), unit.size_bytes())
        roads = ct.parse(raw, True).roads
        for i in range(len(rec.pieces)):
            row = struct.unpack_from(">5H", house, 0x10 + 10 * i)
            self.assertEqual(row, rec.numbers[i])
            # factory: the flag is set on all 597,741 roads with a number and no other
            self.assertEqual(struct.unpack_from(">H", roads, 32 * i + 0x1C)[0] & 1, row != nums.EMPTY)

    def test_a_tile_without_numbers_has_no_unit(self):
        # as 2,297 of the factory's; it has no unit without a number in it
        net, tiles = built([street((1, 0, 0), (2, 1000, 0))], addresses())
        (rec,) = tiles.values()
        self.assertIsNone(rec.numbers)
        raw = rec.logical(net, lambda k: 0x101, bytes(8))
        self.assertEqual(struct.unpack_from(">I", raw, 0x54), (0,))
        self.assertEqual(struct.unpack_from(">I", raw, 0x70), (0x00010000,))


if __name__ == "__main__":
    unittest.main()

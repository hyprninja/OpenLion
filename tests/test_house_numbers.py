"""House-number ranges (report 24): encoding, number parsing, fitting, outliers."""
import collections
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import mapwrite, osm_addr, osm_names  # noqa: E402


class RangeEncoding(unittest.TestCase):
    def test_round_trip(self):
        for code in mapwrite.HN_SIDE:
            for base, delta in ((1, 0), (9, -8), (444, 22), (65535, -511), (2, 511), (70000, 300),
                                (10, 4000), (100000, -131072)):
                kind, rng = mapwrite.encode_range(code, base, delta)
                self.assertEqual(len(rng), 4 if kind == "short_addr" else 6)
                self.assertEqual(mapwrite.decode_range(kind, rng), (code, base, delta))

    def test_short_layout(self):
        # 10-bit signed delta: -8 = 0x3F8 -> top bits 3 in addrinfo, 0xF8 in the delta byte
        self.assertEqual(mapwrite.encode_range(13, 9, -8), ("short_addr", bytes([0xCD, 0xF8, 9, 0])))
        self.assertEqual(mapwrite.encode_range(3, 444, 22), ("short_addr", bytes([3, 22, 0xBC, 1])))
        self.assertEqual(mapwrite.encode_range(3, 1, 512)[0], "long_addr")

    def test_too_big(self):
        with self.assertRaises(ValueError):
            mapwrite.encode_range(3, 1 << 24, 0)


class Numbers(unittest.TestCase):
    def test_parse(self):
        cases = {"12": [12], "12A": [12], "3/45": [45], "1-5": [1, 5], "12;14": [12, 14],
                 "Unit 3, 45": [45], "Lot 5": [], "": [], "0": [], "100-1": [100]}
        for text, want in cases.items():
            self.assertEqual(osm_addr.numbers(text), want, text)

    def test_fit(self):
        self.assertEqual(osm_addr._fit([(0.1, 2), (0.5, 10), (0.9, 18)]), ("even", 2, 20))
        self.assertEqual(osm_addr._fit([(0.1, 19), (0.5, 11), (0.9, 3)]), ("odd", 21, 1))
        self.assertEqual(osm_addr._fit([(0.5, 7)]), ("odd", 7, 7))
        self.assertEqual(osm_addr._fit([(0.2, 1), (0.4, 2), (0.6, 3), (0.8, 4)])[0], "mixed")
        # one stray odd number on an even side is dropped, not made "mixed"
        obs = [(t / 10, 2 * t) for t in range(1, 10)] + [(0.5, 7)]
        self.assertEqual(osm_addr._fit(obs)[0], "even")

    def test_trim_to_segment(self):
        # a stray huge number on a short segment side is dropped, not stretched over
        obs = [(0.1, 3), (0.3, 5), (0.5, 7), (0.9, 132647)]
        self.assertEqual(osm_addr._fit(obs, max_span=60), ("odd", 1, 11))
        self.assertLessEqual(max(osm_addr._fit([(0.5, 65535), (0.6, 65533)])[1:]), 65535)

    def test_outliers(self):
        a = osm_addr.Addresses()
        for k in range(10):
            a.add("LONG STREET", 100, 1000 + 30 * k, [21 + 2 * k])
        a.add("LONG STREET", 101, 1000 + 30 * 8 + 5, [7])         # a stray '7' among 37, 39
        bad = osm_addr.outliers(a)
        self.assertEqual([a.num[i] for i in range(len(a)) if bad[i]], [7])

    def test_pickle(self):
        import pickle
        a = osm_addr.Addresses()
        a.add("A STREET", 1, 2, [3, 5])
        b = pickle.loads(pickle.dumps(a))
        b.add("A STREET", 1, 2, [7])
        self.assertEqual((b.names, list(b.num), list(b.street)), (["A STREET"], [3, 5, 7], [0, 0, 0]))


SUBURB = 7


def roads(*named):
    """A graph of straight east-west roads, about 900 m long: (name, y) each. -> graph, road groups."""
    n = len(named)
    g = types.SimpleNamespace(n_segs=n, node_xy=[(x, y) for _, y in named for x in (0, 1000)],
                              seg_a=list(range(0, 2 * n, 2)), seg_b=list(range(1, 2 * n, 2)),
                              seg_shape=[()] * n, seg_len=[2950] * n)
    return g, osm_names.road_groups(g, [SUBURB] * n, [osm_names.normalise(name) for name, _ in named])


def houses(*streets):
    """Ten houses 20 units north of a road: (street name, y of the road, first number) each.
    assign() stretches their numbers to the road's ends: 1 to 19 becomes 1 to 21."""
    a = osm_addr.Addresses()
    for name, y, first in streets:
        for k in range(10):
            a.add(osm_names.normalise(name), 50 + 100 * k, y + 20, [first + 2 * k])
    return a


class StreetNames(unittest.TestCase):
    """OSM and the official address files punctuate street names differently."""

    def numbers(self, road, address):
        return osm_addr.assign(*roads((road, 0)), houses((address, 0, 1)))[1]

    def test_spaces_and_punctuation_make_no_difference(self):
        for road, address in (("O'Brien Street", "OBRIEN STREET"),
                              ("Frankston-Flinders Road", "FRANKSTON FLINDERS ROAD"),
                              ("Beenleigh-Redland Bay Road", "BEENLEIGH - REDLAND BAY ROAD"),
                              ("She-Oak Avenue", "SHEOAK AVENUE")):
            for a, b in ((road, address), (address, road)):
                with self.subTest(road=a, address=b):
                    self.assertEqual(self.numbers(a, b), {(SUBURB, osm_names.normalise(a), 0): (1, 21)})

    def test_mt_is_mount(self):
        for road, address in (("Mount Alexander Road", "MT ALEXANDER ROAD"), ("Mount Buller Road", "MT. BULLER ROAD"),
                              ("Foster-Mount Best Road", "FOSTER MT BEST ROAD"),
                              ("Mount Margaret-Mount Weld Road", "MT MARGARET - MT WELD ROAD")):
            for a, b in ((road, address), (address, road)):
                with self.subTest(road=a, address=b):
                    self.assertEqual(self.numbers(a, b), {(SUBURB, osm_names.normalise(a), 0): (1, 21)})

    def test_st_at_the_start_is_saint(self):
        for road, address in (("Saint Georges Road", "ST GEORGES ROAD"), ("Saint James Avenue", "ST. JAMES AVENUE"),
                              ("Saint John's Close", "ST JOHNS CLOSE")):
            for a, b in ((road, address), (address, road)):
                with self.subTest(road=a, address=b):
                    self.assertEqual(self.numbers(a, b), {(SUBURB, osm_names.normalise(a), 0): (1, 21)})

    def test_other_letters_or_digits_are_another_street(self):
        for road, address in (("O'Brien Street", "OBRIAN STREET"), ("O'Brien Street", "OBRIEN ROAD"),
                              ("Mountain Road", "MTAIN ROAD"), ("Amount Road", "AMT ROAD"),
                              ("Stanton Street", "ST ANTON STREET"),
                              ("Alexander St Balfour", "ALEXANDER SAINT BALFOUR"),     # St is Street here
                              ("1st Avenue", "21ST AVENUE")):
            with self.subTest(road=road, address=address):
                self.assertEqual(self.numbers(road, address), {})

    def test_a_name_without_letters_or_digits_matches_nothing(self):
        for road, address in (("-", "&"), ("", "-")):
            with self.subTest(road=road, address=address):
                self.assertEqual(self.numbers(road, address), {})

    def test_both_spellings_number_one_road(self):
        # OSM has every second house, the official file the rest
        addresses = osm_addr.Addresses()
        for k in range(10):
            addresses.add("OBRIEN STREET" if k % 2 else "O'BRIEN STREET", 50 + 100 * k, 20, [1 + 2 * k])
        stats = collections.Counter()
        _, numbers = osm_addr.assign(*roads(("O'Brien Street", 0)), addresses, stats)
        self.assertEqual(stats["addresses: matched"], 10)
        self.assertEqual(numbers, {(SUBURB, "O'BRIEN STREET", 0): (1, 21)})

    def test_nearby_roads_with_different_spellings_stay_apart(self):
        g, groups = roads(("Sea View Road", 0), ("Seaview Road", 200))
        self.assertEqual(groups, {(SUBURB, "SEA VIEW ROAD", 0): [0], (SUBURB, "SEAVIEW ROAD", 0): [1]})
        _, numbers = osm_addr.assign(g, groups, houses(("SEA VIEW ROAD", 0, 1), ("SEAVIEW ROAD", 200, 101)))
        self.assertEqual(numbers, {(SUBURB, "SEA VIEW ROAD", 0): (1, 21), (SUBURB, "SEAVIEW ROAD", 0): (99, 121)})


if __name__ == "__main__":
    unittest.main()

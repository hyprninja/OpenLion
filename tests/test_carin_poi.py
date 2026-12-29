"""Places on a VY/VZ disc: brands, the side of the road, the lists in search. Synthetic data only."""
import os
import struct
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from openlion import carin_build as cb, carin_net as cn, carin_poi, carin_search as cs  # noqa: E402
import test_carin_build  # noqa: E402

X, Y = test_carin_build.Network.X, test_carin_build.Network.Y
PETROL, FOOD, HOTEL = 5, 4, 6               # iQ categories; 0x0C, 0x16 and 0x15 on the disc
labels = lambda s: ("testville", "test state")
labels.point = lambda x5, y5: ("testville", "test state")


def places(*rows):
    """rows: (iQ category, east, north, tags), 1e-5 degrees from the test spot."""
    return [(iq, X + east, Y + north, tags) for iq, east, north, tags in rows]


def servos(brand, count, east=100, **tags):
    return places(*[(PETROL, east + 10 * k, 20, dict({"brand": brand, "name": f"{brand} {k}"}, **tags)) for k in range(count)])


def built(pois):
    """(all units, POI tiles, links) on one street that runs 1 km east from the test spot."""
    net = cn.build_net([test_carin_build.Network().way(1, (1, 0, 0), (2, 1000, 0))])
    levels, tiles, node_levels = cb.build_levels(net, labels, test_carin_build.FakeFactory())
    for rec in tiles.values():
        rec.prepare(net, labels, node_levels)
    street = levels[6]
    units, _keys, links, _report = carin_poi.build(
        net, tiles, street.on_disc.__contains__, street.chain_of.__getitem__, labels.point, None, pois,
        0x300000, (frozenset(), ()))
    return units, [u for u in units if u.table == 0x06], links


class Brands(unittest.TestCase):
    def brand_of(self, pois):
        _units, tiles, _links = built(pois)
        return {p.name: p.brand for t in tiles for p in t.pois}

    def test_only_petrol_lodging_and_cars_have_brands(self):
        # factory: every other category has none
        self.assertEqual(set(self.brand_of(servos("Mobil", 3)).values()), {"mobil"})
        cafes = places(*[(FOOD, 100 + k, 20, {"brand": "Beans", "name": f"beans {k}"}) for k in range(5)])
        self.assertEqual(set(self.brand_of(cafes).values()), {""})

    def test_a_brand_needs_several_places(self):
        self.assertEqual(set(self.brand_of(servos("Bob's", 2)).values()), {""})

    def test_a_place_named_after_its_brand_has_that_brand(self):
        named = places((PETROL, 300, 20, {"name": "Mobil"}), (PETROL, 310, 20, {"name": "Corner Store"}))
        found = self.brand_of(servos("Mobil", 3) + named)
        self.assertEqual((found["mobil"], found["corner store"]), ("mobil", ""))

    def test_the_first_of_several_brands_counts(self):
        self.assertEqual(set(self.brand_of(servos("Shell;Coles Express", 3)).values()), {"shell"})

    def test_brand_names_at_the_end_of_a_map_tile(self):
        # factory: 270 of 270 tiles hold just the brands used, once each, in order of first use
        _units, (tile,), _links = built(servos("Shell", 3, 100) + servos("Mobil", 3, 200)
                                        + places((FOOD, 50, 20, {"name": "cafe"})))
        raw = tile.logical(lambda key: 0x101, bytes(8))
        self.assertEqual(len(raw), tile.size_bytes())
        end = 0x20 + 28 * 7
        self.assertEqual(raw[end:], b"shell\0mobil\0")
        brand_at = [struct.unpack_from(">H", raw, 0x20 + 28 * k + 12)[0] for k in range(7)]
        self.assertEqual(brand_at, [0] + [end] * 3 + [end + 6] * 3)

    def test_a_tile_without_brands_ends_with_its_records(self):
        _units, (tile,), _links = built(places((FOOD, 50, 20, {"name": "cafe"})))
        self.assertEqual(len(tile.logical(lambda key: 0x101, bytes(8))), 0x20 + 28)


class Lists(unittest.TestCase):
    """Follow the links as the unit does: place -> category -> brand -> index -> records."""

    def setUp(self):
        pois = servos("Shell", 3) + servos("Mobil", 4, 200) + places(
            (PETROL, 300, 20, {"name": "Corner Store"}), (FOOD, 320, 20, {"name": "Cafe"}),
            *[(HOTEL, 400 + k, 20, {"name": f"Inn {k}", "brand": "Quest"}) for k in range(3)])
        self.units, _tiles, links = built(pois)
        self.place = cs.RecordUnit("places", 0x0C)
        self.place.add(("aville", 2, "test state", ("streets", 12, 1, None, 0, [])))
        self.place.add(("testville", 2, "test state", ("streets", 12, 1, None, 0, links["testville", "test state"])))
        self.keys = {k + 1: u.key for k, u in enumerate(self.units)}
        number = {key: k for k, key in self.keys.items()}
        self.addr = lambda key: number.get(key, 0) << 8 | 1
        self.raw = self.place.logical(self.addr, bytes(8))
        self.unit = {u.key: u for u in self.units}

    def listed(self, address, offset, count):
        """Names of the records an index entry leads to, and where they are."""
        index = self.unit[self.keys[address >> 8]].logical(self.addr, bytes(8))
        out = []
        for k in range(count):
            target, _char, leaf, at, n = struct.unpack_from(">IBBHH", index, offset + 12 * k)
            if not leaf:
                out += self.listed(target, at, n)
                continue
            records = self.unit[self.keys[target >> 8]].pois
            out += [((target >> 8, at + 8 * j), records[(at - 0x28) // 8 + j]) for j in range(n)]
        return out

    def entries(self):
        (links, count), (brands, brand_count) = struct.unpack_from(">HH", self.raw, 0x14), struct.unpack_from(">HH", self.raw, 0x1C)
        rows = [struct.unpack_from(">IHHHH", self.raw, links + 12 * k) for k in range(count + 1)]
        return rows, brands, brand_count

    def test_each_category_says_where_its_brands_are(self):
        rows, brands, brand_count = self.entries()
        text = lambda at: self.raw[at:self.raw.index(b"\0", at)].decode()
        found = {}
        for (address, offset, n, category, first), (*_next, end) in zip(rows, rows[1:]):
            self.assertEqual((end - first) % 12, 0)
            here = [struct.unpack_from(">IHHHH", self.raw, at) for at in range(first, end, 12)]
            self.assertTrue(all(row[4] == 0 for row in here))
            found[category] = (sorted(p.name for _at, p in self.listed(address, offset, n)),
                               {text(name): sorted(p.name for _at, p in self.listed(a, o, c)) for a, o, c, name, _z in here})
        mobil, shell = [f"mobil {k}" for k in range(4)], [f"shell {k}" for k in range(3)]
        inns = [f"inn {k}" for k in range(3)]
        self.assertEqual(found, {0x0C: (["corner store"] + mobil + shell, {"mobil": mobil, "shell": shell}),
                                 0x15: (inns, {"quest": inns}), 0x16: (["cafe"], {})})
        self.assertEqual(rows[0][4], brands)
        self.assertEqual(rows[-1], (0, 0, 0, 0, brands + 12 * brand_count))         # the end mark

    def test_brand_lists_have_their_own_records_after_all_the_others(self):
        rows, brands, brand_count = self.entries()
        plain = [at for a, o, n, _c, _f in rows[:-1] for at, _p in self.listed(a, o, n)]
        own = [at for k in range(brand_count) for at, _p in
               self.listed(*struct.unpack_from(">IHH", self.raw, brands + 12 * k))]
        self.assertEqual(len(own), 10)
        self.assertGreater(min(own), max(plain))
        self.assertEqual(own, sorted(own))

    def test_a_unit_whose_places_have_no_brands(self):
        # as the factory's country record: no brand section, every entry points at its end
        _units, _tiles, links = built(places((FOOD, 320, 20, {"name": "Cafe"})))
        unit = cs.RecordUnit("places", 0x0C)
        unit.add(("testville", 2, "test state", ("streets", 12, 1, None, 0, links["testville", "test state"])))
        self.raw = unit.logical(lambda key: 0x101, bytes(8))
        rows, brands, brand_count = self.entries()
        self.assertEqual((brands, brand_count), (0, 0))
        strings = struct.unpack_from(">H", self.raw, 0x28)[0]
        self.assertEqual([row[4] for row in rows], [strings, strings])
        self.assertEqual(len(self.raw), unit.size_bytes())


class SideOfTheRoad(unittest.TestCase):
    # factory: 96-98% of places 2 m or more off the line; 0 left, 1 right going from A to B
    def test_left_and_right_of_the_way_the_road_is_stored(self):
        road = [(0, 0), (1000, 0), (2000, 1000)]
        self.assertEqual(carin_poi.side_of(500, 300, road), carin_poi.LEFT)
        self.assertEqual(carin_poi.side_of(500, -300, road), carin_poi.RIGHT)
        self.assertEqual(carin_poi.side_of(1400, 900, road), carin_poi.LEFT)
        self.assertEqual(carin_poi.side_of(1900, 200, road), carin_poi.RIGHT)
        self.assertEqual(carin_poi.side_of(500, 50, road), carin_poi.UNSURE)         # 1 m

    def test_written_with_the_road_link(self):
        units, _tiles, _links = built(places((FOOD, 100, 20, {"name": "north"}), (FOOD, 200, -20, {"name": "south"})))
        unit, = [u for u in units if u.table == 0x10]
        raw = unit.logical(lambda key: 0x101, bytes(8))
        links, count = struct.unpack_from(">HH", raw, 0x18)
        self.assertEqual([p.name for p in unit.pois], ["north", "south"])
        self.assertEqual([struct.unpack_from(">H", raw, links + 8 * k + 6)[0] for k in range(count)],
                         [carin_poi.LEFT, carin_poi.RIGHT])


if __name__ == "__main__":
    unittest.main()

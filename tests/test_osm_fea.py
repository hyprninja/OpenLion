"""osm_fea.py: parks, water, coast and rail drawn into the background map's blocks."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import feawrite, features, osm_fea  # noqa: E402

SIZE = 10000                    # one block, degrees * 1e5 (about 10 km)
ORIGIN = (14490000, -3790000)
BOX = (*ORIGIN, ORIGIN[0] + 2 * SIZE, ORIGIN[1] + 2 * SIZE)
PARK, RIVER, SEA, LAND = 55, 90, 125, 110
ENGLISH = 9                     # the MY17 card's number for it


def factory(levels=1):
    """An empty background file with a grid of two by two blocks."""
    level = {"bbox": BOX, "parcel_w": SIZE, "parcel_h": SIZE, "cnt_x": 2, "cnt_y": 2, "norm_x": SIZE, "norm_y": SIZE,
             "feaType": 0, "scales": [1], "raw_parcels": [b""] * 4}
    return feawrite.encode_fea(bytes(0x64), [level] * levels)


def at(x, y):
    return ORIGIN[0] + x, ORIGIN[1] + y


def square(x, y, size):
    return osm_fea.Shape([at(x, y), at(x + size, y), at(x + size, y + size), at(x, y + size), at(x, y)])


class Background(unittest.TestCase):
    def build(self, areas=(), lines=(), coast=()):
        c = osm_fea.Collected()
        c.areas = [(key, name, [ring], [osm_fea._bb(ring)]) for key, name, ring in areas]
        c.lines = [(key, name, line, osm_fea._bb(line)) for key, name, line in lines]
        c.coast = list(coast)
        data, _ = osm_fea.build(c, factory(), BOX, ENGLISH)
        f = features.FeatureFile(data)
        return {(ix, iy): f.features(0, ix, iy) for ix in range(2) for iy in range(2)}

    def types(self, cell):
        return {f["type"] for f in cell}

    def test_a_park_lands_in_its_own_block_only(self):
        cells = self.build(areas=[((2, PARK), "Royal Park", square(2000, 2000, 1000))])
        self.assertIn(PARK, self.types(cells[0, 0]))
        for other in ((1, 0), (0, 1), (1, 1)):
            self.assertNotIn(PARK, self.types(cells[other]))

    def test_labels_are_marked_as_english_the_way_this_card_does(self):
        c = osm_fea.Collected()
        ring = square(2000, 2000, 1000)
        c.areas = [((2, PARK), "Royal Park", [ring], [osm_fea._bb(ring)])]
        block = features.FeatureFile(osm_fea.build(c, factory(), BOX, ENGLISH)[0]).parcel_raw(0, 0, 0)
        self.assertIn(bytes([ENGLISH, len("ROYAL PARK")]) + b"ROYAL PARK", block)

    def test_a_river_is_cut_at_the_block_edge(self):
        river = osm_fea.Shape([at(5000, 5000), at(15000, 5000)])
        cells = self.build(lines=[((1, RIVER), "Yarra River", river)])
        self.assertIn(RIVER, self.types(cells[0, 0]))
        self.assertIn(RIVER, self.types(cells[1, 0]))
        self.assertNotIn(RIVER, self.types(cells[0, 1]))

    def test_nothing_to_draw(self):
        self.build()


class Choice(unittest.TestCase):
    def test_areas(self):
        for tags, want in (({"leisure": "park"}, (2, PARK)), ({"natural": "water"}, (2, 75)),
                           ({"natural": "water", "water": "river"}, (2, 90)), ({"amenity": "hospital"}, (2, 201)),
                           ({"boundary": "national_park", "name": "Lerderderg State Park"}, (2, 12)),
                           ({"building": "yes"}, None), ({}, None)):
            with self.subTest(tags):
                self.assertEqual(osm_fea.classify_area(tags), want)

    def test_lines(self):
        self.assertEqual(osm_fea.classify_line({"waterway": "stream"}), (1, RIVER))
        self.assertEqual(osm_fea.classify_line({"railway": "rail"}), (1, 200))
        self.assertIsNone(osm_fea.classify_line({"railway": "rail", "service": "yard"}))


class Geometry(unittest.TestCase):
    SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]

    def test_clipping_an_area(self):
        self.assertEqual(sorted(osm_fea.clip_poly(self.SQUARE, (5, 5, 20, 20))), [(5, 5), (5, 10), (10, 5), (10, 10)])
        self.assertEqual(osm_fea.clip_poly(self.SQUARE, (50, 50, 60, 60)), [])
        self.assertEqual(osm_fea.clip_poly([], (0, 0, 1, 1)), [])

    def test_clipping_a_line_that_leaves_and_returns(self):
        line = [(1, 1), (1, 20), (3, 20), (3, 1)]
        self.assertEqual(osm_fea.clip_line(line, (0, 0, 10, 10)), [[(1, 1), (1, 10)], [(3, 10), (3, 1)]])
        self.assertEqual(osm_fea.clip_line([(20, 20), (30, 30)], (0, 0, 10, 10)), [])

    def test_simplifying(self):
        self.assertEqual(osm_fea.simplify([(0, 0), (5, 1), (10, 0)], 2), [(0, 0), (10, 0)])
        self.assertEqual(osm_fea.simplify([(0, 0), (5, 5), (10, 0)], 2), [(0, 0), (5, 5), (10, 0)])
        self.assertEqual(osm_fea.simplify([(0, 0)], 2), [(0, 0)])

    def test_coastline_pieces_join_into_an_island(self):
        a = [(1, 0, 0), (2, 10, 0), (3, 10, 10)]
        b = [(3, 10, 10), (4, 0, 10), (1, 0, 0)]
        ring, = osm_fea.coast_rings([b, a])
        self.assertEqual(len(list(ring)), 5)
        self.assertEqual(osm_fea.coast_rings([a]), [])      # an open end isn't an island

    def test_an_area_that_reaches_into_the_map_from_outside(self):
        """Its first 60 corners are far away, and so is every corner of the one that covers the whole map."""
        far, near = [(0.5 + k / 1000, 0.5) for k in range(60)], [(0.001, 0.001)]
        around = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        out = [(2, 2), (3, 2), (3, 3)]
        with tempfile.TemporaryDirectory() as d:
            path, nodes, ways = os.path.join(d, "areas.osm"), [], []
            for name, ring in (("reaches in", far + near), ("covers it", around), ("outside", out)):
                refs = range(len(nodes) + 1, len(nodes) + len(ring) + 1)
                nodes += [f'<node id="{i}" version="1" lon="{145 + x}" lat="{-37 + y}"/>' for i, (x, y) in zip(refs, ring)]
                ways.append(f'<way id="{len(ways) + 1}" version="1">' + "".join(f'<nd ref="{i}"/>' for i in (*refs, refs[0])) +
                            f'<tag k="leisure" v="park"/><tag k="name" v="{name}"/></way>')
            with open(path, "w", encoding="utf-8") as f:
                f.write('<osm version="0.6">' + "".join(nodes + ways) + "</osm>")
            c = osm_fea.read(path, (14490000, -3710000, 14510000, -3690000), margin=0)
        self.assertEqual(sorted(name for _, name, _, _ in c.areas), ["covers it", "reaches in"])

    def test_inside(self):
        self.assertTrue(osm_fea.point_in(self.SQUARE, 5, 5))
        self.assertFalse(osm_fea.point_in(self.SQUARE, 15, 5))


if __name__ == "__main__":
    unittest.main()

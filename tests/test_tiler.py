"""tiler.py: a road graph cut into map blocks reads back as the same roads."""
import collections
import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import mapfile, mapwrite, schema, tiler  # noqa: E402
import small_town  # noqa: E402

HEADER = bytes(0x5E)
SMALL = {"max_nodes": 12, "max_segs": 40, "max_bytes": 32000}


class Tiles(unittest.TestCase):
    def setUp(self):
        self.addCleanup(schema.use, schema.active())
        schema.use(schema.V521)
        self.g = small_town.graph()

    def read(self, data):
        m = mapfile.MapFile(data)
        return m, [mapfile.Parcel(m.parcel(i)) for i in range(m.pcl_cnt)]

    def test_every_junction_is_in_exactly_one_block(self):
        m, parcels = self.read(tiler.tile(self.g, 0, HEADER, SMALL))
        self.assertGreater(m.pcl_cnt, 4)
        found = collections.Counter(tuple(p) for parcel in parcels for p in parcel.positions())
        self.assertEqual(found, collections.Counter(self.g.node_xy))
        self.assertEqual((m.min_long, m.min_lat), small_town.corner(0, 0))

    def test_the_tree_reaches_each_block_once(self):
        m, _ = self.read(tiler.tile(self.g, 0, HEADER, SMALL))
        leaves = [lo for _, lo, _, info in m.kd if info & 8] + [hi for _, _, hi, info in m.kd if info & 128]
        self.assertEqual(sorted(leaves), list(range(m.pcl_cnt)))

    def test_blocks_keep_to_the_limits(self):
        m, parcels = self.read(tiler.tile(self.g, 0, HEADER, SMALL))
        for i, p in enumerate(parcels):
            self.assertLessEqual(len(p.positions()), SMALL["max_nodes"])
            self.assertLessEqual(len(p.segments()), SMALL["max_segs"])
            self.assertLessEqual(len(m.parcel(i)), SMALL["max_bytes"])

    def test_a_road_crossing_a_block_edge_is_in_both_blocks(self):
        _, whole = self.read(tiler.tile(self.g, 0, HEADER))
        _, cut = self.read(tiler.tile(self.g, 0, HEADER, SMALL))
        self.assertEqual(len(whole), 1)
        self.assertEqual(len(whole[0].segments()), self.g.n_segs)
        self.assertGreater(sum(len(p.segments()) for p in cut), self.g.n_segs)
        for p in cut:       # the far end of such a road is the junction in the other block
            self.assertLessEqual({tuple(q) for q in p.positions("exc_pos")}, set(self.g.node_xy))

    def test_the_second_address_lists_are_empty_where_the_first_ones_end(self):
        """Factory blocks give these unused lists a place, not position 0."""
        m, _ = self.read(tiler.tile(self.g, 0, HEADER, SMALL))
        for i in range(m.pcl_cnt):
            block = mapwrite.ParcelContainer.decode(m.parcel(i))
            field = lambda name: block.fields[block.idx(name)]      # noqa: E731
            self.assertGreater(field("adas_list"), 0)
            for kind in ("abs", "short", "long"):
                self.assertEqual(field(f"{kind}_addr_list_2"), field("adas_list"))
                self.assertEqual(field(f"{kind}_addr_cnt_2"), 0)

    def test_speed_limits_are_kept(self):
        _, parcels = self.read(tiler.tile(self.g, 0, HEADER))
        avenues = sum(1 for a in self.g.seg_adas if a)
        self.assertEqual(avenues, small_town.STREETS * (small_town.STREETS - 1))
        self.assertEqual(len(parcels[0].speed_limits()), avenues)

    def test_my10_speed_limits_carry_a_lane_byte(self):
        """Every speed record on the MY10 card has one, 0 where the lanes aren't known; other cards leave it out."""
        for layout, content, lanes in ((schema.V521, 2, None), (schema.V521_COMPACT, 14, 0)):
            schema.use(layout)
            m, _ = self.read(tiler.tile(self.g, 0, HEADER))
            block = mapwrite.ParcelContainer.decode(m.parcel(0))
            limits = mapwrite.decode_adas(block.get("adas_list"), block.fields[block.idx("adas_cnt")])
            self.assertEqual({(x["content"], x["lanes"]) for x in limits}, {(content, lanes)})
            self.assertEqual(len(limits), small_town.STREETS * (small_town.STREETS - 1))

    def test_junctions_on_one_spot_make_one_block(self):
        g = small_town.graph()
        g.node_xy = [small_town.corner(0, 0)] * g.n_nodes
        everything = list(range(g.n_nodes))
        _, leaves, _ = tiler.build_kd(g, everything, SMALL)
        self.assertEqual([sorted(leaf) for leaf in leaves], [everything])


if __name__ == "__main__":
    unittest.main()

"""VY/VZ disc rebuild: clipping, tile building, grids, search trie and ISO relocation.
Synthetic data only.

  python -m unittest discover -s tests -p "test_*.py"
"""
import collections
import math
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openlion import carin, carin_build as cb, carin_iso, carin_net as cn  # noqa: E402
from openlion import carin_search as cs, carin_tile as ct, carin_write as cw  # noqa: E402
import test_carin  # noqa: E402

T = 0xC000          # one minimum detail tile


def P(i, j):
    """A snapped point i, j steps of 64 into the world, off tile edges."""
    return cn.OX + 64 * i, cn.OY + 64 * j


class FakeFactory:
    def grid_cached(self, i):
        return ({0: 0x180000, 1: 0x300000, 2: 0xC00000, 3: 0x600000, 4: 0x300000}[i], [], [])

    def tile_at(self, layer, x, y):
        return None


def tiny_net():
    """A cross of four roads round one junction, with a long road through two tiles."""
    net = cn.Net()
    c = net.add_node(*P(100, 100))
    ends = [net.add_node(*P(100, 300)), net.add_node(*P(300, 100)),
            net.add_node(*P(100, 10)), net.add_node(*P(10, 100))]
    far = net.add_node(*P(30000, 101))      # past the first 0x180000 cell (24,576 steps)
    tags = {"highway": "residential", "name": "Test Street"}
    for e in ends:
        net.add_seg(c, e, [], tags, 0)
    net.add_seg(ends[1], far, [P(20000, 105)], {"highway": "primary", "name": "Main Road", "ref": "A1"}, 1)
    net.finish()
    return net


class Tiling(unittest.TestCase):
    def test_factory_split_shapes(self):
        # a square splits into two wide halves, a wide half into two squares
        sq = (cn.OX, cn.OY, 0x30000, 0x30000)
        a, b = cn.halves(sq)
        self.assertEqual(a, (cn.OX, cn.OY, 0x30000, 0x18000))
        self.assertEqual(b, (cn.OX, cn.OY + 0x18000, 0x30000, 0x18000))
        self.assertEqual(cn.halves(a), ((cn.OX, cn.OY, 0x18000, 0x18000),
                                        (cn.OX + 0x18000, cn.OY, 0x18000, 0x18000)))
        # the smallest street-level tile is 0xC000 x 0x6000
        self.assertTrue(cn.can_split((cn.OX, cn.OY, 0xC000, 0xC000), 0xC000))
        self.assertFalse(cn.can_split((cn.OX, cn.OY, 0xC000, 0x6000), 0xC000))

    def test_locator_finds_rectangles(self):
        top = (cn.OX, cn.OY, 0x180000, 0x180000)
        lower, upper = cn.halves(top)
        left, right = cn.halves(lower)
        loc = cn.Locator([left, right, upper], 0x180000, 0xC000)
        self.assertEqual(loc.find(cn.OX + 10, cn.OY + 10), left)
        self.assertEqual(loc.find(cn.OX + 0x100000, cn.OY + 10), right)
        self.assertEqual(loc.find(cn.OX + 10, cn.OY + 0x100000), upper)


class Clip(unittest.TestCase):
    def test_cells_on_line(self):
        self.assertEqual(cn.cells_on_line(10, 10, 20, 20, 100), [(0, 0)])
        cells = cn.cells_on_line(10, 10, 250, 10, 100)
        self.assertEqual(cells, [(0, 0), (1, 0), (2, 0)])

    def test_clip_two_tiles(self):
        leaves = [(cn.OX, cn.OY, T, T), (cn.OX + T, cn.OY, T, T)]
        loc = cn.Locator(leaves, 0x180000, T)
        pts = [P(100, 100), P(1000, 120)]
        pcs = cn.clip(pts, loc)
        self.assertEqual(len(pcs), 2)
        (r0, a), (r1, b) = pcs
        self.assertEqual(a[-1], b[0])                    # pieces meet at the crossing
        self.assertEqual(a[-1][0], cn.OX + T)            # on the shared edge
        self.assertEqual((a[0], b[-1]), (pts[0], pts[-1]))


class Tiles(unittest.TestCase):
    def build(self, net=None):
        net = net or tiny_net()
        labels = lambda s: ("testville", "test state")
        levels, tiles, node_levels = cb.build_levels(net, labels, FakeFactory())
        for rec in tiles.values():
            rec.prepare(net, labels, node_levels)
        boff = {(k[0], k[1], b): rec.offs[6] + 16 * j for k, rec in tiles.items() for j, b in enumerate(rec.bnd)}
        for key, rec in tiles.items():
            rec.partner_off = (lambda lv: lambda pk, pr: boff[(lv, pr, pk)])(key[0])
        ids = {k: i + 1 for i, k in enumerate(sorted(tiles, key=str))}
        addr = lambda k: (ids.get(k, 0x7F) << 8) | 1
        return net, tiles, addr

    def test_detail_tiles_parse_and_link(self):
        net, tiles, addr = self.build()
        detail = {k: r for k, r in tiles.items() if k[0] == 6}
        self.assertEqual(len(detail), 2)
        out = {}
        for k, rec in detail.items():
            b = rec.logical(net, addr, struct.pack(">IHH", 0, 0, 0))
            t = ct.parse(b, True)
            self.assertEqual(ct.write(t, b[:8]), b)
            out[k] = (b, t)
        roads = sum(t.nroads for _b, t in out.values())
        self.assertEqual(roads, 6)                       # 4 + the long road in two pieces
        for k, (b, t) in out.items():
            self.assertEqual(t.n6, 1)                    # one crossing each side
            x, y, fr, f, a, po, z = struct.unpack_from(">HHHHIHH", t.s6)
            lim = (t.bbox[2] - t.bbox[0]) // 64
            self.assertIn(x, (0, lim))
            other = [ok for ok in out if ok != k][0]
            self.assertEqual(a, addr(other))
            names = [b[p:b.index(b"\0", p)] for p, _f in t.names]
            self.assertIn(b"australia", names)
            self.assertIn(b"testville", names)

    def test_overview_levels(self):
        net, tiles, addr = self.build()
        # an untagged primary road is group 2: levels 2 and 3 (level 1 holds groups 0-1, 2
        # holds 0-2, 3 holds 0-3, as on the factory). A coarse tile with no roads never
        # occurs on the factory disc, so level 1 gets none; every detail tile has a parent
        self.assertEqual([k for k in tiles if k[0] == 1], [])
        self.assertEqual(len([k for k in tiles if k[0] == 2]), 1)
        for key, rec in tiles.items():
            if key[0] == 6:
                self.assertIsNotNone(rec.parent, key)
        lv3 = [k for k in tiles if k[0] == 3]
        self.assertEqual(len(lv3), 1)
        b = tiles[lv3[0]].logical(net, addr, struct.pack(">IHH", 0, 3, 0))
        t = ct.parse(b, False)
        self.assertEqual(t.nroads, 1)                    # the main road, merged into one
        self.assertTrue(t.n8 >= 1)                       # lists its detail children
        # 0x5C: the slot size, the shortest side of any detail tile under it
        smallest = min(min(k[1][2], k[1][3]) for k in tiles if k[0] == 6)
        v = struct.unpack_from(">I", b, 0x5C)[0]
        self.assertEqual(v, smallest)
        # the child list is an x-major slot grid of (w / v) x (h / v) slots, as on the
        # factory disc; every filled slot names the detail tile covering its centre
        x0, y0, x1, y1 = t.bbox
        nx, ny = (x1 - x0) // v, (y1 - y0) // v
        self.assertEqual(t.n8, nx * ny)
        rect_of = {addr(k): k[1] for k in tiles if k[0] == 6}
        for i in range(t.n8):
            a = struct.unpack_from(">I", t.s8, 4 * i)[0]
            if not a:
                continue
            ix, iy = i // ny, i % ny
            px, py = x0 + ix * v + v // 2, y0 + iy * v + v // 2
            rx, ry, rw, rh = rect_of[a]
            self.assertTrue(rx <= px < rx + rw and ry <= py < ry + rh)

    def test_roads_west_to_east_and_junctions_clockwise(self):
        net, tiles, addr = self.build()
        for key, rec in tiles.items():
            b = rec.logical(net, addr, struct.pack(">IHH", 0, key[0] if key[0] != 6 else 0, 0))
            t = ct.parse(b, key[0] == 6)
            rs = ct.road_size(key[0] == 6)
            nodes = {}
            for k in range(t.n5):
                x, y, fr, f = struct.unpack_from(">HHHH", t.s5, 8 * k)
                nodes[t.offsets[5] + 8 * k] = (x, y, f)
            for k in range(t.n6):
                x, y, fr, f = struct.unpack_from(">HHHH", t.s6, 16 * k)
                nodes[t.offsets[6] + 16 * k] = (x, y, f)
            for k in range(t.nroads):
                A, B = struct.unpack_from(">HH", t.roads, rs * k)
                self.assertLessEqual(nodes[A][:2], nodes[B][:2])          # A west of B
            # node level bits: a level-3 node that is on no coarser level is 0x8000
            if key[0] == 3:
                for x, y, f in nodes.values():
                    self.assertIn(f & 0xC000, (0x4000, 0x8000))

    def parsed(self, net=None):
        """[(level, tile key, tile, nodes {offset: (x, y, first, flags, edge)}, roads)]."""
        net, tiles, addr = self.build(net)
        out = []
        for key, rec in tiles.items():
            b = rec.logical(net, addr, struct.pack(">IHH", 0, key[0] if key[0] != 6 else 0, 0))
            t = ct.parse(b, key[0] == 6)
            rs = ct.road_size(key[0] == 6)
            nodes = {t.offsets[5] + 8 * k: struct.unpack_from(">HHHH", t.s5, 8 * k) + (False,) for k in range(t.n5)}
            nodes.update({t.offsets[6] + 16 * k: struct.unpack_from(">HHHH", t.s6, 16 * k) + (True,)
                          for k in range(t.n6)})
            roads = {t.offsets[4] + rs * k: struct.unpack_from(">HHHHHHHBB", t.roads, rs * k) for k in range(t.nroads)}
            out.append((key[0], key, t, nodes, roads))
        return out

    def test_road_length_and_bearings(self):
        # +0x0C: metres; +0x0E, +0x0F: the bearing leaving node A and node B, 256 steps to
        # a circle from north, rounded down (doc 34; 100% of the factory's roads)
        due = {(0, 1): 0, (1, 0): 64, (0, -1): 128, (-1, 0): 192}
        checked = 0
        for _lv, _key, _t, nodes, roads in self.parsed():
            for A, B, _shape, _na, _nb, _cls, length, ba, bb in roads.values():
                (ax, ay), (bx, by) = nodes[A][:2], nodes[B][:2]
                dx, dy = bx - ax, by - ay
                if dx and dy:
                    continue                             # the long road: not straight
                lat = math.radians(cn.OY * 1.8e-7)
                metres = math.hypot(dx * math.cos(lat), dy) * 64 * 1.8e-7 * 111195
                self.assertAlmostEqual(length, metres, delta=1)
                step = ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0))
                self.assertEqual((ba, bb), (due[step], due[(-step[0], -step[1])]))
                checked += 1
        self.assertGreaterEqual(checked, 4)

    def test_coarse_length_is_the_street_length(self):
        # a zoomed-out road is as long as the street-level roads it is made of
        total = collections.Counter()
        for lv, _key, _t, _nodes, roads in self.parsed():
            total[lv] += sum(r[6] for r in roads.values() if r[5] & 0x30)        # one-way: the main road
        self.assertAlmostEqual(total[3], total[6], delta=2)
        self.assertGreater(total[3], 10000)

    def test_zoomed_out_road_keeps_its_street_length_and_bearings(self):
        # drawn as one straight line, but the road itself leaves north and arrives from the
        # south-west: the stored values describe the road, not the drawing
        line = [P(100, 100), P(100, 200), P(300, 200), P(400, 300)]
        drawn = [line[0], line[-1]]
        road = cw.Piece(0, drawn, "a", "b", line)
        self.assertGreater(road.length, cw.length_metres(drawn))
        self.assertEqual(road.length, cw.length_metres(line))
        self.assertEqual(road.bearing_a, 0)
        self.assertTrue(128 < road.bearing_b < 192)
        levels, tiles, _node_levels = cb.build_levels(self.bent_net(), lambda s: ("", ""), FakeFactory())
        length = {lv: sum(p.length for k, r in tiles.items() if k[0] == lv for p in r.pieces) for lv in (6, 3)}
        self.assertAlmostEqual(length[3], length[6], delta=2)

    @staticmethod
    def bent_net():
        """A main road with bends too small (5 steps) for a zoomed-out level to draw."""
        net = cn.Net()
        a, b = net.add_node(*P(100, 1000)), net.add_node(*P(1100, 1000))
        bends = [P(100 + 10 * i, 1000 + (5 if i % 2 else 0)) for i in range(1, 100)]
        net.add_seg(a, b, bends, {"highway": "primary", "name": "Main Road"}, 0)
        net.finish()
        return net

    def test_junction_order_ignores_road_order(self):
        # the roads of a five-way junction, added in no particular order
        net = cn.Net()
        c = net.add_node(*P(1000, 1000))
        for i, j in ((900, 950), (1100, 1100), (1010, 900), (950, 1100), (1100, 980)):
            net.add_seg(c, net.add_node(*P(i, j)), [], {"highway": "residential", "name": f"road {i}"}, 0)
        net.finish()
        (_lv, _key, _t, nodes, roads), = [p for p in self.parsed(net) if p[0] == 6]
        no, first = next((o, n[2]) for o, n in nodes.items() if sum(o in r[:2] for r in roads.values()) == 5)
        bearings, cur = [], first
        for _ in range(5):
            r = roads[cur]
            bearings.append(r[7] if r[0] == no else r[8])
            cur = r[3] if r[0] == no else r[4]
        self.assertEqual(cur, first)
        self.assertEqual(bearings, sorted(bearings))

    def test_road_lists_at_nodes(self):
        # inside a tile the roads at a node form a ring, by stored bearing from the smallest;
        # on a tile edge the list ends with 0 (155,482 of 155,482 factory edge nodes)
        edges = inner = 0
        for _lv, _key, _t, nodes, roads in self.parsed():
            for no, (_x, _y, first, flags, edge) in nodes.items():
                here = [o for o, r in roads.items() if no in r[:2]]
                seq, cur = [], first
                while cur and cur not in seq:
                    seq.append(cur)
                    cur = roads[cur][3] if roads[cur][0] == no else roads[cur][4]
                bearing = [roads[o][7] if roads[o][0] == no else roads[o][8] for o in seq]
                self.assertEqual(sorted(seq), sorted(here))
                self.assertEqual(bearing, sorted(bearing))
                self.assertEqual(cur, 0 if edge else first)
                if edge:
                    self.assertEqual(flags & 0x3FFF, 0x2500)
                edges, inner = edges + edge, inner + (not edge)
        self.assertGreater(edges, 0)
        self.assertGreater(inner, 0)

    def test_street_search_points_at_tile_centres(self):
        # a street entry names each tile by its centre (949,349 of 949,349 on the factory)
        net, tiles, _addr = self.build()
        runs = [r for v in cs.collect(net, tiles).values() for r in v]
        self.assertTrue(runs)
        for centre, key, _off, _n in runs:
            x0, y0, w, h = key[1]
            self.assertEqual(centre, (x0 + w // 2, y0 + h // 2))

    def test_class_codes_are_factory_codes(self):
        net = tiny_net()
        for c in net.cls:
            self.assertIn(c & 0xFF, cn.FACTORY_CLASSES[c >> 8])
        self.assertEqual(cn.factory_class(0x910C), 0x8B0C)   # two-way stays two-way
        self.assertEqual(cn.factory_class(0x8B01), 0x8B11)   # slip roads are one-way


class Chains(unittest.TestCase):
    def test_no_road_dropped(self):
        # a ring of 70 same-class roads: the 64-road cap and the ring rule both stop the
        # forward walk early; every road must still be in exactly one merged road
        net = cn.Net()
        pts = [net.add_node(*P(1000 + 50 * i, 1000 + (i % 2) * 3)) for i in range(70)]
        tags = {"highway": "residential", "name": "Ring Road"}
        for i in range(70):
            a, b = pts[i], pts[(i + 1) % 70]
            if net.x[a] > net.x[b]:
                a, b = b, a
            net.add_seg(a, b, [], tags, 0)
        net.finish()
        segs = list(range(net.n_segs))
        for start in (segs, list(reversed(segs)), segs[35:] + segs[:35]):
            ch = cb.merge_chains(net, start)
            got = [m for v in ch.values() for m in v]
            self.assertEqual(sorted(got), segs)
            for v in ch.values():
                self.assertNotEqual(net.a[v[0]], net.b[v[-1]])   # no self-loops


class Grid(unittest.TestCase):
    def test_cell_unit(self):
        cell = 0x180000
        tiles = [(6, (cn.OX, cn.OY, T, T)), (6, (cn.OX + T, cn.OY, T, T))]
        grids, cells = cb.make_grid(6, cell, tiles)
        self.assertEqual(sum(len(g.keys) for g in grids), 256 * 256)
        cu = [c for c in cells if c.key[2] == (0, 0)][0]
        self.assertEqual(cu.n, 32)
        addr = lambda k: 0x100 * (1 + [t for t in tiles].index(k)) | 1 if k in tiles else 0x5001
        b = cu.logical(addr, struct.pack(">IHH", 0, 9, 0))
        (o0, m), (o1, k), sub = struct.unpack_from(">HH", b, 8), struct.unpack_from(">HH", b, 12), \
            struct.unpack_from(">I", b, 16)[0]
        self.assertEqual((m, k, sub), (1024, 2, T))
        first = struct.unpack_from(">H", b, o0)[0]               # sub-cell (0, 0)
        second = struct.unpack_from(">H", b, o0 + 2 * 32)[0]     # sub-cell (1, 0), x-major
        self.assertEqual(struct.unpack_from(">I", b, first)[0], addr(tiles[0]))
        self.assertEqual(struct.unpack_from(">I", b, second)[0], addr(tiles[1]))


class Search(unittest.TestCase):
    def test_trie_leaves_cover_all(self):
        names = sorted(["a%03d" % i for i in range(600)] + ["b1", "b2", "zz"])
        tr = cs.make_trie(names, 0, len(names))
        spans = list(cs.leaves(tr))
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(names))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(spans, spans[1:])))
        self.assertTrue(all(hi - lo <= cs.MAX_LEAF for lo, hi in spans))
        self.assertEqual(tr[0][1], 0)                    # 'a' has 600 names: a sub-trie


class Iso(unittest.TestCase):
    def test_relocate(self):
        db = test_carin.sample_db()
        img = test_carin.iso_with([(b"carindb", db), (b"DAYTON", b"\x00\x2a" + bytes(40))])
        bigger = db + bytes(5 * 2048)
        out = carin_iso.replace_db(img, bigger)
        files = {f.path: out[f.lba * 2048:f.lba * 2048 + f.size] for f in carin.iso_files(out)}
        self.assertEqual(files["/carindb"], bigger)
        self.assertEqual(files["/DAYTON"], b"\x00\x2a" + bytes(40))


if __name__ == "__main__":
    unittest.main()

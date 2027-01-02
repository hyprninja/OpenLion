"""VY/VZ disc rebuild: clipping, tile building, grids, search trie and ISO relocation.
Synthetic data only.

  python -m unittest discover -s tests -p "test_*.py"
"""
import collections
import dataclasses
import math
import os
import struct
import sys
import types
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openlion import carin, carin_build as cb, carin_iso, carin_net as cn  # noqa: E402
from openlion import carin_codec_e, carin_connect, carin_layout, carin_poi, carin_search as cs, carin_tile as ct  # noqa: E402
from openlion import carin_write as cw, osm_names  # noqa: E402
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
    net.add_seg(ends[1], far, [P(20000, 105)], {"highway": "secondary", "name": "Main Road", "ref": "A1"}, 1)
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

    def test_the_2012_disc_s_big_cells_still_get_small_main_road_tiles(self):
        # its level 1 cells are twice the others' size. Its smallest tile there is 0x60000 square; with
        # a smallest of 0xC0000 x 0x60000 all of Perth's main roads were in one tile of 42 KB
        cell, biggest = 0x1800000, 0x300000
        smallest = cb.smallest_tile(cell, biggest)
        lv = cn.Level(1, 1, 1, cell, biggest, smallest, False, budget=100)
        roads = [[(cn.OX + 0x3000 * i, cn.OY + 0x3000 * k), (cn.OX + 0x3000 * i + 0x1000, cn.OY + 0x3000 * k)]
                 for i in range(64) for k in range(64)]
        sizes = {(w, h) for _x, _y, w, h in cn.make_tiles(roads, lv)}
        self.assertEqual(sizes, {(0x60000, 0x60000)})

    def test_the_other_discs_smallest_tiles(self):
        # cell and biggest tile of the 2004 disc's levels 1 to 3 and streets, and of V12's and V14's
        for cell, biggest, smallest in ((0xC00000, 0x300000, 0x60000), (0x600000, 0x300000, 0x30000),
                                        (0x180000, 0x180000, 0xC000), (0xA00000, 0x280000, 0x50000),
                                        (0x140000, 0x140000, 0xA000), (0x300000, 0x300000, 0x18000)):
            self.assertEqual(cb.smallest_tile(cell, biggest), smallest)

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
    def build(self, net=None, labels=lambda s: ("testville", "test state")):
        net = net or tiny_net()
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

    def test_numbered_roads_lead_with_the_name_in_town_and_the_number_outside(self):
        # the unit shows whichever is first; so on 22,920 of the 2004 disc's 23,394 (doc 39)
        net = cn.Net()
        nodes = [net.add_node(*P(100 * i, 100)) for i in range(1, 6)]
        king = {"highway": "primary", "name": "King Street", "ref": "A60;C7"}
        town, country = {"maxspeed": "50"}, {"maxspeed": "100"}
        for i, tags in enumerate(({**king, **town}, {**king, **country}, {"highway": "primary", "ref": "B2", **town},
                                  {"highway": "primary", "name": "Queen Road", **country})):
            net.add_seg(nodes[i], nodes[i + 1], [], tags, 0)
        net.finish()
        _net, tiles, addr = self.build(net)
        (rec,) = [r for k, r in tiles.items() if k[0] == 6]
        b = rec.logical(net, addr, struct.pack(">IHH", 0, 0, 0))
        t = ct.parse(b, True)
        text = lambda p: b[p:b.index(b"\0", p)].decode()
        listed = []
        for i in range(t.nroads):
            record = struct.unpack_from(">H", b, t.offsets[4] + ct.road_size(True) * i + 26)[0]
            shown, _z, _parent, entry, _w = struct.unpack_from(">5H", b, record)
            names = [struct.unpack_from(">HH", b, entry)]
            while struct.unpack_from(">HH", b, entry + 4 * len(names))[1] in (0x11, 0x20A):
                names.append(struct.unpack_from(">HH", b, entry + 4 * len(names)))
            self.assertEqual(shown, names[0][0])
            listed.append([(text(p), f) for p, f in names])
        self.assertCountEqual(listed, [[("king street", 0x208), ("a60", 0x11), ("c7", 0x11)],
                                       [("a60", 0x10), ("c7", 0x11), ("king street", 0x20A)],
                                       [("b2", 0x10)], [("queen road", 0x208)]])

    def whereabouts(self, net, labels):
        """What the only street tile says of each road, read the way the unit does: (street, how many
        name entries it has, place, state, country), and the street records as stored."""
        _net, tiles, addr = self.build(net, labels)
        (rec,) = [r for k, r in tiles.items() if k[0] == 6]
        b = rec.logical(net, addr, struct.pack(">IHH", 0, 0, 0))
        t = ct.parse(b, True)
        text = lambda p: b[p:b.index(b"\0", p)].decode() if p else ""
        record = lambda p: struct.unpack_from(">5H", b, p)
        said = {}
        for i, p in enumerate(rec.pieces):
            at = struct.unpack_from(">H", b, t.offsets[4] + ct.road_size(True) * i + 26)[0]
            street, following = record(at), record(at + 10)
            place = record(street[2])
            said[p.seg] = (text(street[0]), (following[3] - street[3]) // 4,
                           text(place[0]), text(place[1]), text(record(place[2])[0]))
        return said, [struct.unpack(">5H", r) for r in t.s2]

    def row_of_roads(self, tags):
        net = cn.Net()
        nodes = [net.add_node(*P(100 * i, 100)) for i in range(1, len(tags) + 2)]
        for i, more in enumerate(tags):
            net.add_seg(nodes[i], nodes[i + 1], [], {"highway": "residential", **more}, 0)
        net.finish()
        return net

    def test_an_unnamed_road_says_what_place_it_is_in(self):
        # so on every road of the four genuine discs. Without it the unit takes the road for one
        # in another country (docs/vz/41)
        net = self.row_of_roads([{"name": "First Street"}, {}, {}, {"name": "Second Street"}])
        towns = [("easton", "victoria"), ("easton", "victoria"), ("weston", "victoria"), ("weston", "victoria")]
        said, _records = self.whereabouts(net, lambda s: towns[s])
        self.assertEqual([said[s] for s in range(4)], [
            ("first street", 1, "easton", "victoria", "australia"), ("", 0, "easton", "victoria", "australia"),
            ("", 0, "weston", "victoria", "australia"), ("second street", 1, "weston", "victoria", "australia")])

    def test_street_records_of_a_tile_with_no_names_point_at_none(self):
        # the genuine discs write 4 for "no name entries", not an address
        _said, records = self.whereabouts(self.row_of_roads([{}, {}]), lambda s: ("easton", "victoria"))
        self.assertEqual([r[3:] for r in records], [(0, 0), (4, 4), (4, 4)])

    def test_a_road_outside_every_suburb_takes_the_nearest_one(self):
        net = self.row_of_roads([{"name": "Near Street"}, {"name": "Pier Road"}, {}, {"name": "Far Street"}])
        towns = [("easton", "victoria"), ("", "victoria"), ("", ""), ("weston", "tasmania")]
        said, _records = self.whereabouts(net, lambda s: towns[s])
        self.assertEqual([said[s][2:] for s in range(4)],
                         [("easton", "victoria", "australia")] * 2 + [("weston", "tasmania", "australia")] * 2)

    def test_a_tile_outside_every_suburb_is_in_its_state(self):
        net = self.row_of_roads([{"name": "Pier Road"}, {}])
        for state, place in (("victoria", ("victoria", "victoria", "australia")), ("", ("australia",) * 3)):
            said, _records = self.whereabouts(net, lambda s: ("", state))
            self.assertEqual({said[s][2:] for s in range(2)}, {place})

    def test_a_road_whose_place_does_not_fit_in_its_tile_takes_the_nearest_that_does(self):
        spare = cn.PLACE_CAP + 2
        net = self.row_of_roads([{"name": "Street %s" % i} for i in range(2 * cn.PLACE_CAP)] + [{}, {"name": "Last"}])
        town = lambda s: ("town %02d" % (s // 2 if s < 2 * cn.PLACE_CAP else spare + s), "victoria")
        with mock.patch.object(cn, "can_split", lambda *_a: False):         # a tile at its smallest
            said, _records = self.whereabouts(net, town)
        self.assertEqual([said[s][2] for s in range(2 * cn.PLACE_CAP)], [town(s)[0] for s in range(2 * cn.PLACE_CAP)])
        for s in (2 * cn.PLACE_CAP, 2 * cn.PLACE_CAP + 1):
            self.assertEqual(said[s][2:], ("town 09", "victoria", "australia"))

    def test_a_street_tile_has_the_compass_correction_it_was_given(self):
        net, tiles, addr = self.build()
        rec = next(rec for key, rec in tiles.items() if key[0] == 6)
        for given, written in (((12, 10), "000c000a"), ((0, 0xFFFF), "0000ffff")):      # the 2004 disc, the 2012 one
            rec.compass = given
            self.assertEqual(rec.logical(net, addr, struct.pack(">IHH", 0, 0, 0))[0x6C:0x70].hex(), written)

    def test_roads_that_leave_a_junction_together_have_bearings_of_their_own(self):
        # the unit finds a main road's streets by the bearing it leaves the junction with. Two alike
        # and it gives up on the whole route (doc 39); the 2004 disc has 1 in 767,492 junctions
        net = cn.Net()
        start = net.add_node(*P(100, 100))
        ends = [net.add_node(*P(400, y)) for y in (400, 401, 402)] + [net.add_node(*P(400, 100))]
        for k, end in enumerate(ends):
            net.add_seg(start, end, [], {"highway": "secondary", "name": f"ramp {k}"}, 1)
        for a, b in ((ends[0], ends[1]), (ends[1], ends[2])):
            net.add_seg(a, b, [], {"highway": "secondary", "name": "end road"}, 0)
        net.finish()
        _net, tiles, _addr = self.build(net)
        at_start = {}
        for (level, _rect), rec in tiles.items():
            for piece in rec.pieces:
                for key, bearing in ((piece.ka, piece.bearing_a), (piece.kb, piece.bearing_b)):
                    if key == ("n", start):
                        at_start.setdefault(level, {})[net.name[piece.seg]] = bearing
        self.assertEqual(len(set(at_start[6].values())), 4)
        self.assertLessEqual(max(at_start[6][f"ramp {k}"] for k in range(3)) - min(
            at_start[6][f"ramp {k}"] for k in range(3)), 3)         # still very nearly where they go
        for level in (2, 3):            # a main road's bearing is its street's
            self.assertEqual(at_start[level], at_start[6])

    def test_overview_levels(self):
        net, tiles, addr = self.build()
        # a secondary road is group 2: levels 2 and 3 (level 1 holds groups 0-1, 2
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

    def parsed(self, net=None, labels=lambda s: ("testville", "test state")):
        """[(level, tile key, tile, nodes {offset: (x, y, first, flags, edge)}, roads)]."""
        net, tiles, addr = self.build(net, labels)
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

    def test_every_motorway_road_has_the_motorway_mark(self):
        # attribute bit 0x04: all 8,140 motorway roads on the original, none of its other 1,153,575
        for form in (0x0, 0x1, 0x4, 0x8, 0xB, 0xC, 0xE):
            net = tiny_net()
            net.cls = [c & ~0xF | form if s % 2 else c for s, c in enumerate(net.cls)]
            _net, tiles, addr = self.build(net)
            seen = set()
            for key, rec in tiles.items():
                if key[0] != 6:
                    continue
                t = ct.parse(rec.logical(net, addr, struct.pack(">IHH", 0, 0, 0)), True)
                for k in range(t.nroads):
                    cls, = struct.unpack_from(">H", t.roads, 32 * k + 10)
                    attributes, = struct.unpack_from(">H", t.roads, 32 * k + 28)
                    seen.add(cls & 0xF)
                    self.assertEqual(attributes & 0x0E, 4 if cls & 0xF == 0 else 0, f"form {cls & 0xF:x}")
                    self.assertEqual(attributes & 0x80, cls >> 8 & 0x80)
            self.assertIn(form, seen)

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

    def test_zoomed_out_roads_add_up_exactly(self):
        # a zoomed-out road's length is the sum of its street roads' stored lengths, and it leaves
        # each junction with a street road's stored bearing: a unit goes from one level to the next
        # by them (doc 38; bearings: 453,622 of 453,622 on the original)
        for oneway, westward in ((False, False), (True, False), (False, True), (True, True)):
            _net, tiles, _addr = self.build(self.winding_net(oneway, westward))
            street = collections.defaultdict(list)           # place -> [(place at the other end, metres, bearing)]
            for key, rec in tiles.items():
                for p in rec.pieces if key[0] == 6 else ():
                    street[p.pts[0]].append((p.pts[-1], p.length, p.bearing_a))
                    street[p.pts[-1]].append((p.pts[0], p.length, p.bearing_b))
            for level in (3, 2, 1):
                roads = [p for key, rec in tiles.items() if key[0] == level for p in rec.pieces]
                joined = 0
                for p in roads:
                    ways = []
                    for place, metres, bearing in street[p.pts[0]]:
                        last, count = p.pts[0], 1
                        while place != p.pts[-1] and len(street[place]) == 2:
                            a, b = street[place]
                            onward = b if a[0] == last else a
                            last, place, metres, count = place, onward[0], metres + onward[1], count + 1
                        if place == p.pts[-1]:
                            back = next(b for q, _m, b in street[place] if q == last)
                            ways.append((metres, bearing, back))
                            joined = max(joined, count)
                    self.assertEqual(ways, [(p.length, p.bearing_a, p.bearing_b)], f"level {level}")
                self.assertGreater(joined, 5, f"level {level}")

    def test_two_tiles_list_the_junctions_they_share_in_the_same_order(self):
        # docs/vz/42: every one of the original's 9,598 tiles
        shared, most = 0, 0
        for lv, _key, t, _nodes, _roads in self.parsed(self.crossing_net(), lambda s: (f"suburb {s % 2}", "victoria")):
            partners = collections.defaultdict(list)
            for k in range(t.n6):
                address, offset = struct.unpack_from(">IH", t.s6, 16 * k + 8)
                partners[address].append(offset)
            for offsets in partners.values():
                self.assertEqual(offsets, sorted(offsets))
            shared = max([shared, *map(len, partners.values())])
            neighbours = [struct.unpack_from(">I", t.s9, 8 * k)[0] for k in range(t.n9)]
            self.assertEqual(neighbours, list(partners), f"level {lv}")
            most = max(most, t.n9)
        self.assertGreater(shared, 20)
        self.assertEqual(most, 2)

    def test_places_and_street_records_are_in_alphabetical_order(self):
        # docs/vz/42: every one of the original's 6,454 street tiles, nameless streets first
        labels = lambda s: (("sunbury", "yea", "altona")[s % 3], "victoria")
        net, tiles, addr = self.build(self.crossing_net(), labels)
        most = []
        for key, rec in tiles.items():
            if key[0] != 6:
                continue
            b = rec.logical(net, addr, struct.pack(">IHH", 0, 0, 0))
            t = ct.parse(b, True)
            word = lambda at: b[at:b.index(b"\0", at)] if at else b""
            places, streets = ([word(struct.unpack_from(">H", row)[0]) for row in rows[1:-1]] for rows in (t.s1, t.s2))
            self.assertEqual((places, streets), (sorted(places), sorted(streets)))
            most = max(most, streets, key=len)
            if len(streets) > 1:
                self.assertEqual(places, [b"altona", b"sunbury", b"yea"])
            # and every road still has its own name and place
            seen = collections.Counter()
            for k, p in enumerate(rec.pieces):
                at, = struct.unpack_from(">H", t.roads, 32 * k + 26)
                shown, _second, place = struct.unpack_from(">HHH", b, at)
                name, refs = net.name[p.seg] or "", net.refs[p.seg]
                self.assertEqual(word(shown).decode(), refs[0] if refs else name)
                self.assertEqual(word(struct.unpack_from(">H", b, place)[0]).decode(), labels(p.seg)[0])
                seen[word(shown)] += 1
            self.assertEqual(set(seen), set(streets))
        self.assertGreater(len(most), 20)
        self.assertEqual(most[0], b"")                   # the one without a name
        self.assertIn(b"a1", most)                       # led by its number out of town

    def test_the_point_a_tile_gives_for_its_neighbour(self):
        # records of the original disc: tile, neighbour, point
        side = 0x18000
        for tile, neighbour, point in (
                ((0, 0, 2 * side, side), (2 * side, 0, 2 * side, side), (3072, 768)),          # same size
                ((805931008, -187809792, 1572864, 786432), (807307264, -187023360, 196608, 196608), (20890, 12288)),
                ((807307264, -187023360, 196608, 196608), (805931008, -187809792, 1572864, 786432), (0, 439)),
                ((808880128, -185450496, 196608, 98304), (809076736, -185352192, 98304, 98304), (3072, 1536)),
                ((809076736, -185352192, 98304, 98304), (808880128, -185450496, 196608, 98304), (0, 0))):
            self.assertEqual(cw.TileRec(cn.Level(6, 0, 4, 0x180000, 0x180000, 0xC000, True, budget=1), tile).edge_point(neighbour), point)

    @staticmethod
    def crossing_net():
        """Two groups of streets in neighbouring tiles, joined by thirty roads in no special order and
        two of one name, with more of that name in one tile only. A last road leads on to a third tile."""
        net = cn.Net()
        road = lambda a, b, name, kind="residential": net.add_seg(
            net.add_node(*P(*a)), net.add_node(*P(*b)), [], {"highway": kind, "name": name}, net.n_segs)
        road((24576 + 3000, 12000), (2 * 24576 + 3000, 12000), "far road", "secondary")
        road((20000, 20), (20050, 60), "high street")
        for k in range(2):
            road((20000, 12100 + 50 * k), (24576 + 3000, 12100 + 50 * k), "high street")
        order = [7 * k % 30 for k in range(30)]
        for k in order:
            a, b = net.add_node(*P(24576 - 3000 - 40 * k, 200 + 300 * k)), net.add_node(*P(24576 + 3000, 9000 - 250 * k))
            name = {} if k == 4 else {"name": f"road {chr(97 + k % 26)}{k}"}
            net.add_seg(a, b, [], {"highway": "secondary" if k % 3 else "residential", **name,
                                   **({"ref": "A1"} if k == 9 else {})}, k)
        net.finish()
        return net

    @staticmethod
    def winding_net(oneway, westward):
        """A motorway that wanders through many street tiles, its name changing at every junction."""
        net = cn.Net()
        tags = {"oneway": "yes"} if oneway else {}
        place = lambda k: P(100 + 97 * (300 - k if westward else k), 6000 + round(1500 * math.sin(k / 23)) + 7 * (k % 3))
        nodes = [net.add_node(*place(k)) for k in range(0, 301, 10)]
        for n, (a, b) in enumerate(zip(nodes, nodes[1:])):
            net.add_seg(a, b, [place(10 * n + k) for k in range(3, 10, 3)],
                        {"highway": "motorway", "name": f"part {n}", **tags}, n)
            side = net.add_node(*P(100 + 970 * n, 9000))       # streets nearby, to make small tiles
            for k in range(40):
                net.add_seg(side, net.add_node(*P(100 + 970 * n + 20 * k, 9100 + 13 * k)), [],
                            {"highway": "residential", "name": f"street {n} {k}"}, 1000 + 40 * n + k)
        net.finish()
        return net

    def test_zoomed_out_road_keeps_its_street_length_and_bearings(self):
        # drawn as one straight line, but the road itself leaves north and arrives from the
        # south-west: the stored values describe the road, not the drawing
        line = [P(100, 100), P(100, 200), P(300, 200), P(400, 300)]
        drawn = [line[0], line[-1]]
        first, last = cw.Piece(0, line[:3], "a", "c"), cw.Piece(1, line[2:], "c", "b")
        road = cw.Piece(0, drawn, "a", "b", [first, last])
        self.assertEqual(road.length, first.length + last.length)
        self.assertGreater(road.length, cw.length_metres(drawn))
        self.assertEqual(road.bearing_a, 0)
        self.assertTrue(128 < road.bearing_b < 192)
        _levels, tiles, _node_levels = cb.build_levels(self.bent_net(), lambda s: ("", ""), FakeFactory())
        length = {lv: sum(p.length for k, r in tiles.items() if k[0] == lv for p in r.pieces) for lv in (6, 3)}
        self.assertEqual(length[3], length[6])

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
        for centre, key, _off, _n, _numbers in runs:
            x0, y0, w, h = key[1]
            self.assertEqual(centre, (x0 + w // 2, y0 + h // 2))

    def test_class_codes_are_factory_codes(self):
        net = tiny_net()
        for c in net.cls:
            self.assertIn(c & 0xFF, cn.FACTORY_CLASSES[c >> 8])
        self.assertEqual(cn.factory_class(0x910C), 0x8B0C)   # two-way stays two-way
        self.assertEqual(cn.factory_class(0x8B01), 0x8B11)   # slip roads are one-way


class JunctionKinds(unittest.TestCase):
    """Bearings are 256 to the circle: 0 north, 64 east. An end is 0 where the road starts, 1 where it ends."""
    TWO_WAY, FORWARD, BACK = 0x00, 0x10, 0x20
    HALF, SLIP, STREET = 0x8B04, 0x8B02, 0x8B0C

    def kind(self, *arms):
        return cw.junction_kind(len(arms), arms)

    def test_by_the_number_of_roads(self):
        self.assertEqual([cw.junction_kind(n) for n in (1, 2, 3, 4)], [cw.ROAD_END, cw.GOES_ON, cw.JUNCTION, cw.JUNCTION])

    def test_a_divided_road_becoming_a_two_way_one_is_no_junction(self):
        half, street = self.HALF, self.STREET
        for coming, going in (((half | self.FORWARD, 1), (half | self.FORWARD, 0)), ((half | self.BACK, 0), (half | self.BACK, 1))):
            self.assertEqual(self.kind((*coming, 250), (*going, 20), (street, 0, 135)), cw.GOES_ON)      # 37 degrees, over north
            self.assertEqual(self.kind((*coming, 250), (*going, 60), (street, 0, 160)), cw.JUNCTION)     # 93 degrees

    def test_a_side_street_on_one_half_of_a_divided_road_is_a_junction(self):
        self.assertEqual(self.kind((self.HALF | self.FORWARD, 1, 192), (self.HALF | self.FORWARD, 0, 64), (self.STREET, 0, 0)), cw.JUNCTION)

    def test_a_one_way_street_beside_a_half_is_a_junction(self):
        self.assertEqual(self.kind((self.HALF | self.FORWARD, 1, 5), (self.STREET | self.FORWARD, 0, 20), (self.STREET, 0, 135)), cw.JUNCTION)

    def test_only_a_slip_road_that_splits_into_slip_roads_is_a_fork(self):
        slip = self.SLIP | self.FORWARD
        self.assertEqual(self.kind((slip, 1, 192), (slip, 0, 60), (slip, 0, 70)), cw.FORK)
        self.assertEqual(self.kind((slip, 1, 192), (slip, 1, 180), (slip, 0, 70)), cw.JUNCTION)          # two that meet
        self.assertEqual(self.kind((slip, 1, 192), (slip, 0, 60), (self.STREET | self.FORWARD, 0, 70)), cw.JUNCTION)

    def test_a_zoomed_out_level_shows_the_street_levels_junction(self):
        level, streets = types.SimpleNamespace, types.SimpleNamespace(detail=True)
        half, two_way = self.HALF, self.STREET
        pieces = [level(cls=lambda net, c=c: c, bearing_a=a, bearing_b=b) for c, a, b in
                  ((half | 0x10, 0, 250), (half | 0x10, 20, 0), (two_way, 135, 0))]
        street = level(level=streets, npos={"n": (5, 5)}, inc={"n": [(0, 1), (1, 0), (2, 0)]}, pieces=pieces)
        street.arms = lambda net, node: cw.TileRec.arms(street, net, node)
        self.assertEqual(cb.street_junctions(None, {(6, "here"): street, (1, "here"): level(npos={"n": (5, 5)})}), {(5, 5): cw.GOES_ON})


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


class Network(unittest.TestCase):
    """build_net on made-up OSM ways, 1e-5 degrees (about 1 m) a step near Melbourne."""
    X, Y = 14500000, -3780000

    class Points:
        def __init__(self, ids, xy):
            self.ids, self.xy = ids, xy

    def way(self, number, *points, **tags):
        ids = [p[0] for p in points]
        xy = [v for p in points for v in (self.X + p[1], self.Y + p[2])]
        tags = dict({"highway": "residential", "name": "test street"}, **tags)
        return number, {k: v for k, v in tags.items() if v}, self.Points(ids, xy)

    def test_road_of_no_length_is_dropped_even_with_shape_points(self):
        # three different OSM points on one spot (factory: no road repeats a point)
        net = cn.build_net([self.way(1, (1, 0, 0), (2, 500, 0)),
                            self.way(2, (2, 500, 0), (3, 500, 0), (4, 500, 0)),
                            self.way(3, (4, 500, 0), (5, 500, 500)),
                            self.way(4, (2, 500, 0), (6, 900, 0)), self.way(5, (4, 500, 0), (7, 500, -400))])
        self.assertEqual(net.n_segs, 4)
        self.assertEqual(len({n for n in net.a + net.b if (net.x[n], net.y[n]) == cn.to_carin(self.X + 500, self.Y)}), 1)

    def test_separate_junctions_never_share_a_point(self):
        # two roads crossing on a bridge, each with its own junction at the same spot
        over = [self.way(1, (1, -500, 0), (2, 0, 0)), self.way(2, (2, 0, 0), (3, 500, 0)), self.way(5, (2, 0, 0), (9, 500, 300))]
        under = [self.way(3, (4, 0, -500), (5, 0, 0)), self.way(4, (5, 0, 0), (6, 0, 500)), self.way(6, (5, 0, 0), (8, -500, 300))]
        net = cn.build_net(over + under)
        used = set(net.a) | set(net.b)
        self.assertEqual(net.n_segs, 6)
        self.assertEqual(len({(net.x[n], net.y[n]) for n in used}), len(used))
        self.assertTrue(all((net.x[n] - cn.OX) % 64 == 0 for n in used))

    def test_in_town_is_decided_as_on_the_genuine_discs(self):
        # doc 41: a suburb has far fewer junctions than the middle of a city, and a motorway
        # through one is in town whatever its sign says
        def in_town(junctions, **tags):
            road = [self.way(k, (k, 30 * k, 0), (k + 1, 30 * k + 30, 0), **tags) for k in range(junctions)]
            side_streets = [self.way(100 + k, (k, 30 * k, 0), (100 + k, 30 * k, 90)) for k in range(junctions)]
            net = cn.build_net(road + side_streets)
            return {net.urban[s] for s in range(net.n_segs) if net.way[s] < 100}
        suburb, farms = 20, 5
        self.assertEqual(in_town(suburb), {True})
        self.assertEqual(in_town(farms), {False})
        self.assertEqual(in_town(farms, maxspeed="50"), {True})
        self.assertEqual(in_town(suburb, highway="motorway", maxspeed="100"), {True})
        self.assertEqual(in_town(farms, highway="motorway", maxspeed="100"), {False})
        self.assertEqual(in_town(suburb, highway="primary", maxspeed="100"), {False})

    def test_toll_roads_are_marked(self):
        # what the unit's "avoid toll roads" goes by: bit 0x40 (doc 41)
        toll = dict(highway="motorway", oneway="yes", maxspeed="100")
        net = cn.build_net([self.way(1, (1, 0, 0), (2, 5000, 0), **toll), self.way(2, (2, 5000, 0), (3, 5300, 0), toll="yes", **toll),
                            self.way(3, (3, 5300, 0), (4, 9000, 0), toll="no", **toll)])
        net.group = [1] * 3
        free, paid, not_paid = net.cls
        self.assertEqual((free & 0x40, paid, not_paid), (0, free | 0x40, free))
        cb.even_out_classes(net)
        self.assertEqual(net.cls, [free, paid, free])       # a short toll road stays one, and its neighbours don't become one

    def test_roundabouts_carry_the_factory_junction_type(self):
        # 6 a roundabout, 5 a small one (a ring up to 66 m round), 0 any other road
        def ring(first, size):
            pts = [(first, 0, 0), (first + 1, size, 0), (first + 2, size, size), (first + 3, 0, size)]
            return [self.way(first + k, pts[k], pts[(k + 1) % 4], junction="roundabout") for k in range(4)]
        for size, due in ((40, 6), (12, 5)):
            net = cn.build_net(ring(100, size) + [self.way(1, (100, 0, 0), (50, -500, 0)),
                                                  self.way(2, (102, size, size), (51, 900, 900))])
            self.assertEqual(collections.Counter(net.junction), {due: 4, 0: 2})

    def test_a_link_inside_a_junction_is_an_ordinary_road(self):
        # 2 of the original's 75,491 roads inside junctions have a slip road's form
        one = dict(highway="primary", oneway="yes")
        def link(width):
            net = cn.build_net([
                self.way(1, (1, -900, 0), (2, 0, 0), **one), self.way(2, (2, 0, 0), (3, 900, 0), **one),
                self.way(3, (4, 900, width), (5, 0, width), **one), self.way(4, (5, 0, width), (6, -900, width), **one),
                self.way(5, (2, 0, 0), (5, 0, width), highway="primary_link", oneway="yes"),
                self.way(6, (5, 0, width), (7, 500, 500), highway="primary_link", oneway="yes")])       # the ramp goes on
            s = net.way.index(5)
            return net.junction[s], net.cls[s] & 0x3F, net.x24[s]
        self.assertEqual(link(20), (cn.INSIDE_JUNCTION, 0x1B, 0))
        self.assertEqual(link(300), (0, 0x1A, 0x300))

    def test_roundabouts_are_ordinary_roads_not_divided_ones(self):
        # none of the factory's 48,009 roundabout roads has the divided-road form 4
        square = [(0, 0), (40, 0), (40, 40), (0, 40)]
        ring = [self.way(k, (k, *square[k]), ((k + 1) % 4, *square[(k + 1) % 4]), junction="roundabout",
                         highway=("primary", "primary_link")[k % 2], oneway="yes") for k in range(4)]
        net = cn.build_net(ring + [self.way(9, (0, 0, 0), (50, -500, 0)), self.way(8, (2, 40, 40), (51, 900, 900))])
        forms = {net.cls[s] & 0xF for s in range(net.n_segs) if net.junction[s]}
        self.assertTrue(forms <= {0xB, 0xC}, forms)

    def test_the_gap_in_a_divided_road_is_part_of_the_junction(self):
        # factory: 98-99% of such short roads have junction type 9, whatever kind they are
        def junction(width, *also, kind="primary"):
            one = dict(highway=kind, oneway="yes")
            net = cn.build_net([
                self.way(1, (1, -900, 0), (2, 0, 0), **one), self.way(2, (2, 0, 0), (3, 900, 0), **one),
                self.way(3, (4, 900, width), (5, 0, width), **one), self.way(4, (5, 0, width), (6, -900, width), **one),
                self.way(5, (2, 0, 0), (5, 0, width), name="gap"), self.way(6, (5, 0, width), (7, 0, 900))] + list(also))
            return {net.way[s]: net.junction[s] for s in range(net.n_segs)}
        self.assertEqual(junction(20), {1: 0, 2: 0, 3: 0, 4: 0, 5: cn.INSIDE_JUNCTION, 6: 0})
        self.assertEqual(set(junction(80).values()), {0})                       # too long
        self.assertEqual(set(junction(20, kind="residential").values()), {0})   # not a divided main road

    def test_a_short_road_beside_a_divided_one_is_not_inside_a_junction(self):
        one = dict(highway="primary", oneway="yes")
        net = cn.build_net([self.way(1, (1, -900, 0), (2, 0, 0), **one), self.way(2, (2, 0, 0), (3, 900, 0), **one),
                            self.way(3, (2, 0, 0), (4, 0, 20)), self.way(4, (4, 0, 20), (5, 900, 20))])
        self.assertEqual(set(net.junction), {0})
        # a few metres of one carriageway between two side streets: only one half meets each end
        net = cn.build_net([self.way(1, (1, -900, 0), (2, 0, 0), **one), self.way(2, (2, 0, 0), (3, 20, 0), **one),
                            self.way(3, (3, 20, 0), (4, 900, 0), **one), self.way(4, (2, 0, 0), (5, 0, 500)),
                            self.way(5, (3, 20, 0), (6, 20, 500))])
        self.assertEqual(set(net.junction), {0})

    def test_no_road_is_longer_than_its_length_field_holds(self):
        # 150 km without a junction (factory: 65,496 m at most, the field holds 65,535)
        far = [(k, 1000 * k, 0) for k in range(171)]
        net = cn.build_net([self.way(1, *far, highway="primary")])
        lines = [net.points(s) for s in range(net.n_segs)]
        self.assertTrue(all(cn.line_metres(p) <= cn.LONGEST_ROAD for p in lines))
        chains = cb.cut_long(net, cb.merge_chains(net, range(net.n_segs)), 1)
        for ch in chains.values():
            self.assertLessEqual(cn.line_metres(cb.chain_points(net, ch)), cn.LONGEST_ROAD)
        self.assertAlmostEqual(sum(map(cn.line_metres, lines)), 170 * 879, delta=300)

    def test_no_road_has_more_shape_points_than_the_factorys(self):
        # the unit counts a road's points, ends included, in one byte: 253 and 2 is the most (doc 36)
        most = {1: 67, 2: 54, 3: 34, 6: 253}
        wiggly = [(k, 30 * k, 400 * (k % 2)) for k in range(1200)]
        net = cn.build_net([self.way(1, *wiggly, highway="motorway"),
                            self.way(2, *[(5000 + k, x, y + 3000) for k, x, y in wiggly]),
                            self.way(3, (0, 0, 0), *[(9000 + k, 30 * min(k, 800 - k), 400 * (k % 2) - 9000 - 800 * (k > 400))
                                                     for k in range(1, 800)], (0, 0, 0))])        # back to where it began
        _levels, tiles, _node_levels = cb.build_levels(net, lambda s: ("testville", "test state"), FakeFactory())
        longest = collections.Counter()
        for (level, _rect), rec in tiles.items():
            longest[level] = max([longest[level]] + [len(p.pts) - 2 for p in rec.pieces])
        self.assertEqual(set(longest), set(most))
        for level, points in longest.items():
            self.assertLessEqual(points, most[level], f"level {level}")
            self.assertGreater(points, 0, f"level {level}")

    def ferry(self, *points):
        return self.way(900, *points, highway=cn.FERRY, name="the ferry")

    def test_ferry_joins_two_shores(self):
        mainland = self.way(1, (1, -900, 0), (5, -600, 0), (6, -300, 0), (2, 0, 0), highway="primary")
        island = self.way(2, (3, 60000, 0), (4, 60900, 0), highway="primary")
        lanes = [self.way(k, (n, x, 0), (k * 10, x, 400)) for k, (n, x) in
                 enumerate([(5, -600), (6, -300), (3, 60000), (4, 60900)], 3)]
        # one end on a road's own point, the other at a jetty 300 m short of the road
        net = cn.build_net([mainland, island] + lanes + [self.ferry((2, 0, 0), (7, 30000, 9000), (8, 59700, 0))])
        boats = [s for s in range(net.n_segs) if net.hw[s] == cn.FERRY]
        self.assertTrue(boats)
        self.assertEqual({net.cls[s] for s in boats}, {0x030E})
        self.assertEqual({net.name[s] for s in boats}, {""})
        self.assertEqual(len(self.pieces(net, 4)), 1)

    def test_only_a_ferry_the_main_roads_need_is_in_the_top_group(self):
        # Tasmania's joins two networks of main roads; the other goes to an island that has none
        towns = [self.way(k, *((k * 10 + j, x + 4000 * j, y) for j in range(6)), highway=road)
                 for k, (x, y, road) in enumerate([(-20000, 0, "primary"), (10000, 0, "primary"), (0, 60000, "residential")], 1)]
        towns += [self.way(k * 10 + j, (k * 10 + j, x + 4000 * j, y), (k * 100 + j, x + 4000 * j, y - 400), highway="residential")
                  for k, (x, y) in enumerate([(-20000, 0), (10000, 0), (0, 60000)], 1) for j in range(6)]
        net = cn.build_net(towns + [self.ferry((15, 0, 0), (20, 10000, 0)),
                                    self.way(901, (15, 0, 0), (30, 0, 60000), highway=cn.FERRY)])
        net.bans = []
        cb.join_up(net, lambda s: ("", ""), None)
        groups = {"tasmania" if net.x[net.a[s]] - net.x[net.b[s]] else "island": net.group[s] for s in range(net.n_segs) if net.hw[s] == cn.FERRY}
        self.assertEqual(groups, {"tasmania": 0, "island": cn.LEAST_GROUP})

    def test_ferry_skips_a_terminal_road_cut_off_from_the_town(self):
        # Devonport: the ferry ends on a boarding lane that joins no other road on the disc
        town = [self.way(k, (k, 60000 + 100 * k, 300), (k + 1, 60100 + 100 * k, 300)) for k in range(20, 25)]
        net = cn.build_net([self.way(1, (1, -900, 0), (2, 0, 0)), self.way(2, (2, 0, 0), (3, 0, 500)),
                            self.way(3, (3, 0, 500), (4, 0, 900)),
                            self.way(9, (8, 60000, 0), (9, 60050, 0), name="boarding lane")] + town
                           + [self.ferry((2, 0, 0), (8, 60000, 0))])
        self.assertEqual(len(self.pieces(net, 4)), 1)

    def test_ferry_to_nowhere_is_left_out(self):
        road = self.way(1, (1, -900, 0), (2, 0, 0))
        net = cn.build_net([road, self.ferry((2, 0, 0), (8, 60000, 0))])
        self.assertNotIn(cn.FERRY, net.hw)

    @staticmethod
    def pieces(net, top):
        """The connected pieces of the network a level holds, as sets of junctions."""
        out = []
        for s in range(net.n_segs):
            if net.group[s] > top:
                continue
            joined = [p for p in out if net.a[s] in p or net.b[s] in p]
            out = [p for p in out if p not in joined] + [{net.a[s], net.b[s]}.union(*joined)]
        return out

    def test_main_roads_join_up_through_the_shortest_gap(self):
        # factory: each zoomed-out level is one connected network
        ways = [self.way(1, (1, -9000, 0), (2, 0, 0), highway="primary"),
                self.way(2, (3, 500, 0), (4, 9000, 0), highway="primary"),
                self.way(3, (2, 0, 0), (3, 500, 0), name="short street"),
                self.way(4, (2, 0, 0), (9, 200, 3000), (3, 500, 0), name="long street")]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        for top in (1, 2, 3):
            self.assertEqual(len(self.pieces(net, top)), 1)
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] > 1}, {"long street"})

    def test_joining_respects_one_way_streets(self):
        # the short way across only runs west, so eastbound needs the longer street too
        ways = [self.way(1, (1, -9000, 0), (2, 0, 0), highway="primary"),
                self.way(2, (3, 500, 0), (4, 5000, 0), highway="primary"),
                self.way(3, (2, 0, 0), (3, 500, 0), name="westbound", oneway="-1"),
                self.way(4, (2, 0, 0), (9, 200, 300), (3, 500, 0), name="eastbound", oneway="yes")]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] <= 1},
                         {"test street", "westbound", "eastbound"})

    def test_main_road_with_no_way_to_the_rest_stays_off_the_zoomed_out_levels(self):
        ways = [self.way(1, (1, -9000, 0), (2, 0, 0), highway="primary"),
                self.way(2, (3, 5000, 0), (4, 5900, 0), highway="primary", name="island road")]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        self.assertEqual([net.group[s] for s in range(net.n_segs) if net.name[s] == "island road"], [4])

    def test_a_real_highway_is_joined_even_by_a_long_detour(self):
        # Mitchell Freeway: each junction's own way back added up to more than the road itself
        out = [self.way(k, (k, 3000 * k, 0), (k + 1, 3000 * k + 3000, 0), highway="motorway", name="freeway")
               for k in range(1, 9)]
        exits = [self.way(20 + k, (k, 3000 * k, 0), (k + 100, 3000 * k, 1500), name="exit") for k in range(1, 10)]
        back = [self.way(40 + k, (k + 101, 3000 * k + 3000, 1500), (k + 100, 3000 * k, 1500), name="back")
                for k in range(1, 9)]
        town = [self.way(60, (1, 3000, 0), (200, 2000, 0), highway="motorway", oneway="no"),
                self.way(61, (200, 2000, 0), (201, -40000, 0), highway="motorway", oneway="no")]
        net = cn.build_net(out + exits + back + town)
        carin_connect.join_levels(net)
        self.assertEqual({net.group[s] for s in range(net.n_segs) if net.name[s] == "freeway"}, {0})
        # one way back from the far end is enough: the exits in between stay streets
        self.assertEqual(sum(net.group[s] <= 1 for s in range(net.n_segs) if net.name[s] == "exit"), 2)

    def test_short_gap_at_a_dead_end_is_closed(self):
        # a highway loop broken by 500 m of street: already one network, but a route would
        # have to go back the whole way round
        loop = [(1, 0, 0), (2, 9000, 0), (3, 9000, 9000), (4, 0, 9000), (5, 0, 500)]
        ways = [self.way(k, loop[k], loop[k + 1], highway="primary") for k in range(4)]
        net = cn.build_net(ways + [self.way(9, (5, 0, 500), (1, 0, 0), name="gap"),
                                   self.way(8, (2, 9000, 0), (7, 9400, 0), highway="primary", name="stub"),
                                   self.way(10, (7, 9400, 0), (2, 9000, 0), name="back street"),
                                   self.way(11, (1, 0, 0), (12, -500, 0), highway="primary")])
        carin_connect.join_levels(net)
        moved = {net.name[s] for s in range(net.n_segs) if net.group[s] <= 1}
        self.assertIn("gap", moved)
        self.assertNotIn("back street", moved)      # that end is 400 m from the loop already

    def test_highway_in_pieces_is_joined_piece_by_piece(self):
        # Peninsula Developmental Road: 30 km of highway, 10 km of lesser road, and again. The
        # far piece is 50 km from the network, but only 20 km of that is missing
        at = [(1, -100000), (2, 0), (3, 10000), (4, 40000), (5, 50000), (6, 80000)]
        ways = [self.way(k, (at[k][0], at[k][1], 0), (at[k + 1][0], at[k + 1][1], 0), name="highway" if k % 2 == 0 else "gap",
                         highway="primary" if k % 2 == 0 else "tertiary") for k in range(5)]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        self.assertLessEqual(max(net.group), 1)

    def test_outback_tracks_stay_on_the_street_level(self):
        ways = [self.way(1, (1, -9000, 0), (2, 0, 0), highway="primary"),
                self.way(2, (2, 0, 0), *((k, 40000 * (k - 9), 0) for k in range(10, 18)), name="track")]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        self.assertEqual({net.group[s] for s in range(net.n_segs) if net.name[s] == "track"}, {4})

    def test_outback_square_without_a_main_road_gets_its_best_road(self):
        # the only road for 300 km is a secondary one: it is that country's main road
        ways = [self.way(1, (1, -9000, 0), (2, 0, 0), highway="primary"),
                self.way(2, (2, 0, 0), *((k, 40000 * (k - 9), 0) for k in range(10, 18)), highway="secondary",
                         maxspeed="100", name="outback road")]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        self.assertLessEqual(max(net.group), 1)

    def test_a_road_left_out_goes_whole(self):
        # one road, and two that go on the disc as one, in a tile with no neighbour
        ways = [self.way(1, (1, 0, 0), (2, 500, 0)), self.way(2, (2, 500, 0), (3, 1000, 0))]
        for parts in (1, 2):
            with self.subTest(parts):
                net = cn.build_net(ways[:parts])
                _levels, tiles, _node_levels = cb.build_levels(net, lambda s: ("testville", "test state"), FakeFactory())
                self.assertEqual([len(rec.pieces) for rec in tiles.values()], [1])
                self.assertEqual(cb.isolated_roads(tiles)[6], set(range(parts)))

    def test_a_zoomed_out_road_takes_in_the_short_ones_inside_junctions(self):
        # 756 of 756 on the original: one road, marked as an ordinary one
        one = dict(highway="primary", maxspeed="80")
        ways = [self.way(1, (1, -5000, 0), (2, 0, 0), **one), self.way(2, (2, 0, 0), (3, 20, 0), **one),
                self.way(3, (3, 20, 0), (4, 5000, 0), **one), self.way(4, (2, 0, 0), (5, 0, 900)), self.way(5, (3, 20, 0), (6, 20, 900))]
        net = cn.build_net(ways)
        net.put_inside_junction(net.way.index(2))
        labels = lambda s: ("", "")
        _levels, tiles, node_levels = cb.build_levels(net, labels, FakeFactory())
        kinds = collections.defaultdict(list)
        for (level, _rect), rec in tiles.items():
            rec.prepare(net, labels, node_levels)
            rec.partner_off = lambda key, rect: 0
            t = ct.parse(rec.logical(net, lambda key: 0x101, bytes(8)), level == 6)
            size = ct.road_size(level == 6)
            kinds[level] += [t.roads[size * k + 17] & 0xF for k in range(t.nroads)]
        self.assertEqual({level: sorted(found) for level, found in kinds.items()}, {6: [0, 0, 0, 0, 9], 3: [0], 2: [0], 1: [0]})

    def test_a_road_s_group_follows_its_rank(self):
        # as on the genuine discs: the planner drives group 0 at 63 km/h in town and the rest at 28,
        # and only searches the zoomed-out levels (0-1 on level 1, 0-2 on level 2, 0-3 on level 3)
        ranks = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2, "tertiary": 4, "residential": 4,
                 "motorway_link": 1, "trunk_link": 1, "primary_link": 2, "secondary_link": 3, "tertiary_link": 4}
        for limit in ("60", "100"):         # in town or out of it
            net = cn.build_net([self.way(k, (2 * k, 0, 9000 * k), (2 * k + 1, 9000, 9000 * k), highway=highway,
                                         maxspeed=limit) for k, highway in enumerate(ranks)])
            self.assertEqual(dict(zip(net.hw, net.group)), dict(ranks, primary=2 if limit == "60" else 1))

    def test_a_city_s_slower_primary_roads_are_a_group_lower(self):
        # that gives Melbourne's level 1 about 2,350 km; the genuine discs have 2,334 to 2,733
        for limit, group in (("50", 2), ("60", 2), ("70", 1), ("80", 1), ("100", 1), (None, 1)):
            tags = {"maxspeed": limit} if limit else {}
            net = cn.build_net([self.way(1, (1, 0, 0), (2, 9000, 0), highway="primary", **tags)])
            self.assertEqual((limit, net.group), (limit, [group]))
        self.assertEqual(cn.road_group({"highway": "primary"}, True), 2)        # no limit given, in a built-up area

    def test_a_turning_lane_is_an_ordinary_street(self):
        # round Melbourne OSM has 4,452 links under 200 m away from the freeways, and 40 longer; the
        # original has 34 slip roads there, and its turning lanes are one-way streets of group 4
        def lane(corner, *also, kind="primary", length=900):
            road = lambda k, *nodes: self.way(k, *nodes, highway=kind, oneway="yes")
            net = cn.build_net([road(1, (1, -length, 0), (2, 0, 0)), road(2, (2, 0, 0), (3, length, 0)),
                                road(3, (4, corner, length), (5, corner, corner)), road(4, (5, corner, corner), (6, corner, -length)),
                                self.way(5, (2, 0, 0), (5, corner, corner), highway="primary_link", oneway="yes")] + list(also))
            s = net.way.index(5)
            return net.group[s], net.cls[s] & 0x3F, net.x24[s]
        self.assertEqual(lane(60), (4, 0x1B, 0))
        self.assertEqual(lane(300), (2, 0x1A, 0x300))
        self.assertEqual(lane(60, kind="motorway"), (0, 0x13, 0x300))
        self.assertEqual(lane(20, kind="motorway", length=30), (0, 0x13, 0x300))
        # one piece of a longer ramp isn't a turning lane
        more = self.way(6, (5, 60, 60), (7, 400, 400), highway="primary_link", oneway="yes")
        self.assertEqual(lane(60, more), (2, 0x1A, 0x300))

    def test_a_ramp_from_freeway_to_freeway_is_as_important_as_they_are(self):
        freeway = lambda k, *nodes: self.way(k, *nodes, highway="motorway", oneway="yes")
        net = cn.build_net([freeway(1, (1, 0, 0), (2, 9000, 0)), freeway(2, (2, 9000, 0), (3, 18000, 0)),
                            freeway(3, (4, 9000, 9000), (5, 18000, 9000)), freeway(4, (5, 18000, 9000), (6, 27000, 9000)),
                            self.way(5, (2, 9000, 0), (5, 18000, 9000), highway="motorway_link", oneway="yes")])
        self.assertEqual([net.group[s] for s in range(net.n_segs) if net.hw[s] == "motorway_link"], [0])

    def test_minor_country_roads_keep_the_factory_speeds(self):
        # rural group 4 on the factory: 0x0B (99%) or 0x11, never faster than 0x16
        net = cn.build_net([self.way(1, (1, 0, 0), (2, 9000, 0), maxspeed="100"),
                            self.way(2, (2, 9000, 0), (3, 9000, 9000), highway="tertiary", maxspeed="100")])
        self.assertEqual([c >> 8 for c in net.cls], [0x0B, 0x11])


    def town(self):
        """A joined-up main street and side street, far from everything else in the test."""
        return [self.way(100 + k, (k, 1000 * k, 0), (k + 1, 1000 * k + 1000, 0), highway="primary", name="main street")
                for k in range(8)]

    def test_cut_off_street_is_joined_by_the_service_lane_that_leads_to_it(self):
        lanes = [self.way(1, (1, 1000, 0), (30, 1000, 200), highway="service", name=None),
                 self.way(2, (2, 2000, 0), (31, 2000, 200), highway="service", name=None)]
        net = cn.build_net(self.town() + [self.way(3, (30, 1000, 200), (40, 1000, 900), name="hidden street")], lanes=lanes)
        carin_connect.join_streets(net)
        lane = [net.group[s] for s in range(net.n_segs) if net.hw[s] == "service"]
        self.assertEqual(sorted(lane), [4, cn.LANE_GROUP])
        self.assertEqual(len(self.pieces(net, 4)), 1)

    def test_a_named_service_road_is_a_street(self):
        # OSM tags many real streets and laneways as service roads: Baroda Street, Degraves Street
        lane = lambda k, **tags: self.way(10 + k, (k, 1000 * k, 0), (30 + k, 1000 * k, 200), **{"highway": "service", **tags})
        ways = [lane(1, name="baroda street"), lane(2, name=None), lane(3, name="old track", highway="track"),
                lane(4, name="shop driveway", service="driveway"), lane(5, name="depot road", access="private"),
                lane(6, name="\u8857")]                      # nothing left of the name in the disc's letters
        # the build offers every service road as a spare lane too: none may go in twice
        net = cn.build_net(self.town() + ways, lanes=ways + [lane(7, name=None)])
        carin_connect.join_streets(net)
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] <= 4}, {"main street", "baroda street"})
        kept = [s for s in range(net.n_segs) if net.name[s] == "baroda street"]
        self.assertEqual([net.group[s] for s in kept], [4])          # once, on the street level only

    def test_one_way_street_gets_its_way_out(self):
        # drivable in, but the only way out is a lane
        ways = [self.way(3, (1, 1000, 0), (40, 1000, 900), name="ramp", oneway="yes")]
        net = cn.build_net(self.town() + ways, lanes=[self.way(4, (40, 1000, 900), (2, 2000, 0), highway="service")])
        carin_connect.join_streets(net)
        self.assertEqual({net.group[s] for s in range(net.n_segs) if net.hw[s] == "service"}, {4})

    def test_streets_nothing_leads_to(self):
        # a gated estate: named streets stay on the map, unnamed scraps are left out
        ways = [self.way(3, (50, 3000, 500), (51, 3000, 900), name="estate street"),
                self.way(4, (51, 3000, 900), (52, 3300, 900), name=None),
                self.way(5, (60, 5000, 500), (61, 5000, 900), name=None)]
        net = cn.build_net(self.town() + ways)
        carin_connect.join_streets(net)
        self.assertEqual({net.name[s]: net.group[s] for s in range(net.n_segs) if net.hw[s] == "residential"
                          and net.name[s]}, {"estate street": 4})
        self.assertEqual(sorted(net.group[s] for s in range(net.n_segs) if not net.name[s]), [4, cn.LANE_GROUP])

    def test_state_disc_keeps_the_neighbouring_states_street_it_needs(self):
        # a border street that is only reached through the other state
        ways = [self.way(3, (1, 1000, 0), (40, 1000, 900), name="across"),
                self.way(4, (40, 1000, 900), (41, 1000, 1500), name="border street"),
                self.way(5, (2, 2000, 0), (42, 2000, 900), name="elsewhere")]
        net = cn.build_net(self.town() + ways)
        carin_connect.join_streets(net, lambda s: net.name[s] == "border street")
        self.assertEqual({net.name[s]: net.group[s] for s in range(net.n_segs) if net.group[s] >= 4},
                         {"across": 4, "border street": 4, "elsewhere": cn.LANE_GROUP})

    def test_a_poi_belongs_to_a_road_that_can_be_reached(self):
        # Melbourne Airport: roadworks cut off the drop-off road, the terminal's nearest
        ways = [self.way(3, (50, 3000, 60), (51, 3400, 60), name="drop off"),
                self.way(4, (60, 3000, 9000), (61, 3400, 9000), name="island road")]
        net = cn.build_net(self.town() + ways)
        carin_connect.join_streets(net)
        index = carin_poi.RoadIndex(net)
        self.assertEqual(net.name[index.nearest(*cn.to_carin(self.X + 3200, self.Y + 70))], "main street")
        # nothing better near: its own road will do
        self.assertEqual(net.name[index.nearest(*cn.to_carin(self.X + 3200, self.Y + 9010))], "island road")

    def test_a_road_index_of_the_squares_around_finds_the_same_road(self):
        net = cn.build_net(self.town() + [self.way(3 + k, (50 + k, 400 * k, 300), (150 + k, 400 * k + 350, 700), name=f"road {k}")
                                          for k in range(9)])
        carin_connect.join_streets(net)
        everywhere, found = carin_poi.RoadIndex(net), set()
        for reach in (carin_poi.MAX_LINK, carin_poi.AIRPORT_LINK):
            for east in range(-200, 4000, 130):
                for north in range(-900, 1300, 170):
                    x, y = cn.to_carin(self.X + east, self.Y + north)
                    around = carin_poi.RoadIndex(net, set(carin_poi.squares_around(x, y, reach)))
                    self.assertEqual(around.nearest(x, y, reach), everywhere.nearest(x, y, reach))
                    found.add(around.nearest(x, y, reach))
        self.assertTrue(None in found and len(found) > 5)

    def test_building_can_empty_its_input(self):
        make = lambda: (self.town(), [self.way(9, (1, 1000, 0), (90, 1000, 400), highway="service", name=None)])
        ways, lanes = make()
        kept = vars(cn.build_net(ways, lanes=lanes))
        self.assertEqual((len(ways), len(lanes)), tuple(map(len, make())))
        emptied = vars(cn.build_net(ways, lanes=lanes, consume=True))
        self.assertEqual({k: list(v) for k, v in emptied.items() if isinstance(v, list)},
                         {k: list(v) for k, v in kept.items() if isinstance(v, list)})
        self.assertEqual((ways, lanes), ([], []))

    def test_a_driveway_is_a_street_if_its_name_is_but_any_can_lead_to_one(self):
        made = lambda *marked: types.SimpleNamespace(spare_lanes=set(marked), ways=self.town() + [
            self.way(3, (1, 1000, 0), (50, 1000, 400), highway="service", name="hotel car park"),
            self.way(4, (50, 1000, 400), (51, 1000, 900), name="back street"),
            self.way(5, (2, 2000, 0), (60, 2000, 400), highway="service", name="weighbridge"),
            self.way(6, (2, 2000, 0), (61, 2300, 400), highway="service", name="laneway"),
            self.way(7, (1, 1000, 0), (70, 1400, 400), highway="service", name="Third Avenue North"),
            self.way(8, (2, 2000, 0), (80, 1700, 400), highway="service", name="turning lane")])
        streets = {"back street", "laneway", "third avenue north"}
        for marked, found in (((3, 5, 7, 8), streets | {""}), ((), streets | {"hotel car park", "weighbridge", "turning lane"})):
            c = made(*marked)
            cb.leave_out_driveways(c)
            net = cn.build_net(c.ways, lanes=cb.lanes_near(c.ways, None, None))
            carin_connect.join_streets(net)
            named = {name for name in found if name} | {"main street"}
            on_disc = {net.name[s] for s in range(net.n_segs) if net.group[s] < cn.LANE_GROUP}
            self.assertEqual(on_disc & (streets | {"hotel car park", "weighbridge", "turning lane", "main street"}), named, marked)
            self.assertEqual("" in on_disc, "" in found, marked)            # the way to back street, without its name

    def test_what_a_driveway_that_is_a_street_is_called(self):
        for name in ("Third Avenue", "3rd Avenue", "12TH STREET", "Mill Road North", "The Avenue", "Kangaroo Loop",
                     "Coventry Crescent", "Princes Highway Service Road"):
            self.assertTrue(cb.is_street_name(name), name)
        for name in (None, "", "Avenue", "Hotel Car Park", "Turning Lane", "Weighbridge", "Bogong Access", "103 Marginata Road", "School Access Road",
                     "Scout Hall access road", "Wave Hill Access Track", "Homestead Access Drive", "Mill Access Road North",
                     "1/395 Hull Road", "1A Marri Court", "Driveway 100 Rankin Road", "11-17 Mayfair Lane"):
            self.assertFalse(cb.is_street_name(name), name)

    def test_lanes_off_the_disc_change_nothing_else(self):
        # 120 driveways along 2.4 km of country road don't make it a town
        road = [self.way(1, *((k, 20 * k, 0) for k in range(120)), highway="primary", name="main street")]
        lanes = [self.way(200 + k, (k, 20 * k, 0), (300 + k, 20 * k, 200), highway="service", name=None)
                 for k in range(1, 119)]
        bare, laned = cn.build_net(road), cn.build_net(road, lanes=lanes)
        on_disc = [s for s in range(laned.n_segs) if laned.group[s] < cn.LANE_GROUP]
        self.assertEqual({laned.cls[s] for s in on_disc}, set(bare.cls))
        index = carin_poi.RoadIndex(laned)
        x, y = cn.to_carin(self.X + 1000, self.Y + 100)
        self.assertEqual(laned.name[index.nearest(x, y)], "main street")

    def test_short_changes_of_road_type_are_evened_out(self):
        # 400 m of town speed on a country highway shouldn't cut it into three roads
        speeds, x = [(5000, "100"), (400, "60"), (5000, "100"), (3000, "60")], 0
        ways = []
        for k, (size, speed) in enumerate(speeds):
            ways.append(self.way(k, (k, x, 0), (k + 1, x + size, 0), highway="primary", maxspeed=speed))
            x += size
        net = cn.build_net(ways)
        net.group = [1] * 4
        before = list(net.cls)
        cb.even_out_classes(net)
        self.assertEqual(net.cls, [before[0]] * 3 + [before[3]])
        self.assertNotEqual(before[0], before[3])

    def test_a_road_drawn_in_opposite_directions_is_still_one_road(self):
        ways = [self.way(1, (1, 0, 0), (2, 5000, 0), highway="primary"),
                self.way(2, (3, 9000, 0), (5, 7000, 10), (7, 6000, 900), (2, 5000, 0), highway="primary"),
                self.way(3, (3, 9000, 0), (4, 12000, 0), highway="primary"),
                self.way(4, (6, 15000, 0), (4, 12000, 0), highway="primary", oneway="yes")]
        net = cn.build_net(ways)
        net.group = [1] * 4
        lines = [round(cn.line_metres(net.points(s))) for s in range(4)]
        cb.face_one_way(net)
        chains = cb.merge_chains(net, range(4))
        self.assertEqual(sorted(len(c) for c in chains.values()), [1, 3])
        self.assertEqual([round(cn.line_metres(net.points(s))) for s in range(4)], lines)
        self.assertEqual(net.points(3)[-1], cn.to_carin(self.X + 12000, self.Y))      # one-way: untouched

    def test_a_one_way_main_road_gets_a_way_back(self):
        # a one-way highway whose only way back is a minor road: both belong on the level
        ways = [self.way(1, (1, 0, 0), (2, 5000, 0), highway="trunk", name="circuit"),
                self.way(2, (2, 5000, 0), (3, 10000, 0), highway="trunk", name="out", oneway="yes"),
                self.way(3, (3, 10000, 0), (2, 5000, 0), highway="tertiary", name="back"),
                self.way(4, (3, 10000, 0), (4, 10000, 900), highway="residential", name="side street")]
        net = cn.build_net(ways)
        carin_connect.join_levels(net)
        level = [s for s in range(net.n_segs) if net.group[s] <= 1]
        self.assertEqual({net.name[s] for s in level}, {"circuit", "out", "back"})
        leaving, _entering = carin_connect._directed(net, set(level).__contains__)
        self.assertEqual(carin_connect._largest_loop(net, level, leaving), {n for s in level for n in (net.a[s], net.b[s])})

    def test_a_finer_level_leaves_a_highways_type_alone(self):
        # a side road 400 m in cuts the highway in two on level 2, but it is one 5 km run
        ways = [self.way(1, (1, 0, 0), (2, 400, 0), highway="primary", maxspeed="100"),
                self.way(2, (2, 400, 0), (3, 5000, 0), highway="primary", maxspeed="100"),
                self.way(3, (0, -3000, 0), (1, 0, 0), highway="primary", maxspeed="60"),
                self.way(4, (2, 400, 0), (9, 400, 5000), highway="secondary")]
        net = cn.build_net(ways)
        net.group = [1, 1, 1, 2]
        before = list(net.cls)
        cb.even_out_classes(net)
        self.assertEqual(net.cls, before)

    def test_thinning_never_cuts_off_a_named_street_that_is_already_hard_to_reach(self):
        # "dead street" has a way in but no way out: an unnamed one-way street off an unnamed one
        ways = self.town() + [self.way(3, (1, 1000, 0), (40, 1000, 900), name=None),
                              self.way(4, (40, 1000, 900), (41, 1000, 1500), name=None, oneway="yes"),
                              self.way(5, (41, 1000, 1500), (42, 1400, 1500), name="dead street"),
                              self.way(6, (2, 2000, 0), (43, 2000, 900), name=None)]
        net = cn.build_net(ways)
        carin_connect.join_streets(net)
        unnamed = {s for s in range(net.n_segs) if net.group[s] == 4 and not net.name[s]}
        self.assertEqual(len(unnamed), 3)
        carin_connect.thin_unnamed(net, unnamed)
        x, y = cn.to_carin(self.X + 2000, self.Y + 900)
        self.assertEqual([net.points(s)[-1] for s in unnamed if net.group[s] == cn.LANE_GROUP], [(x, y)])

    def test_evening_out_keeps_one_way_and_ramp_types(self):
        ways = [self.way(1, (1, 0, 0), (2, 5000, 0), highway="tertiary"),
                self.way(2, (2, 5000, 0), (3, 5300, 0), highway="tertiary", oneway="yes"),
                self.way(3, (3, 5300, 0), (4, 9000, 0), highway="tertiary")]
        net = cn.build_net(ways)
        net.group = [1] * 3
        before = list(net.cls)
        cb.even_out_classes(net)
        self.assertEqual(net.cls, before)


class TileLimits(unittest.TestCase):
    """Tiles never hold more than the factory's busiest (doc 34)."""

    def test_roads_per_tile(self):
        lv = cn.Level(1, 1, 1, 0xC00000, 0x300000, 0x60000, False, 10 ** 9)
        lines = [[P(100 + 60 * i, 100 + 700 * j), P(130 + 60 * i, 100 + 700 * j)] for i in range(40) for j in range(40)]
        leaves = cn.make_tiles(lines, lv)
        loc = cn.Locator(leaves, lv.max_size, lv.min_size)
        held = collections.Counter(rect for line in lines for rect, _pp in cn.clip(line, loc))
        self.assertLessEqual(max(held.values()), cn.ROAD_CAP[1])

    def test_a_tile_with_too_many_neighbours_is_split(self):
        # one long tile above nine small ones, each joined to it by a road
        size = 0x300000
        wide, below = (cn.OX, cn.OY + size, 2 * size, size), []
        links = {wide: {(cn.OX + k * size // 8, cn.OY, size // 8, size) for k in range(9)}}
        self.assertEqual(cb.crowded(links, 8), [wide])
        self.assertEqual(cb.crowded(links, 9), below)


    def test_a_street_tile_over_the_factorys_largest_is_split(self):
        # long street names: the tile's real size is far past what its road count suggests
        net = cn.Net()
        for i in range(20):
            for j in range(20):
                a, b = net.add_node(*P(20 + 60 * i, 20 + 30 * j)), net.add_node(*P(50 + 60 * i, 20 + 30 * j))
                net.add_seg(a, b, [], {"highway": "residential", "name": f"{i} {j} the long street name road"}, 0)
        net.finish()
        labels = lambda s: ("testville", "test state")
        _levels, tiles, node_levels = cb.build_levels(net, labels, FakeFactory())
        sizes = []
        for rec in tiles.values():
            rec.prepare(net, labels, node_levels)
            sizes.append(rec.size_bytes)
        self.assertLessEqual(max(sizes), 24576)
        self.assertGreaterEqual(sum(len(r.pieces) for k, r in tiles.items() if k[0] == 6), 400)


class HeaderWords(unittest.TestCase):
    def test_distance_to_a_far_main_road(self):
        near = cb.NearIndex([(0, 0)])
        far = 30_000_000                                   # about 600 km
        self.assertAlmostEqual(near.dist(0, far), far * 1.8e-7 * 110574, delta=5)

    def test_compass_correction_comes_from_the_nearest_factory_tile(self):
        field = cb.CompassField([((0, 0), (12, 10)), ((1000, 0), (359, 10))])
        self.assertEqual(field.at(400, 10), (12, 10))
        self.assertEqual(field.at(700, 10), (359, 10))

    def test_the_2007_disc_s_impossible_corrections_are_not_copied(self):
        # it has 340 in Brisbane, 327 in Sydney: 20 and 33 degrees west, where it is 11 and 13 east
        field = cb.CompassField([((0, 0), (12, 10)), ((1000, 0), (327, 10)), ((1100, 0), (340, 10))])
        self.assertEqual(field.at(1000, 0), (12, 10))

    def test_the_2012_disc_s_no_correction_stays_none(self):
        self.assertEqual(cb.CompassField([((0, 0), (0, 0xFFFF))]).at(5, 5), (0, 0xFFFF))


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

    def test_each_grid_unit_holds_as_many_cells_as_the_unit_works_out(self):
        # from the page count in the root, 48 (doc 36). Discs 7, 10 and 12 broke this and froze
        grids, _cells = cb.make_grid(6, 0x180000, [])
        full = (48 * 512 - 16) // 4
        self.assertEqual([len(g.keys) for g in grids], [full] * 10 + [256 * 256 - 10 * full])

    def test_an_empty_cell_is_a_unit_on_the_2004_disc_and_a_zero_on_the_later_ones(self):
        # so on every cell of the four genuine discs (docs/vz/41)
        tile = (1, (cn.OX, cn.OY, 0x300000, 0x300000))
        for empty_units, distinct in ((True, 2), (False, 1)):
            grids, cells = cb.make_grid(1, 0xC00000, [tile], empty_units=empty_units)
            self.assertEqual(len(cells), distinct)
            keys = {unit.key: n for n, unit in enumerate(cells, 1)}
            b = b"".join(g.logical(lambda k: keys[k] << 9 | 1, bytes(8))[0x10:] for g in grids)
            cell = struct.unpack(f">{len(b) // 4}I", b)
            self.assertEqual(len(cell), 32 * 32)
            self.assertEqual(cell[0], 1 << 9 | 1)
            self.assertEqual(set(cell[1:]), {2 << 9 | 1 if empty_units else 0})

    def test_a_cell_is_a_whole_number_of_sub_squares_across(self):
        # the 2005 disc's cells aren't a multiple of 0x300000, and a unit finds a sub-square by
        # dividing: a remainder sends it past the end of the list
        for size in (0x28000000, 0x30000000, 0x18000000):
            with mock.patch.object(cn, "WORLD", size):
                for layer, across in ((1, 64), (2, 128), (3, 128), (6, 512), ("poi", 256)):
                    _grids, cells = cb.make_grid(layer, size // across, [])
                    for unit in cells:
                        self.assertEqual(unit.sub * unit.n, size // across, (hex(size), layer))


class Placing(unittest.TestCase):
    """The unit keeps blocks from the last disc when the next has the same number, and gives one
    back when its address and size are the ones asked for (docs/vz/41)."""

    def test_no_block_has_the_address_and_size_of_a_factory_one(self):
        page = carin.PAGE
        def unit(off, pages, table):
            return struct.pack(">IHH", off | pages, table, 0).ljust(pages * page, b"\0")
        # the original: a header block, four blocks of 2 pages, and the end block we keep
        db = unit(0, 1, 0x12) + b"".join(unit((1 + 2 * k) * page, 2, 0) for k in range(4)) + unit(9 * page, 1, 0x14)
        factory = types.SimpleNamespace(db=db, by={u.off: u for u in carin.units(db)})
        end = (9 * page, 10 * page)

        def ours(sizes, fixed):
            us = [cb.Blob(("t", i), 0, lambda addr, h, n=n: h + b"x" * (n * page - 8), n * page, compress=False)
                  for i, n in enumerate(sizes)]
            new, place = cb.assemble(factory, us, fixed, page)
            return {(place[u.key][0], place[u.key][1]) for u in us}, carin.units(new)

        old = {(u.off, u.pages) for u in factory.by.values()}
        kept = (3 * page, 5 * page)         # a kept range the builder has to jump over
        for sizes, fixed in (([2], [end]), ([1, 2], [end]), ([2, 2, 2], [end]), ([1, 1, 2, 3], [end]),
                             ([2, 2], [kept, end]), ([1, 1, 2], [kept, end])):
            placed, units = ours(sizes, fixed)
            self.assertEqual(len(placed), len(sizes))
            self.assertEqual(placed & old, set(), (sizes, fixed))
            self.assertLessEqual(placed, {(u.off, u.pages) for u in units})


class StreetPacking(unittest.TestCase):
    """Street tiles are packed as on every genuine disc, and left plain where that saves no page (docs/vz/33)."""

    def build(self, sizes):
        import test_carin_codec_e
        page = carin.PAGE
        head = struct.pack(">IHH", 1, 0x12, 0).ljust(page, b"\0")
        db = head + struct.pack(">IHH", 99 * page | 1, 0x14, 0).ljust(page, b"\0")
        plain = [test_carin_codec_e.tile(pages=n) for n in sizes]
        us = [cb.Blob(("t", i), 0, lambda addr, h, b=b: h + b[8:], len(b)) for i, b in enumerate(plain)]
        for u in us:
            u.street = True
        factory = types.SimpleNamespace(db=db, by={0: carin.units(head)[0]})
        new, place = cb.assemble(factory, us, [], page)
        return plain, {u.off: u for u in carin.units(new[:max(o + p * page for o, p in place.values())])}, new, place

    def test_a_street_tile_is_packed_the_originals_way(self):
        plain, units, new, place = self.build([48, 8, 2, 1])
        for i, b in enumerate(plain):
            u = units[place[("t", i)][0]]
            if len(b) == carin.PAGE:
                self.assertEqual((u.codec, u.pages), (carin.STORED, 1))
                continue
            self.assertEqual((u.codec, u.logical), (carin.CODEC_E, len(b) // carin.PAGE))
            raw = new[u.off:u.off + u.size]
            self.assertEqual(carin_codec_e.to_plain(carin_codec_e.decode_street(raw, u.logical), b[:8]).ljust(len(b), b"\0"), b)


class Traffic(unittest.TestCase):
    """Later discs list the places traffic messages speak of, each with the address of the street
    tile it is on. Our tiles are elsewhere, so a place must point at none (docs/vz/41)."""
    SIZE, FIRST = 100, 0x1C

    def disc(self, codec):
        """A header block, six traffic places (every other one on a street tile) and another block."""
        def place(i):
            rec = bytearray(b"\x55" * self.SIZE)
            rec[0x28:0x34] = struct.pack(">IIHH", 0x07CAE61D, 0x07CAE61D, 0x944, 0x684) if i % 2 else bytes(12)
            return bytes(rec)
        page = carin.PAGE
        logical = struct.pack(">IHHHH", page | 2, 0x17, codec << 8 | (2 if codec else 0), self.FIRST, 6)
        logical = (logical.ljust(self.FIRST, b"\x11") + b"".join(map(place, range(6)))).ljust(2 * page, b"n")
        body = logical[:8] + zlib.compress(logical[8:], 9) if codec else logical
        return (struct.pack(">IHH", 1, 0x12, 0).ljust(page, b"\0") + body.ljust(2 * page, b"\0")
                + struct.pack(">IHH", 3 * page | 1, 0x16, 0).ljust(page, b"\x07")), logical

    def test_a_traffic_place_points_at_no_street_tile(self):
        for codec in (carin.STORED, carin.ZLIB):
            db, logical = self.disc(codec)
            new = cb.unlink_traffic(db, self.SIZE)
            self.assertEqual(len(new), len(db))
            was, now = carin.units(db), carin.units(new)
            self.assertEqual([(u.off, u.pages, u.table, u.codec) for u in was], [(u.off, u.pages, u.table, u.codec) for u in now])
            traffic, = [u for u in now if u.table == 0x17]
            t = carin.decode(new, traffic)
            for i in range(6):
                rec, old = (x[self.FIRST + self.SIZE * i:][:self.SIZE] for x in (t, logical))
                self.assertEqual(rec[0x28:0x34], bytes(12), (codec, i))
                self.assertEqual(rec[:0x28] + rec[0x34:], old[:0x28] + old[0x34:])
            self.assertEqual(t[8:self.FIRST], logical[8:self.FIRST])
            self.assertEqual(t[self.FIRST + 6 * self.SIZE:], logical[self.FIRST + 6 * self.SIZE:])
            for u in was:
                if u.table != 0x17:
                    self.assertEqual(new[u.off:u.off + u.size], db[u.off:u.off + u.size])

    def test_a_traffic_place_keeps_a_street_tile_that_stays(self):
        """New Zealand's, on V19."""
        db, logical = self.disc(carin.ZLIB)
        for kept, there in (({0x07CAE600}, True), ({0x07CAE800}, False)):
            new = cb.unlink_traffic(db, self.SIZE, kept)
            traffic = carin.decode(new, next(u for u in carin.units(new) if u.table == 0x17))
            self.assertEqual(traffic[8:] == logical[8:], there)

    def test_a_disc_without_traffic_places_is_untouched(self):
        db = struct.pack(">IHH", 1, 0x12, 0).ljust(carin.PAGE, b"\0")
        self.assertEqual(cb.unlink_traffic(db, self.SIZE), db)

    def test_the_builders_map_comes_out_as_bytes(self):
        # assemble gives a bytearray, and the checks after this look the country record's names up as they stand
        db, _logical = self.disc(carin.ZLIB)
        new = cb.unlink_traffic(bytearray(db), self.SIZE)
        self.assertEqual((type(new), new), (bytes, cb.unlink_traffic(db, self.SIZE)))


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


class CrowdedCell(unittest.TestCase):
    def test_thinning_keeps_named_streets_and_the_lanes_that_lead_to_them(self):
        # a full grid cell loses unnamed streets, but not the one a named street depends on
        tags = lambda name: {"highway": "residential", "name": name}
        net = cn.Net()
        at = {n: net.add_node(*P(100 + 40 * n[0], 100 + 40 * n[1])) for n in [(i, j) for i in range(30) for j in range(4)]}
        for i in range(29):
            net.add_seg(at[i, 0], at[i + 1, 0], [], tags("high street"), 0)
        for i in range(30):
            net.add_seg(at[i, 0], at[i, 1], [], tags(""), 0)
        net.add_seg(at[7, 1], at[7, 2], [], tags("hidden court"), 0)
        net.finish()
        kept = carin_connect.thin_unnamed(net, set(range(29, 59)))
        self.assertEqual(kept, {29 + 7})
        self.assertEqual([s for s in range(net.n_segs) if net.group[s] == cn.LANE_GROUP],
                         [s for s in range(29, 59) if s != 29 + 7])


class PlaceSearch(unittest.TestCase):
    def test_a_place_name_has_no_full_stop(self):
        # none on the original has one
        ring = [(14470000, -3780000), (14490000, -3780000), (14490000, -3750000), (14470000, -3750000)]
        box = lambda name, level: osm_names.Area(level, name, None, [(ring, [])], level)
        labels = cb.make_labels(tiny_net(), [box("No. 4 Branch", 9), box("Queensland", 4)])
        self.assertEqual(labels.point(14480000, -3767000), ("no 4 branch", "queensland"))

    def test_a_street_and_suburb_in_two_states_say_which(self):
        # none of the 526,724 entries of the original's nationwide list is there twice
        streets = {("arcadia road", "arcadia", "victoria"): ["v"], ("arcadia road", "arcadia", "new south wales"): ["n"],
                   ("arcadia road", "yea", "victoria"): ["y"], ("abbey road", "", ""): ["a"]}
        self.assertEqual(cs.nationwide(streets), [
            ("abbey road", 2, "", ["a"]), ("arcadia road, arcadia", 2, "new south wales", ["n"]),
            ("arcadia road, arcadia", 2, "victoria", ["v"]), ("arcadia road, yea", 2, "", ["y"])])

    def test_place_index_stays_in_one_unit(self):
        # genuine discs keep it whole however big it gets: 93 entries in 2004, 836 in 2012
        names = sorted(a + b + c for a in "abcdefghij" for b in "abcdefghij" for c in "abcdefgh" for _ in range(9))
        writer = cs.TrieWriter(0x0D, "t0d")
        writer.add(cs.make_trie(names, 0, len(names), max_leaf=10), lambda run: (("t0c", 0), run[0], run[1] - run[0]))
        self.assertEqual(len(writer.units), 1)
        self.assertGreater(len(writer.units[0].entries), 836)

    def test_places_that_start_alike_still_fit_in_their_units(self):
        # the later layouts have longer place records: 300 places on one letter outgrew a unit
        links = [(category, (("t11", 0), 0, 1), []) for category in range(7)]
        recs = [(f"mount {a}{b}", 0x0002, "western australia", (("t0f", 0), 0, 1, None, 0, links))
                for a in "abcdefghijklmnopqrstuvwxyz"[:20] for b in "abcdefghijklmno"]
        for layout in (carin_layout.ORIGINAL, LATER, dataclasses.replace(LATER, suburbs_listed=True)):
            units, _trie, _target = cs.pack_places(recs, layout)
            self.assertEqual(sum(len(u.recs) for u in units), 300)
            self.assertLessEqual(max(u.size_bytes() for u in units), cb.MAX_LOGICAL)


class OverflowOrder(unittest.TestCase):
    def test_only_the_street_level_runs_past_the_licensing_block(self):
        self.assertEqual(cb.OVERFLOW_ORDER[-2:], (0x04, 0x00))
        self.assertEqual(sorted(map(str, cb.OVERFLOW_ORDER)), sorted(map(str, cb.DISC_ORDER)))

    def test_streets_and_their_numbers_go_nearest_first_and_everything_else_stays_ahead(self):
        def unit(table, lon, lat):
            tile = 6, (*carin.from_lonlat(lon, lat), 98304, 98304)
            return types.SimpleNamespace(table=table, key=cw.house_number_key(tile) if table == 0x04 else tile)
        perth, sydney, geelong = (115.86, -31.95), (151.21, -33.87), (144.36, -38.15)
        search, coarse = types.SimpleNamespace(table=0x0E, key=("street", 1)), unit(0x01, *geelong)
        units = [unit(0x00, *perth), unit(0x04, *sydney), unit(0x00, *geelong), coarse, unit(0x00, *sydney),
                 unit(0x04, *geelong), search]
        order = sorted(units, key=cb.nearest_first((144.96, -37.81)))
        self.assertEqual(order, [search, coarse, units[5], units[2], units[1], units[4], units[0]])


class NationwideList(unittest.TestCase):
    """Airports, which the country record lists for the whole country, and what a place's record says."""

    def test_a_place_in_a_list_names_its_suburb_only_when_the_town_is_another(self):
        # the original never gives the same name twice: 140,224 records
        unit = carin_poi.PoiUnit(("poi", 0))
        for place, city in (("moe", "moe"), ("melbourne cbd", "melbourne")):
            unit.pois.append(carin_poi.Poi(cat=0x16, name="cafe", place=place, city=city, state="victoria", x=1, y=2,
                                           link=("tile", 40), side=0))
        raw = unit.logical(lambda key: 0x5501, bytes(8))
        word = lambda at: raw[at:raw.index(b"\0", at)] if at else b""
        first, count = struct.unpack_from(">HH", raw, 8)
        records = [struct.unpack_from(">HHHH", raw, first + 8 * k) for k in range(count)]
        self.assertEqual([word(suburb) for _name, _flags, suburb, _details in records], [b"", b"melbourne cbd"])
        towns = [struct.unpack_from(">H", raw, details + 16)[0] for *_name, details in records]
        self.assertEqual([word(town) for town in towns], [b"moe", b"melbourne"])

    X, Y = 14480000, -3767000
    Points = Network.Points

    def airports(self, terminals, pois=None):
        """Melbourne Airport: the only road is 1.7 km from the middle of its grounds."""
        net = cn.build_net([Network.way(self, 1, (1, 1700, 0), (2, 1700, 500), highway="trunk", name="terminal drive")])
        pois = pois or [(26, self.X, self.Y, {"name": "Melbourne Airport"})]
        found, dropped = carin_poi.select(pois, net, lambda s: True, lambda x, y: ("", ""), None,
                                          airports=({"melbourne airport"}, terminals))
        return [(p.name, p.x, p.terminal) for p in found], dropped

    def test_every_place_has_a_town(self):
        # one outside every suburb is in its state, as every one of the original's 137,196 has a town
        net = cn.build_net([Network.way(self, 1, (1, 0, 0), (2, 0, 500), name="cotter road")])
        cafe = [(iq, self.X, self.Y, {"name": "Cafe"}) for iq in carin_poi.CATEGORY]
        for place, town in ((("", "victoria"), "victoria"), (("yea", "victoria"), "yea")):
            found, _dropped = carin_poi.select(cafe, net, lambda s: True, lambda x, y: place, None)
            self.assertGreater(len(found), 1)
            self.assertEqual({p.city for p in found}, {town})

    def test_a_major_airport_is_at_its_largest_terminal(self):
        x, _y = cn.to_carin(self.X + 1650, self.Y + 100)
        small, large = (self.X + 1690, self.Y + 400, 10), (self.X + 1650, self.Y + 100, 90)
        elsewhere = (self.X + 90000, self.Y, 900)
        found, _dropped = self.airports([small, large, elsewhere])
        self.assertEqual(found, [("melbourne airport", x, 90)])

    def test_an_airport_mapped_twice_is_listed_once(self):
        twice = [(26, self.X + k, self.Y, {"name": "Melbourne Airport"}) for k in (0, 800)]
        self.assertEqual(len(self.airports([(self.X + 1650, self.Y, 90)], twice)[0]), 1)

    def test_an_airport_terminal_set_back_from_the_road(self):
        # car parks and ramps: the factory ties a place to a road up to about 600 m away
        self.assertEqual(len(self.airports([(self.X + 1200, self.Y, 90)])[0]), 1)
        self.assertEqual(len(self.airports([(self.X + 900, self.Y, 90)])[0]), 0)

    def test_a_major_airport_with_no_mapped_terminal(self):
        # Moorabbin: kept where OSM has it, but not one of the country's main airports
        field = [(26, self.X + 1300, self.Y, {"name": "Melbourne Airport"})]
        x, _y = cn.to_carin(self.X + 1300, self.Y)
        self.assertEqual(self.airports([], field)[0], [("melbourne airport", x, 0)])

    def test_an_airstrip_stays_where_it_is(self):
        strip = [(26, self.X + 1690, self.Y, {"name": "Tooradin Airstrip"})]
        x, _y = cn.to_carin(self.X + 1690, self.Y)
        self.assertEqual(self.airports([(self.X + 1650, self.Y, 90)], strip)[0], [("tooradin airstrip", x, 0)])

LATER = dataclasses.replace(carin_layout.ORIGINAL, header=0x30, place_size=24, country_size=56, street_size=8, numbers_apart=True)


class LaterLayout(unittest.TestCase):
    """Search units as V12, V14 and V19 have them (doc 40)."""
    ROAD, OTHER = ((5, 6), "tile", 1000, 2, (2, 8, 1, 7)), ((7, 8), "far tile", 2000, 1, cs.carin_numbers.NO_RANGE)

    def streets(self, layout, *runs):
        unit = cs.RecordUnit(("t0e", 0), 0x0E, layout)
        unit.next = ("t0e", 1)
        offsets = [unit.add((f"street {k}", 2, "", list(r))) for k, r in enumerate(runs)]
        self.assertEqual(offsets, [layout.header + 8 * k for k in range(len(runs))])
        return unit

    def test_later_headers_are_longer_and_the_chain_is_at_their_end(self):
        raw = self.streets(LATER, [self.ROAD])
        cs.number_units([raw])
        raw = raw.logical(lambda key: 0x77_01 if key == ("t0e", 1) else 0x55_01, bytes(8))
        self.assertEqual(struct.unpack_from(">HHHH", raw, 8), (0x30, 1, 0x38, 1))
        self.assertEqual(struct.unpack_from(">II", raw, 0x28), (0x7701, 0))

    def test_2005_street_records_have_a_spare_word(self):
        layout = dataclasses.replace(LATER, street_size=6, numbers_apart=False)
        raw = self.streets(layout, [self.ROAD], [self.OTHER]).logical(lambda key: 0x5501, bytes(8))
        s1, _n, s2, runs = struct.unpack_from(">4H", raw, 12)
        self.assertEqual((s2 - s1, runs), (12, 2))
        self.assertEqual([struct.unpack_from(">HBBH", raw, s1 + 6 * k) for k in range(2)], [(s2, 1, 1, 0), (s2 + 24, 1, 0, 0)])
        self.assertEqual(struct.unpack_from(">iiHHHHIHH", raw, s2), (5, 6, 2, 8, 1, 7, 0x5501, 1000, 2))

    def test_the_runs_start_on_a_word_after_an_odd_number_of_2005_streets(self):
        # the unit's processor stops on a longword that isn't: half the 2005 disc's house numbers did that
        layout = dataclasses.replace(LATER, street_size=6, numbers_apart=False)
        unit = self.streets(layout, [self.ROAD], [self.OTHER], [self.ROAD])
        raw = unit.logical(lambda key: 0x5501, bytes(8))
        s1, _n, s2, _runs = struct.unpack_from(">4H", raw, 12)
        self.assertEqual((s2 - s1, s2 % 4), (20, 0))
        self.assertEqual([struct.unpack_from(">H", raw, s1 + 6 * k)[0] for k in range(3)], [s2, s2 + 24, s2 + 48])
        self.assertEqual(struct.unpack_from(">ii", raw, s2 + 48), (5, 6))
        self.assertEqual(len(raw), unit.size_bytes())

    def test_from_2007_the_runs_are_in_their_own_table(self):
        unit = self.streets(LATER, [self.ROAD, self.OTHER], [self.OTHER])
        table, = cs.number_units([unit])
        raw = unit.logical(lambda key: {("t29", 0): 0x9901}.get(key, 0), bytes(8))
        s1, s6 = struct.unpack_from(">H", raw, 12)[0], struct.unpack_from(">HH", raw, 0x20)
        self.assertEqual(s6, (s1 + 16, 1))
        self.assertEqual(struct.unpack_from(">I", raw, s6[0])[0], 0x9901)
        # where the first run is, its lowest bit saying the street has numbers; then how many
        self.assertEqual([struct.unpack_from(">4H", raw, s1 + 8 * k) for k in range(2)],
                         [(s6[0], 0x14 | 1, 2, 0), (s6[0], 0x34, 1, 0)])
        raw = table.logical(lambda key: 0x5501, bytes(8))
        self.assertEqual(struct.unpack_from(">HHII", raw, 8), (0x14, 3, 0, 0))
        self.assertEqual(struct.unpack_from(">4HIHH", raw, 0x14), (2, 8, 1, 7, 0x5501, 1000, 2))
        self.assertEqual(len(raw), table.size_bytes())

    def test_a_street_can_run_on_into_the_next_unit_of_numbers(self):
        most = cs.NumberUnit.MOST_RUNS
        unit = self.streets(LATER, [self.ROAD] * (most - 1), [self.ROAD] * 3, [self.OTHER])
        first, second = cs.number_units([unit])
        self.assertEqual((len(first.runs), len(second.runs), first.next, second.prev), (most, 3, second.key, first.key))
        self.assertEqual([(u.key, offset, count) for u, offset, count in unit.ranges],
                         [(first.key, 0x14, most - 1), (first.key, 0x14 + 16 * (most - 1), 3), (second.key, 0x14 + 32, 1)])
        # a street starting where the first unit is full starts in the second, not past the end
        unit = self.streets(LATER, [self.ROAD] * most, [self.OTHER])
        _first, second = cs.number_units([unit])
        self.assertEqual(unit.ranges[1][:2], (second, 0x14))

    def test_place_records_have_a_spare_word_pair(self):
        unit = cs.RecordUnit(("t0c", 0), 0x0C, LATER)
        for name in ("aville", "bville"):
            unit.add((name, 2, "victoria", ("streets", 12, 3, "tile", 900, [])))
        raw = unit.logical(lambda key: 0x5501, bytes(8))
        s1 = struct.unpack_from(">H", raw, 12)[0]
        self.assertEqual([struct.unpack_from(">IHHHHIHHI", raw, s1 + 24 * k) for k in range(2)],
                         [(0x5501, 12, 3, 0, 0, 0x5501, 900, 0, 0)] * 2)
        self.assertEqual(raw[s1 + 48:], b"aville\0victoria\0bville\0")         # V12 lists no suburbs
        self.assertEqual(len(raw), unit.size_bytes())

    def test_a_place_says_which_suburbs_its_streets_are_in(self):
        """Or the unit greys out Road once the place is chosen (V14 and V19). Ours are all in number 0."""
        listed = dataclasses.replace(LATER, suburbs_listed=True)
        unit = cs.RecordUnit(("t0c", 0), 0x0C, listed)
        links = [(0x0C, (("t11", 0), 12, 1), [("bp", (("t11", 0), 24, 1))])]
        for name in ("aville", "bville"):
            unit.add((name, 2, "victoria", ("streets", 12, 3, "tile", 900, links)))
        raw = unit.logical(lambda key: 0x5501, bytes(8))
        s0, count, s1 = struct.unpack_from(">HHH", raw, 8)
        (brands, brand_count), (lists, size) = struct.unpack_from(">HH", raw, 0x1C), struct.unpack_from(">HH", raw, 0x24)
        self.assertEqual((lists, size), (brands + 12 * brand_count, 4))
        where = [struct.unpack_from(">HH", raw, s1 + 24 * k + 20) for k in range(count)]
        self.assertEqual(where, [(lists, 2), (lists + 2, 2)])
        self.assertEqual(raw[lists:lists + size], b"\1\0\1\0")            # one number each: 0
        names = [struct.unpack_from(">H", raw, s0 + 8 * k)[0] for k in range(count)]
        self.assertEqual([raw[at:raw.index(b"\0", at)] for at in names], [b"aville", b"bville"])
        self.assertEqual(names[0], lists + size)
        self.assertEqual(len(raw), unit.size_bytes())

    def test_grid_units_hold_what_the_root_says(self):
        # V19's have 64 pages, the others' 48
        grids, _cells = cb.make_grid(6, 0x180000, [], 64)
        self.assertEqual({len(g.keys) for g in grids[:-1]}, {8188})

    def test_the_root_says_how_many_pages_a_grid_unit_has(self):
        factory = cb.Factory.__new__(cb.Factory)
        for address, pages in ((0x123440, 64), (0x123430, 48), (0x123405, 48)):     # V19, the others, a single short unit
            factory.layer = lambda i: (address, 0, 0)
            self.assertEqual(factory.grid_pages(0), pages)

    def test_a_disc_is_read_in_its_own_world(self):
        """Not in the one a build has switched to: the finished disc is checked by a process that hasn't."""
        factory = cb.Factory.__new__(cb.Factory)
        for west in (0x23C31000, 0x2A518800):       # V19's and the 2004 disc's
            factory.layout = types.SimpleNamespace(world=(west, 0, 0x28000000))
            self.assertEqual(factory.square_of(160, 0x8000), (round(190 / 1.8e-7) - west) // 0x8000)

    def test_tiles_are_halves_of_the_grid_cell(self):
        self.assertEqual([cb.biggest_tile(cell, 0x300000) for cell in (0x140000, 0x300000, 0xA00000, 0x1800000)],
                         [0x140000, 0x300000, 0x280000, 0x300000])

    def test_another_discs_world(self):
        before = cn.OX, cn.OY, cn.WORLD
        self.addCleanup(cn.use_world, before, 0x180000)
        cn.use_world((0x23C31000, 0xEB94E000 - (1 << 32), 0x28000000), 0x140000)
        x, y = cn.to_carin(14500000, -3780000)
        self.assertEqual(((x - 0x23C31000) % 64, (y - (0xEB94E000 - (1 << 32))) % 64), (0, 0))
        self.assertLess(abs(x * 1.8e-7 - 30 - 145), 2e-5)
        self.assertEqual(cn.EDGE_GRID, 0x5000)
        self.assertLess(cn.WORLD_5[0], 9700000)            # further west than the 2004 disc's


class DiscOrder(unittest.TestCase):
    def test_tables_follow_the_factory_order(self):
        def unit(table, layer=None):
            u = type("U", (), {})()
            u.table, u.key = table, ("cell", layer, 0) if layer else ("x", table)
            return u
        mixed = [unit(0x01), unit(0x09, 6), unit(0x00), unit(0x0E), unit(0x06), unit(0x10), unit(0x09, "poi"),
                 unit(0x0D), unit(0x03), unit(0x09, 1), unit(0x0F), unit(0x02), unit(0x0C), unit(0x11), unit(0x09, 3)]
        order = [(u.table, u.key[1]) if u.table == 9 else u.table for u in sorted(mixed, key=cb.disc_order)]
        self.assertEqual(order, [0x0D, 0x0C, 0x0F, 0x0E, 0x11, 0x10, (9, "poi"), 0x06, (9, 6), 0x00,
                                 (9, 3), 0x03, 0x02, (9, 1), 0x01])


class Iso(unittest.TestCase):
    def test_relocate(self):
        db = test_carin.sample_db()
        img = test_carin.iso_with([(b"carindb", db), (b"DAYTON", b"\x00\x2a" + bytes(40))])
        bigger = db + bytes(5 * 2048)
        out = carin_iso.replace_db(img, bigger)
        files = {f.path: out[f.lba * 2048:f.lba * 2048 + f.size] for f in carin.iso_files(out)}
        self.assertEqual(files["/carindb"], bigger)
        self.assertEqual(files["/DAYTON"], b"\x00\x2a" + bytes(40))

    def test_a_map_that_grows_takes_every_pointer_along(self):
        db, S = test_carin.sample_db(), 2048
        img = bytearray(test_carin.iso_with([(b"carindb", db), (b"TPD", bytes(40))]))
        moved = next(f.lba for f in carin.iso_files(bytes(img)) if f.path == "/TPD")
        table = lambda order: b"".join(struct.pack(f"{order}BBIH", len(name), 0, lba, 1) + name + bytes(len(name) & 1)
                                       for name, lba in ((b"\0", 21), (b"TPD", moved)))
        for sector, order in ((18, "<"), (19, ">")):
            img[sector * S:sector * S + len(table(order))] = table(order)
        carin_iso._both32(img, 16 * S + 80, len(img) // S)
        carin_iso._both32(img, 16 * S + 132, len(table("<")))
        struct.pack_into("<I", img, 16 * S + 140, 18)
        struct.pack_into(">I", img, 16 * S + 148, 19)
        img[17 * S:18 * S] = img[16 * S:17 * S]                     # the second copy of the descriptor
        out = carin_iso.replace_db(bytes(img), db + bytes(5 * S))
        moved += 5
        self.assertEqual(next(f.lba for f in carin.iso_files(out) if f.path == "/TPD"), moved)
        for sector, order in ((18, "<"), (19, ">")):
            self.assertEqual(out[sector * S:sector * S + len(table(order))], table(order))
        for descriptor in (16, 17):
            self.assertEqual(struct.unpack_from("<I", out, descriptor * S + 80)[0], len(out) // S)

    def test_a_packed_map_is_packed_again(self):
        db = test_carin.sample_db()
        img = test_carin.iso_with([(b"carindb", carin.pack_db(db)), (b"DAYTON", b"\x00\x2a" + bytes(40))])
        for new in (db, db[:-1] + b"\x01", db + bytes(range(256)) * 400):
            out = carin_iso.replace_db(img, new)
            files = {f.path: out[f.lba * 2048:f.lba * 2048 + f.size] for f in carin.iso_files(out)}
            self.assertEqual(files["/carindb"][:4], carin.PACKED_DB_MARK)
            self.assertEqual(carin.read_db(out)[1], new)
            self.assertEqual(files["/DAYTON"], b"\x00\x2a" + bytes(40))

    def test_a_map_that_packs_smaller_moves_no_other_file(self):
        """A unit that still has the last disc's directory in memory finds every file of this one."""
        db = test_carin.sample_db() + bytes(range(256)) * 400
        img = bytearray(test_carin.iso_with([(b"carindb", carin.pack_db(db + os.urandom(40000))), (b"DAYTON", b"\x00\x2a" + bytes(40))]))
        carin_iso._both32(img, 16 * 2048 + 80, len(img) // 2048)      # the volume's size
        img = bytes(img)
        out = carin_iso.replace_db(img, db)
        before, after = ({f.path: (f.lba, f.size) for f in carin.iso_files(i)} for i in (img, out))
        self.assertLess(after["/carindb"][1], before["/carindb"][1])
        self.assertEqual((after["/DAYTON"], len(out)), (before["/DAYTON"], len(img)))
        self.assertEqual(carin.read_db(out)[1], db)
        lba, size = after["/carindb"]
        self.assertEqual(out[lba * 2048 + size:after["/DAYTON"][0] * 2048].strip(b"\0"), b"")

    def disc(self, text=b"CD-ID  11175\rDB-CA-REL  27\rBSW-CA-REL 10\r\n"):
        return test_carin.iso_with([(b"BIBLIOGR", text), (b"DAYTON", b"CD-ID  11175"), (b"carindb", test_carin.sample_db())])

    def test_a_rebuilt_disc_keeps_the_originals_number(self):
        # in the car the same map loaded with the original's number and was refused with another (doc 37)
        for text in (b"CD-ID  11175\rDB-CA-REL  27\rBSW-CA-REL 10\r\n", b"CD-ID  12345\rDB-CA-REL  27\r"):
            for db in (test_carin.sample_db()[:-1] + b"\x01", test_carin.sample_db() + bytes(5 * 2048)):
                out = carin_iso.replace_db(self.disc(text), db)
                files = {f.path: out[f.lba * 2048:f.lba * 2048 + f.size] for f in carin.iso_files(out)}
                self.assertEqual(files["/BIBLIOGR"], text)
                self.assertEqual(files["/carindb"], db)


if __name__ == "__main__":
    unittest.main()

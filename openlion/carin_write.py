"""Build CARiN road tiles (tables 0x00-0x03) and house-number units (0x04) from a
carin_net network. See docs/vz/29_vz_map_disc.md and carin_tile.py for the layout.

Units refer to each other by address (offset >> 8 | pages), which is only known once
everything is laid out, so tiles are built as TileRec objects and turned into bytes by
TileRec.logical(addr), where addr(key) gives the final address of any unit.
"""
import collections
import math
import struct
from fractions import Fraction

from . import carin_net as cn
from . import carin_numbers
from . import carin_tile as ct
from .carin_lines import pack, unpack
from .graph import shared

LEVELS = (
    # num, table, max group, max tile size, min tile size, detail, weight budget (bytes,
    # estimated as in carin_net.make_tiles; the factory's largest tiles: 22 KB overview,
    # 24 KB street level; nothing written may pass 32 KB)
    # each finer level adds one group, as on the factory: level 1 groups 0-1, level 2
    # 0-2, level 3 0-3 (doc 32); a road keeps its group on every level it is on
    (1, 0x01, 1, 0x300000, 0x60000, False, 22000),
    (2, 0x02, 2, 0x300000, 0x30000, False, 20000),
    (3, 0x03, 3, 0x300000, 0x18000, False, 21000),
    (6, 0x00, 4, 0x180000, 0x0C000, True, 23000),
)
COARSER = {6: (3, 2, 1), 3: (2, 1), 2: (1,), 1: ()}
OVERVIEW_CONST = 0x0020C49B
COUNTRY = "australia"
NO_ENTRIES = 4             # in a street record, where the address of its name entries would be


def level_of_group(g):
    """Coarsest level a road of this group appears on."""
    return 1 if g <= 1 else 2 if g <= 2 else 3 if g <= 3 else 6


MAX_GROUP = {1: 1, 2: 2, 3: 3, 6: 4}
# node flags, bits 14-15: the coarsest level the node reaches (doc 32)
LEVEL_CODE = {1: 0x0000, 2: 0x4000, 3: 0x8000, 6: 0xC000}
HAS_NUMBERS = 0x01         # road attributes +0x1C: the road has house numbers (all 1,057,700 on the factory)
MOTORWAY = 0x04            # ... the road is a motorway, form 0 (all 8,140 on the factory, no other road)
# node flags, bits 8-11: what kind of junction it is on the street level (doc 42)
JUNCTION, ROAD_END, FORK, GOES_ON = 0x0000, 0x0100, 0x0200, 0x0500
DIVIDED = 0x4                   # road forms
SLIP_ROADS = {0x1, 0x2, 0x3, 0x8, 0x9, 0xA}
HALVES_APART = 75 * 256 // 360  # the halves of a divided road leave its end less than 75 degrees apart
EDGE_NODE_FLAGS = 0x2500  # tile-edge node where one road is cut in two (98% of the factory's)


def bearing(pts):
    """The way a road leaves pts[0], clockwise from north in 1/256 turns, rounded down."""
    x, y = pts[0]
    qx, qy = next((q for q in pts[1:] if q != pts[0]), pts[-1])
    east = (qx - x) * math.cos(math.radians(y * cn.UNIT_DEGREES))
    return int(math.degrees(math.atan2(east, qy - y)) % 360 * 256 / 360) & 0xFF


def junction_kind(roads, arms=()):
    """The node flag for a junction of so many roads. arms, when there are three: (class, end, bearing)
    of each, the end being 0 if the road starts here and 1 if it ends here. Three roads are no junction to a
    driver where a divided road becomes a two-way one: marked so at 9,811 of 9,926 on the genuine discs. All 64
    of their slip roads that split into two are marked as forks."""
    if roads != 3 or len(arms) != 3:
        return {1: ROAD_END, 2: GOES_ON}.get(roads, JUNCTION)
    coming, going = [], []
    for road, end, heading in arms:
        one_way = road & 0x30
        if one_way:
            (coming if (one_way == 0x10) == end else going).append((road & 0xF, heading))
    if len(coming) == len(going) == 1:
        (form, a), (other, b) = coming[0], going[0]
        if form == other == DIVIDED and abs((a - b + 128) % 256 - 128) < HALVES_APART:
            return GOES_ON
    elif len(coming) == 1 and len(going) == 2 and {form for form, _heading in coming + going} <= SLIP_ROADS:
        return FORK
    return JUNCTION


def length_metres(pts):
    return min(0xFFFF, max(1, round(cn.line_metres(pts))))


def in_level(g, lv):
    return g <= MAX_GROUP[lv]


class Piece:
    """A road inside one tile. A zoomed-out one is made of `street` pieces: its length is the sum
    of theirs and its bearings are theirs, whatever its simplified shape. A unit goes from one
    level to the next by those numbers, and on the factory they are the same (doc 38)."""
    __slots__ = ("seg", "line", "ka", "kb", "flip", "length", "bearing_a", "bearing_b", "index")

    def __init__(self, seg, pts, ka, kb, street=()):
        self.seg, self.pts, self.ka, self.kb, self.flip = seg, pts, ka, kb, False
        if street:
            self.length = min(0xFFFF, sum(p.length for p in street))
            self.bearing_a, self.bearing_b = street[0].bearing_a, street[-1].bearing_b
        else:
            self.length = length_metres(pts)
            self.bearing_a, self.bearing_b = bearing(pts), bearing(pts[::-1])

    @property
    def pts(self):
        return unpack(self.line)

    @pts.setter
    def pts(self, points):
        self.line = pack(points)

    def orient(self):
        """Every factory road runs west to east (A before B by x, then y): reverse the piece
        if it doesn't. A reversed one-way road swaps its direction bits when written."""
        pts = self.pts
        if pts[-1] < pts[0]:
            self.pts = pts[::-1]
            self.ka, self.kb = self.kb, self.ka
            self.bearing_a, self.bearing_b = self.bearing_b, self.bearing_a
            self.flip = True

    def cls(self, net):
        c = net.cls[self.seg]
        if self.flip and c & 0x30 in (0x10, 0x20):
            c ^= 0x30
        return c


class TileRec:
    def __init__(self, level, rect):
        self.level, self.rect = level, rect          # rect = (x0, y0, w, h)
        self.pieces = []
        self.members = {}         # chain head seg -> the network roads it is made of, if more than itself
        self.bans = []            # (piece, node key it is left by, banned piece, its tile record)
        self.bnodes = {}          # key -> (x, y, partner tile rect, partner key, group)
        self.key = (level.num, rect)
        self.children = []        # finer-level tile keys (overview)
        self.parent = None
        self.numbers = None       # detail: a house-number record per road (carin_numbers)
        self.head_words = (0, 0, 0)   # detail: header 0x60, 0x64, 0x68 (set by the builder)
        self.compass = (0, 0)         # detail: header 0x6C and 0x6E, compass correction (same)
        self.finest_child = None  # overview: smallest finer-level tile under this one
        self._layout = None

    @property
    def numbers(self):
        return self._numbers and list(struct.iter_unpack(carin_numbers.ROW, self._numbers))

    @numbers.setter
    def numbers(self, rows):
        self._numbers = rows and b"".join(struct.pack(carin_numbers.ROW, *row) for row in rows)

    def arms(self, net, node):
        """(class, end, bearing) of each road at a node, for junction_kind."""
        return [(self.pieces[i].cls(net), end, self.pieces[i].bearing_b if end else self.pieces[i].bearing_a)
                for i, end in self.inc[node]]

    def find_places(self, labels):
        """(the places in this street tile, {road: its (place, state)}). Every road has a place,
        named or not, as on all four genuine discs: without one the unit takes it for a road in
        another country (docs/vz/41). A road outside every suburb takes the nearest road's, and so
        does one whose suburb is over the limit: the factory's 2004 disc never has more than 10
        places in a tile, so the busiest stay."""
        own = {p.seg: labels(p.seg) for p in self.pieces}
        busy = collections.Counter(own[p.seg] for p in self.pieces if own[p.seg][0])
        kept = set(sorted(busy, key=lambda pk: -busy[pk])[:cn.PLACE_CAP])
        middle = {p.seg: pts[len(pts) // 2] for p in self.pieces for pts in (p.pts,)}
        inside = [s for s in own if own[s] in kept]
        states = collections.Counter(state for _place, state in own.values() if state)
        state = max(states, key=states.get, default=COUNTRY)
        place_of = {}
        for s, pk in own.items():
            if pk in kept:
                place_of[s] = pk
            elif inside:
                place_of[s] = own[min(inside, key=lambda other: math.dist(middle[s], middle[other]))]
            else:
                place_of[s] = (state, state)
        return sorted(set(place_of.values()), key=lambda pk: (pk[0], pk[1] or COUNTRY)), place_of

    # -- build the static part once (everything but addresses) ---------------------
    def prepare(self, net, labels, node_levels):
        lv = self.level
        detail = lv.detail
        x0, y0, w, h = self.rect
        rel = lambda p: ((p[0] - x0) // cn.Q, (p[1] - y0) // cn.Q)
        # names (detail only)
        self.str_pool = {}
        entries = []           # (string, flags)

        def sref(s):
            if s not in self.str_pool:
                self.str_pool[s] = None
            return s

        street_of = {}
        if detail:
            self.places, place_of = self.find_places(labels)
            for p in self.pieces:
                s = p.seg
                nm, refs = net.name[s], net.refs[s]
                street_of[s] = nm, refs, place_of[s], bool(nm and refs and not net.urban[s])
            # in order of the name shown, nameless ones first (every factory tile, docs/vz/42)
            shown = lambda sk: sk[1][0] if sk[1] and (sk[3] or not sk[0]) else sk[0] or ""
            self.streets = sorted(dict.fromkeys(street_of.values()), key=shown)
            index = {sk: i for i, sk in enumerate(self.streets)}
            street_of = {s: index[sk] for s, sk in street_of.items()}
        # order roads: by group, then street record, then segment
        grp = lambda p: net.group[p.seg]
        for p in self.pieces:
            p.orient()
        self.pieces.sort(key=lambda p: (grp(p), street_of.get(p.seg, 0), p.seg))
        self.street_of = street_of
        for i, p in enumerate(self.pieces):
            p.index = i
        # nodes
        inc = collections.defaultdict(list)            # node key -> [(road idx, end)]
        for i, p in enumerate(self.pieces):
            inc[p.ka].append(shared((i, 0)))
            inc[p.kb].append(shared((i, 1)))
        # each node's roads by their stored bearing, smallest first (factory: 99.998% of nodes)
        by_bearing = lambda ie: (self.pieces[ie[0]].bearing_b if ie[1] else self.pieces[ie[0]].bearing_a, ie)
        inc = {k: tuple(sorted(ends, key=by_bearing)) for k, ends in inc.items()}
        one = {k: k for k in inc}               # each node's key kept once, not once per road
        for p in self.pieces:
            p.ka, p.kb = one[p.ka], one[p.kb]
        real = [k for k in inc if k[0] == "n"]
        bnd = [k for k in inc if k[0] == "b"]
        ming = {k: min(grp(self.pieces[i]) for i, _e in inc[k]) for k in inc}
        npos = {k: (self.pieces[inc[k][0][0]].pts[0] if inc[k][0][1] == 0 else self.pieces[inc[k][0][0]].pts[-1])
                for k in inc}
        self.npos = npos
        # inner nodes: by group, then x, then y (factory: every tile)
        real.sort(key=lambda k: (ming[k], npos[k]))
        # edge junctions: by the road cut there, then which of its cuts it is, so that two tiles
        # list the junctions they share in the same order (every factory tile, docs/vz/42)
        bnd.sort(key=lambda k: k[1:])
        self.real, self.bnd, self.inc, self.ming = real, bnd, inc, ming
        self.node_levels = node_levels
        self.rel = rel
        # shapes, in road order
        self.n7 = sum(len(p.pts) - 2 for p in self.pieces)
        # name strings / entries
        if detail:
            self.entries = [(COUNTRY, 0x200)]
            self.place_entry = {}
            for pk in self.places:
                self.place_entry[pk] = len(self.entries)
                self.entries.append((pk[0], 0x200))
            self.street_entry = {}
            for sk in self.streets:
                nm, refs, _pk, number_first = sk
                self.street_entry[sk] = len(self.entries)
                if number_first:
                    # a road with both leads with the name in town and the number outside, on
                    # 22,920 of the factory's 23,394 (doc 39). The unit shows the first one
                    self.entries.append((refs[0], 0x10))
                    self.entries += [(r, 0x11) for r in refs[1:]]
                    self.entries.append((nm, 0x20A))
                elif nm:
                    self.entries.append((nm, 0x208))
                    self.entries += [(r, 0x11) for r in refs]
                elif refs:
                    self.entries.append((refs[0], 0x10))
                    self.entries += [(r, 0x11) for r in refs[1:]]
            self.state_entry = {}
            for pk in self.places:
                self.state_entry[pk] = len(self.entries)
                self.entries.append((pk[1] or COUNTRY, 0x200))
            strings, soff = bytearray(), {}
            for s, _f in self.entries:
                if s not in soff:
                    soff[s] = len(strings)
                    strings += s.encode("ascii", "replace")[:250] + b"\0"
            self.strings, self.soff = bytes(strings), soff
        # neighbours in the order the edge junctions name them (docs/vz/42), children are set by the caller
        self.neigh = list(dict.fromkeys(self.bnodes[k][2] for k in bnd))
        t = ct.Tile(detail, (x0, y0, x0 + w, y0 + h), bytes(32))
        t.s0 = [bytes(10)] * (3 if detail else 2)
        t.s1 = [bytes(10)] * ((len(self.places) + 2) if detail else 2)
        t.s2 = [bytes(10)] * ((len(self.streets) + 2) if detail else 2)
        t.s3 = bytes(32)
        t.nroads = len(self.pieces)
        t.roads = bytes(ct.road_size(detail) * (t.nroads + 1))
        t.n5, t.s5 = len(real), bytes(8 * len(real))
        t.n6, t.s6 = len(bnd), bytes(16 * len(bnd))
        t.n7, t.s7 = self.n7, bytes(6 * self.n7)
        # child list = slot grid (x-major), slot = shortest finer side (header 0x5C)
        if self.children:
            v = self.finest_child
            self.slots = (w // v, h // v)
        else:
            self.slots = (0, 0)
        t.n8 = self.slots[0] * self.slots[1]
        t.s8 = bytes(4 * t.n8)
        t.n9, t.s9 = len(self.neigh), bytes(8 * len(self.neigh))
        t.n10, t.s10 = len(self.bans), bytes(8 * len(self.bans))
        t.names = [(0, 0)] * (len(self.entries) if detail else 0)
        t.strings = self.strings if detail else b""
        self.tile = t
        self.offs, self.end = ct.layout(t)
        self.size_bytes = self.end + len(t.strings)

    # -- serialise with final addresses ---------------------------------------------
    def logical(self, net, addr, unit_header):
        t, O = self.tile, self.offs
        detail = self.level.detail
        rs = ct.road_size(detail)
        x0, y0, w, h = self.rect
        rel = self.rel
        node_off = {}
        for i, k in enumerate(self.real):
            node_off[k] = O[5] + 8 * i
        for i, k in enumerate(self.bnd):
            node_off[k] = O[6] + 16 * i
        road_off = lambda i: O[4] + rs * i
        # next-road links round each node: a ring inside the tile, but a list ending with 0
        # at a tile-edge node (all 155,482 on the factory disc)
        nxt = {}
        for k, lst in self.inc.items():
            n = len(lst)
            if k in self.bnodes:
                for (i, e), (ni, _ne) in zip(lst, lst[1:]):
                    nxt[(i, e)] = road_off(ni)
                nxt[lst[-1]] = 0
                continue
            for j, (i, e) in enumerate(lst):
                step = 1
                # a road whose two ends meet at this node occupies two entries;
                # pointing one entry at the other would leave the list unclosed
                while step < n and lst[(j + step) % n][0] == i:
                    step += 1
                ni, ne = lst[(j + step) % n]
                nxt[(i, e)] = road_off(ni)
        # names
        if detail:
            eoff = lambda j: O[14] + 4 * j
            names_end = O[14] + 4 * len(self.entries)
            name_ptr = O[14]
            t.names = [(names_end + self.soff[s], f) for s, f in self.entries]
            s0r = lambda j: O[0] + 10 * j
            s1r = lambda j: O[1] + 10 * j
            s2r = lambda j: O[2] + 10 * j
            sval = lambda s: names_end + self.soff[s]
            first_place = eoff(1)
            first_street = eoff(1 + len(self.places))
            first_state = eoff(1 + len(self.places) + sum(
                (1 + len(sk[1])) if sk[0] else len(sk[1]) for sk in self.streets))
            t.s0 = [bytes(10),
                    struct.pack(">HHHHH", sval(COUNTRY), 0x000D, eoff(0), 0, 0),
                    struct.pack(">HHHHH", 0, 0, first_place, 0, 0)]
            pidx = {pk: j + 1 for j, pk in enumerate(self.places)}
            t.s1 = [struct.pack(">HHHHH", 0, 0, s0r(0), 0, 0)]
            for pk in self.places:
                t.s1.append(struct.pack(">HHHHH", sval(pk[0]), sval(pk[1] or COUNTRY), s0r(1),
                                        eoff(self.place_entry[pk]), eoff(self.state_entry[pk])))
            t.s1.append(struct.pack(">HHHHH", 0, 0, s0r(0), first_street, names_end))
            t.s2 = [struct.pack(">HHHHH", 0, 0, s1r(0), 0, 0)]
            # a tile where no road has a name or number has no entries to point at
            entry_at = lambda at: at if first_street != first_state else NO_ENTRIES
            for sk in self.streets:
                name, refs, place, _number_first = sk
                first = sval(self.entries[self.street_entry[sk]][0]) if name or refs else 0
                t.s2.append(struct.pack(">HHHHH", first, 0, s1r(pidx[place]),
                                        entry_at(eoff(self.street_entry[sk])), NO_ENTRIES))
            t.s2.append(struct.pack(">HHHHH", 0, 0, s1r(0), entry_at(first_state), NO_ENTRIES))
        else:
            name_ptr = self.end
        # banned turns, in the order of the roads they belong to; each road points at its first
        s10, ban_ptr = bytearray(), []
        bans_of = collections.defaultdict(list)
        for ban in self.bans:
            bans_of[ban[0].index].append(ban)
        for i in range(len(self.pieces) + 1):
            ban_ptr.append(O[10] + len(s10))
            for p, node, banned, where in bans_of[i]:
                s10 += struct.pack(">IHH", addr(where.key), where.offs[4] + rs * banned.index, node == p.kb)
        t.s10 = bytes(s10)
        # roads + shapes
        numbers = self.numbers
        roads = bytearray(rs * (len(self.pieces) + 1))
        s7 = bytearray(6 * self.n7)
        sp = 0
        for i, p in enumerate(self.pieces):
            s = p.seg
            g = net.group[s]
            kinds = {net.junction[m] for m in self.members.get(s, (s,))}
            flags = 0x20 | (g << 8) | (kinds.pop() if len(kinds) == 1 else 0)
            struct.pack_into(">HHHHHHHBBHHHHH", roads, rs * i,
                             node_off[p.ka], node_off[p.kb], O[7] + 6 * sp,
                             nxt[(i, 0)], nxt[(i, 1)], p.cls(net), p.length, p.bearing_a, p.bearing_b, flags,
                             ban_ptr[i], name_ptr, name_ptr, net.x24[s])
            if detail:
                st = self.street_of.get(s)
                srec = (O[2] + 10 * (st + 1)) if st is not None else O[2]
                attributes = 0x1080 if net.urban[s] else 0x1000
                if numbers and numbers[i] != carin_numbers.EMPTY:
                    attributes |= HAS_NUMBERS
                if p.cls(net) & 0xF == 0:
                    attributes |= MOTORWAY
                struct.pack_into(">HHH", roads, rs * i + 26, srec, attributes, name_ptr)
            for q in p.pts[1:-1]:
                struct.pack_into(">HHH", s7, 6 * sp, *rel(q), 0)
                sp += 1
        fence = rs * len(self.pieces)
        last_node = 0 if detail else node_off[self.pieces[-1].ka] if self.pieces else O[5]
        struct.pack_into(">HHH", roads, fence, last_node, 0, O[7] + 6 * sp)
        struct.pack_into(">HHH", roads, fence + 18, ban_ptr[-1], name_ptr, name_ptr)
        if detail:
            struct.pack_into(">H", roads, fence + 30, name_ptr)
        t.roads, t.s7 = bytes(roads), bytes(s7)
        # groups
        s3 = bytearray(32)
        for g in range(7):
            ri = next((i for i, p in enumerate(self.pieces) if net.group[p.seg] >= g), len(self.pieces))
            ni = next((j for j, k in enumerate(self.real) if self.ming[k] >= g), len(self.real))
            struct.pack_into(">HH", s3, 4 * g, road_off(ri), O[5] + 8 * ni)
        struct.pack_into(">HH", s3, 28, road_off(len(self.pieces)), O[5] + 8 * len(self.real))
        t.s3 = bytes(s3)
        # nodes
        lvnum = self.level.num

        def flags(k, edge):
            # bits 14-15: coarsest level with a node here; 0x1000: a real junction or road
            # end, not just a cut at a tile edge
            P = self.npos[k]
            level = LEVEL_CODE[self.coarsest_level(P, lvnum)]
            if edge:
                return level | EDGE_NODE_FLAGS
            return level | 0x1000 | self.street_junction(P, len(self.inc[k]))
        s5 = bytearray(8 * len(self.real))
        for j, k in enumerate(self.real):
            struct.pack_into(">HHHH", s5, 8 * j, *rel(self.npos[k]), road_off(self.inc[k][0][0]), flags(k, False))
        s6 = bytearray(16 * len(self.bnd))
        for j, k in enumerate(self.bnd):
            x, y, prect, pkey, g = self.bnodes[k]
            struct.pack_into(">HHHHIHH", s6, 16 * j, *rel((x, y)), road_off(self.inc[k][0][0]), flags(k, True),
                             addr((lvnum, prect)), self.partner_off(pkey, prect), 0)
        t.s5, t.s6 = bytes(s5), bytes(s6)
        # children, neighbours
        s8 = bytearray(4 * t.n8)
        if t.n8:
            v = self.finest_child
            nx, ny = self.slots
            for ix in range(nx):
                for iy in range(ny):
                    px, py = x0 + ix * v + v // 2, y0 + iy * v + v // 2
                    for c in self.children:
                        cx, cy, cw_, ch_ = c[1]
                        if cx <= px < cx + cw_ and cy <= py < cy + ch_:
                            struct.pack_into(">I", s8, 4 * (ix * ny + iy), addr(c))
                            break
        t.s8 = bytes(s8)
        s9 = bytearray()
        for prect in self.neigh:
            s9 += struct.pack(">IHH", addr((lvnum, prect)), *self.edge_point(prect))
        t.s9 = bytes(s9)
        # header 0x54..0x74
        parent = addr(self.parent) if self.parent else 0
        if detail:
            # 0x60-0x68: distances to the level 1/2/3 network (builder); 0x70 = 0x01010000
            # only with a house-number unit (all 4,149 on the factory), else 0x00010000
            extra = struct.pack(">IIIII", *self.head_words, self.compass[0] << 16 | self.compass[1], 0x01010000 if self.numbers else 0x00010000)
            head = struct.pack(">II", addr(house_number_key(self.key)) if self.numbers else 0, parent) + struct.pack(">I", 0) + extra
        else:
            # 0x5C: the smallest tile of the next finer level under this one (the factory's
            # value on 83-96% of coarse tiles; when it differs it is smaller, never larger)
            head = struct.pack(">IIIIIIII", 0, parent, self.finest_child or w, OVERVIEW_CONST,
                               OVERVIEW_CONST, OVERVIEW_CONST, 0, 0x00010000)
        t.head = head
        return ct.write(t, unit_header)

    def edge_point(self, prect):
        """The point this tile gives for its neighbour prect, in this tile's units: where the line
        between their middles leaves this tile, or the corner if that is all they share (docs/vz/42)."""
        x0, y0, w, h = self.rect
        px, py, pw, ph = prect
        dx, dy = 2 * px + pw - 2 * x0 - w, 2 * py + ph - 2 * y0 - h      # twice middle to middle
        if abs(dx) == w + pw and abs(dy) == h + ph:
            return (w // cn.Q if dx > 0 else 0), (h // cn.Q if dy > 0 else 0)
        reach = min(Fraction(size, abs(d)) for size, d in ((w, dx), (h, dy)) if d)
        return tuple(math.floor((size + reach * d) / (2 * cn.Q) + Fraction(1, 2)) for size, d in ((w, dx), (h, dy)))

    partner_off = None   # set by the builder: (partner key, partner rect) -> node offset
    street_junction = staticmethod(lambda P, roads: junction_kind(roads))      # set by the builder: as on the street level
    coarsest_level = staticmethod(lambda P, lv: lv)    # set by the builder


def cn_levels_above(lv):
    return COARSER[lv]


def house_number_key(tile_key):
    return "hn", tile_key


class HouseNumbers:
    """0x04 unit: the house numbers of a street-level tile, one record per road."""
    table = 0x04

    def __init__(self, tile):
        self.tile, self.key = tile, house_number_key(tile.key)

    def size_bytes(self):
        return 0x10 + 10 * len(self.tile.numbers)

    def logical(self, addr, unit_header):
        out = bytearray(unit_header) + struct.pack(">HHI", 0x10, len(self.tile.numbers), addr(self.tile.key))
        for row in self.tile.numbers:
            out += struct.pack(">5H", *row)
        return bytes(out)

"""Rebuild a VY/VZ map disc's road data from OpenStreetMap (CARiN carindb).

  python -m openlion.carin_build NAV_DB.iso OUT.iso [--roads roads6_AU.pickle]
         [--boundaries boundaries3_AU.pickle] [--bbox lon0 lat0 lon1 lat1]

Kept byte for byte from the user's disc: every file except carindb; in carindb the
volume header, metadata, the C-IQ licensing tables and the whole background block
(sea, land, water at six scales, with its grids). Rebuilt: road tiles at four levels,
house-number units, the road and POI grids and the search
tables, and the points of interest. On V19 New Zealand stays VDO's (docs/vz/44).
See docs/vz/29_vz_map_disc.md.
"""
import argparse
import collections
import copy
import math
import pickle
import re
import struct
import sys
import time
import zlib

from . import carin
from . import carin_codec_e
from . import carin_connect
from . import carin_country
from . import carin_iso
from . import carin_kept
from . import carin_layout
from .carin_lines import LineOf
from .graph import shared
from . import carin_net as cn
from . import carin_numbers
from . import carin_poi
from . import carin_tile as ct
from . import carin_turns
from . import carin_write as cw

PAGE = carin.PAGE
# no unit on the factory disc unpacks to more than 32 KB (search units reach it exactly)
MAX_LOGICAL = 32768
MAX_STREET_TILE = 24576         # the factory's largest street-level tile
# store street-level tiles unpacked; for tests, because it roughly triples their size
STORED_TILES = False
# detail-level shape tolerance in tile steps (1 step = 64 units, about 1.3 m)
DETAIL_SHAPE_TOL = 1.5
EMPTY = "empty"
TRAFFIC_TABLE, TRAFFIC_TILES = 0x17, 0x28     # the places traffic messages speak of; where one names its street tiles
NO_CELL = 0             # what later discs have in a grid for an empty cell; the 2004 disc has an empty unit


def log(msg, t0=[time.time()]):
    print(f"[{time.time() - t0[0]:7.1f}s] {msg}", flush=True)


# ---- the factory database ------------------------------------------------------

class Factory:
    def __init__(self, db):
        self.db = db
        self.units = carin.units(db)
        self.by = {u.off: u for u in self.units}
        self.layout = carin_layout.Layout.of(db)
        self.root = carin.decode(db, self.by[self.layout.root])
        self.demands = carin_country.Demands.of(self.layout, carin.decode(db, self.by[self.layout.country]))
        self._grids = {}

    def raw(self, addr):
        u = self.by[(addr >> 8) << 8]
        return carin.decode(self.db, u) if u.codec != carin.CODEC_E else self.db[u.off:u.off + u.size]

    def layer(self, i):
        """Root entry i: (t08 address, level, scale)."""
        at = self.layout.layers + self.layout.layer_size * i
        a, = struct.unpack_from(">I", self.root, at)
        lvl, sc = struct.unpack_from(">HH", self.root, at + 20)
        return a, lvl, sc

    def grid_pages(self, i):
        """The page count of a grid's units in the root. Only a grid of several units needs it: a
        single one can be shorter than the map's cells once were, so it counts as a full one."""
        return max(self.layer(i)[0] & 0xFF, GridUnit.PAGES)

    def grid_of(self, layer, i, cell, tiles):
        """make_grid for root entry i, in this disc's own way."""
        return make_grid(layer, cell, tiles, self.grid_pages(i), empty_units=NO_CELL not in self.grid_cached(0)[1])

    def street_cell(self):
        """Side of a street-level grid cell."""
        return struct.unpack_from(">I", self.raw(self.layer(0)[0]), 12)[0]

    def grid(self, i):
        """Root entry i -> (cell size, [t09 address per cell], [t08 units])."""
        a = self.layer(i)[0]
        off = (a >> 8) << 8
        cells, units = [], []
        cell = None
        while off in self.by and self.by[off].table == 0x08:
            b = carin.decode(self.db, self.by[off])
            s, c = struct.unpack_from(">HH", b, 8)
            cell = struct.unpack_from(">I", b, 12)[0]
            cells += struct.unpack_from(f">{c}I", b, s)
            units.append(off)
            off += self.by[off].size
            n = int(round(len(cells) ** 0.5))
            if cell and (carin_world() // cell) ** 2 == len(cells):
                break
        return cell, cells, units

    @staticmethod
    def square_of(lon, size):
        """How many squares of a grid from its western edge this longitude is."""
        return (round((lon + 30) / 1.8e-7) - cn.OX) // size

    def tile_at(self, layer, x, y):
        cell, cells, _u = self.grid_cached(layer)
        n = carin_world() // cell
        cx, cy = (x - cn.OX) // cell, (y - cn.OY) // cell
        if not (0 <= cx < n and 0 <= cy < n):
            return None
        if cells[cx * n + cy] == NO_CELL:
            return None
        b = self.raw(cells[cx * n + cy])
        (o0, m), (_o1, k) = struct.unpack_from(">HH", b, 8), struct.unpack_from(">HH", b, 12)
        sub = struct.unpack_from(">I", b, 16)[0]
        if not k:
            return None
        sn = cell // sub
        ix, iy = (x - cn.OX - cx * cell) // sub, (y - cn.OY - cy * cell) // sub
        e = struct.unpack_from(">H", b, o0 + 2 * (ix * sn + iy))[0]
        return struct.unpack_from(">I", b, e)[0] if e else None

    def grid_cached(self, i):
        if i not in self._grids:
            self._grids[i] = self.grid(i)
        return self._grids[i]

    def coverage(self, kept):
        """deg*1e5 box around every street-level grid cell that holds tiles, but for other countries' (the factory's
        map area: no Christmas, Norfolk or Lord Howe Island)."""
        cell, cells, _u = self.grid_cached(0)
        n = carin_world() // cell
        xs, ys = [], []
        others = kept.squares.get(0, ())
        for i, a in enumerate(cells):
            if a == NO_CELL or i in others:
                continue
            b = self.raw(a)
            if struct.unpack_from(">H", b, 14)[0]:
                xs.append(i // n)
                ys.append(i % n)
        to5 = lambda x, y: (round((x * 1.8e-7 - 30) * 1e5), round(y * 1.8e-7 * 1e5))
        lo = to5(cn.OX + min(xs) * cell, cn.OY + min(ys) * cell)
        hi = to5(cn.OX + (max(xs) + 1) * cell, cn.OY + (max(ys) + 1) * cell)
        return lo + hi

    def background_start(self):
        """Lowest offset of anything reachable from the background layers."""
        lo = None
        for i in (5, 6, 7, 9, 10, 11):
            _cell, cells, units = self.grid(i)
            for a in (set(cells) | set(units)) - {NO_CELL}:
                o = (a >> 8) << 8
                lo = o if lo is None else min(lo, o)
                if a in cells:
                    b = self.raw(a)
                    (_o0, _m), (o1, k) = struct.unpack_from(">HH", b, 8), struct.unpack_from(">HH", b, 12)
                    for t in struct.unpack_from(f">{k}I", b, o1):
                        lo = min(lo, (t >> 8) << 8)
        return lo

    def span(self, tables, roots=()):
        """(lo, hi) extent of every unit of the given tables, plus the 0x08/0x09
        grid-and-cell chains reachable from the root entries in `roots`."""
        lo = hi = None
        def add(o, s):
            nonlocal lo, hi
            lo = o if lo is None else min(lo, o)
            hi = s if hi is None else max(hi, s)
        for u in self.units:
            if u.table in tables:
                add(u.off, u.off + u.size)
        cells = []
        for i in roots:
            a = self.layer(i)[0]
            off = (a >> 8) << 8
            while off in self.by and self.by[off].table == 0x08:
                add(off, off + self.by[off].size)
                b = self.raw(off)
                s, c = struct.unpack_from(">HH", b, 8)
                cells += struct.unpack_from(f">{c}I", b, s)
                off += self.by[off].size
        for ca in set(cells):
            u = self.by.get((ca >> 8) << 8)
            if u and u.table == 0x09:
                add(u.off, u.off + u.size)
        return (lo, hi)


def carin_world():
    return cn.WORLD


# ---- grids ------------------------------------------------------------------

class CellUnit:
    """0x09: the tiles of one grid cell, on an x-major sub-grid."""

    def __init__(self, layer, cell_xy, cell, tiles, empty_sub=None):
        self.key = ("cell", layer, cell_xy)
        self.table = 0x09
        x0 = cn.OX + (cell_xy[0] * cell if tiles else 0)
        y0 = cn.OY + (cell_xy[1] * cell if tiles else 0)
        if tiles:
            # a sub-cell is the smallest tile's short side (factory: down to cell / 64)
            sub = min(min(r[2], r[3]) for r in (t[1] for t in tiles))
            sub = max(sub, cell // 64)
        else:
            sub = empty_sub or cell
        n = cell // sub
        self.sub, self.n = sub, n
        self.entries = []       # tile key per sub-cell (or None)
        order = []
        for ix in range(n):
            for iy in range(n):
                px, py = x0 + ix * sub + sub // 2, y0 + iy * sub + sub // 2
                hit = None
                for key in tiles:
                    tx, ty, tw, th = key[1]
                    if tx <= px < tx + tw and ty <= py < ty + th:
                        hit = key
                        break
                self.entries.append(hit)
                if hit is not None and hit not in order:
                    order.append(hit)
        self.order = order
        self.s1 = 0x14 + ((2 * n * n + 3) & ~3)

    def size_bytes(self):
        return self.s1 + 4 * len(self.order)

    def logical(self, addr, unit_header):
        out = bytearray(self.size_bytes())
        out[:8] = unit_header
        struct.pack_into(">HHHHI", out, 8, 0x14, self.n * self.n, self.s1, len(self.order), self.sub)
        pos = {k: self.s1 + 4 * i for i, k in enumerate(self.order)}
        for i, k in enumerate(self.entries):
            struct.pack_into(">H", out, 0x14 + 2 * i, pos[k] if k is not None else 0)
        for k, p in pos.items():
            struct.pack_into(">I", out, p, addr(k))
        return bytes(out)


class GridUnit:
    """0x08: a run of cell-unit addresses (x-major over the world)."""

    # The unit works out where a cell's address is from the page count in the root: every grid
    # unit is that far from the last and holds (48 pages x 512 - 16) / 4 cells (doc 36).
    # V19 has 64 pages
    PAGES = 48

    @staticmethod
    def per_unit(pages):
        return (pages * PAGE - 0x10) // 4

    # Zlib in the factory's own slots, as on disc A, which works in the car
    compress = True
    force_zlib = True

    def __init__(self, layer, part, cell, keys):
        self.key = ("grid", layer, part)
        self.table = 0x08
        self.cell, self.keys = cell, keys
        self.first = 0          # the number of its first square
        self.kept = {}          # {square: address of its cell unit} for other countries (carin_kept)

    def size_bytes(self):
        return 0x10 + 4 * len(self.keys)

    def logical(self, addr, unit_header):
        out = bytearray(unit_header) + struct.pack(">HHI", 0x10, len(self.keys), self.cell)
        for square, k in enumerate(self.keys, self.first):
            out += struct.pack(">I", self.kept.get(square) or (addr(k) if k else NO_CELL))
        return bytes(out)


def make_grid(layer, cell, tiles, pages=GridUnit.PAGES, empty_units=True):
    """tiles: [tile key (level, rect)] -> (grid units, cell units). As on the 2004 disc, every
    run of empty cells (x-major) gets an empty unit of its own, and an empty cell of levels
    1-3 keeps a sub-grid no coarser than 0x300000 (doc 31, 2.13). The later discs have a zero
    in the grid instead (docs/vz/41): empty_units=False."""
    n = cn.WORLD // cell
    per = collections.defaultdict(list)
    for key in tiles:
        x0, y0, w, h = key[1]
        for cx in range((x0 - cn.OX) // cell, (x0 + w - 1 - cn.OX) // cell + 1):
            for cy in range((y0 - cn.OY) // cell, (y0 + h - 1 - cn.OY) // cell + 1):
                per[(cx, cy)].append(key)
    cells = {xy: CellUnit(layer, xy, cell, ts) for xy, ts in per.items()}
    empty_sub = cell // math.ceil(cell / 0x300000) if layer in (1, 2, 3) else cell
    empties, keys, run = [], [], None
    for cx in range(n):
        for cy in range(n):
            if (cx, cy) in cells:
                keys.append(cells[(cx, cy)].key)
                run = None
                continue
            if not empty_units:
                keys.append(None)
                continue
            if run is None:
                run = CellUnit(layer, EMPTY, cell, [], empty_sub)
                run.key = ("cell", layer, EMPTY, len(empties))
                empties.append(run)
            keys.append(run.key)
    per_unit = GridUnit.per_unit(pages)
    grids = [GridUnit(layer, i, cell, keys[i:i + per_unit]) for i in range(0, len(keys), per_unit)]
    for g, first in zip(grids, range(0, len(keys), per_unit)):
        g.first = first
    return grids, list(cells.values()) + empties


# ---- road levels ------------------------------------------------------------

class LevelInfo:
    def __init__(self, num, table, max_group, max_size, min_size, detail, budget, cell, root_entry):
        self.num, self.table, self.max_group = num, table, max_group
        self.max_size, self.min_size, self.detail, self.budget = max_size, min_size, detail, budget
        self.cell, self.root_entry = cell, root_entry


STATES = {"VIC": "victoria", "NSW": "new south wales", "QLD": "queensland", "SA": "south australia",
          "WA": "western australia", "TAS": "tasmania", "NT": "northern territory",
          "ACT": "australian capital territory", "JBT": "jervis bay territory"}
BORDER = 20000          # 0.2 degrees beyond the state, in degrees * 1e5
# the factory's longest road per level, in shape points (doc 36)
ROAD_SHAPE_LIMIT = {1: 67, 2: 54, 3: 34, 6: cn.MAX_SEG_SHAPE}
# how far a zoomed-out road's drawn line may stray, in tile steps (about 83, 42 and 26 m).
# The factory's lines are plainer still: 0.64, 0.51 and 0.43 shape points a road
TOL = {1: 64, 2: 32, 3: 20}


def simplify_to(pts, tol, limit):
    out = simplify(pts, tol)
    while len(out) - 2 > limit:
        tol *= 2
        out = simplify(pts, tol)
    return out


HOUSE_NUMBER = re.compile(r"\d+(?!\d|(?:ST|ND|RD|TH)\b)")           # 103 Marginata Road, not 3RD AVENUE


def is_street_name(name):
    """Third Avenue and Mill Road North, but not Hotel Car Park, Turning Lane or 103 Marginata Road."""
    from . import osm_names, street_names
    name = osm_names.normalise(name)
    words = name.split()
    if len(words) > 2 and words[-1] in osm_names.DIRECTIONS:
        words.pop()
    return (len(words) > 1 and words[-1] in osm_names.TYPE_WORDS
            and not HOUSE_NUMBER.search(name) and not street_names.is_ramp_name(name))


def leave_out_driveways(c):
    """A driveway or car park lane is a street if it has a street's name: many are the streets of a village or a
    caravan park. Any other loses its name, and so stays off the disc unless it's the only way to a street (the
    owner's decision, 31 December 2026)."""
    for way, tags, _points in c.ways:
        if way in c.spare_lanes and not is_street_name(tags.get("name")):
            tags.pop("name", None)


def lanes_near(ways, boundaries, states):
    """The service lanes and tracks that might be needed to join up a disc's streets: on a
    state disc, those around the state."""
    lanes = [w for w in ways if w[1].get("highway") in ("service", "track")]
    if states is None:
        return lanes
    boxes = [area.bbox for area in boundaries if area.level == 4 and cn.ascii_name(area.name) in states]
    x0, y0 = min(b[0] for b in boxes) - BORDER, min(b[1] for b in boxes) - BORDER
    x1, y1 = max(b[2] for b in boxes) + BORDER, max(b[3] for b in boxes) + BORDER
    return [w for w in lanes if x0 <= w[2].xy[0] <= x1 and y0 <= w[2].xy[1] <= y1]


def join_up(net, labels, states):
    """Make every level one network, as on the factory disc (doc 34)."""
    carin_connect.join_levels(net, log)
    join_turns(net)
    if states is None:
        carin_connect.join_streets(net, log=log)
    else:
        log(f"state disc: every street of {', '.join(sorted(states))}, main roads nationwide")
        carin_connect.join_streets(net, lambda s: labels(s)[1] in states, log)
    join_turns(net)
    face_one_way(net)
    even_out_classes(net)
    raised = carin_turns.show_on_levels(net, carin_turns.settle(net, net.bans, streets_of(net)))
    log(f"banned turns: {raised:,} roads moved up to the levels that have a way round to them")
    carin_connect.rank_ferries(net)


def forget_lanes(net):
    """Drop the lines of the lanes and tracks that no street turned out to need: a third of all roads."""
    for s in range(net.n_segs):
        if net.hw[s] in cn.SKIP and net.group[s] == cn.LANE_GROUP:
            net.shape[s] = []


def read_cache(path):
    with open(path, "rb") as f:
        return pickle.load(f)


def join_turns(net):
    carin_connect.join_turns(net, carin_turns.settle(net, net.bans, streets_of(net)), log)


def streets_of(net):
    return {s for s in range(net.n_segs) if net.group[s] <= carin_connect.STREET_GROUP}


def level_segs(net, lv, excl=frozenset()):
    return [s for s in range(net.n_segs) if net.group[s] <= lv.max_group and s not in excl]


def cut_long(net, chains, num):
    """Split chains whose simplified shape or length would pass the factory's longest road."""
    cap, tol = ROAD_SHAPE_LIMIT[num], (TOL.get(num, DETAIL_SHAPE_TOL)) * cn.Q
    out, todo = {}, list(chains.values())
    while todo:
        ch = todo.pop()
        pts = chain_points(net, ch)
        if len(ch) > 1 and (cn.line_metres(pts) > cn.LONGEST_ROAD or len(simplify(pts, tol)) - 2 > cap):
            m = len(ch) // 2
            todo += [ch[:m], ch[m:]]
        else:
            out[ch[0]] = ch
    return out


def smallest_tile(cell, biggest):
    """Width of a level's smallest tile: a 32nd of a grid cell, as on the genuine discs, whose cells
    are up to four of their biggest tiles across. V19's level 1 cells are eight, the tiles the same."""
    return min(cell // 32, biggest // 8)


def biggest_tile(cell, most):
    """The biggest tile a grid cell halves into that is no bigger than `most`."""
    while cell > most:
        cell //= 2
    return cell


def build_levels(net, labels, factory, excl=None):
    made = None
    while made is None:
        made = try_levels(net, labels, factory, excl)
    return made


def make_chains(net, labels, levels, bans, excl):
    """{level: {first road: [roads that go on the disc as one]}}. Made coarsest first, each level breaking its
    roads wherever a coarser level has a road end, so every coarse node is a node of every finer level."""
    chains_of, breaks = {}, set()
    for num in (1, 2, 3, 6):
        lv = levels[num]
        segs = level_segs(net, lv, (excl or {}).get(num, frozenset()))
        if lv.detail:
            # street level: merge only where nothing a driver or the search would see
            # changes (name, route numbers, class, suburb, urban/rural)
            same = lambda o, s: (net.cls[o] == net.cls[s] and net.group[o] == net.group[s]
                                 and net.name[o] == net.name[s] and net.refs[o] == net.refs[s]
                                 and net.urban[o] == net.urban[s] and net.junction[o] == net.junction[s]
                                 and labels(o) == labels(s))
        else:
            # the short roads inside junctions go into the road they are on, and lose their mark
            # there (756 of 756 on the factory's zoomed-out levels, docs/vz/42)
            kind = lambda s: 0 if net.junction[s] == cn.INSIDE_JUNCTION else net.junction[s]
            same = lambda o, s: (net.cls[o] == net.cls[s] and net.group[o] == net.group[s] and kind(o) == kind(s))
        # two roads with a banned turn between them must not become one, nor either of them and the
        # way between. Without that way on the level there is no turn to ban there
        here = set(segs)
        gaps = carin_turns.roads_out(net, (s for s in segs if net.junction[s]))
        breaks.update(n for came, left, banned, entered in bans if came in here and banned in here
                      and (lv.detail or carin_turns.reaches(net, gaps, left, entered)) for n in (left, entered))
        chains = cut_long(net, merge_chains(net, segs, same, breaks), num)
        chains_of[num] = chains
        for ch in chains.values():
            breaks.update(chain_ends(net, ch))
    return chains_of


def try_levels(net, labels, factory, excl=None):
    """(levels, tiles, node levels), or None if streets were taken off the disc and the levels have to be made
    again. Tiles are made finest first (each coarser level covers and nests the finer tiles), and the coarse
    levels' roads are put together from the street level's own pieces, so their tile-edge
    nodes sit exactly on street-level nodes (factory: 139,743 of 139,743, doc 31)."""
    root_entry = {1: 2, 2: 3, 3: 4, 6: 0}
    levels = {}
    for num, table, maxg, max_size, _min, detail, budget in cw.LEVELS:
        cell = factory.grid_cached(root_entry[num])[0]
        biggest = biggest_tile(cell, max_size)
        levels[num] = LevelInfo(num, table, maxg, biggest, smallest_tile(cell, biggest), detail,
                                budget, cell, root_entry[num])
    bans = carin_turns.settle(net, net.bans, set(level_segs(net, levels[6], (excl or {}).get(6, frozenset()))))
    chains_of = make_chains(net, labels, levels, bans, excl)
    on_level = collections.defaultdict(set)
    for num in (1, 2, 3):
        for ch in chains_of[num].values():
            for n in chain_ends(net, ch):
                on_level[n].add(num)

    def node_levels(n):
        return on_level[n] | {6}

    tiles, locs = {}, {}
    street_pieces = {}     # street chain first seg -> its [(tile, piece)] in order
    street_chain = {}      # seg -> street chain first seg
    cover = ()
    finer_leaves = None
    for num in (6, 3, 2, 1):
        lv = levels[num]
        chains = chains_of.pop(num)
        segs = sorted(chains)
        lines, made_of = LineOf(), {}
        if lv.detail:
            lv.chain_of = {m: first for first, ch in chains.items() for m in ch}
            lv.on_disc = lv.chain_of.keys()     # every road the street level holds
            for s in segs:
                # shapes within DETAIL_SHAPE_TOL of the OSM line (OSM draws curves far
                # denser than the unit can show)
                lines[s] = simplify(chain_points(net, chains[s]), DETAIL_SHAPE_TOL * cn.Q)
        else:
            # a coarse road is made of the street level's pieces
            for s in segs:
                made_of[s] = [tp for sc in dict.fromkeys(street_chain[m] for m in chains[s])
                              for tp in street_pieces[sc]]
                lines[s] = join_points(piece for _tile, piece in made_of[s])
        place_ids = None
        if lv.detail:
            ids = {}
            place_ids = [ids.setdefault(labels(sg), len(ids)) for sg in lines]
        clv = cn.Level(num, lv.table, lv.max_group, lv.cell, lv.max_size, lv.min_size, lv.detail, lv.budget)
        finer_min = None
        if not lv.detail and finer_leaves:
            # the shortest side of the finer tiles in each of this level's weight cells,
            # so a coarse tile never needs more child slots than the factory's
            m = lv.min_size // 2
            finer_min = {}
            for fx, fy, fw, fh in finer_leaves:
                short = min(fw, fh)
                for ci in range((fx - cn.OX) // m, (fx + fw - 1 - cn.OX) // m + 1):
                    for cj in range((fy - cn.OY) // m, (fy + fh - 1 - cn.OY) // m + 1):
                        if finer_min.get((ci, cj), 1 << 40) > short:
                            finer_min[(ci, cj)] = short
        plain = None if lv.detail else [simplify(p, TOL[num] * cn.Q) for p in lines.values()]
        too_big = set()
        while True:
            leaves = cn.make_tiles(plain or lines.values(), clv, cover, place_ids, finer_min, finer_leaves, too_big)
            if lv.detail:
                leaves = fit_cells(net, chains, segs, lines, leaves, clv, labels, lv, too_big)
                if leaves is None:
                    return None
                street_chain = lv.chain_of
            loc = cn.Locator(leaves, lv.max_size, lv.min_size)
            if lv.detail:
                cuts = ((s, cn.clip(lines[s], loc)) for s in segs)
            else:
                cuts = ((s, put_in_tiles(made_of[s], loc)) for s in segs)
            recs, pieces = cut_into_tiles(net, lv, chains, cuts, leaves, bans)
            busy = set(oversized(recs, net, labels, node_levels) if lv.detail else crowded(
                {r: {v[2] for v in rec.bnodes.values()} for r, rec in recs.items()}, cn.NEIGHBOUR_CAP[num]))
            if busy <= too_big:         # none left, or none that can be split
                break
            too_big |= busy
            let_go(recs)
            del recs, pieces
        if lv.detail:
            street_pieces = pieces
        cover = [(x0 + w // 2, y0 + h // 2) for x0, y0, w, h in leaves]
        finer_leaves = leaves
        locs[num] = loc
        for r, rec in recs.items():
            tiles[(num, r)] = rec
        big = max(((sum(len(p.pts) for p in r.pieces) * 6 + len(r.pieces) * 40, k) for k, r in recs.items()),
                  default=(0, None))
        log(f"level {num}: {len(segs):,} roads, {len(leaves):,} tiles, heaviest ~{big[0]:,} B at {big[1]}")
    # a coarse tile with no roads never occurs on the factory disc: drop any the cover
    # pass made; the tiles under them keep parent 0, as 0.2-2.7% of factory tiles do
    for key in [k for k, r in tiles.items() if k[0] != 6 and not r.pieces]:
        del tiles[key]
    # parents and children
    finer = {1: 2, 2: 3, 3: 6}
    for num, fnum in finer.items():
        for key, rec in tiles.items():
            if key[0] != fnum:
                continue
            x0, y0, w, h = key[1]
            p = locs[num].find(x0 + w // 2, y0 + h // 2)
            if p is not None and (num, p) in tiles:
                rec.parent = (num, p)
            # every coarser tile this one overlaps lists it as a child
            for ckey in overlapping(locs[num], key[1]):
                c = tiles.get((num, ckey))
                if c is not None:
                    c.children.append(key)
                    c.finest_child = min(c.finest_child or min(w, h), min(w, h))
    for rec in tiles.values():
        rec.children.sort()
    return levels, tiles, node_levels


MOST_BANS = 3           # banned turns out of one road (factory: never more)


def join_points(pieces):
    """The line of road pieces that follow each other."""
    pts = []
    for piece in pieces:
        pts += piece.pts[1:] if pts else piece.pts
    return pts


def put_in_tiles(street, loc):
    """The street pieces of a zoomed-out road -> [(tile, [pieces])]: a new one wherever the road
    goes on in another of this level's tiles. The street tiles lie inside them."""
    out = []
    for (x0, y0, w, h), piece in street:
        tile = loc.find(x0 + w // 2, y0 + h // 2)
        if out and out[-1][0] == tile:
            out[-1][1].append(piece)
        else:
            out.append((tile, [piece]))
    return out


def cut_into_tiles(net, lv, chains, cuts, leaves, bans=()):
    """Put a level's roads in its tiles. cuts: (road, [(tile, its points there, or on a coarse level its
    street pieces)]) of each. Returns {tile: record} and, for the roads that zoomed-out levels are put
    together from, {road: [(tile, piece)]}."""
    banned_ends = {end for came, left, banned, entered in bans for end in ((came, left), (banned, entered))}
    end_of = {}             # of those: (road, junction it ends at) -> (its tile's record, the piece there)
    recs = {r: cw.TileRec(lv, r) for r in leaves}
    pieces, twins = {}, []
    for s, pcs in cuts:
        on_coarse = net.group[s] <= cw.MAX_GROUP[3]
        street = [()] * len(pcs)
        if not lv.detail:
            street = [parts for _rect, parts in pcs]
            # simplify each piece on its own: the ends (tile-edge nodes) stay put; a piece
            # still longer than the factory's longest road on this level is simplified harder
            pcs = [(rect, simplify_to(join_points(parts), TOL[lv.num] * cn.Q, ROAD_SHAPE_LIMIT[lv.num]))
                   for rect, parts in pcs]
        if on_coarse:
            pieces[s] = []
        na, nb = chain_ends(net, chains[s])
        for i, (rect, pp) in enumerate(pcs):
            ka = ("n", na) if i == 0 else ("b", s, i - 1, 1)
            kb = ("n", nb) if i == len(pcs) - 1 else ("b", s, i, 0)
            piece = cw.Piece(s, pp, ka, kb, street[i])
            recs[rect].pieces.append(piece)
            if on_coarse:
                as_drawn = copy.copy(piece)         # the tile turns its own west to east
                pieces[s].append((rect, as_drawn))
                twins.append((piece, as_drawn))
            else:
                twins.append((piece,))
            if len(chains[s]) > 1:
                recs[rect].members[s] = chains[s]
            if i == 0 and (chains[s][0], na) in banned_ends:
                end_of[chains[s][0], na] = recs[rect], recs[rect].pieces[-1]
            if i == len(pcs) - 1 and (chains[s][-1], nb) in banned_ends:
                end_of[chains[s][-1], nb] = recs[rect], recs[rect].pieces[-1]
            if i > 0:
                recs[rect].bnodes[ka] = (pp[0][0], pp[0][1], pcs[i - 1][0], ("b", s, i - 1, 0), net.group[s])
            if i < len(pcs) - 1:
                recs[rect].bnodes[kb] = (pp[-1][0], pp[-1][1], pcs[i + 1][0], ("b", s, i, 1), net.group[s])
    if lv.detail:
        tell_apart(twins)
    for came, left, banned, entered in sorted(bans):
        if (came, left) in end_of and (banned, entered) in end_of:
            (rec, piece), (where, to) = end_of[came, left], end_of[banned, entered]
            if piece is not to and sum(ban[0] is piece for ban in rec.bans) < MOST_BANS:
                rec.bans.append((piece, ("n", left), to, where))
    return recs, pieces


def let_go(tiles):
    """Untie tiles that are done with: banned turns lead from one to the next and back, and would keep them all in
    memory."""
    for rec in tiles.values():
        rec.bans.clear()


def tell_apart(twins):
    """Give every road at a junction a bearing of its own. The unit goes from a main road to its
    streets by the bearing they leave the junction with; of two alike it may take the wrong one, and
    then it drops the whole route (doc 39). twins: [copies of one road piece, changed alike]."""
    leaving = collections.defaultdict(list)     # point -> [(bearing, order, copies, which end)]
    for order, copies in enumerate(twins):
        pts = copies[0].pts
        for name, end in (("bearing_a", 0), ("bearing_b", -1)):
            leaving[pts[end]].append((getattr(copies[0], name), order, copies, name))
    for ends in leaving.values():
        if len({bearing for bearing, *_end in ends}) == len(ends):
            continue
        taken = set()
        for bearing, _order, copies, name in sorted(ends, key=lambda end: (*end[:2], end[3])):
            while bearing in taken:
                bearing = (bearing + 1) % 256
            taken.add(bearing)
            for piece in copies:
                setattr(piece, name, bearing)


def crowded(neighbours, cap):
    """Tiles whose roads lead to more than cap other tiles. neighbours: {tile: set of tiles}."""
    return [tile for tile, others in neighbours.items() if len(others) > cap]


def oversized(recs, net, labels, node_levels):
    """Street tiles that come out larger than the factory's largest: make_tiles only estimates."""
    for rec in recs.values():
        rec.prepare(net, labels, node_levels)
    return [tile for tile, rec in recs.items() if rec.size_bytes > MAX_STREET_TILE]


CELL_TILE_CAP = 267      # the factory's busiest street-level grid cell (Melbourne CBD)
# a grid cell that needs more tiles gets fuller ones, then plainer shapes (tolerance in tile
# steps of about 1.3 m)
FULL_TILE_BUDGET = 25000
THIN_STEPS = (DETAIL_SHAPE_TOL, 2, 4)


def fit_cells(net, chains, segs, lines, leaves, clv, labels, lv, too_big):
    """Street level: a grid cell may not need more tiles than the factory's busiest. Cells
    over CELL_TILE_CAP are thinned in steps and tiled again; the rest of the map is left
    exactly as it was. Returns the leaves, or None if that wasn't enough and unnamed local
    streets nothing else depends on have been taken off the disc: the streets they met can
    now be merged, so the level has to be made again."""
    cell = lv.max_size
    full = cn.Level(clv.num, clv.table, clv.max_group, clv.cell, clv.max_size, clv.min_size, clv.detail,
                    FULL_TILE_BUDGET)

    def cell_of(xy):
        return ((xy[0] - cn.OX) // cell, (xy[1] - cn.OY) // cell)

    def too_many(lvs):
        c = collections.Counter(cell_of(r) for r in lvs)
        return {k for k, v in c.items() if v > CELL_TILE_CAP}

    def tile_again(over):
        ids = {}
        place_ids = [ids.setdefault(labels(sg), len(ids)) for sg in lines]
        fuller = cn.make_tiles(lines.values(), full, (), place_ids, too_big=too_big)
        return [r for r in leaves if cell_of(r) not in over] + [r for r in fuller if cell_of(r) in over]

    over = too_many(leaves)
    middle = lambda pts: pts[len(pts) // 2]
    inside = lambda sg: cell_of(middle(lines[sg])) in over
    for tol in THIN_STEPS:
        if not over:
            return leaves
        log(f"street level: {len(over)} grid cell(s) over {CELL_TILE_CAP} tiles; thinning (shapes {tol * 1.3:.1f} m)")
        for sg in filter(inside, segs):
            lines[sg] = simplify(chain_points(net, chains[sg]), tol * cn.Q)
        leaves = tile_again(over)
        over = too_many(leaves)
    if over:
        unnamed = {m for sg in filter(inside, segs) for m in chains[sg]
                   if net.group[sg] >= 4 and not net.name[sg] and not net.refs[sg]}
        gone = unnamed - carin_connect.thin_unnamed(net, unnamed)
        if gone:
            log(f"street level: {len(gone):,} unnamed local streets left out there")
            return None
        log(f"street level: {len(over)} grid cell(s) still over {CELL_TILE_CAP} tiles")
    return leaves


def merge_chains(net, segs, same=None, breaks=frozenset()):
    """Join roads that meet end to end at a node no other road of the level touches, when
    same(o, s) says they match (default: same class and group), and the node isn't in
    `breaks` (road ends of coarser levels). Returns {first seg: [segs in order, each
    oriented as stored]} with the chain running from the first seg's a end."""
    if same is None:
        same = lambda o, s: net.cls[o] == net.cls[s] and net.group[o] == net.group[s]
    ends = collections.defaultdict(list)
    for s in segs:
        ends[net.a[s]].append(s)
        ends[net.b[s]].append(s)
    used = set()
    out = {}

    def through(n, s):
        lst = ends[n]
        if len(lst) != 2 or n in breaks:
            return None
        o = lst[0] if lst[1] == s else lst[1]
        if o == s or o in used or not same(o, s):
            return None
        # keep one orientation so the class's direction bits stay right
        return o if net.a[o] == n else None

    def grow(first):
        chain = [first]
        used.add(first)
        cur = first
        while True:
            o = through(net.b[cur], cur)
            # the factory has no road whose ends meet: a ring stops one short of closing
            if o is None or len(chain) >= 64 or net.b[o] == net.a[first]:
                break
            chain.append(o)
            used.add(o)
            cur = o
        out[first] = chain

    for s in segs:
        if s in used:
            continue
        # walk back to the start of the chain
        first = s
        seen = {s}
        while True:
            n = net.a[first]
            lst = ends[n]
            if len(lst) != 2 or n in breaks:
                break
            o = lst[0] if lst[1] == first else lst[1]
            if o in seen or o in used or net.b[o] != n or not same(o, first):
                break
            seen.add(o)
            first = o
        grow(first)
        # the forward walk can stop before it gets back to s (64-road cap, ring rule):
        # whatever it didn't reach starts chains of its own, so no road is ever dropped
        while s not in used:
            grow(next(m for m in seen if m not in used))
    return out


SHORT_RUN = 1000        # metres


def even_out_classes(net):
    """Speed limits and the town/country estimate change for a few hundred metres at a time,
    and every change cuts a zoomed-out road in two: level 1 had 9,790 mid-road junctions to
    the factory's 4,202 (doc 34). A run shorter than SHORT_RUN takes the type of the longer
    road beside it. One-way direction, ramps, divided and toll roads stay as they are."""
    plain = (0xB, 0xC)
    fixed = 0x30 | cn.TOLL
    alike = lambda o, s: (net.group[o] == net.group[s] and net.cls[o] & fixed == net.cls[s] & fixed
                          and (net.cls[o] & 0xF == net.cls[s] & 0xF
                               or (net.cls[o] & 0xF in plain and net.cls[s] & 0xF in plain)))
    for top in (1, 2, 3):
        segs = [s for s in range(net.n_segs) if net.group[s] <= top]
        for chain in merge_chains(net, segs, alike).values():
            if max(net.group[chain[0]], 1) != top:      # done on its own level
                continue
            runs = [[net.cls[s], 0, [s]] for s in chain]
            for run in runs:
                run[1] = cn.line_metres(net.points(run[2][0]))
            while True:
                k = 1
                while k < len(runs):            # join neighbours of one type
                    if runs[k][0] == runs[k - 1][0]:
                        _cls, metres, segs_there = runs.pop(k)
                        runs[k - 1][1] += metres
                        runs[k - 1][2] += segs_there
                    else:
                        k += 1
                k = min(range(len(runs)), key=lambda i: runs[i][1])
                if len(runs) == 1 or runs[k][1] >= SHORT_RUN:
                    break
                runs[k][0] = max(runs[max(k - 1, 0):k] + runs[k + 1:k + 2], key=lambda run: run[1])[0]
            for cls, _metres, segs_there in runs:
                for s in segs_there:
                    net.cls[s] = cls
                    net.urban[s] = bool(cls & 0x8000)


def face_one_way(net):
    """Turn two-way roads that OSM draws in opposite directions to run the same way, so
    merge_chains can join them (the direction a two-way road is stored in means nothing)."""
    for top in (1, 2, 3, 4):
        ends = collections.defaultdict(list)
        for s in range(net.n_segs):
            if net.group[s] <= top:
                ends[net.a[s]].append(s)
                ends[net.b[s]].append(s)
        faced = set()
        for first in range(net.n_segs):
            if net.group[first] != top and (top > 1 or net.group[first] > 1):
                continue
            if first in faced or net.cls[first] & 0x30:
                continue
            faced.add(first)
            for side in ("b", "a"):             # onwards from both of its ends
                s = first
                while True:
                    n = getattr(net, side)[s]
                    near = [o for o in ends[n] if o != s]
                    if len(near) != 1 or near[0] in faced or net.cls[near[0]] & 0x30 \
                            or net.group[near[0]] != net.group[s]:
                        break
                    s = near[0]
                    faced.add(s)
                    if getattr(net, side)[s] == n:
                        net.a[s], net.b[s] = net.b[s], net.a[s]
                        net.shape[s] = net.shape[s][::-1]


def chain_points(net, chain):
    pts = [(net.x[net.a[chain[0]]], net.y[net.a[chain[0]]])]
    for s in chain:
        pts += net.shape[s]
        pts.append((net.x[net.b[s]], net.y[net.b[s]]))
    return pts


def chain_ends(net, chain):
    return net.a[chain[0]], net.b[chain[-1]]


def overlapping(loc, rect):
    """Leaves of `loc` that overlap rect. Probes every loc.min cell inside rect, at a step
    no bigger than rect itself (a rect smaller than loc.min used to be probed outside
    itself and could be listed under the wrong coarse tile)."""
    x0, y0, w, h = rect
    out = set()
    step = min(loc.min // 2, w, h)        # the finer tile's short side, at most
    for x in range(x0, x0 + w, step):
        for y in range(y0, y0 + h, step):
            k = loc.find(x + step // 2, y + step // 2)
            if k is not None:
                out.add(k)
    return sorted(out)


def simplify(pts, tol):
    """Douglas-Peucker on absolute points (ends kept). A closed line (both ends at one
    point) keeps its farthest point too, so a ring never collapses to no length."""
    if len(pts) <= 2:
        return pts
    if pts[0] == pts[-1]:
        far = max(range(1, len(pts) - 1), key=lambda k: abs(pts[k][0] - pts[0][0]) + abs(pts[k][1] - pts[0][1]))
        return simplify(pts[:far + 1], tol) + simplify(pts[far:], tol)[1:]
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = pts[i], pts[j]
        dx, dy = x2 - x1, y2 - y1
        L = (dx * dx + dy * dy) ** 0.5 or 1.0
        best, bk = -1.0, None
        for k in range(i + 1, j):
            d = abs(dy * (pts[k][0] - x1) - dx * (pts[k][1] - y1)) / L
            if d > best:
                best, bk = d, k
        if bk is not None and best > tol:
            keep[bk] = True
            stack += [(i, bk), (bk, j)]
    return [p for p, k in zip(pts, keep) if k]


# ---- layout and assembly ---------------------------------------------------------

class Blob:
    """A unit whose logical bytes don't depend on addresses (or are patched by fn)."""

    def __init__(self, key, table, data_fn, size, compress=True):
        self.key, self.table, self.data_fn, self._size, self.compress = key, table, data_fn, size, compress

    def size_bytes(self):
        return self._size

    def logical(self, addr, unit_header):
        return self.data_fn(addr, unit_header)


MOST_LAYOUTS = 30       # a unit never gets a smaller place than before, so it settles well before


def assemble(factory, units, fixed, start):
    """Lay out units from `start`, filling up to each reserved range in `fixed`
    (sorted (lo, hi) pairs, e.g. the POI slab, the routing block and the background
    block) and resuming after it. Returns the new carindb, a bytearray. Units: objects with
    key, table, size_bytes(), logical(addr, hdr)."""
    db = factory.db
    est = {}          # key -> pages on disc
    enc = {}

    def encode(u, addr):
        logical_len = u.size_bytes()
        pages_l = -(-logical_len // PAGE)
        hdr = struct.pack(">IHH", 0, u.table, 0)
        data = u.logical(addr, hdr)
        data = data.ljust(pages_l * PAGE, b"\0")
        if getattr(u, "street", False):
            try:
                body = carin_codec_e.pack_street(data)
            except carin_codec_e.CannotPack as why:
                log(f"street tile {u.key} zipped instead: {why}")
            else:
                if -(-(8 + len(body)) // PAGE) < pages_l:
                    return data[:8], body, pages_l, carin.CODEC_E
                return data[:8], data[8:], pages_l, carin.STORED
        if getattr(u, "compress", True):
            body = zlib.compress(data[8:], 9)
            if 8 + len(body) < len(data) - PAGE or getattr(u, "force_zlib", False):
                return data[:8], body, pages_l, carin.ZLIB
        return data[:8], data[8:], pages_l, carin.STORED

    place = {}

    # units pinned to a factory address and slot (the grids): reserved like the fixed
    # ranges, written by us rather than copied
    pinned = [u for u in units if getattr(u, "pin", None)]
    units = [u for u in units if not getattr(u, "pin", None)]
    copied = list(fixed)
    fixed = sorted(copied + [(u.pin[0], u.pin[0] + u.pin[1] * PAGE) for u in pinned])

    def layout():
        place.clear()
        pos = start
        order = []
        for u in pinned:
            place[u.key] = u.pin
            order.append(("unit", u.pin[0], u))
        ri = 0
        for u in units:
            p = est[u.key]
            while True:
                if ri < len(fixed) and pos + p * PAGE > fixed[ri][0]:
                    # skip every reserved range this unit would touch (a unit starting exactly
                    # on a range's first byte used to be written over the kept factory data)
                    if pos < fixed[ri][0]:
                        order.append(("fill", pos, (fixed[ri][0] - pos) // PAGE))
                    pos = max(pos, fixed[ri][1])
                    ri += 1
                elif pos in factory.by and factory.by[pos].pages == p:
                    # never the address and size of a factory unit: with the same disc number
                    # the car's unit can take the original's block for ours (docs/vz/41)
                    order.append(("fill", pos, 1))
                    pos += PAGE
                else:
                    break
            place[u.key] = (pos, p)
            order.append(("unit", pos, u))
            pos += p * PAGE
        for lo, hi in fixed[ri:]:
            if pos < lo:
                order.append(("fill", pos, (lo - pos) // PAGE))
            pos = max(pos, hi)
        return order, pos

    def addr(key):
        pos, p = place[key]
        return (pos >> 8) << 8 | p

    # pass 0: sizes with dummy addresses; nothing may unpack to more than the factory's
    # 32 KB (for the stored and zlib codecs)
    for u in units + pinned:
        place[u.key] = (0, 1)
    for u in units + pinned:
        size = u.size_bytes()
        if size > MAX_LOGICAL:
            raise RuntimeError(f"a table {u.table:#04x} unit unpacks to {size:,} bytes; no factory "
                               f"unit in these codecs exceeds {MAX_LOGICAL:,}")
    for u in pinned:
        est[u.key] = u.pin[1]
    street = []         # packed the original's way: the size doesn't change with the addresses
    for u in units:
        h, body, pl, codec = encode(u, lambda k: 0x01000101)
        if codec == carin.CODEC_E:
            street.append(u)
        est[u.key] = -(-(8 + len(body)) // PAGE) + (1 if codec == carin.ZLIB and (8 + len(body)) % PAGE > PAGE - 64 else 0)
    sized = {u.key for u in street}
    for attempt in range(MOST_LAYOUTS):
        order, end = layout()
        grew = False
        for kind, pos, u in order:
            if kind != "unit" or u.key in sized:
                continue
            h, body, pl, codec = encode(u, addr)
            need = -(-(8 + len(body)) // PAGE)
            if getattr(u, "pin", None):
                if need > u.pin[1]:
                    raise RuntimeError(f"{u.key} takes {need} pages; its place on the disc has {u.pin[1]}")
                enc[u.key] = (body, pl, codec)
                continue
            if need > est[u.key]:
                est[u.key] = need
                grew = True
            enc[u.key] = (body, pl, codec)
        if not grew:
            break
        log(f"layout: some units grew, pass {attempt + 2}")
    else:
        raise RuntimeError("layout did not settle")
    for u in street:
        _h, body, pl, codec = encode(u, addr)
        if codec != carin.CODEC_E or 8 + len(body) > est[u.key] * PAGE:
            raise RuntimeError(f"street tile {u.key} changed size with its addresses")
        enc[u.key] = (body, pl, codec)
    out = bytearray(db[:start])
    out += bytes(max(end, len(db)) - start)
    for lo, hi in copied:
        out[lo:hi] = db[lo:hi]
    prev = None
    for kind, pos, u in order:
        if kind == "fill":
            p = u
            while p > 0:
                k = min(p, 0xFF)
                owner = prev if prev is not None else pos
                struct.pack_into(">IHH", out, pos, ((owner >> 8) << 8) | k, 0x05, 0)
                prev, pos, p = pos, pos + k * PAGE, p - k
            continue
        body, pl, codec = enc.pop(u.key)
        c = (codec << 8) | (0 if codec == carin.STORED else pl)
        out[pos:pos + 8] = struct.pack(">IHH", addr(u.key), u.table, c)
        out[pos + 8:pos + 8 + len(body)] = body
        prev = pos
    if end > len(db):
        # overflow went after the fixed block; the file ends where the last unit does
        del out[end:]
    return out, place


def unlink_traffic(db, place_size, kept=frozenset()):
    """Take the street tile addresses out of the places traffic messages speak of. They are the
    original disc's, and lead the unit to whatever is there now. A place with none is ordinary:
    so are 1,207 of the 2007 disc's 5,262 (docs/vz/41). kept: the original's street tiles that are still there."""
    new = bytearray(db)
    for u in carin.units(db):
        if u.table != TRAFFIC_TABLE:
            continue
        logical = bytearray(carin.decode(db, u))
        first, count = struct.unpack_from(">HH", logical, 8)
        for k in range(count):
            at = first + k * place_size + TRAFFIC_TILES
            tiles = struct.unpack_from(">II", logical, at)      # two tile addresses, and then a road in each
            if not all(t >> 8 << 8 in kept for t in tiles if t):
                logical[at:at + 12] = bytes(12)
        new[u.off:u.off + u.size] = carin.encode_in_place(u, bytes(logical))
    return bytes(new)


def finished_disc(img, factory, kept, new):
    """The disc image with the new map in it. Raises where the map isn't what the disc's signature allows (docs/vz/43), or
    another country's part of it has changed (docs/vz/44)."""
    new = unlink_traffic(new, factory.layout.traffic_size, kept.units)
    carin_country.check_signed(factory.db, new)
    built = Factory(new)
    carin_country.check_lists(factory.demands, built)
    kept.check(factory, built)
    disc = carin_iso.replace_db(img, new)
    carin_country.check_files(img, disc)
    return disc


class TileUnit:
    def __init__(self, rec, net):
        self.rec, self.net = rec, net
        self.key = rec.key
        self.table = rec.level.table
        self.street = rec.level.detail and not STORED_TILES
        self.compress = not (STORED_TILES and rec.level.detail)

    def size_bytes(self):
        return self.rec.size_bytes

    def logical(self, addr, unit_header):
        return self.rec.logical(self.net, addr, unit_header)


def make_labels(net, boundaries):
    """segment -> (suburb, state) from OSM admin areas (levels 9 and 4)."""
    from . import osm_names
    if boundaries is None:
        none = lambda s: ("", "")
        none.point = lambda x5, y5: ("", "")
        return none
    loc = osm_names.Localities(boundaries)
    states = [a for a in boundaries if a.level == 4]
    st_idx = osm_names.AreaIndex(states, cell=50000)
    cache = {}
    # no place on the factory disc has a full stop: "No. 4 Branch"
    name = lambda area: cn.ascii_name(area.name.replace(".", ""))

    def to5(x, y):
        return int(round((x * 1.8e-7 - 30.0) * 1e5)), int(round(y * 1.8e-7 * 1e5))

    def labels(s):
        if s in cache:
            return cache[s]
        sh = net.shape[s]
        if sh:
            x, y = sh[len(sh) // 2]
        else:
            x = (net.x[net.a[s]] + net.x[net.b[s]]) // 2
            y = (net.y[net.a[s]] + net.y[net.b[s]]) // 2
        x5, y5 = to5(x, y)
        i = loc.find(x5, y5)
        place = name(loc.loc[i]) if i is not None else ""
        j = st_idx.find(x5, y5)
        state = name(states[j]) if j is not None else ""
        cache[s] = shared((place, state))
        return cache[s]

    def point(x5, y5):
        """(suburb, state) at a point in deg * 1e5 (POIs)."""
        i = loc.find(x5, y5)
        j = st_idx.find(x5, y5)
        return (name(loc.loc[i]) if i is not None else "",
                name(states[j]) if j is not None else "")
    labels.point = point
    return labels


class NearIndex:
    """Nearest point of a set, in metres (rough, for the street header words)."""
    CELL = 0x40000

    def __init__(self, pts):
        self.g = collections.defaultdict(list)
        for p in pts:
            self.g[(p[0] // self.CELL, p[1] // self.CELL)].append(p)

    def dist(self, x, y):
        cx, cy = x // self.CELL, y // self.CELL
        best = None
        for r in range(0, 64):
            for i in range(cx - r, cx + r + 1):
                for j in range(cy - r, cy + r + 1):
                    if max(abs(i - cx), abs(j - cy)) != r:
                        continue
                    for p in self.g.get((i, j), ()):
                        d = math.hypot((p[0] - x) * 0.82, p[1] - y)
                        if best is None or d < best:
                            best = d
            if best is not None and best <= r * self.CELL:
                break
        if best is None:             # further off than the cells searched (about 300 km)
            best = min(math.hypot((p[0] - x) * 0.82, p[1] - y) for pts in self.g.values() for p in pts)
        return int(best * 1.8e-7 * 110574)


class CompassField:
    """Compass correction by place: street header 0x6C, the magnetic declination in whole degrees (0-359),
    and 0x6E, which is 10, or 0xFFFF where the disc gives none (V19). Taken from the nearest factory
    street tile: Perth 359, Darwin 4, Adelaide 8, Melbourne 12, Sydney 13, Hobart 14 (doc 34). V14 has
    340 in Brisbane and 327 in Sydney, which can't be right (doc 40): those tiles are passed over."""
    AUSTRALIA = (355, 15)               # nowhere further west or east of true north, in degrees

    def __init__(self, samples):
        west, east = self.AUSTRALIA
        self.samples = [s for s in samples if s[1][0] <= east or s[1][0] >= west]       # [((x, y), (0x6C, 0x6E))]

    @classmethod
    def of(cls, factory):
        samples = []
        for u in factory.units:
            if u.table == 0x00:
                b = factory.raw(u.off)
                x0, y0, x1, y1 = struct.unpack_from(">iiii", b, 0x44)
                samples.append((((x0 + x1) // 2, (y0 + y1) // 2), struct.unpack_from(">HH", b, 0x6C)))
        return cls(samples)

    def at(self, x, y):
        return min(self.samples, key=lambda s: (s[0][0] - x) ** 2 + (s[0][1] - y) ** 2)[1]


def head_words(rect, rec, near):
    """Street header 0x60, 0x64, 0x68. On the factory they track the distance from the tile
    to the nearest level-1, level-2 and level-3 node (rank correlation 0.83; equal when one
    node is nearest for all three); the exact formula isn't known (doc 32). Here: the
    largest such distance in metres over the tile's corners and centre, never 0."""
    x0, y0, w, h = rect
    probe = [(x0, y0), (x0 + w, y0), (x0, y0 + h), (x0 + w, y0 + h), (x0 + w // 2, y0 + h // 2)]
    return tuple(max(1, max(near[n].dist(x, y) for x, y in probe)) for n in (1, 2, 3))


def isolated_roads(tiles):
    """Every factory tile has a neighbour (doc 31, 2.12). Roads in a tile that has none
    (an island, or a scrap of national road with nothing else around it on a state disc)
    are left out: on the street level everywhere, on a coarse level there and above."""
    excl = collections.defaultdict(set)
    for key, rec in tiles.items():
        if rec.pieces and not rec.bnodes:
            segs = {m for p in rec.pieces for m in rec.members.get(p.seg, (p.seg,))}
            for num in ((1, 2, 3, 6) if key[0] == 6 else tuple(n for n in (1, 2, 3) if n <= key[0])):
                excl[num] |= segs
    return excl


def street_junctions(net, tiles):
    """{place: what kind of junction it is on the street level}, the same on every level (doc 32)."""
    roads_at, kinds = collections.Counter(), {}
    for (level, _rect), rec in tiles.items():
        if level == 6:
            for node, place in rec.npos.items():
                roads_at[place] += len(rec.inc[node])
                kinds[place] = cw.junction_kind(roads_at[place], rec.arms(net, node))
    return kinds


def build_db(factory, net, labels, kept, keep_poi=False, states=None, poi_cache=None, airports=(frozenset(), ()),
             addresses=()):
    """poi_cache, addresses: the files, read when they're needed and not kept."""
    levels, tiles, node_levels = build_levels(net, labels, factory)
    excl = isolated_roads(tiles)
    for _pass in range(6):
        if not excl:
            break
        log(f"leaving out roads in tiles with no neighbour: "
            + ", ".join(f"level {n}: {len(v):,}" for n, v in sorted(excl.items())) + "; rebuilding")
        log("streets among them: " + ", ".join(sorted({", ".join(filter(None, (net.name[s], labels(s)[0])))
                                                       for s in excl[6] if net.name[s]})))
        let_go(tiles)
        del levels, tiles, node_levels          # never two sets in memory
        levels, tiles, node_levels = build_levels(net, labels, factory, excl)
        more = isolated_roads(tiles)
        for n, v in more.items():
            excl[n] |= v
        if not more:
            break
    for rec in tiles.values():
        rec.prepare(net, labels, node_levels)
    if addresses:
        found = carin_numbers.number(net, tiles, *addresses, read=read_cache)
        log("house numbers: " + ", ".join(f"{k} {v:,}" for k, v in sorted(found.items())))
    # boundary node offsets, for the partner pointers
    boff = {}
    for key, rec in tiles.items():
        for j, k in enumerate(rec.bnd):
            boff[(key[0], key[1], k)] = rec.offs[6] + 16 * j

    def partner(lvnum):
        return lambda pkey, prect: boff[(lvnum, prect, pkey)]
    # node positions per level and the kind of junction each is on the street level, for the
    # node flags (doc 32)
    pos = {num: set() for num in (1, 2, 3, 6)}
    for key, rec in tiles.items():
        pos[key[0]].update(rec.npos.values())
    kinds = street_junctions(net, tiles)
    coarser = {6: (3, 2, 1), 3: (2, 1), 2: (1,), 1: ()}

    def coarsest(P, lvnum):
        top = lvnum
        for c in coarser[lvnum]:
            if P not in pos[c]:
                break
            top = c
        return top
    near = {num: NearIndex(pos[num]) for num in (1, 2, 3)}
    compass = CompassField.of(factory)
    for key, rec in tiles.items():
        rec.partner_off = partner(key[0])
        rec.street_junction = lambda P, roads: kinds[P] if P in kinds else cw.junction_kind(roads)
        rec.coarsest_level = coarsest
        if rec.level.detail:
            rec.head_words = head_words(key[1], rec, near)
            x0, y0, w, h = key[1]
            rec.compass = compass.at(x0 + w // 2, y0 + h // 2)
    big = max(rec.size_bytes for rec in tiles.values())
    log(f"tiles: {len(tiles):,}, largest {big:,} bytes")
    if big > MAX_LOGICAL:
        raise RuntimeError(f"a tile is {big:,} bytes; no factory unit unpacks to more than "
                           f"{MAX_LOGICAL:,}. Lower the level budget or simplify harder")
    units = []
    hns = []
    for num in (1, 2, 3, 6):
        for key in sorted(k for k in tiles if k[0] == num):
            rec = tiles[key]
            units.append(TileUnit(rec, net))
            if rec.numbers:
                hns.append(cw.HouseNumbers(rec))
    units += hns
    grids = {}
    for num in (1, 2, 3, 6):
        lv = levels[num]
        g, cells = factory.grid_of(num, lv.root_entry, lv.cell, [k for k in tiles if k[0] == num])
        grids[lv.root_entry] = g
        units += g + cells
    # POI layer: every cell empty (or, with keep_poi, the factory's own POI layer
    # is preserved byte for byte and root entry 1 keeps the factory address)
    poi_links = {}
    if poi_cache is not None:
        lv = levels[6]
        poi_cell = factory.grid_cached(1)[0]
        pu, ptiles, poi_links, report = carin_poi.build(
            net, tiles, lambda seg: seg in lv.on_disc, lambda seg: lv.chain_of[seg], labels.point,
            states, read_cache(poi_cache), poi_cell, airports, progress=log,
            header=factory.layout.header, kinds=factory.layout.kinds, wanted=factory.demands.lists,
            room=kept.room(factory.demands.lists[0][1].address), under=kept.without_ours(factory, factory.demands.lists[0][1].address))
        log("POIs: " + ", ".join(f"{k} {v:,}" for k, v in report.items()))
        g, cells = factory.grid_of("poi", 1, poi_cell, ptiles)
        grids[1] = g
        units += pu + g + cells
    elif not keep_poi:
        poi_cell = factory.grid_cached(1)[0]
        g, cells = factory.grid_of("poi", 1, poi_cell, [])
        grids[1] = g
        units += g + cells
    build_db.poi_links = poi_links
    return units, grids, tiles


def patch_root(factory, db, grids):
    u = factory.by[factory.layout.root]
    root = bytearray(carin.decode(db, u))
    for entry, g in grids.items():
        struct.pack_into(">I", root, factory.layout.layers + factory.layout.layer_size * entry, g[0])
    return carin.encode_in_place(u, bytes(root))


# the factory's order on the disc: place search first, then streets, POIs and the map from the
# street level up, each level's grid cells ahead of its tiles
DISC_ORDER = (0x0D, 0x0C, 0x0F, 0x0E, carin_layout.NUMBER_TABLE, 0x11, 0x10, ("cell", "poi"), 0x06, ("cell", 6), 0x04, 0x00,
              ("cell", 3), 0x03, ("cell", 2), 0x02, ("cell", 1), 0x01)


# a map too big for the space before the licensing block: only the street level runs past it
OVERFLOW_ORDER = tuple(k for k in DISC_ORDER if k not in (0x04, 0x00)) + (0x04, 0x00)


def disc_order(unit, order=DISC_ORDER):
    return order.index(("cell", unit.key[1]) if unit.table == 0x09 else unit.table)


def nearest_first(spot):
    """The overflow order, with the street level by distance from spot (lon, lat), each tile's house numbers beside it:
    what fits before the licensing block is then one whole area, not a strip of the west coast."""
    x, y = carin.from_lonlat(*spot)
    squeeze = math.cos(math.radians(spot[1]))
    street = {0x00, 0x04}

    def order(unit):
        if unit.table not in street:
            return 0, disc_order(unit, OVERFLOW_ORDER)
        tile = unit.key[1] if unit.table == 0x04 else unit.key
        left, bottom, width, height = tile[1]
        return 1, math.hypot((left + width / 2 - x) * squeeze, bottom + height / 2 - y), tile, -unit.table
    return order


MAP_RELEASES = (27, 32, 34)     # the layouts of the 2004 disc, V12, and V14 and V19: those the builder knows


def main(argv=None):
    global STORED_TILES, DETAIL_SHAPE_TOL
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("iso")
    ap.add_argument("out")
    ap.add_argument("--roads", required=True, help="roads6_AU.pickle from an OpenLion build: roads, "
                    "car ferries and banned turns")
    ap.add_argument("--boundaries", help="boundaries3_AU.pickle (suburb and state names)")
    ap.add_argument("--bbox", nargs=4, type=float, help="lon0 lat0 lon1 lat1 (test builds)")
    ap.add_argument("--db-only", action="store_true", help="write carindb instead of an ISO")
    ap.add_argument("--keep-factory-poi", action="store_true",
                    help="keep the factory POI layer (0x06/0x10/0x11) byte for byte at its "
                         "factory offset, instead of an empty POI layer")
    ap.add_argument("--pois", help="pois3_AU.pickle from an OpenLion build: current OSM POIs "
                    "replace the factory ones (each linked to the road it sits on)")
    ap.add_argument("--addresses", nargs="+", default=(), help="house numbers from an OpenLion build: "
                    "addr1_AU.pickle and, for the streets OSM has none on, gnaf1_AU.pickle")
    ap.add_argument("--airports", help="major airports and their terminals from tools/carin_research/"
                    "extract_airports.py; without them most are too far from a road to be kept")
    ap.add_argument("--states", help="state disc: full street detail only for these states, "
                    "e.g. VIC or VIC,TAS (needs --boundaries); major roads stay national")
    ap.add_argument("--stored-tiles", action="store_true",
                    help="store street-level tiles unpacked")
    ap.add_argument("--detail-tol", type=float, default=DETAIL_SHAPE_TOL,
                    help="detail shape tolerance in tile steps of about 1.3 m (default %(default)s)")
    ap.add_argument("--allow-overflow", action="store_true",
                    help="let units go past the licensing block when the map doesn't fit "
                         "before it. V9.80 reads there; no disc that did this has had a good signature in the car")
    ap.add_argument("--first", nargs=2, type=float, metavar=("LON", "LAT"),
                    help="with --allow-overflow: the streets nearest here go before the licensing block")
    a = ap.parse_args(argv)
    if a.first and not a.allow_overflow:
        ap.error("--first needs --allow-overflow")
    STORED_TILES, DETAIL_SHAPE_TOL = a.stored_tiles, a.detail_tol
    img = open(a.iso, "rb").read()
    base = carin.edition(img)
    if base.map_release not in MAP_RELEASES:
        raise SystemExit(f"this disc ({base.name}) has map release {base.map_release}. "
                         f"The builder knows {', '.join(map(str, MAP_RELEASES))}.")
    factory = Factory(carin.read_db(img)[1])
    if carin_poi.is_ours(factory.db):
        raise SystemExit("OpenLion made this disc. Build from the original disc instead.")
    del img                                 # not needed until the map is ready
    cn.use_world(factory.layout.world, factory.street_cell())
    log(f"base disc: {base.name}, map release {base.map_release}")
    new, over, kept = new_map(a, factory)       # the roads and tiles are gone before the disc's copies are made
    log(f"carindb: {len(new):,} bytes ({len(factory.db):,} before); {over:,} units past the licensing block")
    if not carin_poi.is_ours(new):
        log("OpenLion HQ isn't on this disc: OpenLion won't know it as its own")
    if over and not a.allow_overflow:
        raise SystemExit(f"{over:,} units don't fit before the licensing block. Shrink the build, or pass --allow-overflow.")
    disc = finished_disc(open(a.iso, "rb").read(), factory, kept, new)
    log("everything the disc's signature covers is unchanged")
    open(a.out, "wb").write(new if a.db_only else disc)
    log(f"wrote {a.out}")
    return 0


def new_map(a, factory):
    """The carindb main's options ask for, how many of its units are past the licensing block, and what it keeps of the
    original's (carin_kept.Kept)."""
    log("reading OSM roads")
    c = pickle.load(open(a.roads, "rb"))
    bbox = tuple(int(v * 1e5) for v in a.bbox) if a.bbox else None
    kept = carin_kept.Kept.of(factory)
    if kept.units:
        log(f"another country's map stays as it is: {len(kept.units):,} units")
    coverage = factory.coverage(kept)
    log(f"factory map area: {coverage[0] / 1e5:.2f}..{coverage[2] / 1e5:.2f} E, "
        f"{coverage[1] / 1e5:.2f}..{coverage[3] / 1e5:.2f}")
    boundaries = pickle.load(open(a.boundaries, "rb")) if a.boundaries else None
    states = {STATES[x.strip().upper()] for x in a.states.split(",")} if a.states else None
    leave_out_driveways(c)
    lanes = lanes_near(c.ways, boundaries, states)
    restrictions = carin_turns.signs(c.restrictions)
    net = cn.build_net(c.ways, bbox, progress=log, coverage=coverage, lanes=lanes,
                       via=carin_turns.via_nodes(restrictions), consume=True)
    del c, lanes
    net.bans = carin_turns.for_disc(net, restrictions, log)
    log(f"network: {net.n_segs:,} roads, {len(net.x):,} nodes")
    labels = make_labels(net, boundaries)
    join_up(net, labels, states)
    forget_lanes(net)
    if a.pois and a.keep_factory_poi:
        raise SystemExit("--pois replaces the factory POIs; don't combine it with --keep-factory-poi")
    if not (a.pois or a.keep_factory_poi):
        raise SystemExit("--pois or --keep-factory-poi is needed: the disc's signed country record speaks of places")
    units, grids, tiles = build_db(factory, net, labels, kept, keep_poi=a.keep_factory_poi, states=states,
                                   poi_cache=a.pois,
                                   airports=pickle.load(open(a.airports, "rb")) if a.airports else (frozenset(), ()),
                                   addresses=a.addresses)
    from . import carin_search
    units += carin_search.build(factory, net, tiles, labels, kept, build_db.poi_links, log)
    pinned = [g for gs in grids.values() for g in gs]
    order = OVERFLOW_ORDER if a.allow_overflow else DISC_ORDER
    units = pinned + sorted((u for u in units if u.table != 0x08),
                            key=nearest_first(a.first) if a.first else lambda u: disc_order(u, order))
    # every grid at its factory address, in its factory slot sizes, stored like the
    # factory's: then the root is the factory's own, and the unit never has to find a
    # grid's later units anywhere a factory disc doesn't put them (docs/vz/30)
    for entry, gs in grids.items():
        slots = factory.grid_cached(entry)[2]
        if len(slots) != len(gs):
            raise RuntimeError(f"root entry {entry}: {len(gs)} grid units, factory has {len(slots)}")
        for g, off in zip(gs, slots):
            g.pin = (off, factory.by[off].pages)
            g.compress = g.force_zlib = False
            g.kept = kept.squares.get(entry, {})
    fixed = [(factory.background_start(), len(factory.db))]
    fixed += kept.spans(factory, {u.pin[0] for u in units if getattr(u, "pin", None)})
    if a.keep_factory_poi:
        poi = factory.span({0x06, 0x10, 0x11}, roots=(1,))
        fixed += [poi]
        # the factory 0x04 units are house numbers for the factory's own detail tiles;
        # rebuilt tiles carry house-number address 0, so nothing reads them: not kept
        log(f"keeping factory POI layer {poi[0]:#x}..{poi[1]:#x}")
    fixed.sort()
    log(f"laying out {len(units):,} units; fixed block from {fixed[0][0]:#x}")
    new, place = assemble(factory, units, fixed, factory.layout.start)
    grid_addr = {e: [(place[g.key][0] >> 8) << 8 | place[g.key][1] for g in gs] for e, gs in grids.items()}
    new[slice(factory.layout.root, factory.layout.country_index)] = patch_root(factory, new, grid_addr)
    let_go(tiles)
    return new, sum(1 for pos, _p in place.values() if pos >= len(factory.db)), kept


if __name__ == "__main__":
    sys.exit(main())

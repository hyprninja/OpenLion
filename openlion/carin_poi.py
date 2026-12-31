"""OSM POIs for a CARiN disc: selection, road links, records (0x10), POI tiles (0x06),
the POI index (0x11) and the per-place category lists. See docs/vz/29_vz_map_disc.md.

Input is the POI read cache of an OpenLion build (pois3_<country>.pickle): a list of
(iQ category, lon * 1e5, lat * 1e5, tags), categories as in osm_poi.RULES.

Every factory POI links to at least one street-level road (none has zero), so a POI is
only written if the road it actually sits on is on the disc:
  - the nearest drivable road in the whole OSM network, within MAX_LINK, is its road;
  - in the disc's state(s) every road is on the disc;
  - interstate, the POI is kept only if its own road is one of the major roads the
    state disc carries nationwide (a servo on the highway, not a cafe one street back).
"""
import collections
import copy
import math
import struct

from . import carin, carin_layout
from . import carin_net as cn
from . import carin_search

# iQ category (osm_poi.RULES) -> CARiN category (docs/vz/29). Missing = left out.
CATEGORY = {
    1: 0x2F, 2: 0x3C, 3: 0x24, 4: 0x16, 5: 0x0C, 6: 0x15, 7: 0x2F, 8: 0x2F, 9: 0x17,
    10: 0x17, 11: 0x19, 12: 0x38, 13: 0x0E, 14: 0x37, 16: 0x23, 17: 0x32, 18: 0x30,
    19: 0x29, 20: 0x3C, 21: 0x2B, 22: 0x16, 23: 0x0D, 24: 0x2A, 25: 0x14, 26: 0x34,
    27: 0x38, 28: 0x33, 29: 0x39, 30: 0x20, 31: 0x14, 32: 0x31, 33: 0x25, 35: 0x26,
    36: 0x31, 38: 0x1F, 39: 0x28, 40: 0x1A, 41: 0x35, 42: 0x2C, 43: 0x26, 45: 0x26,
    46: 0x23, 47: 0x2E, 48: 0x2D, 49: 0x1D, 53: 0x2F, 61: 0x2F, 62: 0x2B, 65: 0x2F,
    66: 0x2F, 67: 0x15, 68: 0x2F, 69: 0x2F, 70: 0x2F,
}
# on a disc whose root doesn't list a kind, where VDO's 2012 disc puts such places: banks with cash
# machines, libraries with council offices, churches with community groups, doctors with hospitals
STAND_IN = {0x17: 0x1E, 0x19: 0x2B, 0x24: 0x18, 0x2D: 0x29, 0x3C: 0x0B}
# a nationwide list a disc can ask for of a kind no place of ours has: the kind it is chosen from, and what its places' names
# should have in them. VDO's 2012 disc has Sydney Opera House, two cultural centres, and national parks and other sights.
CHOSEN_FROM = {0x21: (0x31, "sydney opera house"), 0x22: (0x31, "cultural centre"), 0x27: (0x14, " zoo")}
# name for a POI OSM left unnamed, where the factory has the same habit ("petrol station 7")
DEFAULT_NAME = {0x0C: "petrol station", 0x0E: "car park", 0x17: "atm"}

BRANDED = (0x0C, 0x15, 0x3C)    # petrol, places to stay, car dealers and repairs: the only ones with brands
WELL_KNOWN = 3                  # places a name needs, nationwide, to count as a brand
LEFT, RIGHT, UNSURE = 0, 1, 2   # side of the road, travelling from its node A to node B
ON_THE_ROAD = 2 / 0.02          # nearer than 2 m to the line there is no telling which side

AIRPORT = 0x34
MAX_LINK = 150 / 0.02          # 150 m in CARiN units (1 unit is about 2 cm)
AIRPORT_LINK = 600 / 0.02      # a terminal is set back behind its car parks (factory: up to 603 m)
AIRPORT_GROUNDS = 4000         # a terminal this near (about 4 km, 1e-5 degrees) is the airport's
CELL = 8192                    # road index cell (~165 m)
POI_RECORDS_PER_TILE = 850     # the factory's largest POI tile (24 KB at 28 B a record)
UNIT_BYTES = 24000
# when a smallest-size POI tile still holds too many, the most useful are kept
PRIORITY = (0x0C, 0x29, 0x2A, 0x2E, 0x34, 0x33, 0x35, 0x15, 0x1F, 0x0E, 0x0D, 0x2C, 0x30,
            0x17, 0x1E, 0x2D, 0x16, 0x39, 0x14, 0x20, 0x31, 0x24, 0x18, 0x2B, 0x19, 0x38, 0x1A, 0x1D,
            0x28, 0x23, 0x26, 0x25, 0x27, 0x32, 0x37, 0x22, 0x21, 0x3C, 0x0B, 0x2F, 0x3D)

# The place that marks a disc as OpenLion's, as in the read cache: on the loneliest stretch of the Oodnadatta Track, 17 km from
# the next road. The track is one of the main roads that every disc has, a single state's too.
HQ = (31, 13508911, -2731784, {"name": "OpenLion HQ"})


class Poi:
    __slots__ = ("cat", "x", "y", "name", "brand", "street", "house", "phone", "postcode",
                 "city", "place", "state", "seg", "link", "side", "s0_unit", "s0_off", "terminal")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def is_ours(db):
    """Whether OpenLion made this map."""
    name = _clean(HQ[3]["name"]).encode("ascii")
    return any(name in carin.decode(db, unit).split(b"\0") for unit in carin.units(db) if unit.table == 0x10)


def _clean(s):
    return cn.ascii_name(s or "")[:60]


def _brand(tags):
    return _clean(tags.get("brand", "").split(";")[0])


def well_known(pois):
    """{(category, brand)} for the brands with several places."""
    count = collections.Counter((CATEGORY.get(iq), _brand(tags)) for iq, _x, _y, tags in pois if "brand" in tags)
    return {(cat, brand) for (cat, brand), n in count.items() if cat in BRANDED and brand and n >= WELL_KNOWN}


def _phone(tags):
    p = tags.get("phone") or tags.get("contact:phone") or ""
    p = p.split(";")[0]
    digits = "".join(ch for ch in p if ch.isdigit())
    if not digits:
        return ""
    if digits.startswith("61"):
        return "+" + digits
    if digits.startswith("0"):
        return "+61" + digits[1:]
    return "+61" + digits


def squares_around(x, y, reach):
    """The squares of the road index that hold every road within reach."""
    around = range(-math.ceil(reach / CELL), math.ceil(reach / CELL) + 1)
    return [(x // CELL + dx, y // CELL + dy) for dx in around for dy in around]


class RoadIndex:
    """Nearest drivable road to a point: one that can be reached, if there is any. squares: the
    only ones to index (None: all), to save memory when it's known where it will be asked."""

    def __init__(self, net, squares=None):
        self.net = net
        self.grid = collections.defaultdict(list)
        for s in range(net.n_segs):
            if net.hw[s] == cn.FERRY or (net.hw[s] in cn.SKIP and net.group[s] == cn.LANE_GROUP):
                continue
            pts = net.points(s)
            seen = set()
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                n = int(max(abs(x2 - x1), abs(y2 - y1)) // (CELL // 2)) + 1
                for k in range(n + 1):
                    c = ((x1 + (x2 - x1) * k // n) // CELL, (y1 + (y2 - y1) * k // n) // CELL)
                    if c not in seen and (squares is None or c in squares):
                        seen.add(c)
                        self.grid[c].append(s)

    def nearest(self, x, y, reach=MAX_LINK, usable=lambda s: True):
        best = far = (reach, None)          # among roads that can be driven to, and any others
        for square in squares_around(x, y, reach):
            for s in filter(usable, self.grid.get(square, ())):
                d = dist_to_line(x, y, self.net.points(s))
                if s in self.net.stranded:
                    far = min(far, (d, s), key=lambda found: found[0])
                elif d < best[0]:
                    best = (d, s)
        return far[1] if best[1] is None else best[1]


def dist_to_line(x, y, pts):
    best = math.inf
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        vx, vy = x2 - x1, y2 - y1
        L = vx * vx + vy * vy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - x1) * vx + (y - y1) * vy) / L))
        d = math.hypot(x - (x1 + t * vx), y - (y1 + t * vy))
        if d < best:
            best = d
    return best


def terminal_of(airport, terminals):
    """The airport's largest terminal (x5, y5, size), or None. OSM puts the airport itself in the middle of
    its grounds, out among the runways."""
    near = [t for t in terminals if math.dist(airport, t[:2]) < AIRPORT_GROUNDS]
    return max(near, key=lambda t: t[2]) if near else None


def select(pois, net, on_disc, point_labels, states, progress=None, airports=(frozenset(), ()),
           kinds=carin_layout.ORIGINAL.kinds):
    """pois: the read cache. on_disc(seg) -> True if the road is in the street level.
    point_labels(x5, y5) -> (suburb, state). airports: (names of the major ones, terminals as
    (x5, y5, size)) from tools/carin_research/extract_airports.py. kinds: those the disc has. Returns [Poi]."""
    major, terminals = airports
    placed = set()                  # major airports already on the disc (some are mapped twice)
    brands = well_known(pois)
    spots = [(x5, y5, AIRPORT_LINK if CATEGORY[iq] == AIRPORT else MAX_LINK) for iq, x5, y5, _tags in pois if iq in CATEGORY]
    spots += [(*terminal[:2], AIRPORT_LINK) for terminal in terminals]
    idx = RoadIndex(net, {square for x5, y5, reach in spots for square in squares_around(*cn.to_carin(x5, y5), reach)})
    if progress:
        progress(f"POIs: road index over {len(idx.grid):,} squares")
    out, dropped = [], collections.Counter()
    for k, (iq, x5, y5, tags) in enumerate(pois):
        cat = CATEGORY.get(iq)
        if cat is None:
            dropped["category not carried"] += 1
            continue
        if not (cn.WORLD_5[0] < x5 < cn.WORLD_5[2] and cn.WORLD_5[1] < y5 < cn.WORLD_5[3]):
            dropped["outside the world box"] += 1
            continue
        name = _clean(tags.get("name") or tags.get("brand") or tags.get("operator")) or DEFAULT_NAME.get(cat, "")
        if not name:
            dropped["no name"] += 1
            continue
        big_airport = cat == AIRPORT and name in major
        terminal = terminal_of((x5, y5), terminals) if big_airport else None
        if terminal:
            if (name, terminal) in placed:
                dropped["airport mapped twice"] += 1
                continue
            placed.add((name, terminal))
            x5, y5 = terminal[:2]
        place, state = point_labels(x5, y5)
        x, y = cn.to_carin(x5, y5)
        seg = idx.nearest(x, y, AIRPORT_LINK, on_disc) if big_airport else idx.nearest(x, y)
        if seg is None:
            dropped["no road within 150 m"] += 1
            continue
        if not on_disc(seg):
            dropped["its road isn't on this disc"] += 1
            continue
        home = states is None or state in states
        # many a branded place has the brand for a name and no brand tag
        brand = next((b for b in (_brand(tags), name) if (cat, b) in brands), "")
        out.append(Poi(cat=cat if cat in kinds else STAND_IN[cat], x=x, y=y, name=name, brand=brand,
                       # with no address of its own it is on its road, as on the genuine discs (docs/vz/41)
                       street=_clean(tags.get("addr:street")) or net.name[seg] or next(iter(net.refs[seg]), ""),
                       house=_clean(tags.get("addr:housenumber"))[:10],
                       phone=_phone(tags), postcode="", city=_clean(tags.get("addr:city")) or place or state,
                       place=place, state=state, seg=seg, terminal=terminal[2] if terminal else 0))
        if not home:
            dropped["kept: interstate, on a road the disc carries"] += 1
        if progress and k % 50000 == 0:
            progress(f"POIs: {k:,}/{len(pois):,}")
    return out, dropped


# ---- road links -----------------------------------------------------------------

def link(pois, tiles, chain_of):
    """For each POI, the street-level piece of its road nearest to it: (tile key, road
    offset), and the side of it the POI is on. chain_of(seg) -> the first segment of the merged street-level road holding it."""
    by_chain = {chain_of(poi.seg): [] for poi in pois}
    for key, rec in tiles.items():
        if not rec.level.detail:
            continue
        for i, p in enumerate(rec.pieces):
            if p.seg in by_chain:
                by_chain[p.seg].append((key, rec.offs[4] + 32 * i, p))
    missing = 0
    for poi in pois:
        cands = by_chain[chain_of(poi.seg)]
        if not cands:
            missing += 1
            continue
        key, off, piece = min(cands, key=lambda c: dist_to_line(poi.x, poi.y, c[2].pts))
        poi.link = (key, off)
        poi.side = side_of(poi.x, poi.y, piece.pts)
    return missing


def side_of(x, y, pts):
    """Which side of a road a place is on."""
    if dist_to_line(x, y, pts) < ON_THE_ROAD:
        return UNSURE
    (x1, y1), (x2, y2) = min(zip(pts, pts[1:]), key=lambda stretch: dist_to_line(x, y, stretch))
    return LEFT if (x2 - x1) * (y - y1) > (y2 - y1) * (x - x1) else RIGHT


# ---- 0x10 POI units ---------------------------------------------------------------

class PoiUnit:
    """0x10: name records (s0), 40-byte details (s1), road links (s4), strings."""

    def __init__(self, key, header=carin_layout.ORIGINAL.header):
        self.key, self.table, self.header = key, 0x10, header
        self.pois = []
        self.next = self.prev = None
        self._lay = None

    def strings(self):
        pool, out = {}, bytearray()
        for p in self.pois:
            for s in (p.name, p.place, p.brand, p.street, p.city, p.state, "australia", p.house,
                      p.phone, p.postcode):
                if s and s not in pool:
                    pool[s] = len(out)
                    out += s.encode("ascii", "replace") + b"\0"
        return pool, bytes(out)

    def layout(self):
        if self._lay is None:
            n = len(self.pois)
            s1 = self.header + 8 * n
            s4 = s1 + 40 * n
            sstart = s4 + 8 * n
            self._lay = (n, s1, s4, sstart, self.strings())
        return self._lay

    def size_bytes(self):
        n, s1, s4, sstart, (pool, sb) = self.layout()
        return sstart + len(sb)

    def logical(self, addr, unit_header):
        n, s1, s4, sstart, (pool, sb) = self.layout()
        out = bytearray(sstart)
        out[:8] = unit_header
        struct.pack_into(">HHHHHHHHHH", out, 8, self.header, n, s1, n, 0, 0, 0, 0, s4, n)
        struct.pack_into(">II", out, self.header - 8, addr(self.next) if self.next else 0, addr(self.prev) if self.prev else 0)
        sp = lambda s: sstart + pool[s] if s else 0
        for i, p in enumerate(self.pois):
            # the list names the suburb only when it isn't the town in the details (none of the factory's 140,224)
            suburb = p.place if p.place != p.city else ""
            struct.pack_into(">HHHH", out, self.header + 8 * i, sp(p.name), 0x0002, sp(suburb), s1 + 40 * i)
            struct.pack_into(">iiHHHHHHHIHHHHHHH", out, s1 + 40 * i, p.x, p.y, s4 + 8 * i, 1,
                             sp(p.brand), sp(p.street), sp(p.city), sp(p.state), sp("australia"),
                             0, sp(p.house), 0, 0, sp(p.phone), sp(p.postcode), 0, 0)
            tile, roff = p.link
            struct.pack_into(">IHH", out, s4 + 8 * i, addr(tile), roff, p.side)
        return bytes(out) + sb


def pack_units(leaves, header=carin_layout.ORIGINAL.header):
    """leaves: [[Poi]] in index order; a leaf (a run the index points at) never splits
    across units. Sets each POI's name-record unit and offset; returns the units."""
    units = []
    cur, size = None, 0
    for leaf in leaves:
        est = sum(8 + 40 + 8 + 24 + sum(len(s) + 1 for s in (p.name, p.place, p.brand, p.street,
                                                              p.house, p.phone) if s) for p in leaf)
        if cur is None or (size + est > UNIT_BYTES and cur.pois):
            cur = PoiUnit(("poi", len(units)), header)
            units.append(cur)
            size = header + 64
        for p in leaf:
            p.s0_unit, p.s0_off = cur.key, header + 8 * len(cur.pois)
            cur.pois.append(p)
        size += est
    for a, b in zip(units, units[1:]):
        a.next, b.prev = b.key, a.key
    return units


COUNTRY = ("", "country")       # the group of the lists for the whole country


def nationwide(pois, wanted):
    """Second records for the lists of the whole country, {kind of place: [Poi]}. wanted: [(kind, how many first letters
    its list has)], which the disc's signed country record settles. Airports: every major one on the letters
    with the largest terminals. Of the other kinds one a letter, as nearly always on the originals."""
    lists = {}
    for kind, letters in wanted:
        if kind == AIRPORT:
            choice = sorted((p for p in pois if p.cat == kind and p.terminal), key=lambda p: (-p.terminal, p.name))
        else:
            source, fitting = CHOSEN_FROM.get(kind, (kind, ""))
            choice = sorted((p for p in pois if p.cat == source),
                            key=lambda p: (fitting not in p.name, "australia" not in p.name, p.name, p.x, p.y))
        first = {}
        for p in choice:
            first.setdefault(p.name[0], p)
        if len(first) < letters:
            raise RuntimeError(f"the nationwide list of kind {kind:#x} needs {letters} first letters, and there are {len(first)}")
        kept = list(first)[:letters]
        lists[kind] = [copy.copy(p) for p in (choice if kind == AIRPORT else first.values()) if p.name[0] in kept]
    return lists


class Listing:
    """A list the driver can page through, with its search index: the places of a category in
    a suburb, or those of one brand among them."""

    def __init__(self, key, pois):
        self.key = key
        self.pois = sorted(pois, key=lambda p: (p.name, p.x, p.y))
        self.trie = carin_search.make_trie([p.name for p in self.pois], 0, len(self.pois))

    def leaves(self):
        return [self.pois[lo:hi] for lo, hi in carin_search.leaves(self.trie)]

    def target(self, span):
        first = self.pois[span[0]]
        return first.s0_unit, first.s0_off, span[1] - span[0]


def build(net, tiles, on_disc, chain_of, point_labels, states, cache, cell, airports, progress=None,
          header=carin_layout.ORIGINAL.header, kinds=carin_layout.ORIGINAL.kinds, wanted=(), room=None, under=None):
    """wanted: the nationwide lists the country record speaks of (carin_country.Demands.lists). room, under: the entries
    their block has room for, and what of it stays (carin_kept).
    -> (units, POI tile keys, {(place, state): [(category, (trie unit, offset, count),
    [(brand, (trie unit, offset, count))])]}, report). The POI grid is made by the caller from the tile keys."""
    pois, report = select([*cache, HQ], net, on_disc, point_labels, states, progress, airports, kinds)
    missing = link(pois, tiles, chain_of)
    pois = [p for p in pois if p.link]
    report["no street-level piece found"] += missing
    # tiles first: a tile that can't be split below the grid's smallest cell keeps its
    # 850 most useful POIs, and the rest leave the disc entirely (map and search)
    ptiles, thinned = make_tiles(pois, cell, cell // 32)
    gone = {id(p) for p in thinned}
    pois = [p for p in pois if id(p) not in gone]
    report["thinned from over-full tiles"] = len(thinned)
    # index order: category, place, name; one trie per (place, category)
    groups = collections.defaultdict(list)
    for p in pois:
        groups[(p.cat, p.place, p.state)].append(p)
    of_country = [Listing((kind, *COUNTRY), listed)
                  for kind, listed in nationwide(pois, [(kind, where.count) for kind, where in wanted]).items()]
    lists = [Listing(gk, groups[gk]) for gk in sorted(groups)]
    # a brand's list has its own copies of the records, after everybody's lists of a category
    branded = {cat_list: [Listing(brand, [copy.copy(p) for p in cat_list.pois if p.brand == brand])
                          for brand in sorted({p.brand for p in cat_list.pois if p.brand})] for cat_list in lists}
    in_order = of_country + lists + [b for cat_list in lists for b in branded[cat_list]]
    units = pack_units([leaf for listing in in_order for leaf in listing.leaves()], header)
    trie = carin_search.TrieWriter(0x11, "t11", wanted[0][1].pin if wanted else None, room, under)
    for listing, (_kind, place) in zip(of_country, wanted):
        trie.add_at(place, listing.trie, listing.target)
    where = {listing: trie.add(listing.trie, listing.target) for listing in in_order[len(of_country):]}
    links = collections.defaultdict(list)
    for cat_list in lists:
        cat, place, state = cat_list.key
        if place:
            links[(place, state)].append((cat, where[cat_list], [(b.key, where[b]) for b in branded[cat_list]]))
    report["written"] = len(pois)
    report["home state"] = sum(1 for p in pois if states is None or p.state in states)
    return units + trie.units + ptiles, [t.key for t in ptiles], links, report


# ---- 0x06 POI tiles ----------------------------------------------------------------

class PoiTile:
    """0x06: (0x20, n), u32 0, bbox, 28-byte records, then the brands they name."""

    def __init__(self, rect):
        self.rect = rect
        self.key = ("poitile", rect)
        self.table = 0x06
        self.pois = []

    def brands(self):
        """{brand: its offset in the tile}, in the order the records first name them."""
        out, end = {}, 0x20 + 28 * len(self.pois)
        for p in self.pois:
            if p.brand and p.brand not in out:
                out[p.brand] = end
                end += len(p.brand) + 1
        return out

    def size_bytes(self):
        return 0x20 + 28 * len(self.pois) + sum(len(brand) + 1 for brand in self.brands())

    def logical(self, addr, unit_header):
        x0, y0, w, h = self.rect
        out = bytearray(unit_header) + struct.pack(">HHI", 0x20, len(self.pois), 0)
        out += struct.pack(">iiii", x0, y0, x0 + w, y0 + h)
        brands = self.brands()
        for p in self.pois:
            out += struct.pack(">IHHHHH", addr(p.s0_unit), p.s0_off, (p.x - x0) // cn.Q, (p.y - y0) // cn.Q, p.cat,
                               brands.get(p.brand, 0))
            out += bytes(14)            # 28-byte record
        return bytes(out) + b"".join(brand.encode("ascii") + b"\0" for brand in brands)


POI_TILES_PER_CELL = 25        # the factory's busiest POI grid cell


def make_tiles(pois, cell, min_size):
    """POI tiles inside each grid cell, split like the road tiles (a square into two wide
    halves, a half into two squares), at most POI_RECORDS_PER_TILE each and at most
    POI_TILES_PER_CELL per cell. Where that can't hold everything, the least useful
    categories are thinned first. Returns (tiles, thinned POIs)."""
    rank = {c: i for i, c in enumerate(PRIORITY)}
    by_cell = collections.defaultdict(list)
    for p in pois:
        by_cell[((p.x - cn.OX) // cell, (p.y - cn.OY) // cell)].append(p)
    tiles, dropped = [], []

    def split(rect, ps, out, over):
        if len(ps) <= POI_RECORDS_PER_TILE or not cn.can_split(rect, min_size):
            if len(ps) > POI_RECORDS_PER_TILE:       # can't split further: thin it
                ps = sorted(ps, key=lambda p: (rank.get(p.cat, len(PRIORITY)), p.name))
                over.extend(ps[POI_RECORDS_PER_TILE:])
                ps = ps[:POI_RECORDS_PER_TILE]
            t = PoiTile(rect)
            t.pois = sorted(ps, key=lambda p: (p.x, p.y))     # x then y, as every factory tile
            out.append(t)
            return
        for half in cn.halves(rect):
            hx, hy, hw, hh = half
            sub = [p for p in ps if hx <= p.x < hx + hw and hy <= p.y < hy + hh]
            if sub:
                split(half, sub, out, over)

    for (cx, cy), ps in by_cell.items():
        rect = (cn.OX + cx * cell, cn.OY + cy * cell, cell, cell)
        ps = sorted(ps, key=lambda p: (rank.get(p.cat, len(PRIORITY)), p.name))
        while True:
            out, over = [], []
            split(rect, ps, out, over)
            if len(out) <= POI_TILES_PER_CELL:
                break
            ps = ps[:int(len(ps) * 0.9)]          # least useful categories go first
        dropped.extend(set(map(id, by_cell[(cx, cy)])) - set(map(id, (p for t in out for p in t.pois))))
        tiles.extend(out)
    gone = set(dropped)
    return tiles, [p for p in pois if id(p) in gone]

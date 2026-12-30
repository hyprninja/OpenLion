"""Check a VY/VZ map disc against every rule the factory disc follows (docs 31-33).
    python check_rules.py DISC.iso [DISC2.iso ...]

Works on the factory disc (codec 0x0E street tiles are unpacked with carin_codec_e) and on
rebuilt discs. For each disc, prints every rule as passes / total. Run it on the factory
disc next to a build: a rule the factory passes at 100% must pass at 100% on the build.
Only the map database is read; the background and licensing block is skipped."""
import collections
import heapq
import itertools
import math
import random
import re
import struct
import sys

from common import Disc, Tile, carin
from openlion import carin_codec_e as ce, carin_country
from openlion.carin_write import FORK, JUNCTION, junction_kind
from openlion.carin_layout import NUMBER_TABLE

LIMITS = {0: 253, 3: 34, 2: 54, 1: 67}         # factory's longest road, shape points
SLIP = {1: 1, 8: 1, 2: 2, 9: 2, 3: 3, 10: 3}   # road form -> slip type in word +24
LONGEST_ROAD = 65500                            # metres (factory 65,496; the field stops at 65,535)
# magnetic declination, whole degrees: header word 0x6C near each city (longitude, latitude)
COMPASS = {(115.9, -32.0): 359, (130.8, -12.5): 4, (138.6, -34.9): 8, (145.8, -16.9): 7,
           (153.0, -27.5): 11, (145.0, -37.8): 12, (151.2, -33.9): 13, (147.3, -42.9): 14}
COMPASS_SLACK = 10          # tiles midway between two cities
NO_COMPASS = b"\0\0\xFF\xFF"                # V19 only: no correction given
LEVEL_CODE = {1: 0x0000, 2: 0x4000, 3: 0x8000, 0: 0xC000}


TOLL = 0x40                                     # road class: what "avoid toll roads" goes by
DEAD_END = 0x0100                               # node flags: one road here, counting every street
PAGE = 512
SECTOR = carin.SECTOR
HEADER_SECTORS = (16, 17)
ORIGINAL, V19 = [11175] * 4, [21373]
GENUINE_NUMBERS = (ORIGINAL, [15210], [19408], V19)      # in the order of doc 40, V12 and V14 between them
GRID_HEADER = 16
NO_NUMBER = 0x7FFF
NO_NUMBERS = (NO_NUMBER,) * 4
CONSECUTIVE = 1                                 # house-number scheme: odd and even together
BRANDED = (0x0C, 0x15, 0x3C, 0x0B)              # place categories with brands (0x0B: V19's car dealers)
LENGTH_SAMPLE = 5000                            # zoomed-out roads followed on the street level, a level
LENGTH_SLACK = 60                               # metres past the stored length to look
ON_THE_ROAD = 2 / 0.02                          # 2 m: no telling which side a place is on


def text(b, at):
    return b[at:b.index(b"\0", at)]


class U:
    def __init__(self, off, table):
        self.off, self.table = off, table


def heading(m, no, r):
    p = [(m.nodes[r["A"]]["x"], m.nodes[r["A"]]["y"])] + [(q[0], q[1]) for q in r["shp"]] + \
        [(m.nodes[r["B"]]["x"], m.nodes[r["B"]]["y"])]
    if r["A"] != no:
        p = p[::-1]
    q = next((q for q in p[1:] if q != p[0]), p[-1])
    return math.degrees(math.atan2(q[0] - p[0][0], q[1] - p[0][1])) % 360


def road_line(m, r):
    a, b = m.nodes[r["A"]], m.nodes[r["B"]]
    return [m.abs(a["x"], a["y"])] + [m.abs(q[0], q[1]) for q in r["shp"]] + [m.abs(b["x"], b["y"])]


def compass_off(m):
    """Degrees between a street tile's compass word and the nearest city's."""
    x, y = (m.bbox[0] + m.bbox[2]) / 2 * 1.8e-7 - 30, (m.bbox[1] + m.bbox[3]) / 2 * 1.8e-7
    city = min(COMPASS, key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)
    return abs((struct.unpack_from(">H", m.b, 0x6C)[0] - COMPASS[city] + 180) % 360 - 180)


def road_networks(tiles):
    """Roads in each connected piece of a level, biggest first."""
    parent = {}

    def find(p):
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p
    ends = []
    for m in tiles:
        at = {o: m.abs(nd["x"], nd["y"]) for o, nd in m.nodes.items()}
        for r in m.roads:
            parent[find(at[r["A"]])] = find(at[r["B"]])
            ends.append(at[r["A"]])
    return sorted(collections.Counter(map(find, ends)).values(), reverse=True)


def check_levels(tiles, rule):
    """A zoomed-out road against the street-level roads it stands for (doc 38)."""
    ends = lambda m, r: [m.abs(m.nodes[r[e]]["x"], m.nodes[r[e]]["y"]) for e in "AB"]
    bearings, onward = collections.defaultdict(list), collections.defaultdict(list)
    for m in tiles:
        for r in m.roads if m.L == 0 else ():
            a, b = ends(m, r)
            bearings[a].append(r["rid"] >> 8 & 0xFF)
            bearings[b].append(r["rid"] & 0xFF)
            onward[a].append((b, r["rid"] >> 16, r["g"]))
            onward[b].append((a, r["rid"] >> 16, r["g"]))
    for leaving in bearings.values():
        rule("no two roads leave a junction with the same stored bearing (the original: all but 1)",
             len(set(leaving)) == len(leaving))
    for level in (3, 2, 1):
        roads = [(m, r) for m in tiles if m.L == level for r in m.roads]
        for m, r in roads:
            a, b = ends(m, r)
            for place, bearing in ((a, r["rid"] >> 8 & 0xFF), (b, r["rid"] & 0xFF)):
                rule(f"level {level}: leaves its junction with a street road's stored bearing", bearing in bearings[place],
                     hex(m.u.off))
        for m, r in random.Random(level).sample(roads, min(len(roads), LENGTH_SAMPLE)):
            a, b = ends(m, r)
            rule(f"level {level}: as long as its street roads together (~97%)",
                 shortest(onward, a, b, level, (r["rid"] >> 16) + LENGTH_SLACK) == r["rid"] >> 16, hex(m.u.off))


def shortest(onward, start, end, group, limit):
    """Metres from start to end over street roads of this group or a more important one, or None."""
    best, todo = {start: 0}, [(0, start)]
    while todo:
        metres, place = heapq.heappop(todo)
        if place == end and metres:
            return metres
        if metres > best[place]:
            continue
        for there, length, g in onward[place]:
            if g <= group and metres + length <= min(limit, best.get(there, limit + 1) - 1):
                best[there] = metres + length
                heapq.heappush(todo, (metres + length, there))
    return None


def road_metres(m, r):
    """Length of a road's drawn line in metres."""
    line = road_line(m, r)
    squash = math.cos(math.radians(line[0][1] * 1.8e-7))
    return sum(math.hypot((b[0] - a[0]) * squash, b[1] - a[1]) for a, b in zip(line, line[1:])) * 1.8e-7 * 111195


def load_tiles(d):
    """All road tiles of a disc as plain Tile models (codec 0x0E unpacked)."""
    out = []
    for u in d.units:
        if u.table > 3:
            continue
        raw = d.db[u.off:u.off + u.size]
        if u.codec == carin.CODEC_E:
            b = ce.to_plain(ce.decode_street(raw, u.logical), raw[:8])
        else:
            b = carin.decode(d.db, u)
        out.append(Tile(U(u.off, u.table), b))
    return out


def neighbour_point(box, other):
    """Where the line between the middles of two touching tiles leaves the first, in its units;
    the corner if that is all they share."""
    size = [box[2] - box[0], box[3] - box[1]]
    away = [(other[k] + other[k + 2] - box[k] - box[k + 2]) / 2 for k in (0, 1)]
    if all(other[k] in (box[k + 2], box[k] - other[k + 2] + other[k]) for k in (0, 1)):
        return [size[k] / 64 if away[k] > 0 else 0 for k in (0, 1)]
    reach = min(size[k] / 2 / abs(away[k]) for k in (0, 1) if away[k])
    return [(size[k] / 2 + reach * away[k]) / 64 for k in (0, 1)]


def check_order(tiles, by, rule):
    """The order of the lists in a road tile (docs/vz/42)."""
    for m in tiles:
        where, level = hex(m.u.off), "street" if m.L == 0 else "zoomed out"
        partners = collections.defaultdict(list)
        for off in sorted(o for o, nd in m.nodes.items() if nd["edge"]):
            partners[m.nodes[off]["nb"]].append(m.nodes[off]["po"])
        rule(f"{level}: edge junctions to one neighbour in the same order in both tiles",
             all(offsets == sorted(offsets) for offsets in partners.values()), where)
        neighbours = [struct.unpack_from(">IHH", m.b, m.offs[9] + 8 * k) for k in range(m.t.n9)]
        rule(f"{level}: neighbours in the order the edge junctions name them",
             [n[0] for n in neighbours] == list(partners), where)
        for address, x, y in neighbours:
            px, py = neighbour_point(m.bbox, by[address >> 8 << 8].bbox)
            rule(f"{level}: neighbour's point where the line between the middles leaves the tile (~99.9%)",
                 abs(x - px) <= 0.5 and abs(y - py) <= 0.5, where)
        if m.L:
            continue
        names = {}
        for section, count in ((1, len(m.t.s1)), (2, len(m.t.s2))):
            rows = [struct.unpack_from(">HH", m.b, m.offs[section] + 10 * k) for k in range(1, count - 1)]
            names[section] = [tuple(text(m.b, at) if at else b"" for at in row) for row in rows]
        rule("street: places in alphabetical order, each one once",
             names[1] == sorted(set(names[1])), where)
        rule("street: street records in alphabetical order, nameless ones first",
             names[2] == sorted(names[2]), where)


def check_bans(tiles, by, rule):
    """Banned turns (section 10, doc 35)."""
    bearing = lambda r, end: (r["rid"] if end else r["rid"] >> 8) & 0xFF
    found = {L: set() for L in range(4)}            # (road left: point, bearing; road banned: the same)
    leaving = {L: set() for L in range(4)}
    for m in tiles:
        where, (first, count) = hex(m.u.off), struct.unpack_from(">HH", m.b, 0x30)
        at = {o: m.abs(nd["x"], nd["y"]) for o, nd in m.nodes.items()}
        starts = [r["ptrs"][0] for r in m.roads]
        starts.append(struct.unpack_from(">H", m.b, m.offs[4] + (32 if m.L == 0 else 26) * len(m.roads) + 18)[0])
        rule("banned turns: the roads' lists make up the tile's", not count or (starts[0], starts[-1]) == (first, first + 8 * count), where)
        for r, start, stop in zip(m.roads, starts, starts[1:]):
            leaving[m.L] |= {(at[r["A"]], bearing(r, 0)), (at[r["B"]], bearing(r, 1))}
            if stop > start:
                rule("banned turns: three at most on one road", stop - start <= 24, where)
            for p in range(start, stop, 8):
                address, offset, end = struct.unpack_from(">IHH", m.b, p)
                there = by.get(address >> 8 << 8)
                banned = there.road_at.get(offset) if there else None
                fine = banned is not None and there.L == m.L and end in (0, 1) and banned is not r
                rule("banned turns: name another road of the same level", fine, where)
                if not fine:
                    continue
                left = at[r["B" if end else "A"]]
                point = lambda no: there.abs(there.nodes[no]["x"], there.nodes[no]["y"])
                open_ends = [(math.dist(left, point(banned[k])), n, point(banned[k])) for n, k in enumerate("AB")
                             if banned["cls"] >> 4 & 3 != (1 if n else 2)]
                rule("banned turns: a car could leave the one road and enter the other",
                     open_ends and r["cls"] >> 4 & 3 != (2 if end else 1), where)
                if not open_ends:
                    continue
                _far, enter, entered = min(open_ends)
                found[m.L].add((left, bearing(r, end), entered, bearing(banned, enter)))
    for ban in found[0]:
        for L in (3, 2, 1):
            if ban[:2] in leaving[L] and ban[2:] in leaving[L]:
                rule("banned turns: on every level that has both roads (~99%)", ban in found[L], ban)


def still_joined(tiles):
    """Roads of a level that can be both reached and left without making a banned turn, and
    all of them; then the same for the directions they can be driven in. The unit turns a
    car round only at a node marked as a dead end, on the street level too (doc 36)."""
    number, ends, spots, dead_ends = {}, [], {}, set()
    for m in tiles:
        at = {o: spots.setdefault(m.abs(nd["x"], nd["y"]), len(spots)) for o, nd in m.nodes.items()}
        dead_ends |= {at[o] for o, nd in m.nodes.items() if nd["f"] & 0x0F00 == DEAD_END}
        for r in m.roads:
            number[m.u.off, r["off"]] = len(ends)
            ends.append((at[r["A"]], at[r["B"]], r["cls"] >> 4 & 3))
    banned = set()
    for m in tiles:
        stops = [r["ptrs"][0] for r in m.roads[1:]] + [struct.unpack_from(">H", m.b, 0x30)[0] + 8 * m.t.n10]
        for r, stop in zip(m.roads, stops):
            for p in range(r["ptrs"][0], stop, 8):
                address, offset, end = struct.unpack_from(">IHH", m.b, p)
                came, to = number[m.u.off, r["off"]], number.get((address >> 8 << 8, offset))
                if to is not None and ends[came][end] in ends[to][:2]:
                    banned.add((came, to, ends[came][end]))
    # a drive is 2 x road going from A to B, and 1 more going from B to A
    legal = [ends[drive >> 1][2] != (1 if drive & 1 else 2) for drive in range(2 * len(ends))]
    leaving = collections.defaultdict(list)
    for drive in filter(legal.__getitem__, range(len(legal))):
        leaving[ends[drive >> 1][drive & 1]].append(drive)
    onward, back = {}, collections.defaultdict(list)
    for drive in filter(legal.__getitem__, range(len(legal))):
        came, spot = drive >> 1, ends[drive >> 1][1 - (drive & 1)]
        steps = [o for o in leaving[spot] if o >> 1 != came and (came, o >> 1, spot) not in banned]
        onward[drive] = steps or [drive ^ 1] * (legal[drive ^ 1] and spot in dead_ends)
        for o in onward[drive]:
            back[o].append(drive)

    def reached(start, step):
        seen, stack = {start}, [start]
        while stack:
            for drive in step.get(stack.pop(), ()):
                if drive not in seen:
                    seen.add(drive)
                    stack.append(drive)
        return seen
    best = set()
    for start in onward:
        if start not in best:
            best = max(best, reached(start, onward) & reached(start, back), key=len)
            if len(best) > len(ends) / 2:
                break
    return (len({drive >> 1 for drive in best}), len(ends)), (len(best), sum(legal))


def house_numbers(d, tiles, by, rule):
    """{tile: its number records}; checks the 0x04 units (doc 35)."""
    out = {}
    for m in tiles:
        address = struct.unpack_from(">I", m.b, 0x54)[0] if m.L == 0 else 0
        records = []
        if address:
            b = carin.decode(d.db, d.unit(address))
            first, count, back = struct.unpack_from(">HHI", b, 8)
            rule("house numbers: one record a road, and the unit names its tile",
                 count == len(m.roads) and by.get(back >> 8 << 8) is m, hex(m.u.off))
            records = [struct.unpack_from(">5H", b, first + 10 * k) for k in range(count)]
            rule("house numbers: a unit has some", any(row[:4] != NO_NUMBERS for row in records), hex(m.u.off))
        out[m.u.off] = records
        for k, r in enumerate(m.roads if m.L == 0 else ()):
            flag = m.b[r["off"] + 0x1D] & 1
            rule("house numbers: the road's flag says whether it has any",
                 flag == bool(records and records[k][:4] != NO_NUMBERS), hex(m.u.off))
    return out


def search_range(records):
    """Lowest and highest even and odd number on a run of roads."""
    seen = []
    for *ends, scheme in records:
        there = [n for n in ends if n != NO_NUMBER]
        seen += range(min(there), max(there) + 1) if there and scheme == CONSECUTIVE else there
    out = ()
    for parity in (0, 1):
        these = [n for n in seen if n % 2 == parity]
        out += (min(these), max(these)) if these else (NO_NUMBER, NO_NUMBER)
    return out


def layer_grid(d, entry):
    """Address of a map layer's grid, from the root unit."""
    root = carin.decode(d.db, d.by[d.layout.root])
    return struct.unpack_from(">I", root, d.layout.layers + d.layout.layer_size * entry)[0]


def street_runs(d):
    """The street search's runs of roads: (unit, its tile's centre or None, house numbers, tile, first road, roads).
    From 2007 they have a table of their own, which leaves the centre out (doc 40)."""
    table, at, size, centre = (NUMBER_TABLE, 8, 16, 0) if d.layout.numbers_apart else (0x0E, 16, 24, 8)
    for u in d.units:
        if u.table != table or u.codec == carin.CODEC_E:
            continue
        b = carin.decode(d.db, u)
        first, count = struct.unpack_from(">HH", b, at)
        for o in range(first, first + size * count, size):
            yield (u, struct.unpack_from(">ii", b, o) if centre else None, struct.unpack_from(">4H", b, o + centre),
                   *struct.unpack_from(">IHH", b, o + centre + 8))


def check_grids(d, rule):
    """A grid's units must be where the unit works them out to be: it takes the first one's page
    count for all of them, both their spacing and the cells each one holds (doc 36)."""
    world = d.layout.world[2]
    for entry in range(5):
        address = layer_grid(d, entry)
        first, spacing = address >> 8 << 8, (address & 0xFF) * PAGE
        full = (spacing - GRID_HEADER) // 4
        left = (world // struct.unpack_from(">I", carin.decode(d.db, d.by[first]), 12)[0]) ** 2
        for k in range(-(-left // full)):
            u = d.by.get(first + k * spacing)
            count = struct.unpack_from(">H", carin.decode(d.db, u), 10)[0] if u and u.table == 0x08 else None
            rule("map grids: each unit where the first one's page count puts it", count == min(left, full), hex(first + k * spacing))
            left -= full


def check_places(d, by, rule):
    """Place lists, brands and the side of the road (doc 35)."""
    units = collections.defaultdict(list)
    for u in d.units:
        if u.table in (0x06, 0x0C, 0x10) and u.codec != carin.CODEC_E:
            units[u.table].append((u, carin.decode(d.db, u)))
    for u, b in units[0x0C]:
        (links, count), (brands, brand_count) = struct.unpack_from(">HH", b, 0x14), struct.unpack_from(">HH", b, 0x1C)
        if not count:
            continue
        rows = [struct.unpack_from(">IHHHH", b, links + 12 * k) for k in range(count + 1)]
        rule("place lists: an end mark after the last", rows[-1][:4] == (0, 0, 0, 0)
             and (not brand_count or rows[-1][4] == brands + 12 * brand_count), hex(u.off))
        for row, after in zip(rows, rows[1:]):
            size = after[4] - row[4]
            rule("place lists: brands only for petrol, lodging and cars",
                 size == 0 or size > 0 and size % 12 == 0 and row[3] in BRANDED, hex(u.off))
        for k in range(brand_count):
            address, _offset, n, name, zero = struct.unpack_from(">IHHHH", b, brands + 12 * k)
            rule("place lists: a brand has a name and an index entry",
                 d.unit(address).table == 0x11 and n > 0 and zero == 0 and len(text(b, name)) > 0, hex(u.off))
    for u, b in units[0x06]:
        first, count = struct.unpack_from(">HH", b, 8)
        named = [struct.unpack_from(">HH", b, first + 28 * k + 10) for k in range(count)]
        rule("map places: brands only on petrol, lodging and cars", all(cat in BRANDED for cat, brand in named if brand), hex(u.off))
        pool, end = list(dict.fromkeys(brand for _cat, brand in named if brand)), first + 28 * count
        for brand in pool:
            rule("map places: brand names follow the records in order of first use", brand == end, hex(u.off))
            end = brand + len(text(b, brand)) + 1
    for u, b in units[0x10]:
        listed, count = struct.unpack_from(">HH", b, 8)
        for k in range(count):
            _name, _flags, suburb, details = struct.unpack_from(">HHHH", b, listed + 8 * k)
            town, = struct.unpack_from(">H", b, details + 16)
            rule("places: every one has a town", town > 0, hex(u.off))
            rule("places: the list gives the suburb only where it isn't the town",
                 not suburb or text(b, suburb) != text(b, town), hex(u.off))
        details, count = struct.unpack_from(">HH", b, 0x0C)
        for k in range(count):
            x, y, link, links = struct.unpack_from(">iiHH", b, details + 40 * k)
            sides = [struct.unpack_from(">IHH", b, link + 8 * n) for n in range(links)]
            rule("places: side of the road is 0, 1 or 2 (unsure)", all(row[2] <= 2 for row in sides), hex(u.off))
            address, offset, side = sides[0]
            m = by[address >> 8 << 8]
            line = road_line(m, m.road_at[offset])
            away, cross = min((away_from(x, y, *ends), k) for k, ends in enumerate(zip(line, line[1:])))
            if side < 2 and away > ON_THE_ROAD:
                (x1, y1), (x2, y2) = line[cross], line[cross + 1]
                rule("places: on the side of the road it says (~97%)",
                     side == ((x2 - x1) * (y - y1) < (y2 - y1) * (x - x1)), hex(u.off))


def away_from(x, y, start, end):
    """Distance from a point to a straight stretch of road."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    along = max(0, min(1, ((x - start[0]) * dx + (y - start[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x - start[0] - along * dx, y - start[1] - along * dy)


def disc_numbers(img):
    """The disc's number in each place it has one: both copies of the disc header, ABSTRACT and BIBLIOGR."""
    text = {f.path: img[f.lba * SECTOR:f.lba * SECTOR + f.size] for f in carin.iso_files(img)}
    places = [img[sector * SECTOR:(sector + 1) * SECTOR] for sector in HEADER_SECTORS] + [text["/ABSTRACT"], text["/BIBLIOGR"]]
    return [int(n) for place in places for n in re.findall(rb"(?:MAPCD_|CD-ID +)(\d{5})", place)]


def demanded_lists(d):
    """(name, slice, table) of each index the country record speaks of."""
    demands = carin_country.Demands.of(d.layout, carin.decode(d.db, d.by[d.layout.country]))
    for places, lists in ((demands.places, demands.lists), *demands.others):
        yield "place index", places, 0x0D
        for _kind, where in lists:
            yield "nationwide list", where, 0x11


def check(path):
    d = Disc(path)
    R = collections.defaultdict(lambda: [0, 0])
    ex = {}

    def rule(name, ok, where=None):
        R[name][0] += bool(ok)
        R[name][1] += 1
        if not ok and name not in ex and where is not None:
            ex[name] = where
    numbers_on_disc = disc_numbers(d.img)
    rule("disc number is a genuine disc's everywhere (doc 37)", numbers_on_disc in GENUINE_NUMBERS)
    for name, listed, table in demanded_lists(d):
        rule(f"{name}: where the signed country record says (doc 43)", (listed.address, listed.pages, table) in
             {(u.off, u.pages, u.table) for u in d.units}, hex(listed.address))
    tiles = load_tiles(d)
    by = {m.u.off: m for m in tiles}
    lvname = lambda m: "street" if m.L == 0 else f"level {m.L}"
    # positions of nodes per level, and the kind of junction on the street level at each position
    pos = {L: set() for L in range(4)}
    roads_at, kinds = collections.Counter(), {}
    for m in tiles:
        inc, at_node = collections.Counter(), collections.defaultdict(list)
        for r in m.roads:
            for o, end, bearing in ((r["A"], 0, r["rid"] >> 8 & 0xFF), (r["B"], 1, r["rid"] & 0xFF)):
                inc[o] += 1
                at_node[o].append((r["cls"], end, bearing))
        m.inc = inc
        for o, nd in m.nodes.items():
            P = m.abs(nd["x"], nd["y"])
            pos[m.L].add(P)
            if m.L == 0:
                roads_at[P] += inc[o]
                kinds[P] = junction_kind(roads_at[P], at_node[o])
    order = {0: [3, 2, 1], 3: [2, 1], 2: [1], 1: []}
    for m in tiles:
        L, where = m.L, hex(m.u.off)
        rs = 32 if L == 0 else 26
        w, h = (m.bbox[2] - m.bbox[0]) // 64, (m.bbox[3] - m.bbox[1]) // 64
        inc = collections.defaultdict(list)
        at_node = collections.defaultdict(list)
        for r in m.roads:
            at_node[r["A"]].append(r)
            at_node[r["B"]].append(r)
        for r in m.roads:
            a, b = m.nodes[r["A"]], m.nodes[r["B"]]
            rule(f"{lvname(m)}: road runs west to east", (a["x"], a["y"]) <= (b["x"], b["y"]), where)
            rule("no zero-length road", len(set(road_line(m, r))) > 1, where)
            rule("no road over 65,500 m", r["rid"] >> 16 <= LONGEST_ROAD, where)
            halves = lambda no: sum(o is not r and o["cls"] & 0xF == 4 and o["cls"] & 0x30 != 0 for o in at_node[no])
            if L == 0 and r["rid"] >> 16 < 50 and not (a["edge"] or b["edge"]) and min(halves(r["A"]), halves(r["B"])) >= 2:
                rule("short road between divided roads has junction type 9 (~99%)", r["fl"] & 0xF == 9, where)
            if r["fl"] & 0xF == 9:
                rule("roads inside junctions aren't slip roads (all but 3)", r["cls"] & 0xF not in SLIP, where)
            if r["fl"] & 0xF == 5 and L == 0:
                rule("small roundabouts have no house numbers", r["attr"] & 1 == 0, where)
            if r["fl"] & 0xF in (5, 6):
                rule("roundabouts are ordinary roads (form 0xB or 0xC)", r["cls"] & 0xF in (0xB, 0xC), where)
            if L == 0:
                attributes, = struct.unpack_from(">H", m.b, r["off"] + 0x1C)
                rule("street: motorway mark on motorways only", attributes & 0x0E == 4 if r["cls"] & 0xF == 0
                     else attributes & 0x04 == 0, where)
                street, = struct.unpack_from(">H", m.b, r["off"] + 0x1A)
                place, = struct.unpack_from(">H", m.b, street + 4)
                rule("street: every road is in a place with a name (~99.99%, docs/vz/41)", any(m.b[place:place + 2]), where)
                # doc 34: +0x0C metres, +0x0E and +0x0F the bearings leaving A and B
                metres, length = road_metres(m, r), r["rid"] >> 16
                rule("street: stored length matches the line (3 m or 2%)", abs(length - metres) <= max(3, metres * 0.02), where)
                if metres >= 100 and not r["shp"]:
                    off = (heading(m, r["A"], r) - (r["rid"] >> 8 & 0xFF) * 360 / 256 + 180) % 360 - 180
                    rule("street: stored bearing matches a straight road (15 degrees)", abs(off) <= 15, where)
            rule(f"{lvname(m)}: shape points on one road <= {LIMITS[L]}", len(r["shp"]) <= LIMITS[L], where)
            f = r["cls"] & 0xF
            if f in SLIP:
                rule("slip roads: word +24 set", (r["x24"] >> 8) & 3 == SLIP[f], where)
            inc[r["A"]].append(r)
            inc[r["B"]].append(r)
        for no, nd in m.nodes.items():
            lst = inc[no]
            seq, cur, seen = [], nd["fr"], set()
            while cur in m.road_at and cur not in seen:
                seen.add(cur)
                r = m.road_at[cur]
                seq.append(r)
                cur = r["nA"] if r["A"] == no else r["nB"]
            rule("road list closes in a ring, or ends with 0 on a tile edge", cur == (0 if nd["edge"] else nd["fr"]), where)
            if nd["edge"] and len(lst) == 1 and nd["f"] & 0x1000 == 0:
                rule("cut road at a tile edge: node flags 0x2500", nd["f"] & 0x3F00 in (0x2500, 0x2000, 0x2200), where)
            stored = [(r["rid"] >> 8 if r["A"] == no else r["rid"]) & 0xFF for r in seq]
            if not nd["edge"] and len(seq) == len(lst):
                rule("junction list sorted by stored bearing", stored == sorted(stored), where)
            rule("junction list holds every road at the node", sorted(x["k"] for x in seq) == sorted(x["k"] for x in lst), where)
            P = m.abs(nd["x"], nd["y"])
            top = L
            for M in order[L]:
                if P in pos[M]:
                    top = M
                else:
                    break
            rule("node level bits = coarsest level the node reaches", nd["f"] & 0xC000 == LEVEL_CODE[top], where)
            if L in (2, 3):
                rule("level 2/3 node is also a street node", P in pos[0], where)
            if L == 2:
                rule("level 2 node is also a level 3 node", P in pos[3], where)
            lo = nd["f"] & 0x0F00
            if P in kinds:              # the genuine discs have more forks than a rule was found for (doc 42)
                rule(f"{lvname(m)}: node says what kind of junction it is on the street level",
                     lo == kinds[P] or lo == FORK and kinds[P] == JUNCTION, where)
        s5 = [o for o in sorted(m.nodes) if not m.nodes[o]["edge"]]
        if L == 0:
            rule(f"street: compass word within {COMPASS_SLACK} degrees of the nearest city's",
                 m.b[0x6C:0x70] == NO_COMPASS if numbers_on_disc == V19 else
                 compass_off(m) <= COMPASS_SLACK and m.b[0x6E:0x70] == b"\0\x0A", where)
        g = collections.defaultdict(lambda: 9)
        for r in m.roads:
            for e in (r["A"], r["B"]):
                g[e] = min(g[e], r["g"])
        rule("inner nodes sorted by group, then x, y",
             [(g[o], m.nodes[o]["x"], m.nodes[o]["y"]) for o in s5] ==
             sorted((g[o], m.nodes[o]["x"], m.nodes[o]["y"]) for o in s5), where)
        rule("roads sorted by group", all(a["g"] <= b["g"] for a, b in zip(m.roads, m.roads[1:])), where)
        for gg in range(7):
            first = [r for r in m.roads if r["g"] >= gg]
            rule("group table", m.groups[gg][0] == (first[0]["off"] if first else m.offs[4] + rs * len(m.roads)), where)
        grp = {r["g"] for r in m.roads}
        rule(f"{lvname(m)}: groups used <= {L if L else 6}", max(grp, default=0) <= (L if L else 6), where)
        rule("every tile has a neighbour", m.t.n9 > 0, where)
        p = struct.unpack_from(">I", m.b, 0x58)[0]
        if p:
            pt = by.get((p >> 8) << 8)
            if pt is not None:
                X0, Y0, X1, Y1 = pt.bbox
                x0, y0, x1, y1 = m.bbox
                rule("tile inside its parent", X0 <= x0 and x1 <= X1 and Y0 <= y0 and y1 <= Y1, where)
        if L:
            rule("zoomed-out tile has a child slot", m.t.n8 > 0, where)
        if L == 0:
            h54, h70 = struct.unpack_from(">I", m.b, 0x54)[0], struct.unpack_from(">I", m.b, 0x70)[0]
            rule("house-number flag only with a house-number unit", (h70 == 0x01010000) == bool(h54) or h70 in (0, 0x01000000), where)
            flags = [fl for _po, fl in m.t.names]
            for r in m.roads:
                name, _place, _numbers, entry = struct.unpack_from(">4H", m.b, r["srec"]) if r["srec"] else (0, 0, 0, 0)
                if not name or entry < m.offs[14]:          # a road without a name
                    continue
                first = (entry - m.offs[14]) // 4
                others = list(itertools.takewhile(lambda f: f in (0x11, 0x20A), flags[first + 1:]))
                if (0x11 if flags[first] == 0x208 else 0x20A) in others:
                    rule("numbered road leads with its name in town, its number outside (~98%)",
                         (flags[first] == 0x208) == bool(r["attr"] & 0x80), where)
            for po, fl in m.t.names:
                s = m.b[po:m.b.index(b"\0", po)]
                rule("map label <= 43 characters", len(s) <= 43, where)
                rule("label characters a-z 0-9 space ' . /", re.fullmatch(rb"[a-z0-9 './]*", s) is not None, where)
                if fl in (0x10, 0x11):
                    rule("route number = shield code + digits, <= 4 characters",
                         re.fullmatch(rb"[a-z]{1,2}[0-9]{1,3}", s) is not None and len(s) <= 4, where)
    def points_at(address, table):
        u = d.by.get(address >> 8 << 8)
        return u is not None and u.table == table and u.pages == address & 0xFF

    for m in tiles:
        numbers = struct.unpack_from(">I", m.b, 0x54)[0]
        if m.L == 0 and numbers:
            rule("house-number address is a house-number unit", points_at(numbers, 0x04), hex(m.u.off))
    for L in (1, 2, 3):
        pieces = road_networks([m for m in tiles if m.L == L])
        R[f"level {L}: roads in the one joined network"] = [pieces[0], sum(pieces)]
    for L in (0, 1, 2, 3):
        level = f"level {L}" if L else "street"
        roads, directions = still_joined([m for m in tiles if m.L == L])
        R[f"{level}: roads no banned turn cuts off (99.5% or more)"] = roads
        R[f"{level}: directions that can be driven into and out of (99.1% or more)"] = directions
        if L:
            meet = [m.inc[o] for m in tiles if m.L == L for o, nd in m.nodes.items() if not nd["edge"]]
            R[f"{level}: junctions where more than two roads meet (the original: 82, 89 and 93%)"] = [sum(n != 2 for n in meet), len(meet)]
        rule("every level marks its toll roads (docs/vz/41)",
             any(r["cls"] & TOLL for m in tiles if m.L == L for r in m.roads), level)
    check_levels(tiles, rule)
    check_bans(tiles, by, rule)
    check_order(tiles, by, rule)
    check_grids(d, rule)
    check_places(d, by, rule)
    numbers = house_numbers(d, tiles, by, rule)
    # street search: each run names a street tile by its centre, and its house numbers
    for u, centre, own, tile, road, roads in street_runs(d):
        m = by[tile >> 8 << 8]
        x0, y0, x1, y1 = m.bbox
        start = (road - m.offs[4]) // 32
        rule("street search: the house numbers of its roads",
             own == search_range(numbers[m.u.off][start:start + roads]), hex(u.off))
        if centre:
            rule("street search names the tile by its centre", centre == ((x0 + x1) // 2, (y0 + y1) // 2), hex(u.off))
    # grids: empty cells
    for entry in (0, 1, 2, 3, 4):
        a = layer_grid(d, entry)
        off, cells = (a >> 8) << 8, []
        while off in d.by and d.by[off].table == 0x08:
            b = carin.decode(d.db, d.by[off])
            s, c = struct.unpack_from(">HH", b, 8)
            cell = struct.unpack_from(">I", b, 12)[0]
            cells += struct.unpack_from(f">{c}I", b, s)
            off += d.by[off].size
            if (d.layout.world[2] // cell) ** 2 == len(cells):
                break
        runs = collections.Counter()
        prev = None
        for c in cells:
            if c != prev:
                runs[c] += 1
            prev = c
        no_unit = runs.pop(0, 0)
        rule("every grid cell has a unit on the original (later discs may leave an empty one out)",
             not no_unit or numbers_on_disc != ORIGINAL)
        for c, n in runs.items():
            b = carin.decode(d.db, d.unit(c))
            k = struct.unpack_from(">H", b, 14)[0]
            if k == 0:
                rule("empty grid cell: one unit per run of empty cells", n == 1, hex(c))
                sub = struct.unpack_from(">I", b, 16)[0]
                if entry in (2, 3, 4):
                    rule("empty zoomed-out cell: sub-cell <= 0x300000", sub <= 0x300000, hex(c))
    # country record
    b = carin.decode(d.db, d.by[d.layout.country])
    lists_at, n = struct.unpack_from(">HH", b, 0x14)
    rule("country record POI lists: counted or cleared", (lists_at > 0) == (n > 0), hex(d.layout.country))
    return R, ex


def main(argv):
    results = [(p, *check(p)) for p in argv]
    names = sorted(set().union(*(r.keys() for _p, r, _e in results)))
    print(f"{'rule':74s}" + "".join(f"{p.rsplit('/', 1)[-1][:22]:>26s}" for p in argv))
    for nm in names:
        row = f"{nm:74s}"
        for _p, r, ex in results:
            ok, n = r.get(nm, (0, 0))
            cellv = f"{ok:,}/{n:,}" if n else "-"
            mark = "" if ok == n else " X"
            row += f"{cellv + mark:>26s}"
        print(row)
    for p, r, ex in results:
        bad = {k: v for k, v in ex.items()}
        if bad:
            print(f"\n{p.rsplit('/', 1)[-1]} examples:", ", ".join(f"{k} @ {v}" for k, v in sorted(bad.items())))


if __name__ == "__main__":
    main(sys.argv[1:])

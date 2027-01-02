"""House numbers on a VY/VZ disc (table 0x04, and the ranges in street search). See doc 35.

A record per street-level road: the numbers at its start and end on the left and on the
right, seen travelling from node A to node B, and a scheme: EACH_SIDE_OWN when each side has
only odd or only even numbers, CONSECUTIVE when they run on through both.
"""
import collections
import struct
import zlib

from . import gov_addr, mapwrite, osm_addr
from .carin_net import SMALL_ROUNDABOUT, UNIT_DEGREES
from .osm_names import normalise

NONE = 0x7FFF                       # no number there
CONSECUTIVE, EACH_SIDE_OWN = 1, 2
EMPTY = (NONE, NONE, NONE, NONE, CONSECUTIVE)
NO_RANGE = (NONE, NONE, NONE, NONE)
CELL = 1024                         # squares of about 1 km that addresses are sorted into
FOOT = 0.3048
BATCHES = 16                        # street names are matched a part at a time: Australia has 14.6 million addresses
ROW = ">5H"


def spelling(name):
    """A street name's letters and digits. OSM and the address files differ on the rest:
    "O'Brien Street" and "OBRIEN STREET", "Frankston-Flinders Road" with and without its hyphen."""
    return "".join(filter(str.isalnum, normalise(name)))


def batch_of(name):
    return zlib.crc32(name.encode()) % BATCHES


def numbered_streets(net, tiles):
    """[[(tile record, piece, spelling)] per batch] of the street-level roads that can have numbers, and the squares
    they run through."""
    batches, squares = [[] for _ in range(BATCHES)], set()
    known = {}                                      # name -> (spelling, its batch)
    for rec in tiles.values():
        for piece in rec.pieces if rec.level.detail else ():
            shown = net.name[piece.seg]
            if shown not in known:
                name = spelling(shown)
                known[shown] = name, batches[batch_of(name)]
            name, batch = known[shown]
            if not name or net.junction[piece.seg] == SMALL_ROUNDABOUT:      # none of the factory's 30,470 has numbers
                continue
            batch.append((rec, piece, name))
            line = degrees(piece)
            for (x1, y1), (x2, y2) in zip(line, line[1:]):
                steps = max(abs(x2 - x1), abs(y2 - y1)) // CELL + 1
                squares.update(((x1 + (x2 - x1) * k // steps) // CELL, (y1 + (y2 - y1) * k // steps) // CELL)
                               for k in range(steps + 1))
    return batches, squares


def degrees(piece):
    """A road's line in 1e-5 degrees."""
    return [(round((x * UNIT_DEGREES - 30) * 1e5), round(y * UNIT_DEGREES * 1e5)) for x, y in piece.pts]


class Streets:
    """Street-level roads as osm_addr.assign wants them: 1e-5 degrees, lengths in feet."""

    def __init__(self, roads):
        self.node_xy, self.seg_a, self.seg_b, self.seg_shape, self.seg_len = [], [], [], [], []
        self.groups = collections.defaultdict(list)
        for number, (_rec, piece, name) in enumerate(roads):
            line = degrees(piece)
            self.groups["", name].append(number)
            self.seg_a.append(len(self.node_xy))
            self.seg_b.append(len(self.node_xy) + 1)
            self.node_xy += [line[0], line[-1]]
            self.seg_shape.append(line[1:-1])
            self.seg_len.append(piece.length / FOOT)


def nearby(addresses, squares):
    """The addresses in or next to these squares, by batch."""
    held = {(i + di, j + dj) for i, j in squares for di in (-1, 0, 1) for dj in (-1, 0, 1)}
    batches = [osm_addr.Addresses() for _ in range(BATCHES)]
    names = [(name, batches[batch_of(name)]) for name in map(spelling, addresses.names)]
    for x, y, street, house in zip(addresses.x, addresses.y, addresses.street, addresses.num):
        if (x // CELL, y // CELL) in held:
            name, batch = names[street]
            batch.add(name, x, y, (house,))
    return batches


def number(net, tiles, osm, official=None, read=lambda addresses: addresses):
    """Give every street-level tile its number records (rec.numbers, one per road in the
    tile's order); a tile without a number in it gets none. osm, official: Addresses, the
    second only used where the first has nothing; or whatever read makes Addresses of, so that
    they're in memory one at a time and only while they're sorted. Returns what became of the addresses."""
    total = collections.Counter()
    batches, squares = numbered_streets(net, tiles)
    osm = nearby(read(osm), squares)
    official = nearby(read(official), squares) if official is not None else [None] * BATCHES
    del squares
    found = {}                              # tile -> its records, packed
    for k, roads in enumerate(batches):
        addresses, extra = osm[k], official[k]
        batches[k] = osm[k] = official[k] = None
        stats = collections.Counter()
        if extra is not None:
            addresses = gov_addr.combine(addresses, extra, stats)
        streets = Streets(roads)
        ranges, _streets = osm_addr.assign(streets, streets.groups, addresses, stats)
        for sides_of in ranges.values():        # one street's roads at a time; here a road has one name
            for s, sides in sides_of.items():
                rec, piece, _name = roads[s]
                if rec.key not in found:
                    found[rec.key] = bytearray(struct.pack(ROW, *EMPTY) * len(rec.pieces))
                struct.pack_into(ROW, found[rec.key], struct.calcsize(ROW) * piece.index, *record(sides))
        total.update(stats)
    for key, rows in found.items():
        rows = list(struct.iter_unpack(ROW, rows))
        tiles[key].numbers = rows if any(row != EMPTY for row in rows) else None
    return total


def record(sides):
    """osm_addr's [(code of side and parity, number at A, change to B)] -> a disc record."""
    ends = {"left": (NONE, NONE), "right": (NONE, NONE)}
    parities = []
    for code, first, change in sides:
        side, parity = mapwrite.HN_SIDE[code]
        last = first + change
        if max(first, last) < NONE:
            ends[side] = first, last
            parities.append(parity)
    if not parities:
        return EMPTY
    own = "mixed" not in parities and len(set(parities)) == len(parities)
    (left_a, left_b), (right_a, right_b) = ends["left"], ends["right"]
    return left_a, right_a, left_b, right_b, EACH_SIDE_OWN if own else CONSECUTIVE


def search_range(records):
    """(lowest even, highest even, lowest odd, highest odd) of a run of roads."""
    seen = []
    for *ends, scheme in records:
        there = [n for n in ends if n != NONE]
        seen += range(min(there), max(there) + 1) if there and scheme == CONSECUTIVE else there
    out = []
    for parity in (0, 1):
        these = [n for n in seen if n % 2 == parity]
        out += [min(these), max(these)] if these else [NONE, NONE]
    return tuple(out)

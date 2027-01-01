"""How each year's VY/VZ map disc lays out its database (doc 40).

A disc describes itself: its first unit (table 0x12) lists the size of every record type and the
tables there are, its root (table 0x07) the map layers, and the unit reads everything by them. So
the builder follows whichever disc it is given, and those two units stay true of the new map.

Between the 2004 disc and the later ones the street, zoomed-out, place and POI tiles are the same.
The directory, place list, street search and POI search grew, and from 2007 on the search's
house numbers have a table of their own (0x29), and a place lists the suburbs its streets are in.
"""
import struct
from dataclasses import dataclass

from . import carin

# record types in the first unit's list of sizes
LAYER, PLACE, COUNTRY, SEARCH_HEADER, STREET, TRAFFIC_PLACE = 0x18, 0x1F, 0x20, 0x2B, 0x41, 0x46
NUMBER_TABLE = 0x29
HEADER_WITH_NUMBERS_APART = 48  # bytes before the first record of a search unit: it says where the numbers are
LAYERS = 12                     # map layers in the root
LISTS_SUBURBS, FROM_RELEASE = 0x0100, 29    # what bits 8 and 9 of a word in the root are then, and the first release it counts from
SPLIT_STREET = 8                # bytes of a street record where the numbers have their own table


@dataclass(frozen=True)
class Layout:
    root: int                   # where the units at the front of the database are
    country_index: int
    country: int
    start: int                  # the first unit the builder makes: the place index
    layers: int                 # offset of the first map layer in the root unit
    layer_size: int
    header: int                 # bytes before the first record of a search unit
    place_size: int
    country_size: int
    street_size: int
    traffic_size: int           # bytes of a place traffic messages speak of (table 0x17)
    numbers_apart: bool         # house-number ranges are in table 0x29
    suburbs_listed: bool        # of a place's streets, the unit offers only those whose suburb's number the place lists
    world: tuple                # (x, y, size) of the square the grids cover
    kinds: frozenset            # the kinds of place it has (carin_poi)

    @classmethod
    def of(cls, db):
        units = carin.units(db)
        where = {}
        for u in units:
            where.setdefault(u.table, u)
        first, root = carin.decode(db, where[0x12]), carin.decode(db, where[0x07])
        sizes, tables = record_sizes(first), table_list(first)
        grids = {u.off for u in units if u.table == 0x08}
        layers = next(o for o in range(8, 64, 2) if struct.unpack_from(">I", root, o)[0] >> 8 << 8 in grids)
        x0, y0, x1, y1 = struct.unpack_from(">4i", root, layers + 4)
        if x1 - x0 != y1 - y0:
            raise carin.DamagedTable("the map area in the root unit isn't a square")
        apart = NUMBER_TABLE in tables
        suburbs_listed = _suburbs_listed(first, root, layers + LAYERS * sizes[LAYER] + 8)
        return cls(where[0x07].off, where[0x0B].off, where[0x0A].off, where[0x0D].off, layers, sizes[LAYER],
                   sizes[SEARCH_HEADER], sizes[PLACE], sizes[COUNTRY], SPLIT_STREET if apart else sizes[STREET],
                   sizes[TRAFFIC_PLACE], apart, suburbs_listed, (x0, y0, x1 - x0), kinds_of_place(root))


def _suburbs_listed(first, root, at):
    (release,), (word,) = struct.unpack_from(">H", first, 0x1A), struct.unpack_from(">H", root, at)
    return release >= FROM_RELEASE and word & 0x0300 == LISTS_SUBURBS


def record_sizes(unit):
    """{record type: bytes}"""
    start, count = struct.unpack_from(">HH", unit, 0x28)
    return dict(struct.unpack_from(">HH", unit, start + 4 * k) for k in range(count))


def kinds_of_place(root):
    start, count = struct.unpack_from(">HH", root, 8)
    return frozenset(struct.unpack_from(">H", root, start + 6 * k)[0] for k in range(count))


def table_list(unit):
    start, count = struct.unpack_from(">HH", unit, 0x24)
    return set(struct.unpack_from(f">{count}H", unit, start))


def surprises(first):
    """Sizes in a disc's first unit that the builder isn't written for: [(record type, bytes)]. The types it follows can
    have any size one of the four known discs gives them: a version between two of them can have either. Only the room
    for house numbers in a table of their own needs the longer header. Those that never changed must be the same still.
    The rest differ between known discs too, and it doesn't use them."""
    sizes = record_sizes(first)
    found = [(kind, size) for kind, size in sizes.items() if size not in FOLLOWED.get(kind, (SAME_ON_ALL.get(kind, size),))]
    if NUMBER_TABLE in table_list(first) and sizes[SEARCH_HEADER] < HEADER_WITH_NUMBERS_APART:
        found.append((SEARCH_HEADER, sizes[SEARCH_HEADER]))
    return found


FOLLOWED = {LAYER: (24, 28), PLACE: (20, 24), COUNTRY: (44, 56), SEARCH_HEADER: (40, 48), STREET: (4, 6), TRAFFIC_PLACE: (56, 84, 100)}
SAME_ON_ALL = {                 # {record type: bytes}
    0x01: 12, 0x02: 16, 0x03: 8, 0x04: 28, 0x05: 8, 0x06: 16, 0x07: 8, 0x08: 32, 0x09: 26, 0x0a: 6, 0x0b: 116,
    0x0c: 6, 0x0d: 4, 0x0e: 48, 0x0f: 8, 0x10: 8, 0x11: 60, 0x12: 4, 0x13: 6, 0x14: 8, 0x15: 6, 0x16: 6, 0x1d:
    4, 0x1e: 8, 0x21: 16, 0x22: 4, 0x23: 4, 0x24: 4, 0x25: 20, 0x26: 4, 0x27: 8, 0x28: 12, 0x29: 12, 0x2a: 4,
    0x2c: 8, 0x2d: 8, 0x2f: 40, 0x30: 12, 0x31: 8, 0x32: 28, 0x33: 32, 0x34: 16, 0x35: 8, 0x36: 16, 0x37: 10,
    0x38: 4, 0x39: 4, 0x3a: 20, 0x3b: 4, 0x3c: 16, 0x3d: 52, 0x3e: 20, 0x3f: 24, 0x40: 10, 0x42: 24, 0x43: 28,
    0x44: 4, 0x45: 16, 0x47: 16, 0x48: 4, 0x49: 4, 0x4a: 8, 0x4b: 20, 0x4c: 8, 0x4d: 12, 0x4e: 28, 0x4f: 4,
    0x50: 16, 0x51: 40, 0x52: 16, 0x53: 4, 0x54: 4, 0x55: 8, 0x56: 24, 0x57: 12, 0x58: 4, 0x59: 4, 0x5a: 2,
    0x5d: 4, 0x5e: 20, 0x5f: 4, 0x60: 8, 0x61: 6, 0x62: 20, 0x63: 4, 0x64: 8, 0x65: 6, 0x66: 20, 0x67: 4, 0x68:
    8, 0x69: 6, 0x6a: 20, 0x6b: 4, 0x6c: 8, 0x6d: 6, 0x6e: 20, 0x6f: 4, 0x70: 8, 0x71: 6, 0x72: 20, 0x73: 4,
    0x74: 8, 0x75: 12, 0x76: 20, 0x77: 4, 0x78: 8, 0x79: 6, 0x7a: 2, 0x7b: 20, 0x7c: 4, 0x7d: 8, 0x7e: 6, 0x7f:
    6, 0x80: 20, 0x81: 4, 0x82: 8, 0x83: 6}
ORIGINAL = Layout(root=0xC00, country_index=0xE00, country=0x1000, start=0x1200, layers=0x10, layer_size=24, header=0x28,
                  place_size=20, country_size=44, street_size=4, traffic_size=56, numbers_apart=False, suburbs_listed=False,
                  world=(0x2A518800, 0xEE924000 - (1 << 32), 0x18000000),
                  kinds=frozenset([*range(0x0C, 0x0F), *range(0x14, 0x18), 0x19, 0x1A, 0x1D, *range(0x1F, 0x36),
                                   *range(0x37, 0x3A), 0x3C, 0x3D]))

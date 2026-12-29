"""How each year's VY/VZ map disc lays out its database (doc 40).

A disc describes itself: its first unit (table 0x12) lists the size of every record type and the
tables there are, its root (table 0x07) the map layers, and the unit reads everything by them. So
the builder follows whichever disc it is given, and those two units stay true of the new map.

Between the 2004 disc and the later ones the street, zoomed-out, place and POI tiles are the same.
The directory, place list, street search and POI search grew, and from 2007 on the search's
house numbers have a table of their own (0x29).
"""
import struct
from dataclasses import dataclass

from . import carin

# record types in the first unit's list of sizes
LAYER, PLACE, COUNTRY, SEARCH_HEADER, STREET, TRAFFIC_PLACE = 0x18, 0x1F, 0x20, 0x2B, 0x41, 0x46
NUMBER_TABLE = 0x29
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
        return cls(where[0x07].off, where[0x0B].off, where[0x0A].off, where[0x0D].off, layers, sizes[LAYER],
                   sizes[SEARCH_HEADER], sizes[PLACE], sizes[COUNTRY], SPLIT_STREET if apart else sizes[STREET],
                   sizes[TRAFFIC_PLACE], apart, (x0, y0, x1 - x0), kinds_of_place(root))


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


ORIGINAL = Layout(root=0xC00, country_index=0xE00, country=0x1000, start=0x1200, layers=0x10, layer_size=24, header=0x28,
                  place_size=20, country_size=44, street_size=4, traffic_size=56, numbers_apart=False,
                  world=(0x2A518800, 0xEE924000 - (1 << 32), 0x18000000),
                  kinds=frozenset([*range(0x0C, 0x0F), *range(0x14, 0x18), 0x19, 0x1A, 0x1D, *range(0x1F, 0x36),
                                   *range(0x37, 0x3A), 0x3C, 0x3D]))

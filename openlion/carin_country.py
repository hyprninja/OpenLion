"""The blocks of a VY/VZ map disc that its signature covers, and what they demand of a new map (doc 43).

The PC5400 checks the disc's DAYTON file, a digital signature, against a hash of the start-up blocks, the
licensing blocks, BIBLIOGR and the TPD files. None of them holds a road. The five discs tried in a car that keep them
all as they were work (1, 2, 6, A, C), and none that changed one ever has. So they stay the disc's own, byte for byte.

One of them, the country record (table 0x0A), says where the place index and the nationwide lists of places
are: address, pages, offset and number of entries. The new map has to have them exactly there.
"""
import struct
from dataclasses import dataclass

from . import carin

PLACE_INDEX, PLACES, POI_INDEX, POIS = 0x0D, 0x0C, 0x11, 0x10
SIGNED_TABLES = frozenset([0x07, 0x0A, 0x0B, 0x12, 0x13, *range(0x1F, 0x29), 0x2A, 0x2C])
AUSTRALIA = b"australia"
LISTS = 0x18                    # where a country's record has the address of its lists of places
EDITION = 0x30                  # where the first block has the address of the last signed one


@dataclass(frozen=True)
class Slice:
    """Entries of an index block that has to be at an address, and fill a number of pages, given beforehand."""
    address: int
    pages: int
    offset: int
    count: int

    @classmethod
    def of(cls, unit, offset, count):
        return cls(unit >> 8 << 8, unit & 0xFF, offset, count)

    @property
    def unit(self):
        return self.address | self.pages

    @property
    def pin(self):
        return self.address, self.pages


@dataclass(frozen=True)
class Demands:
    places: Slice
    lists: tuple                # ((kind of place, Slice), ...) in the order they are in
    others: tuple = ()          # (places, lists) of each other country, which stays as it is (carin_kept)

    @classmethod
    def of(cls, layout, record):
        names, count, first, countries = struct.unpack_from(">4H", record, 8)
        where = {}
        for k in range(count):
            name, _flags, _area, country = struct.unpack_from(">4H", record, names + 8 * k)
            where[record[name:record.index(b"\0", name)]] = country
        if AUSTRALIA not in where:
            raise ValueError("this disc's country record doesn't have Australia")

        def demanded(country):
            lists_at, count = struct.unpack_from(">HH", record, country + LISTS)
            lists = [struct.unpack_from(">IHHH", record, lists_at + 12 * k) for k in range(count)]
            return (Slice.of(*struct.unpack_from(">IHH", record, country)),
                    tuple((kind, Slice.of(unit, offset, entries)) for unit, offset, entries, kind in lists))

        every = [first + layout.country_size * k for k in range(countries)]
        return cls(*demanded(where[AUSTRALIA]), tuple(demanded(c) for c in every if c != where[AUSTRALIA]))


def signed_blocks(db):
    """{address: bytes} of every signed block of the map database."""
    units = carin.units(db)
    first = next(u for u in units if u.table == 0x12)
    edition = struct.unpack_from(">I", carin.decode(db, first), EDITION)[0] >> 8 << 8
    return {u.off: db[u.off:u.off + u.size] for u in units if u.table in SIGNED_TABLES or u.off == edition}


def check_lists(demands, new):
    """Raise unless the finished map (a Factory) has each index the signed country record speaks of where it says: entries
    in order of letter, that lead on to the same index or to its records."""
    def leads_on(where, index, records):
        block = new.by.get(where.address)
        if block is None or (block.table, block.pages) != (index, where.pages):
            return False
        letters = []
        for k in range(where.count):
            target, letter, leaf, _at, entries = struct.unpack_from(">IBBHH", new.raw(where.unit), where.offset + 12 * k)
            to = new.by.get(target >> 8 << 8)
            if to is None or to.table != (records if leaf else index) or not entries:
                return False
            letters.append(letter)
        return letters == sorted(set(letters))

    for places, lists in ((demands.places, demands.lists), *demands.others):
        for where, index, records in [(places, PLACE_INDEX, PLACES), *((where, POI_INDEX, POIS) for _kind, where in lists)]:
            if not leads_on(where, index, records):
                raise RuntimeError(f"no index of table {index:#x} where the signed country record says: {where}")


def check_files(old, new):
    """Raise unless the new disc image has every file of the disc it is made from, unchanged, but for the map itself."""
    def beside_the_map(img):
        return {f.path: img[f.lba * carin.SECTOR:f.lba * carin.SECTOR + f.size] for f in carin.iso_files(img)
                if f.path != "/" + carin.DB_NAME.decode()}
    before, after = beside_the_map(old), beside_the_map(new)
    changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    if changed:
        raise RuntimeError("the disc's signature no longer fits: changed " + ", ".join(changed))


def check_signed(old, new):
    """Raise unless the new database keeps every signed block of the disc it is made from."""
    before, after = signed_blocks(old), signed_blocks(new)
    changed = sorted(at for at in before.keys() | after.keys() if before.get(at) != after.get(at))
    if changed:
        raise RuntimeError("the disc's signature no longer fits: changed the signed blocks at "
                           + ", ".join(f"{at:#x}" for at in changed))

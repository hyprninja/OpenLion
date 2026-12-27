"""The live-traffic table (auz.tmc): which road pieces each broadcast location covers.

  counts at 0x5E: u16 regions, u16 longest chain, u16 largest location
  per region, 20 B: char[4] table name, u32 first location code, u32 locations,
                    u32 offset of its forward list, u32 of its backward list
  each list: (locations + 1) x u32 file offsets; location k runs from entry k to entry k + 1
  a location, when the two differ: u8 chains (low 4 bits; the high 4 count a subset), then per
                    chain u32 (side:1, block << 12 | piece), u16 pieces, u8 arms

The road pieces are numbered as in the factory's own auz.mp0. On a new map the numbers mean
other roads, or none: the unit's lookup doesn't check that a block has that many pieces
(report 30). So a new map gets this table with no roads at any location, written the way the
factory marks the quarter of its locations that have none.
"""
import struct

from .common import DamagedTable, HDR

COUNTS = struct.Struct("<3H")
REGION = struct.Struct("<4s4I")
CHAIN = struct.Struct("<IHB")
PIECE_BITS = 0x7FFFFFFF         # without the side
OFFSET_BYTES = 4


def regions(raw):
    """[(name, first location code, locations, forward list offset, backward list offset)]"""
    try:
        count = COUNTS.unpack_from(raw, HDR)[0]
        found = [REGION.unpack_from(raw, HDR + COUNTS.size + REGION.size * k) for k in range(count)]
    except struct.error:
        raise DamagedTable("traffic table: its list of regions is cut short") from None
    for name, _, locations, *lists in found:
        if any(at + OFFSET_BYTES * (locations + 1) > len(raw) for at in lists):
            raise DamagedTable(f"traffic table: region {name!r} runs past the end of the file")
    return found


def road_pieces(raw):
    """{(block, piece)} of every road piece the table points at."""
    out = set()
    for _, _, locations, *lists in regions(raw):
        for at in lists:
            ends = struct.unpack_from(f"<{locations + 1}I", raw, at)
            for start, end in zip(ends, ends[1:]):
                if start == end:
                    continue
                for k in range(raw[start] & 15):
                    piece = CHAIN.unpack_from(raw, start + 1 + CHAIN.size * k)[0] & PIECE_BITS
                    out.add((piece >> 12, piece & 0xFFF))
    return out


def clear(raw):
    """The same table with no roads at any location."""
    out = bytearray(raw)
    for _, _, locations, *lists in regions(raw):
        for at in lists:
            out[at:at + OFFSET_BYTES * (locations + 1)] = raw[at:at + OFFSET_BYTES] * (locations + 1)
    return bytes(out)

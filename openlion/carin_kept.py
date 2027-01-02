"""The parts of a disc that stay VDO's because they are another country's (doc 44).

V19 covers New Zealand as well as Australia. Its country record is signed and speaks of both, so the new map
needs both. New Zealand's streets, places, search and house numbers stay the disc's own blocks at their own
addresses. Four kinds of block hold both countries' entries. In the index of places, the index of points of interest
and the grids, New Zealand's are put back where they were. The fourth is the places traffic messages speak of, where
only Australia's are changed (carin_build.unlink_traffic).
"""
import struct

from . import carin

EAST_OF_AUSTRALIA = 160         # degrees. On V19 the last Australian square is at 153.6 and the first other one at 164.1
MAP_LAYERS = range(5)           # the root's grids of streets, points of interest and zoomed-out roads
HOUSE_NUMBERS, NUMBER_RANGES = 0x04, 0x29


def address(unit_id):
    return unit_id >> 8 << 8


class Kept:
    """The blocks to keep whole, the grid squares they are in, and the slices of index blocks that have both countries."""

    def __init__(self):
        self.units = set()
        self.squares = {}       # {map layer: {square: address of its cell unit}}
        self.slices = {}        # {index block: [(offset, entries)]}

    @classmethod
    def of(cls, factory):
        kept = cls()
        if factory.demands.others:
            kept._map(factory)
            kept._search(factory)
            kept._house_numbers(factory)
        return kept

    def _map(self, factory):
        for layer in MAP_LAYERS:
            size, squares, _units = factory.grid_cached(layer)
            across = round(len(squares) ** 0.5)
            east = factory.square_of(EAST_OF_AUSTRALIA, size)
            self.squares[layer] = {k: cell for k, cell in enumerate(squares) if cell and k // across >= east}
            for cell in self.squares[layer].values():
                raw = factory.raw(cell)
                start, count = struct.unpack_from(">HH", raw, 0x0C)
                self.units |= {address(cell), *map(address, struct.unpack_from(f">{count}I", raw, start))}

    def _index(self, factory, unit_id, offset, count):
        """Follow a slice of an index. -> [(block of records, offset, count)]"""
        if not count:
            return []
        self.units.add(address(unit_id))
        self.slices.setdefault(address(unit_id), []).append((offset, count))
        found, raw = [], factory.raw(unit_id)
        for k in range(count):
            target, _letter, leaf, start, entries = struct.unpack_from(">IBBHH", raw, offset + 12 * k)
            if leaf:
                self.units.add(address(target))
                found.append((target, start, entries))
            else:
                found += self._index(factory, target, start, entries)
        return found

    def _search(self, factory):
        for places, lists in factory.demands.others:
            for _kind, where in lists:
                self._index(factory, where.unit, where.offset, where.count)
            for unit_id, offset, count in self._index(factory, places.unit, places.offset, places.count):
                raw = factory.raw(unit_id)
                for place in range(count):
                    record, = struct.unpack_from(">H", raw, offset + 8 * place + 6)
                    streets, start, entries, links, kinds = struct.unpack_from(">IHHHH", raw, record)
                    self._index(factory, streets, start, entries)
                    if kinds:
                        brands, end = (struct.unpack_from(">H", raw, links + 12 * k + 10)[0] for k in (0, kinds))
                        for at in [*range(links, links + 12 * kinds, 12), *range(brands, end, 12)]:
                            self._index(factory, *struct.unpack_from(">IHH", raw, at))

    def _house_numbers(self, factory):
        """Those that name a street tile that stays. A street's ranges can go on in the next block, so that stays too.
        So does every block of ranges in VDO's own packing, which isn't read here: 56 on V19."""
        for u in factory.units:
            if u.table == HOUSE_NUMBERS:
                tile, = struct.unpack_from(">I", factory.raw(u.off), 0x0C)
                if address(tile) in self.units:
                    self.units.add(u.off)
            elif u.table == NUMBER_RANGES and u.codec == carin.CODEC_E:
                self.units.add(u.off)
            elif u.table == NUMBER_RANGES:
                raw = factory.raw(u.off)
                first, count, following = struct.unpack_from(">HHI", raw, 8)
                if any(address(struct.unpack_from(">I", raw, first + 16 * k + 8)[0]) in self.units for k in range(count)):
                    self.units |= {u.off, address(following)} - {0}

    def without_ours(self, factory, unit):
        """An index block with only the entries that stay: ours go in the room before them. None if none stay in it."""
        if unit not in self.slices:
            return None
        raw = factory.raw(unit)
        out = bytearray(len(raw))
        out[:0x0C] = raw[:0x0C]
        for offset, count in self.slices[unit]:
            out[offset:offset + 12 * count] = raw[offset:offset + 12 * count]
        return bytes(out)

    def room(self, unit):
        """Entries that fit before the first one that stays."""
        return (min(offset for offset, _count in self.slices[unit]) - 0x0C) // 12 if unit in self.slices else None

    def check(self, old, new):
        """Raise unless the finished map has everything of the other country's as it was. old, new: Factory of each."""
        demands = old.demands
        shared = {demands.places.address, *(where.address for _kind, where in demands.lists)}

        def stays(at):
            if at not in new.by:
                return False
            if at not in shared:
                end = at + old.by[at].size
                return old.db[at:end] == new.db[at:end]
            before, after = old.raw(at), new.raw(at)
            return all(before[offset:offset + 12 * count] == after[offset:offset + 12 * count] for offset, count in self.slices[at])

        changed = [f"{at:#x}" for at in sorted(self.units) if not stays(at)]
        for layer, squares in self.squares.items():
            now = new.grid_cached(layer)[1]
            changed += [f"square {k} of layer {layer}" for k, cell in squares.items() if now[k] != cell]
        if changed:
            raise RuntimeError("another country's part of the map isn't as it was: " + ", ".join(changed[:10]))

    def spans(self, factory, written):
        """[(start, end)] of the blocks to copy, but for those the builder writes."""
        spans = []
        for at in sorted(self.units - set(written)):
            end = at + factory.by[at].size
            if spans and spans[-1][1] == at:
                spans[-1] = (spans[-1][0], end)
            else:
                spans.append((at, end))
        return spans

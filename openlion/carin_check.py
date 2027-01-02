"""Check the structure of a VY/VZ map disc's database: does everything in it lead where it should?

  python -m openlion.carin_check NAV_DB.iso [FACTORY.iso]

Reads only. Exit status 1 when something is wrong. Checks, per table:
  tiles 0x00-0x03  section table in bounds and 4-aligned, road node/shape references
                   inside s5+s6 / s7 and aligned, shape lists monotonic with the fence
                   at the section end, every per-node circular road list closes, s6
                   partner back-references (tile and offset) correct
  grids 0x08/0x09  offset and address sections inside the unit, a cell a whole number
                   of its sub-squares across (docs/vz/41)
  search 0x0A-0x11 sections on 4-byte boundaries, leaf offsets inside their target units
  places 0x0C      one of a place's streets, at least, is in a suburb it lists, on discs with such lists
  places 0x06      every place is of a kind that the root lists
  traffic 0x17     a place points at a street tile that is there, or at none (docs/vz/41)
  root   0x07      all 12 layer entries resolve to 0x08 units
In-tile references are absolute byte offsets into the tile (not indices). Node
references may legitimately point into s5 (interior nodes) or s6 (edge nodes).

VDO's own V14 has one problem, so a disc is held to these only when we built it. With the factory
disc given, a block of an index or of places that is still VDO's own may lead nowhere: some on V19
have entries for the old Australia, which nothing leads to (docs/vz/44).
"""
import collections
import functools
import os
import struct
import sys

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import carin, carin_layout  # noqa: E402
from openlion.carin_tile import ORDER  # noqa: E402

STREETS = 0x00
TILES = {STREETS, 0x01, 0x02, 0x03}
GRID, CELL, ROOT, PLACES, STREET_INDEX, STREET_LIST, TOWNS, TRAFFIC = 0x08, 0x09, 0x07, 0x06, 0x0F, 0x0E, 0x0C, 0x17
SEARCH = {0x0A, TOWNS, STREET_LIST, 0x10}
STREET_ROAD, MAIN_ROAD = 32, 26         # bytes of a road's record
STREET_SPAN, MAIN_SPAN = 0x6000, 0xC000     # a node's place in its tile is below this


def problems(db, factory_db=None, only=None):
    """Counter of what is wrong with a database, by kind. factory_db: the one it was built from. only: the addresses of the
    blocks to look at, if not all."""
    return _Database(db, factory_db).problems(only)


def suburb_numbers(listed):
    """A place's list: how many numbers below 255 there are, those, a byte each, then the others, two bytes each."""
    if not listed:
        return set()
    single = 1 + listed[0]
    return {*listed[1:single], *struct.unpack(f">{(len(listed) - single) // 2}H", listed[single:])}


class _Database:
    def __init__(self, db, factory_db):
        self.db, self.factory_db = db, factory_db
        self.by = {u.off: u for u in carin.units(db)}
        self.layout = carin_layout.Layout.of(db)
        self.out = collections.Counter()
        self.decoded = functools.lru_cache(maxsize=64)(lambda address: carin.decode(db, self.by[address]))

    def to(self, unit_id):
        """The block an address leads to, or None."""
        return self.by.get(unit_id >> 8 << 8)

    def problems(self, only):
        self._root()
        checks = {GRID: self._grid, CELL: self._cell, PLACES: self._places, STREET_INDEX: self._street_index,
                  TRAFFIC: self._traffic, **dict.fromkeys(TILES, self._tile), **dict.fromkeys(SEARCH, self._search)}
        for u in self.by.values():
            if u.table in checks and u.codec != carin.CODEC_E and (only is None or u.off in only):
                checks[u.table](u, carin.decode(self.db, u))
        return +self.out

    def _root(self):
        root = carin.decode(self.db, self.by[self.layout.root])
        for entry in range(carin_layout.LAYERS):
            grid, = struct.unpack_from(">I", root, self.layout.layers + self.layout.layer_size * entry)
            if grid and (self.to(grid) is None or self.to(grid).table != GRID):
                self.out["root_entry_not_grid"] += 1

    def _grid(self, _u, b):
        start, count = struct.unpack_from(">HH", b, 8)
        size, = struct.unpack_from(">I", b, 12)
        for cell in struct.unpack_from(f">{count}I", b, start):
            to = self.to(cell) if cell else None
            if to and size % struct.unpack_from(">I", carin.decode(self.db, to), 16)[0]:
                self.out["cell_not_whole_sub_squares"] += 1

    def _cell(self, _u, b):
        entries, many, addresses, tiles = struct.unpack_from(">4H", b, 8)
        if entries + 2 * many > addresses or addresses + 4 * tiles > len(b):
            self.out["cell_sections_overlap"] += 1
        for k in range(many):
            at, = struct.unpack_from(">H", b, entries + 2 * k)
            if at and at + 4 > addresses + 4 * tiles:
                self.out["cell_entry_oob"] += 1

    def _traffic(self, _u, b):
        start, count = struct.unpack_from(">HH", b, 8)
        for k in range(count):
            for tile in struct.unpack_from(">II", b, start + self.layout.traffic_size * k + 0x28):
                to = self.to(tile)
                if tile and (to is None or to.table != STREETS or to.pages != tile & 0xFF):
                    self.out["traffic_place_not_on_a_street_tile"] += 1

    def _search(self, u, b):
        for k in range((self.layout.header - 16) // 4):         # the header ends with the next and previous unit
            start, count = struct.unpack_from(">HH", b, 8 + 4 * k)
            if count and (start % 4 or start > len(b)):
                self.out["search_section_misplaced"] += 1
        if u.table == TOWNS and self.layout.suburbs_listed and not self._still_the_factorys(u):
            self._towns(b)

    def _towns(self, b):
        start, count = struct.unpack_from(">HH", b, 12)
        for k in range(count):
            at = start + self.layout.place_size * k
            index, offset, entries = struct.unpack_from(">IHH", b, at)
            lists, size = struct.unpack_from(">HH", b, at + 20)
            if entries and not self._has_street_in(suburb_numbers(b[lists:lists + size]), index, offset, entries):
                self.out["place_without_streets_to_choose"] += 1

    def _has_street_in(self, suburbs, index, offset, entries):
        """Whether any street in this slice of an index has one of these suburb numbers, or is packed in a way we can't read."""
        if not suburbs or self.to(index) is None:
            return False
        raw = self.decoded(index >> 8 << 8)
        for k in range(entries):
            target, _letter, leaf, at, many = struct.unpack_from(">IBBHH", raw, offset + 12 * k)
            to = self.to(target)
            if not leaf:
                if self._has_street_in(suburbs, target, at, many):
                    return True
            elif to is not None:
                if to.codec == carin.CODEC_E:
                    return True
                streets = self.decoded(to.off)
                for name in range(at, at + 8 * many, 8):
                    record, = struct.unpack_from(">H", streets, name + 6)
                    if struct.unpack_from(">H", streets, record + self.layout.street_size - 2)[0] in suburbs:
                        return True
        return False

    def _places(self, _u, b):
        start, count = struct.unpack_from(">HH", b, 8)
        kinds = (struct.unpack_from(">H", b, start + 28 * k + 10)[0] for k in range(count))
        self.out["place_of_a_kind_not_listed"] += sum(kind not in self.layout.kinds for kind in kinds)

    def _still_the_factorys(self, u):
        return self.factory_db is not None and self.factory_db[u.off:u.off + u.size] == self.db[u.off:u.off + u.size]

    def _street_index(self, u, b):
        if self._still_the_factorys(u):
            return
        start, count = struct.unpack_from(">HH", b, 8)
        for k in range(count):
            target, _letter, leaf, offset, _entries = struct.unpack_from(">IBBHH", b, start + 12 * k)
            if not leaf:
                continue
            to = self.to(target)
            if to is None or to.table != STREET_LIST:
                self.out["trie_leaf_target_bad"] += 1
            elif offset >= max(to.logical * carin.PAGE, to.size):
                self.out["trie_leaf_offset_past_end"] += 1

    def _tile(self, u, b):
        out, size = self.out, STREET_ROAD if u.table == STREETS else MAIN_ROAD
        sections = [struct.unpack_from(">HH", b, 8 + 4 * k) for k in range(15)]
        starts = [sections[k][0] for k in ORDER if not (k == 14 and sections[k][1] == 0)]
        if starts != sorted(starts):
            out["section_order_wrong"] += 1
        for k, (start, count) in enumerate(sections):
            if start % 4 and count:
                out[f"s{k}_misaligned"] += 1
            if start > len(b):
                out[f"s{k}_offset_past_end"] += 1
        (o4, n4), (o5, n5), (o6, n6), (o7, n7) = sections[4:8]
        end4, end5, end6, end7 = o4 + size * (n4 + 1), o5 + 8 * n5, o6 + 16 * n6, o7 + 6 * n7
        if max(end4, end5, end6, end7) > len(b):
            out["section_past_end"] += 1
            return
        roads = [struct.unpack_from(">HHHHHH", b, o4 + size * k) for k in range(n4 + 1)]

        def is_road(at):
            return o4 <= at < end4 and (at - o4) % size == 0

        def is_node(at):
            return o5 <= at < end5 and (at - o5) % 8 == 0 or o6 <= at < end6 and (at - o6) % 16 == 0

        for from_node, to_node, shape, next_from, next_to, _class in roads[:n4]:
            out["node_ref_bad"] += sum(bool(node) and not is_node(node) for node in (from_node, to_node))
            out["next_road_bad"] += sum(bool(road) and not is_road(road) for road in (next_from, next_to))
            if not o7 <= shape <= end7 or (shape - o7) % 6:
                out["shape_ref_bad"] += 1
        shapes = [road[2] for road in roads]
        if shapes[n4] != end7:
            out["shape_fence_wrong"] += 1
        out["shape_list_backwards"] += sum(b < a for a, b in zip(shapes, shapes[1:n4]))

        span = STREET_SPAN if u.table == STREETS else MAIN_SPAN
        for k in range(n5):
            x, y, first, _flags = struct.unpack_from(">HHHH", b, o5 + 8 * k)
            if x >= span or y >= span:
                out["node_coord_outside"] += 1
            if not is_road(first):
                out["node_first_road_bad"] += 1
                continue
            node, road, seen = o5 + 8 * k, first, set()
            while road not in seen and is_road(road):
                seen.add(road)
                r = roads[(road - o4) // size]
                road = r[3] if r[0] == node else r[4]
            if road != first:
                out["node_list_no_close"] += 1
        self._neighbours(u, b, o6, n6)

    def _neighbours(self, u, b, start, count):
        """The nodes on a tile's edge name the same node of the next tile, and are named back."""
        for k in range(count):
            tile, node = struct.unpack_from(">IH", b, start + 16 * k + 8)
            to = self.to(tile)
            if to is None:
                self.out["partner_tile_missing"] += 1
            elif to.codec != carin.CODEC_E:
                other = carin.decode(self.db, to)
                first, many = struct.unpack_from(">HH", other, 8 + 4 * 6)
                if node + 16 > first + 16 * many:
                    self.out["partner_offset_oob"] += 1
                elif struct.unpack_from(">I", other, node + 8)[0] >> 8 << 8 != u.off:
                    self.out["partner_no_backref"] += 1


def main(argv):
    dbs = []
    for path in argv:
        with open(path, "rb") as f:
            dbs.append(carin.read_db(f.read())[1])
    found = problems(*dbs)
    print(f"{argv[0]}: {len(carin.units(dbs[0]))} units, {sum(found.values())} problem(s)")
    for kind, count in sorted(found.items()):
        print(f"  {kind}: {count}")
    return 1 if found else 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit("usage: python -m openlion.carin_check NAV_DB.iso [FACTORY.iso]")
    sys.exit(main(sys.argv[1:]))

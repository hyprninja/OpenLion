"""What stays VDO's on a disc that covers another country too: V19's New Zealand (docs/vz/44)."""
import os
import struct
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from openlion import carin, carin_build as cb, carin_country, carin_kept, carin_search as cs  # noqa: E402

PAGE = carin.PAGE
AIRPORT = 0x34
ACROSS = 4                      # grid squares to a side: the last column is east of Australia
ENTRY = ">IBBHH2x"


class TwoCountries:
    """Just enough of a disc: Australia's blocks below 0x8000, New Zealand's from there on, and the three kinds of block with both."""
    PLACE_INDEX, POI_INDEX, HERE, THERE = 0x1000, 0x2000, 0x3000, 0x9000

    def __init__(self, others=True):
        self.raws, self.tables, self.codecs = {}, {}, {}
        slices = carin_country.Slice.of
        ours = slices(self.PLACE_INDEX | 1, 0x0C, 2), ((AIRPORT, slices(self.POI_INDEX | 1, 0x0C, 1)),)
        theirs = slices(self.PLACE_INDEX | 1, 0x90, 1), ((AIRPORT, slices(self.POI_INDEX | 1, 0x60, 1)),)
        self.demands = carin_country.Demands(*ours, (theirs,) if others else ())
        self.index(0x0D, self.PLACE_INDEX, {0x0C: (0x3000, 1), 0x18: (0x3000, 1), 0x90: (self.PLACE_INDEX, 0), 0x9C: (0x9000, 1)}, onward=0x9C)
        self.index(0x11, self.POI_INDEX, {0x0C: (0x3200, 1), 0x60: (0x9200, 1)})
        # a place, its index of streets, a kind of place it has, one brand of that kind, and one with no places
        place = bytearray(PAGE)
        struct.pack_into(">H", place, 0x20 + 6, 0x40)
        struct.pack_into(">IHHHH", place, 0x40, 0x9400 | 1, 0x0C, 1, 0x60, 1)
        struct.pack_into(">IHHHH", place, 0x60, 0x9600 | 1, 0x0C, 1, 0, 0x78)
        struct.pack_into(">IHHHH", place, 0x6C, 0, 0, 0, 0, 0x90)
        struct.pack_into(">IHHHH", place, 0x78, 0x9600 | 1, 0x30, 1, 0, 0)
        self.put(0x9000, 0x0C, place)
        self.index(0x0F, 0x9400, {0x0C: (0x9800, 1)})
        self.index(0x11, 0x9600, {0x0C: (0x9A00, 1), 0x30: (0x9C00, 1)})
        for at in (0x3000, 0x3200, 0x9200, 0x9800, 0x9A00, 0x9C00):
            self.put(at, 0x0E, bytes(PAGE))
        # a grid whose squares point at a cell unit each, with one street tile each
        self.cells = {2: 0x3400, 13: 0xA000}
        for cell, tile in ((0x3400, 0x3600), (0xA000, 0xA200)):
            raw = bytearray(PAGE)
            struct.pack_into(">HH", raw, 0x0C, 0x20, 1)
            struct.pack_into(">I", raw, 0x20, tile | 1)
            self.put(cell, 0x09, raw)
            self.put(tile, 0x00, bytes(PAGE))
        # house numbers of a tile, and ranges of numbers that lead to tiles
        for at, tile in ((0x3800, 0x3600), (0xA400, 0xA200)):
            self.put(at, 0x04, bytes(0x0C) + struct.pack(">I", tile | 1))
        for at, tile, following in ((0x3A00, 0x3600, 0), (0xA600, 0xA200, 0xA800 | 1), (0xA800, 0x3600, 0), (0xAA00, 0xA200, 0)):
            self.put(at, 0x29, bytes(8) + struct.pack(">HHI", 0x10, 1, following) + struct.pack(">QII", 0, tile | 1, 0))
        self.put(0x3C00, 0x29, bytes(PAGE), carin.CODEC_E)
        self.units = [types.SimpleNamespace(off=at, table=t, codec=self.codecs[at], size=PAGE) for at, t in sorted(self.tables.items())]
        self.by = {u.off: u for u in self.units}

    def put(self, at, table, raw, codec=carin.STORED):
        self.raws[at], self.tables[at], self.codecs[at] = bytes(raw).ljust(PAGE, b"\0"), table, codec

    def index(self, table, at, entries, onward=None):
        raw = bytearray(PAGE)
        raw[:0x0C] = b"heading here"
        for offset, (target, leaf) in entries.items():
            struct.pack_into(ENTRY, raw, offset, target | 1, ord("a"), leaf, 0x20 if leaf else onward, 1)
        self.put(at, table, raw)

    @property
    def db(self):
        """The disc from its start, blocks that aren't there left blank."""
        return b"".join(self.raws.get(at, bytes(PAGE)) for at in range(0, max(self.raws) + PAGE, PAGE))

    def raw(self, unit_id):
        return self.raws[unit_id >> 8 << 8]

    def grid_cached(self, _layer):
        return 1, [self.cells.get(k, 0) and self.cells[k] | 1 for k in range(ACROSS * ACROSS)], []

    @staticmethod
    def square_of(_lon, _size):
        return ACROSS - 1


class Kept(unittest.TestCase):
    def setUp(self):
        self.disc = TwoCountries()
        self.kept = carin_kept.Kept.of(self.disc)

    def test_a_disc_of_one_country_keeps_nothing(self):
        kept = carin_kept.Kept.of(TwoCountries(others=False))
        self.assertEqual((kept.units, kept.squares, kept.slices), (set(), {}, {}))
        self.assertIsNone(kept.room(0x1000))
        self.assertIsNone(kept.without_ours(None, 0x1000))

    def test_everything_new_zealands_streets_and_search_lead_to_stays(self):
        theirs = {at for at in self.disc.raws if at >= 0x9000}
        self.assertEqual(theirs - self.kept.units, set())

    def test_nothing_of_australias_stays_but_what_is_shared_or_unreadable(self):
        ours = {at for at in self.kept.units if at < 0x9000}
        self.assertEqual(ours, {0x1000, 0x2000, 0x3C00})        # both indexes, and ranges in VDO's own packing

    def test_no_block_is_at_address_nought(self):
        self.assertNotIn(0, self.kept.units)

    def test_a_grid_keeps_the_squares_east_of_australia(self):
        self.assertEqual(self.kept.squares, {layer: {13: 0xA000 | 1} for layer in carin_kept.MAP_LAYERS})

    def test_a_grid_block_leads_to_our_cells_and_theirs(self):
        grid = cb.GridUnit(0, 1, 1, [None, "our cell", None, None])
        grid.first, grid.kept = 12, {13: 0xA000 | 1, 15: 0xA200 | 1}        # squares 12 to 15
        cells = struct.unpack_from(">4I", grid.logical(lambda key: 0x3401, bytes(8)), 0x10)
        self.assertEqual(cells, (cb.NO_CELL, 0xA001, cb.NO_CELL, 0xA201))

    def test_an_index_block_without_our_entries(self):
        old, new = self.disc.raw(0x1000), self.kept.without_ours(self.disc, 0x1000)
        self.assertEqual(new[:0x0C], old[:0x0C])
        self.assertEqual(new[0x0C:0x90], bytes(0x90 - 0x0C))
        self.assertEqual(new[0x90:0xA8], old[0x90:0xA8])
        self.assertEqual(self.kept.room(0x1000), 11)

    def test_our_entries_go_before_theirs_in_the_same_block(self):
        under = self.kept.without_ours(self.disc, 0x1000)
        trie = cs.TrieWriter(0x0D, "t0d", (0x1000, 1), self.kept.room(0x1000), under)
        self.assertEqual(trie.add([(ord("a"), 1, 5), (ord("b"), 1, 6)], lambda leaf: ("places", 8 * leaf, 1)), (("t0d", 0), 0x0C, 2))
        block = trie.units[0].logical(lambda key: 0x3001, bytes(8))
        self.assertEqual([struct.unpack_from(ENTRY, block, 0x0C + 12 * k) for k in range(2)],
                         [(0x3001, ord("a"), 1, 40, 1), (0x3001, ord("b"), 1, 48, 1)])
        self.assertEqual((block[0x24:], trie.units[0].pin), (under[0x24:], (0x1000, 1)))

    def test_an_index_that_isnt_where_the_signed_record_says(self):
        def add(place, entries):
            trie = cs.TrieWriter(0x0D, "t0d", (0x1000, 1))
            return trie.add_at(place, [(k, 1, k) for k in range(entries)], lambda leaf: ("places", leaf, 1))
        self.assertEqual(add(carin_country.Slice(0x1000, 1, 12, 5), 5), (("t0d", 0), 12, 5))
        for place, entries in ((carin_country.Slice(0x1000, 1, 12, 5), 6), (carin_country.Slice(0x1000, 1, 12, 5), 4),
                               (carin_country.Slice(0x1000, 1, 24, 5), 5), (carin_country.Slice(0x1000, 2, 12, 5), 5),
                               (carin_country.Slice(0x2000, 1, 12, 5), 5)):
            with self.subTest(place=place, entries=entries), self.assertRaisesRegex(RuntimeError, "country record"):
                add(place, entries)

    def test_entries_that_would_reach_theirs_go_in_another_block(self):
        trie = cs.TrieWriter(0x0D, "t0d", (0x1000, 1), self.kept.room(0x1000), self.kept.without_ours(self.disc, 0x1000))
        for _slice in range(3):
            trie.add([(k, 1, k) for k in range(5)], lambda leaf: ("places", leaf, 1))
        self.assertEqual([len(u.entries) for u in trie.units], [10, 5])

    def test_a_finished_map_with_new_zealand_as_it_was(self):
        new = TwoCountries()
        shared = bytearray(self.kept.without_ours(self.disc, 0x1000))
        struct.pack_into(ENTRY, shared, 0x0C, 0x3401, ord("z"), 1, 0, 1)        # our own entry, before theirs
        new.raws[0x1000], new.raws[0x3600], new.cells[2] = bytes(shared), b"our streets".ljust(PAGE), 0x3800
        self.kept.check(self.disc, new)

    def test_a_finished_map_without_all_of_new_zealand_stops_the_build(self):
        def other_streets(new): new.raws[0xA200] = b"x" + bytes(PAGE - 1)
        def an_entry_in_a_shared_block(new): new.raws[0x1000] = new.raws[0x1000].replace(b"\x00\x00\x90", b"\x00\x00\x92")
        def the_heading_of_an_index_of_theirs(new): new.raws[0x9400] = b"Heading" + new.raws[0x9400][7:]
        def a_block_gone(new): del new.by[0x9400]
        def a_square_of_a_grid(new): new.cells[13] = 0x3400
        for damage in (other_streets, an_entry_in_a_shared_block, the_heading_of_an_index_of_theirs, a_block_gone, a_square_of_a_grid):
            new = TwoCountries()
            damage(new)
            with self.subTest(damage.__name__), self.assertRaisesRegex(RuntimeError, "another country"):
                self.kept.check(self.disc, new)

    def test_what_is_copied_leaves_out_what_the_builder_writes(self):
        spans = self.kept.spans(self.disc, {0x1000, 0x2000})
        self.assertEqual(spans, [(0x3C00, 0x3E00), (0x9000, 0x9E00), (0xA000, 0xAC00)])       # neighbours go together
        covered = {at for a, b in spans for at in range(a, b, PAGE)}
        self.assertEqual(covered, self.kept.units - {0x1000, 0x2000})


if __name__ == "__main__":
    unittest.main()

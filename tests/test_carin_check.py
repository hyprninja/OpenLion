"""The structure check finds what is wrong with a map, and passes over VDO's own leftovers (carin_check.py)."""
import dataclasses
import os
import struct
import sys
import unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import carin, carin_check, carin_layout  # noqa: E402
import test_carin  # noqa: E402

PAGE = carin.PAGE
ROOT, GRID, TILE, INDEX, STREETS = 0, PAGE, 2 * PAGE, 4 * PAGE, 5 * PAGE
LAYOUT = dataclasses.replace(carin_layout.ORIGINAL, root=ROOT)
S4, S5, S6, S7, FILL = 0x80, 0x80 + 3 * 32, 0x80 + 3 * 32 + 2 * 8, 0x80 + 3 * 32 + 2 * 8 + 16, 0x80 + 3 * 32 + 2 * 8 + 16 + 12


def words(body, at, *values, form="H"):
    struct.pack_into(f">{len(values)}{form}", body, at - 8, *values)


def tile():
    """A street tile of two roads that meet: a node inside, a second one, and one on the tile's own edge."""
    b = bytearray(2 * PAGE - 8)
    for k in range(15):
        words(b, 8 + 4 * k, *{4: (S4, 2), 5: (S5, 2), 6: (S6, 1), 7: (S7, 2)}.get(k, (S4 if k < 4 else FILL, 0)))
    words(b, S4, S5, S5 + 8, S7, S4 + 32, S4, 0)                # from the first node to the second, one shape point
    words(b, S4 + 32, S5, S6, S7 + 6, S4, S4 + 32, 0)                # from the first node to the edge
    words(b, S4 + 64, 0, 0, S7 + 12, 0, 0, 0)                   # the end of the shapes
    words(b, S5, 100, 100, S4, 0)
    words(b, S5 + 8, 200, 200, S4, 0)
    words(b, S6, 0, 0, S4 + 32, 0)
    words(b, S6 + 8, TILE | 2, form="I")
    words(b, S6 + 12, S6)
    return b


def database(tile_body=None, leads_to=STREETS | 1, offset=12):
    root = bytearray(PAGE - 8)
    words(root, LAYOUT.layers, GRID | 1, form="I")
    grid = bytearray(PAGE - 8)
    words(grid, 8, 16, 0)
    index = bytearray(PAGE - 8)
    words(index, 8, 12, 1)
    words(index, 12, leads_to, form="I")
    index[8:10] = b"a\1"
    words(index, 18, offset, 1)
    streets = bytearray(PAGE - 8)
    body = tile() if tile_body is None else tile_body
    return b"".join(test_carin.unit(at, table, bytes(b)) for at, table, b in (
        (ROOT, 0x07, root), (GRID, 0x08, grid), (TILE, 0x00, body), (INDEX, 0x0F, index), (STREETS, 0x0E, streets)))


class Structure(unittest.TestCase):
    def setUp(self):
        layout = mock.patch.object(carin_layout.Layout, "of", return_value=LAYOUT)
        layout.start()
        self.addCleanup(layout.stop)

    def broken(self, at, value, form="H"):
        body = tile()
        words(body, at, value, form=form)
        return set(carin_check.problems(database(body)))

    def test_a_sound_map(self):
        self.assertEqual(carin_check.problems(database()), {})

    def test_what_can_be_wrong_with_a_street_tile(self):
        for what, at, value in (("node_ref_bad", S4, S5 + 4), ("next_road_bad", S4 + 6, S4 + 30), ("shape_ref_bad", S4 + 4, S7 + 1),
                                ("shape_fence_wrong", S4 + 64 + 4, S7 + 6), ("shape_list_backwards", S4 + 4, S7 + 12),
                                ("node_coord_outside", S5, 0x6000), ("node_first_road_bad", S5 + 4, S4 + 2),
                                ("node_list_no_close", S4 + 32 + 6, 0), ("partner_offset_oob", S6 + 12, S6 + 16),
                                ("s4_misaligned", 8 + 4 * 4, S4 + 2), ("section_past_end", 8 + 4 * 7 + 2, 9999)):
            with self.subTest(what):
                self.assertIn(what, self.broken(at, value))

    def test_a_neighbour_that_is_not_there_or_does_not_know_us(self):
        self.assertIn("partner_tile_missing", self.broken(S6 + 8, 0x99900 | 1, "I"))
        db = bytearray(database() + test_carin.unit(6 * PAGE, 0x00, bytes(tile())))     # it names the other tile, not itself
        self.assertEqual(set(carin_check.problems(bytes(db))), {"partner_no_backref"})

    def test_an_index_that_leads_nowhere(self):
        self.assertEqual(carin_check.problems(database(leads_to=GRID | 1)), {"trie_leaf_target_bad": 1})
        self.assertEqual(carin_check.problems(database(offset=PAGE)), {"trie_leaf_offset_past_end": 1})

    def test_vdos_own_leftovers_are_not_our_problem(self):
        ours = database(leads_to=GRID | 1)
        self.assertEqual(carin_check.problems(ours, factory_db=ours), {})
        self.assertEqual(carin_check.problems(ours, factory_db=database()), {"trie_leaf_target_bad": 1})

    def test_a_place_whose_streets_cannot_be_chosen(self):
        """On a disc where a place lists the suburbs of its streets, one of its streets has to be in one of them."""
        street_in = lambda number: struct.pack(">HHHH", 0, 0, 0, number)
        for listed, suburbs, street, found in ((True, b"\1\0", 0, 0), (True, b"", 0, 1), (True, b"\1\7", 0, 1), (True, b"\2\3\7", 7, 0),
                                               (True, b"\0\1\x2c", 300, 0), (True, b"\1\x2c", 300, 1), (False, b"", 0, 0)):
            layout = dataclasses.replace(LAYOUT, header=0x30, place_size=24, street_size=8, numbers_apart=True, suburbs_listed=listed)
            streets, places = bytearray(PAGE - 8), bytearray(PAGE - 8)
            words(streets, 8, 0x30, 1, 0x38, 1)
            words(streets, 0x30, 0, 2, 0, 0x38)
            streets[0x38 - 8:0x38] = street_in(street)
            words(places, 8, 0x30, 1, 0x38, 1)
            words(places, 0x38, INDEX | 1, form="I")
            words(places, 0x3C, 12, 1)
            words(places, 0x38 + 20, 0x60, len(suburbs))
            places[0x60 - 8:0x60 - 8 + len(suburbs)] = suburbs
            db = bytearray(database(offset=0x30))
            db[STREETS:] = test_carin.unit(STREETS, 0x0E, bytes(streets)) + test_carin.unit(STREETS + PAGE, 0x0C, bytes(places))
            with self.subTest((listed, suburbs, street)), mock.patch.object(carin_layout.Layout, "of", return_value=layout):
                self.assertEqual(carin_check.problems(bytes(db))["place_without_streets_to_choose"], found)
                self.assertFalse(carin_check.problems(bytes(db), bytes(db)))        # VDO's own leftovers

    def test_a_layer_that_is_no_grid(self):
        db = bytearray(database())
        struct.pack_into(">I", db, LAYOUT.layers, TILE | 2)
        self.assertEqual(carin_check.problems(bytes(db)), {"root_entry_not_grid": 1})


if __name__ == "__main__":
    unittest.main()

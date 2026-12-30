"""traffic.py: the factory's live-traffic table points at factory road pieces, so a new map must not keep them."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import traffic  # noqa: E402
from openlion.common import DamagedTable, HDR, build_header  # noqa: E402

HEADER = bytes(HDR)
CHAIN = struct.Struct("<IHB")


def location(*pieces):
    """One traffic location covering road pieces [(block, piece)], in the card's layout."""
    return bytes([len(pieces)]) + b"".join(CHAIN.pack(block << 12 | piece | 1 << 31, 1, 0) for block, piece in pieces)


def table(*regions):
    """regions: [(name, first location code, forward locations, backward locations)]"""
    offset = HDR + traffic.COUNTS.size + traffic.REGION.size * len(regions)
    data_at = offset + sum(4 * (len(side) + 1) for _, _, *sides in regions for side in sides)
    heads, offsets, data = b"", b"", b""
    for name, start, *sides in regions:
        at = []
        for side in sides:
            at.append(offset)
            ends = [data_at + len(data)]
            for blob in side:
                data += blob
                ends.append(data_at + len(data))
            offsets += struct.pack(f"<{len(ends)}I", *ends)
            offset += 4 * len(ends)
        heads += traffic.REGION.pack(name, start, len(sides[0]), *at)
    body = traffic.COUNTS.pack(len(regions), 40, 60) + heads + offsets + data
    return build_header(HEADER, 0, HDR + len(body)) + body


SYDNEY = (b"254", 11011, [location((5, 7), (5, 8)), b"", location((9, 4095))], [b"", location((5, 7)), b""])
MELBOURNE = (b"301", 15, [location((6818, 0))], [location((6818, 0))])


class Traffic(unittest.TestCase):
    def setUp(self):
        self.table = table(SYDNEY, MELBOURNE)

    def test_reads_the_road_pieces_it_points_at(self):
        self.assertEqual(traffic.road_pieces(self.table), {(5, 7), (5, 8), (9, 4095), (6818, 0)})

    def test_clearing_leaves_no_road_piece(self):
        self.assertEqual(traffic.road_pieces(traffic.clear(self.table)), set())

    def test_clearing_keeps_every_location_and_the_header(self):
        cleared = traffic.clear(self.table)
        self.assertEqual(len(cleared), len(self.table))
        regions = HDR + traffic.COUNTS.size + 2 * traffic.REGION.size
        self.assertEqual(cleared[:regions], self.table[:regions])

    def test_cleared_locations_look_like_the_factorys_own_without_roads(self):
        """Factory form: the location starts and ends at the same place, inside the file."""
        cleared = traffic.clear(self.table)
        for _, _, count, *lists in traffic.regions(cleared):
            for at in lists:
                ends = struct.unpack_from(f"<{count + 1}I", cleared, at)
                self.assertEqual(len(set(ends)), 1)
                self.assertLess(ends[0], len(cleared))

    def test_clearing_twice_changes_nothing(self):
        cleared = traffic.clear(self.table)
        self.assertEqual(traffic.clear(cleared), cleared)

    def test_the_factorys_empty_table_stays_as_it_is(self):
        empty = table()
        self.assertEqual(traffic.clear(empty), empty)

    def test_a_table_cut_short_is_refused(self):
        for size in (HDR + 2, HDR + traffic.COUNTS.size + 5, HDR + traffic.COUNTS.size + 2 * traffic.REGION.size + 3):
            with self.subTest(size), self.assertRaises(DamagedTable):
                traffic.clear(self.table[:size])


if __name__ == "__main__":
    unittest.main()

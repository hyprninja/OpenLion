"""Damaged or hostile card tables must fail with DamagedTable, not crash or allocate wildly.

  python -m unittest discover -s tests -p "test_*.py"
"""
import contextlib
import io
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import compat, flat, mapfile, schema  # noqa: E402
from openlion.common import DamagedTable  # noqa: E402

MAGIC = b"zip\x01"


class FlatContainer(unittest.TestCase):
    def test_round_trip(self):
        raw = bytes(range(256)) * 50
        self.assertEqual(flat.unpack(flat.pack(raw)), raw)

    def test_empty_table_packs(self):
        self.assertEqual(flat.unpack(flat.pack(b"")), b"")

    def test_zero_block_size(self):
        d = MAGIC + struct.pack("<III", 0, 100, 0) + struct.pack("<I", 20)
        with self.assertRaises(DamagedTable):
            flat.unpack(d)

    def test_huge_total(self):
        d = MAGIC + struct.pack("<III", 0xC00, 0xFFFFFFF0, 0) + struct.pack("<3I", 28, 28, 28)
        with self.assertRaises(DamagedTable):
            flat.unpack(d)

    def test_offsets_past_end(self):
        d = MAGIC + struct.pack("<III", 0xC00, 0xC00 * 100, 0) + struct.pack("<2I", 24, 24)
        with self.assertRaises(DamagedTable):
            flat.unpack(d)

    def test_truncated_header(self):
        with self.assertRaises(DamagedTable):
            flat.unpack(MAGIC + b"\x00\x0c")

    def test_corrupt_block(self):
        d = bytearray(flat.pack(b"x" * 5000))
        d[-3] ^= 0xFF
        with self.assertRaises(DamagedTable):
            flat.unpack(bytes(d))

    def test_offsets_out_of_order(self):
        z = zlib.compress(b"a" * 10)
        d = MAGIC + struct.pack("<III", 0xC00, 10, len(z)) + struct.pack("<2I", 30, 24 + len(z)) + z
        with self.assertRaises(DamagedTable):
            flat.unpack(d)


def map_header(pcl_cnt, kd_cnt):
    return bytes(0x5E) + mapfile.MAPHDR.pack(0, 0, 0, 0, 0, pcl_cnt, kd_cnt, 0, 0, 0)


class MapFileHeaders(unittest.TestCase):
    def test_truncated_header(self):
        with self.assertRaises(DamagedTable):
            mapfile.MapFile(bytes(100))

    def test_huge_kd_count(self):
        with self.assertRaises(DamagedTable):
            mapfile.MapFile(map_header(5, 0x7FFFFFFF))

    def test_directory_past_end(self):
        with self.assertRaises(DamagedTable):
            mapfile.MapFile(map_header(5, 3))

    def test_parcel_outside_file(self):
        d = map_header(1, 0) + mapfile.HNDL.pack(1 << 20, 10, 10)
        m = mapfile.MapFile(d)
        with self.assertRaises(DamagedTable):
            m.parcel(0)

    def test_corrupt_parcel(self):
        head = map_header(1, 0)
        d = head + mapfile.HNDL.pack(len(head) + 8, 10, 4) + b"\x00\x01\x02\x03"
        with self.assertRaises(DamagedTable):
            mapfile.MapFile(d).parcel(0)

    def test_short_parcel_layout(self):
        with self.assertRaises(ValueError):
            schema.for_parcel(b"\x01")
        with self.assertRaises(ValueError):
            schema.for_parcel(struct.pack("<H", schema.V521.offs_len))


class LayoutProbe(unittest.TestCase):
    """schema.use_card reads auz.mp0's first parcel: a damaged file says so, and names itself."""

    AU_MOD = bytes(0x60) + b"Arriba\0\0\0" + b"5.2.1 (Europe)\0" + bytes(0x80)

    def probe(self, mp0):
        with tempfile.TemporaryDirectory() as db:
            with open(os.path.join(db, "au.mod"), "wb") as f:
                f.write(self.AU_MOD)
            with open(os.path.join(db, "AUZ.MP0"), "wb") as f:     # case as on the MY13 card
                f.write(mp0)
            prev = schema.active()
            try:
                return schema.use_card(db)
            finally:
                schema.use(prev)

    def test_damaged_files(self):
        head = map_header(1, 0)
        first = len(head) + 8
        cases = {
            "truncated header": bytes(50),
            "huge kd-tree": map_header(1, 0x7FFFFFF),
            "negative kd-tree": map_header(1, -5),
            "parcel past the end": head + mapfile.HNDL.pack(first, 10, 400) + bytes(10),
            "parcel inside the header": head + mapfile.HNDL.pack(4, 10, 10) + bytes(10),
            "corrupt parcel": head + mapfile.HNDL.pack(first, 10, 4) + b"\x00\x01\x02\x03",
        }
        for what, mp0 in cases.items():
            with self.assertRaises(DamagedTable, msg=what) as cm:
                self.probe(mp0)
            self.assertEqual(cm.exception.table, "AUZ.MP0", what)

    def test_unknown_layout_names_the_map_file(self):
        z = zlib.compress(struct.pack("<H", 400) + bytes(398))
        head = map_header(1, 0)
        with self.assertRaisesRegex(ValueError, "pcl_offs size 400") as cm:
            self.probe(head + mapfile.HNDL.pack(len(head) + 8, 400, len(z)) + z)
        self.assertEqual(cm.exception.table, "AUZ.MP0")

    def test_compat_reports_the_map_file(self):
        with tempfile.TemporaryDirectory() as nav:
            db = os.path.join(nav, "db_aunz", "db")
            os.makedirs(db)
            with open(os.path.join(db, "au.mod"), "wb") as f:
                f.write(self.AU_MOD)
            with open(os.path.join(db, "auz.mp0"), "wb") as f:
                f.write(map_header(1, 0x7FFFFFF))
            out = io.StringIO()
            prev = schema.active()
            try:
                with contextlib.redirect_stdout(out):
                    self.assertFalse(compat.run(nav, as_json=True))
            finally:
                schema.use(prev)
            self.assertIn('"failed": ["auz.mp0"]', out.getvalue())


if __name__ == "__main__":
    unittest.main()

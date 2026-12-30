"""Parcel list codecs fail with a ValueError on damaged input, and refuse values their
bit fields can't hold, instead of raising IndexError/struct.error or writing wrapped bits.
Synthetic data only.

  python -m unittest discover -s tests -p "test_*.py"
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import mapfile, mapwrite  # noqa: E402


class Varints(unittest.TestCase):
    def test_five_bytes_is_the_limit(self):
        out = bytearray()
        mapwrite.write_uv(2 ** 34, out)
        self.assertEqual(len(out), 5)
        self.assertEqual(mapwrite.read_uv(out, 0), (2 ** 34, 5))
        with self.assertRaisesRegex(ValueError, "longer than 5 bytes"):
            mapwrite.read_uv(b"\x80" * 5 + b"\x01", 0)

    def test_truncated(self):
        with self.assertRaisesRegex(ValueError, "past the end"):
            mapwrite.read_uv(b"\x80\x80", 0)
        with self.assertRaisesRegex(ValueError, "past the end"):
            mapwrite.read_uv(b"", 0)
        out = bytearray()
        mapwrite.write_pair(1000, -1000, out)
        with self.assertRaisesRegex(ValueError, "past the end"):
            mapwrite.read_pair(out[:-1], 0)


class Adas(unittest.TestCase):
    def test_truncated_list(self):
        blob = mapwrite.encode_adas([{"seg": 7, "speed_kmh": 60, "n_limits": 0, "speed_rl": 50}])
        self.assertEqual(len(mapwrite.decode_adas(blob, 1)), 1)
        for cut in range(len(blob)):
            with self.assertRaisesRegex(ValueError, "adas framing"):
                mapwrite.decode_adas(blob[:cut], 1)
        with self.assertRaisesRegex(ValueError, "adas framing"):
            mapwrite.decode_adas(blob, 2)


class TurnRestrictions(unittest.TestCase):
    def test_five_arms_round_trip(self):
        t = {"seg": 4095, "direction": 1, "arms": [0, 7, 3, 5, 1], "hand": 1}
        back = mapwrite.decode_turn_res(mapwrite.encode_turn_res([t]))[0]
        self.assertEqual({k: back[k] for k in t}, t)
        self.assertEqual(back["count"], 4)

    def test_a_factory_record_reads_as_a_chain_of_roads(self):
        """From the MY12 card: road 435, then arm 2 (road 436), then arm 1 (road 437)."""
        blob = struct.pack("<I", 435 | 1 << 13 | 2 << 16 | 1 << 19 | 1 << 31)
        record = mapwrite.decode_turn_res(blob)[0]
        self.assertEqual((record["seg"], record["direction"], record["arms"], record["hand"]), (435, 0, [2, 1], 1))
        self.assertEqual(mapwrite.encode_turn_res([record]), blob)

    def test_refuses_what_the_bits_cant_hold(self):
        base = {"seg": 1, "direction": 0, "hand": 0}
        for arms in ([], [0] * 6, [0] * 7, [8], [-1]):
            with self.assertRaises(ValueError, msg=arms):
                mapwrite.encode_turn_res([dict(base, arms=arms)])


class NoStaleLayoutConstants(unittest.TestCase):
    def test_removed(self):
        # pinned to MY12's 5.2.1 layout, wrong for every other card (report 29)
        for name in ("OFFS_LEN", "N_FIELDS", "LIST_FIELDS", "ADAS2_LIST"):
            self.assertFalse(hasattr(mapwrite, name), name)
        self.assertFalse(hasattr(mapfile, "PCL_OFFS_FIELDS"))


if __name__ == "__main__":
    unittest.main()

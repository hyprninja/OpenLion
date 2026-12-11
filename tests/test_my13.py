"""MY13 parcel layout (schema.V521_TRUCK): 5.2.1 with 5.3's truck lists. The layout is
told apart by its parcel header size, and use_card() picks it from auz.mp0. Synthetic data only.

  python -m unittest discover -s tests -p "test_*.py"
"""
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import mapwrite, schema  # noqa: E402


def write_card(db, sch):
    """A db folder with a 5.2.1 au.mod and an auz.mp0 holding one empty parcel of layout sch."""
    with open(os.path.join(db, "au.mod"), "wb") as f:
        f.write(bytes(0x60) + b"Arriba\0\0\0" + b"5.2.1 (Europe and China Unification)\0" + bytes(0x80))
    pc = mapwrite.ParcelContainer([0] * sch.n_fields, [0] * sch.trailer_len, {}, set(), sch)
    z = zlib.compress(pc.encode())
    first = 0x5E + 0x20 + 8
    head = bytearray(first)
    struct.pack_into("<Ii", head, 0x5E + 18, 1, 0)                # pcl_cnt 1, kd_cnt 0
    struct.pack_into("<iHH", head, 0x5E + 0x20, first, len(pc.encode()), len(z))
    with open(os.path.join(db, "auz.mp0"), "wb") as f:
        f.write(bytes(head) + z)


class My13(unittest.TestCase):
    def setUp(self):
        self.prev = schema.active()

    def tearDown(self):
        schema.use(self.prev)

    def test_layout(self):
        s = schema.V521_TRUCK
        self.assertEqual((s.n_fields, s.trailer_len, s.offs_len), (89, 76, 330))
        self.assertEqual(s.road_numbers, "u16pair")
        self.assertFalse(s.max_pcl_id)
        names = list(s.pcl_fields)
        # truck lists follow adas_oot_cnt as in 5.3; tmcp stays as in 5.2.1
        i = names.index("adas_oot_cnt")
        self.assertEqual(names[i + 1:i + 7], ["truck_list", "truck_cnt", "truck_speed_list",
                                              "truck_speed_cnt", "truck_oot_list", "truck_oot_cnt"])
        self.assertIn("tmcp_list", s.idx)
        self.assertEqual(names.index("tmcp_list") + 2, names.index("intersection_view_list"))

    def test_layouts_have_distinct_sizes(self):
        sizes = [s.offs_len for s in schema.PARCEL_LAYOUTS]
        self.assertEqual(len(sizes), len(set(sizes)))
        self.assertIs(schema.for_parcel(struct.pack("<H", 330) + bytes(328)), schema.V521_TRUCK)

    def test_container_round_trip(self):
        sch = schema.V521_TRUCK
        pc = mapwrite.ParcelContainer([0] * sch.n_fields, [0] * sch.trailer_len, {}, set(), sch)
        pc.set("pos_list", mapwrite.encode_positions(mapwrite.blocks_from_points([(1, 2), (3, 4)])), 2)
        # directional speeds (content bits 6-7), as the factory MY13 data uses them
        pc.set("adas_list", mapwrite.encode_adas([{"seg": 0, "n_limits": 0, "speed_rl": 60,
                                                   "speed_lr": 80}]), 1)
        raw = pc.encode()
        back = mapwrite.ParcelContainer.decode(raw)
        self.assertIs(back.schema, sch)
        self.assertEqual(back.encode(), raw)
        a = mapwrite.decode_adas(back.get("adas_list"), 1)[0]
        self.assertEqual((a["speed_rl"], a["speed_lr"]), (60, 80))

    def test_use_card_picks_layout_from_mp0(self):
        for sch, expected in ((schema.V521_TRUCK, schema.V521_TRUCK), (schema.V521, schema.V521),
                              (schema.V53, schema.V521_MAPS53), (schema.V521_COMPACT, schema.V521_COMPACT)):
            with tempfile.TemporaryDirectory() as db:
                write_card(db, sch)
                self.assertIs(schema.use_card(db), expected, sch.name)
                self.assertIs(schema.active(), expected)


if __name__ == "__main__":
    unittest.main()

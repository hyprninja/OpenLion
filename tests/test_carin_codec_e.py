"""Codec 0x0E, the original's packing of street tiles (doc 33). Synthetic tiles only.

  python -m unittest discover -s tests -p "test_*.py"
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import carin_codec_e as ce, carin_tile as ct  # noqa: E402

CODE = {**{v.decode(): k for k, v in ce.SHORT.items()}}


def encode(text, dictionary=()):
    """Reference encoder for the test: dictionary slots first, else the short code, else
    the letter / digit / punctuation groups."""
    out, i = [], 0
    while i < len(text):
        for k, e in enumerate(dictionary):
            if text.startswith(e, i):
                out.append("110100" + format(k + 1, "03b"))
                i += len(e)
                break
        else:
            c = text[i]
            if c in CODE:
                out.append(CODE[c])
            elif c == "'":
                out.append("110100111")
            elif c in ",.":
                out.append("110101" + format({",": 4, ".": 6}[c], "03b"))
            elif c.isdigit():
                out.append("11011" + format(int(c), "04b"))
            else:
                out.append("1111" + format(ord(c) - 0x60, "05b"))
            i += 1
    return "".join(out)


class StringCode(unittest.TestCase):
    def decode(self, bits, dictionary, n):
        r = ce.Bits(b"")
        r.b, r.p = bits, 0
        return ce._text(r, [d.encode() for d in dictionary], n)

    def test_australia_known_bits(self):
        # 'aus t r ali a' + NUL, as on the factory tiles whose dictionary starts 'ali', 'aus'
        self.assertEqual(self.decode("110100010" + "0101" + "0110" + "110100001" + "000" + "0111",
                                     ["ali", "aus"], 10), b"australia\0")

    def test_round_trip_all_symbol_groups(self):
        text = "o'connell st,mt keira rd 2a.\0zebra quay\0"
        dic = ["st", "ra", "ay\0"]
        self.assertEqual(self.decode(encode(text, dic), dic, len(text)), text.encode())

    def test_unknown_code_raises(self):
        with self.assertRaises(ValueError):
            self.decode("1100" + "0" * 12, [], 1)


def tile(names=("collins street", "a1", "melbourne", "victoria", "australia"), flags=(0xD502, 0xC001, 0), road_24=0x300,
         steps=((0, 0), (90, 40), (4000, 3)), pages=2):
    """A plain street tile with two roads, two junctions inside it and one on its edge."""
    text = b"".join(n.encode() + b"\0" for n in names)
    t = ct.Tile(True, (0, 0, 0x100000, 0x100000), struct.pack(">II", 0, 0x1234501) + bytes(24))
    t.s0, t.s1, t.s2, t.names = [bytes(10)] * 3, [bytes(10)] * 2, [bytes(10)] * 3, [(0, 0)] * 3
    t.s3, t.nroads, t.roads = struct.pack(">HH", 0, 0) + struct.pack(">HH", 2, 2) * 7, 2, bytes(96)
    t.n5, t.n6, t.n7, t.n9 = 2, 1, len(steps), 1
    t.s5, t.s6, t.s7, t.s9 = bytes(16), bytes(16), bytes(6 * len(steps)), struct.pack(">II", 0x2345602, 77)
    o, _end = ct.layout(t)
    at = [o[14] + 12 + sum(len(n) + 1 for n in names[:k]) for k in range(len(names) + 1)]
    t.s0 = [struct.pack(">5H", *r) for r in ((0, 0, 0, 0, 0), (at[4], 13, o[14], 0, 0), (0, 0, o[14] + 4, 0, 0))]
    t.s1 = [struct.pack(">5H", *r) for r in ((0, 0, 0, 0, 0), (at[2], at[3], o[0] + 10, o[14], o[14] + 8))]
    t.s2 = [struct.pack(">5H", *r) for r in ((0, 0, 0, 0, 0), (at[0], 0, o[1] + 10, o[14] + 4, o[14] + 8),
                                             (at[1], 0, o[1] + 10, o[14] + 12, o[14] + 12))]
    t.names = [(at[0], 0x200), (at[1], 0x10), (at[2], 0x20A)]
    road = lambda a, b, shape, following, kind, length, word, record: struct.pack(
        ">HHHHHHIHHHHHHHH", a, b, o[7] + 6 * shape, following, 0, kind, length, 0x40, o[10], o[11], o[12], word,
        o[2] + 10 * record, 1, o[13])
    t.roads = (road(o[5], o[5] + 8, 0, o[4] + 32, 0x4B, 0x00401234, 0, 1)
               + road(o[5] + 8, o[6], min(2, len(steps)), 0, 0x41, 0xF0401234, road_24, 2)
               + struct.pack(">HHHHHHIHHHHHHHH", 0, 0, o[7] + 6 * len(steps), 0, 0, 0, 0, 0, o[10], o[11], o[12],
                             road_24, 0, 0, o[13]))
    t.s5 = struct.pack(">4H", 100, 200, o[4], flags[0]) + struct.pack(">4H", 9000, 10, o[4], flags[1])
    t.s6 = struct.pack(">4HIHH", 0x4000, 77, o[4] + 32, flags[2], 0x2345602, 0x1F0, 0)
    t.s7 = b"".join(struct.pack(">HHH", 500 + x, 600 - y, 0) for x, y in steps)
    t.strings = text
    return ct.write(t, struct.pack(">IHH", 0, 0, 0)).ljust(512 * pages, b"\0")


def unpacked(plain, body):
    model = ce.decode_street(plain[:8] + body, len(plain) // 512)
    return ce.to_plain(model, plain[:8]).ljust(len(plain), b"\0")


class Packing(unittest.TestCase):
    """Every genuine disc packs its town street tiles this way, and no unit in a car has yet taken one of ours packed
    any other way (docs/vz/41). A packed tile must give back exactly the tile it was made from."""

    def test_a_tile_comes_back_the_same(self):
        for plain in (tile(), tile(names=("o'connell st. no 2", "m31", "bridport", "wa", "australia")), tile(pages=48),
                      tile(steps=((0, 0),)), tile(steps=((0, 0), (0, 599), (20000, 0), (3, 599)))):
            self.assertEqual(unpacked(plain, ce.pack_street(plain)), plain)

    def test_the_marks_on_a_junction_keep_their_place(self):
        # the low 3 bits were once read 5 places too high
        for low in range(8):
            plain = tile(flags=(0xD500 | low, 0xC000, 0x100 | low))
            self.assertEqual(unpacked(plain, ce.pack_street(plain)), plain)

    def test_what_the_packing_cannot_say_is_refused_not_lost(self):
        for plain in (tile(flags=(0xD520, 0, 0)), tile(names=("a/b", "a1", "c", "d", "e")), tile(names=("a-b", "a1", "c", "d", "e"))):
            with self.assertRaises(ce.CannotPack):
                ce.pack_street(plain)

    def test_a_tile_without_names_is_not_packed(self):
        t = ct.parse(tile(), True)
        t.names, t.strings = [], b""
        with self.assertRaises(ce.CannotPack):
            ce.pack_street(ct.write(t, bytes(8)).ljust(1024, b"\0"))

    def test_the_dictionary_pays_for_itself(self):
        text = b"".join(b"%d smith street\0" % k for k in range(40))
        chosen = ce.choose_dictionary(text)
        self.assertEqual(len(chosen), 6)
        self.assertLess(len(ce.text_bits(text, chosen)), 0.7 * len(ce.text_bits(text, [ce.UNUSED] * 6)))
        self.assertEqual(ce.choose_dictionary(b"xy\0"), [ce.UNUSED] * 6)


if __name__ == "__main__":
    unittest.main()

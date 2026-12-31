"""The disc's signature is checked with VDO's public key. The tests sign with a throwaway key made on the spot
(carin_signature.py, docs/vz/43)."""
import hashlib
import os
import random
import struct
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import carin, carin_signature as cs  # noqa: E402
from openlion.common import DamagedTable  # noqa: E402
import test_carin  # noqa: E402

PAGE = carin.PAGE
SECRET = random.Random(1).randrange(1, cs.ORDER)
KEY = b"".join(v.to_bytes(20, "big") for v in cs.times(SECRET, cs.BASE))
EDITION_AT, STREETS_AT = 5, 4


def sign(message):
    z = int.from_bytes(hashlib.sha1(message).digest(), "big")
    k = random.Random(z).randrange(1, cs.ORDER)
    r = cs.times(k, cs.BASE)[0] % cs.ORDER
    s = pow(k, -1, cs.ORDER) * (z + r * SECRET) % cs.ORDER
    return r.to_bytes(21, "big") + s.to_bytes(21, "big")


def map_db(newer=False):
    """The tables the signature covers, one page each, with a street block between them."""
    first = bytearray(0x40)
    struct.pack_into(">I", first, 0x30 - 8, EDITION_AT * PAGE | 1)
    blocks = [(0x12, bytes(first)), (0x13, b"second"), (0x07, b"root"), (0x0B, b"index"), (0x00, b"streets"), (0x05, b"edition"),
              (0x0A, b"country"), (0x24, b"licence"), (0x27, b"more"), *([(0x2A, b"later"), (0x2C, b"last")] if newer else [])]
    return b"".join(test_carin.unit(k * PAGE, table, body) for k, (table, body) in enumerate(blocks))


def disc(newer=False, db=None):
    """A disc signed with the test's own key."""
    files = [(b"BIBLIOGR", b"CD-ID  11175\r"), (b"TPD3.DIC", b"\xffwords\0"), (b"A.PSC", b"program"), (b"carindb", db or map_db(newer))]
    unsigned = test_carin.iso_with([*files, (b"DAYTON2" if newer else b"DAYTON", bytes(42))])
    signature = sign(cs.signed_message(unsigned))
    return test_carin.iso_with([*files, (b"DAYTON2" if newer else b"DAYTON", signature)])


def changed(img, inside):
    """The disc with one bit of the first place that holds these bytes changed."""
    out = bytearray(img)
    out[img.index(inside)] ^= 1
    return bytes(out)


class Signature(unittest.TestCase):
    def test_vdos_key_is_a_point_on_the_curve(self):
        x, y = cs.point(cs.PUBLIC_KEY)
        self.assertEqual((y * y - x ** 3 - cs.A * x - cs.B) % cs.PRIME, 0)

    def test_a_disc_as_it_was_signed_fits(self):
        for newer in (False, True):
            with self.subTest(newer=newer):
                self.assertTrue(cs.fits(disc(newer), KEY))

    def test_another_key_does_not_fit(self):
        self.assertFalse(cs.fits(disc()))

    def test_one_changed_bit_in_anything_signed(self):
        img = disc(newer=True)
        for part in (b"second", b"root", b"index", b"edition", b"country", b"licence", b"more", b"later", b"last", b"CD-ID", b"words"):
            with self.subTest(part):
                self.assertFalse(cs.fits(changed(img, part), KEY))

    def test_streets_can_change(self):
        self.assertTrue(cs.fits(changed(disc(), b"streets"), KEY))

    def test_a_changed_signature(self):
        img = disc()
        for at in (0, 20, 41):
            out = bytearray(img)
            out[len(img) - 2048 + at] ^= 1
            with self.subTest(at):
                self.assertFalse(cs.fits(bytes(out), KEY))

    def test_a_signature_of_noughts(self):
        img = bytearray(disc())
        img[len(img) - 2048:len(img) - 2048 + 42] = bytes(42)
        self.assertFalse(cs.fits(bytes(img), KEY))

    def test_a_disc_without_one(self):
        with self.assertRaisesRegex(DamagedTable, "DAYTON"):
            cs.fits(test_carin.iso_with([(b"BIBLIOGR", b"CD-ID  11175\r"), (b"TPD3.DIC", b"x"), (b"carindb", map_db())]), KEY)


if __name__ == "__main__":
    unittest.main()

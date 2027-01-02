"""A map disc's image of any kind comes out as the same plain ISO, or is refused with what is wrong (carin_image.py)."""
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import carin_image  # noqa: E402
from openlion.carin_image import NotAnImage  # noqa: E402
from openlion.common import DamagedTable  # noqa: E402
import test_carin  # noqa: E402

ISO = test_carin.iso_with([(b"carindb", test_carin.sample_db())])


def checksum(data):
    """A CD sector's own checksum, a bit at a time."""
    c = 0
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = c >> 1 ^ (0xD8018001 if c & 1 else 0)
    return struct.pack("<I", c)


def raw_sector(number, data, mode=2):
    at = number + 150
    bcd = [n // 10 << 4 | n % 10 for n in (at // 75 // 60, at // 75 % 60, at % 75)]
    head = b"\0" + b"\xff" * 10 + b"\0" + bytes([*bcd, mode])
    if mode == 1:
        return (head + data + checksum(head + data)).ljust(2352, b"\0")
    body = bytes([0, 0, 8, 0]) * 2 + data
    return (head + body + checksum(body)).ljust(2352, b"\0")


def raw_image(iso, mode=2):
    return b"".join(raw_sector(k // 2048, iso[k:k + 2048], mode) for k in range(0, len(iso), 2048))


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def file(self, name, content):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(content)
        return path


class EveryKind(Folder):
    def test_a_plain_iso(self):
        self.assertEqual(carin_image.read(self.file("NAV_DB.iso", ISO)), ISO)

    def test_raw_sectors_of_either_mode_under_any_name(self):
        for mode in (1, 2):
            for name in ("NAV_DB.BIN", "NAV_DB.IMG", "NAV_DB.iso"):
                with self.subTest(name, mode=mode):
                    self.assertEqual(carin_image.read(self.file(name, raw_image(ISO, mode))), ISO)

    def test_a_cue_sheet_leads_to_the_file_it_names(self):
        self.file("map disc.BIN", raw_image(ISO))
        for named in ('"map disc.BIN"', '"MAP DISC.bin"', '"C:\\rips\\map disc.BIN"'):
            with self.subTest(named):
                cue = self.file("map.cue", b"FILE " + named.encode() + b" BINARY\r\n  TRACK 01 MODE2/2352\r\n    INDEX 01 00:00:00\r\n")
                self.assertEqual(carin_image.read(cue), ISO)

    def test_a_ccd_file_leads_to_the_image_beside_it(self):
        self.file("NAV_DB.img", raw_image(ISO))
        self.assertEqual(carin_image.read(self.file("NAV_DB.CCD", b"[CloneCD]\r\nVersion=3\r\n")), ISO)

    def test_names_from_any_language(self):
        self.file("Käyttäjä 地図.bin", raw_image(ISO))
        cue = self.file("Käyttäjä 地図.cue", 'FILE "Käyttäjä 地図.bin" BINARY\n'.encode())
        self.assertEqual(carin_image.read(cue), ISO)

    def test_the_original_is_only_read(self):
        for content in (ISO, raw_image(ISO)):
            path = self.file("disc.bin", content)
            os.chmod(path, 0o444)
            carin_image.read(path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), content)
            os.chmod(path, 0o644)


class Refused(Folder):
    def test_a_file_that_is_no_disc_image(self):
        for content in (b"", b"PK\3\4" + bytes(60000), bytes(40000), ISO[:20000]):
            with self.subTest(len(content)), self.assertRaises(NotAnImage):
                carin_image.read(self.file("holiday.iso", content))

    def test_a_film_is_not_read_into_memory(self):
        path = self.file("film.iso", ISO)
        with mock.patch.object(carin_image, "MOST_BYTES", len(ISO) - 1), self.assertRaisesRegex(NotAnImage, "too big"):
            carin_image.read(path)

    def test_a_cue_or_ccd_without_its_image(self):
        for name, text in (("a.cue", b'FILE "gone.bin" BINARY'), ("a.cue", b"REM nothing"), ("a.ccd", b"[CloneCD]")):
            with self.subTest(text), self.assertRaises(NotAnImage):
                carin_image.read(self.file(name, text))

    def test_a_cut_short_raw_image(self):
        raw = raw_image(ISO)
        with self.assertRaisesRegex(DamagedTable, "cut short"):
            carin_image.read(self.file("disc.bin", raw[:-1000]))

    def test_a_cut_short_iso(self):
        whole = bytearray(ISO)
        struct.pack_into("<I", whole, 16 * 2048 + 80, len(ISO) // 2048)     # the size the disc says it has
        self.assertEqual(carin_image.read(self.file("disc.iso", bytes(whole))), whole)
        with self.assertRaisesRegex(DamagedTable, "cut short"):
            carin_image.read(self.file("disc.iso", bytes(whole[:-2048])))

    def test_a_scrambled_sector(self):
        raw = raw_image(ISO)
        at = 23 * 2352
        for what, place in (("no start mark", 4), ("another sector's address", 14), ("wrong data", 1000), ("wrong checksum", 2073)):
            bad = bytearray(raw)
            bad[at + place] ^= 1
            with self.subTest(what), self.assertRaisesRegex(DamagedTable, "sector 23"):
                carin_image.read(self.file("disc.bin", bytes(bad)))

    def test_a_sector_of_an_unknown_mode(self):
        raw = bytearray(raw_image(ISO))
        raw[5 * 2352 + 15] = 0
        with self.assertRaisesRegex(DamagedTable, "sector 5"):
            carin_image.read(self.file("disc.bin", bytes(raw)))


if __name__ == "__main__":
    unittest.main()

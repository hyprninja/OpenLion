"""What OpenLion says of a disc image before it will build from it (carin_disc.py)."""
import contextlib
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import carin, carin_disc, carin_signature  # noqa: E402
import test_carin  # noqa: E402
import test_carin_image  # noqa: E402
import test_carin_poi  # noqa: E402
import test_carin_signature  # noqa: E402

V2004 = b"CD-ID  11175\rDB-CA-REL  27\rBSW-CA-REL 10\r\n"


def signed_disc(db=None, about=V2004):
    """A made-up disc that says it is VDO's 2004 one, signed with the tests' own key."""
    files = [(b"BIBLIOGR", about), (b"TPD3.DIC", b"\xffwords\0"), (b"A.PSC", b"program"),
             (b"carindb", db or test_carin_signature.map_db())]
    unsigned = test_carin.iso_with([*files, (b"DAYTON", bytes(42))])
    return test_carin.iso_with([*files, (b"DAYTON", test_carin_signature.sign(carin_signature.signed_message(unsigned)))])


class SignedByUs(test_carin_image.Folder):
    """With the tests' own key in the place of VDO's, and the made-up disc in the place of the 2004 one."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(carin_signature, "PUBLIC_KEY", test_carin_signature.KEY),
                      mock.patch.dict(carin_disc.KNOWN_DISCS, {11175: carin_disc.fingerprint(signed_disc())})):
            patch.start()
            self.addCleanup(patch.stop)


class Check(SignedByUs):
    def reason(self, img, name="NAV_DB.iso"):
        with self.assertRaises(carin_disc.NotUsable) as refused:
            carin_disc.look(self.file(name, img))
        self.assertTrue(str(refused.exception))
        return refused.exception.reason

    def test_a_genuine_disc(self):
        img = signed_disc()
        disc = carin_disc.look(self.file("NAV_DB.iso", img))
        self.assertEqual((disc.edition.disc_id, disc.edition.name, disc.img), (11175, "original (2004)", img))

    def test_a_raw_image_is_the_same_disc(self):
        disc = carin_disc.look(self.file("NAV_DB.BIN", test_carin_image.raw_image(signed_disc())))
        self.assertEqual(disc.img, signed_disc())

    def test_files_that_are_no_map_disc(self):
        self.assertEqual(self.reason(b"holiday snaps" * 9000), carin_disc.NOT_A_MAP_DISC)
        self.assertEqual(self.reason(test_carin.iso_with([(b"SONGS", b"la la")])), carin_disc.NOT_A_MAP_DISC)

    def test_a_year_we_have_never_seen(self):
        for about in (b"CD-ID  999\rDB-CA-REL  27\rBSW-CA-REL 10\r", b"CD-ID  11175\rDB-CA-REL  36\rBSW-CA-REL 10\r"):
            self.assertEqual(self.reason(signed_disc(about=about)), carin_disc.UNKNOWN_YEAR)

    def test_an_unknown_year_is_told_before_its_map_is_read(self):
        with mock.patch.object(carin, "units", side_effect=AssertionError("read the map")):
            self.assertEqual(self.reason(test_carin.iso_with([(b"BIBLIOGR", b"CD-ID  9\rDB-CA-REL  40\rBSW-CA-REL 1\r"),
                                                              (b"carindb", b"another layout" * 100)])), carin_disc.UNKNOWN_YEAR)

    def test_a_disc_openlion_made(self):
        ours = test_carin_signature.map_db()
        place = test_carin.unit(len(ours), 0x10, b"\0" * 8 + test_carin_poi.carin_poi.HQ[3]["name"].lower().encode() + b"\0")
        self.assertEqual(self.reason(signed_disc(ours + place)), carin_disc.OURS)

    def test_damaged_copies(self):
        img = signed_disc()
        db = test_carin_signature.map_db()
        cut = bytearray(img)
        struct.pack_into("<I", cut, 16 * 2048 + 80, len(img) // 2048 + 1)
        for what, bad in (("signed block", test_carin_signature.changed(img, b"licence")), ("no longer VDO's", signed_disc(db + bytes(2048))),
                          ("cut short", bytes(cut)), ("no signature", test_carin.iso_with([(b"BIBLIOGR", V2004), (b"TPD3.DIC", b"x"), (b"carindb", db)])),
                          ("doesn't say what it is", test_carin.iso_with([(b"carindb", db)]))):
            with self.subTest(what):
                self.assertEqual(self.reason(bad), carin_disc.DAMAGED)

    def test_a_scratch_anywhere(self):
        """Most of a map has no check of its own; the software update beside it and the disc's own lists of files none at all."""
        img = signed_disc()
        end = max(f.lba * carin.SECTOR + f.size for f in carin.iso_files(img))
        for at in [*range(0, end, 61), end - 1]:
            bad = bytearray(img)
            bad[at] ^= 1
            self.assertIn(self.reason(bytes(bad)), (carin_disc.DAMAGED, carin_disc.UNKNOWN_YEAR, carin_disc.NOT_A_MAP_DISC), at)

    def test_the_blank_end_of_a_disc_can_be_any_length(self):
        img = signed_disc()
        self.assertEqual(carin_disc.look(self.file("NAV_DB.iso", img + bytes(150 * 2048))).edition.disc_id, 11175)

    def test_a_report_says_whether_the_signature_fits(self):
        """It does on another version of a disc, if VDO made any, and that's how we'd find out."""
        for img, said in ((signed_disc(test_carin_signature.map_db() + bytes(2048)), "The signature fits"),
                          (test_carin_signature.changed(signed_disc(), b"licence"), "The signature does not fit")):
            with self.assertRaises(carin_disc.NotUsable) as refused:
                carin_disc.look(self.file("NAV_DB.iso", img))
            self.assertIn(said, refused.exception.detail)

    def test_garbage_is_never_a_crash(self):
        """A crash would be shown as OpenLion's fault, not the disc's."""
        img = signed_disc()
        for at in range(16 * 2048, len(img), 97):
            bad = bytearray(img)
            bad[at:at + 40] = b"\xa5" * 40
            try:
                carin_disc.look(self.file("NAV_DB.iso", bytes(bad)))
            except carin_disc.NotUsable:
                pass


class Command(SignedByUs):
    def run_it(self, img, *options):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = carin_disc.main([self.file("NAV_DB.iso", img), "--json", *options])
        return code, json.loads(said.getvalue().splitlines()[-1])

    def test_what_the_app_is_told(self):
        img = signed_disc()
        code, said = self.run_it(img)
        self.assertEqual((code, said["event"], said["ok"], said["name"], said["disc_id"], said["map_release"], said["sha256"]),
                         (0, "result", True, "original (2004)", 11175, 27, hashlib.sha256(img).hexdigest()))
        code, said = self.run_it(b"holiday snaps" * 9000)
        self.assertEqual((code, said["ok"], said["reason"]), (1, False, carin_disc.NOT_A_MAP_DISC))
        self.assertTrue(said["error"])

    def test_an_unknown_year_says_which(self):
        _code, said = self.run_it(signed_disc(about=b"CD-ID  999\rDB-CA-REL  27\rBSW-CA-REL 10\r"))
        self.assertEqual((said["reason"], said["disc_id"], said["map_release"]), (carin_disc.UNKNOWN_YEAR, 999, 27))

    def test_the_plain_iso_can_be_saved(self):
        saved = os.path.join(self.folder, "copy.iso")
        code, _said = self.run_it(test_carin_image.raw_image(signed_disc()), "--save", saved)
        with open(saved, "rb") as f:
            self.assertEqual((code, f.read()), (0, signed_disc()))
        self.assertEqual(sorted(os.listdir(self.folder)), ["NAV_DB.iso", "copy.iso"])

    def test_nothing_is_saved_of_a_bad_disc_or_over_another_file(self):
        saved = os.path.join(self.folder, "copy.iso")
        self.assertEqual(self.run_it(test_carin_signature.changed(signed_disc(), b"licence"), "--save", saved)[0], 1)
        self.assertEqual(os.listdir(self.folder), ["NAV_DB.iso"])
        self.file("copy.iso", b"something of the owner's")
        code, said = self.run_it(signed_disc(), "--save", saved)
        self.assertEqual((code, said["ok"]), (1, False))
        with open(saved, "rb") as f:
            self.assertEqual(f.read(), b"something of the owner's")

    def test_a_copy_is_never_saved_over_the_image_it_comes_from(self):
        saved = os.path.join(self.folder, "copy.iso")
        image = self.file("copy.iso.partial", signed_disc())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(carin_disc.main([image, "--json", "--save", saved]), 1)
        with open(image, "rb") as f:
            self.assertEqual(f.read(), signed_disc())

    def test_what_went_wrong_in_plain_words(self):
        gone = FileNotFoundError(2, "No such file or directory", "/somewhere/a.iso")
        for trouble, said in ((MemoryError(), "ran out of memory"), (gone, "isn't there any more (a.iso)"),
                              (OSError(28, "No space left on device"), "disk is full"),
                              (PermissionError(13, "Permission denied", "/somewhere/a.iso"), "Check the disk"),
                              (KeyError("raw words"), "Please report this")):
            with self.subTest(said), mock.patch.object(carin_disc, "look", side_effect=trouble):
                code, result = self.run_it(signed_disc())
                self.assertEqual((code, result["ok"], result["reason"]), (1, False, "failed"))
                self.assertIn(said, result["error"])
                self.assertNotIn("somewhere", str(result))

    def test_no_home_folder_in_what_is_said(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                carin_disc.main([os.path.join(home, "gone.iso"), "--json"])
            self.assertNotIn(home, said.getvalue())
            self.assertFalse(json.loads(said.getvalue().splitlines()[-1])["ok"])


if __name__ == "__main__":
    unittest.main()

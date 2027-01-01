"""What OpenLion says of a disc image before it will build from it (carin_disc.py)."""
import contextlib
import dataclasses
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
from openlion import carin, carin_country, carin_disc, carin_layout, carin_poi, carin_signature  # noqa: E402
import test_carin  # noqa: E402
import test_carin_check  # noqa: E402
import test_carin_country  # noqa: E402
import test_carin_image  # noqa: E402
import test_carin_poi  # noqa: E402
import test_carin_signature  # noqa: E402

V2004 = b"CD-ID  11175\rDB-CA-REL  27\rBSW-CA-REL 10\r\n"
UNSEEN = b"CD-ID  17000\rDB-CA-REL  33\rBSW-CA-REL 11\r\n"
PAGE = carin.PAGE
ORDINARY = {carin_layout.LAYER: 24, carin_layout.PLACE: 20, carin_layout.COUNTRY: 44, carin_layout.SEARCH_HEADER: 40,
            carin_layout.STREET: 4, carin_layout.TRAFFIC_PLACE: 56, 0x03: 8, 0x17: 318}
KINDS = tuple(sorted(set(carin_poi.CATEGORY.values())))


def whole_map(sizes=ORDINARY, country=b"australia", place_table=0x0C, dead_ends=0, numbers_apart=False, kinds=KINDS,
              nationwide=carin_poi.AIRPORT, square=0x10000, suburbs_listed=False):
    """A small map that is complete enough to be followed: it says how it's laid out, a country leads to its places and a
    nationwide list, and the root to the kinds of place and a grid. dead_ends: entries of a street index that lead nowhere."""
    def words(at, *values, form="H"):
        return at, struct.pack(f">{len(values)}{form}", *values)

    def body(*parts, size=PAGE - 8):
        raw = bytearray(size)
        for at, content in parts:
            raw[at - 8:at - 8 + len(content)] = content
        return bytes(raw)
    # None: the one before it takes two pages
    tables = (0x12, 0x13, 0x00, None, 0x07, None, 0x0B, 0x05, 0x0A, 0x24, 0x27, 0x0D, 0x0C, 0x11, 0x10, 0x0F, 0x08, 0x15)
    at = {table: k * PAGE for k, table in enumerate(tables)}
    layout = dataclasses.replace(carin_layout.ORIGINAL, header=sizes[carin_layout.SEARCH_HEADER], country_size=sizes[carin_layout.COUNTRY])
    first = body(words(0x24, 0x40, 1), words(0x40, carin_layout.NUMBER_TABLE if numbers_apart else 0),
                 words(0x1A, 29), words(0x28, 0x50, len(sizes)), words(0x30, at[0x05] | 1, form="I"),
                 *(words(0x50 + 4 * k, *record) for k, record in enumerate(sizes.items())))
    record = test_carin_country.country_record(layout, (at[0x0D] | 1, 12, 1), [(nationwide, at[0x11] | 1, 12, 1)])
    record = record.replace(b"australia", country)
    blocks = {
        0x12: first, 0x13: b"second", 0x00: bytes(test_carin_check.tile()), 0x05: b"edition", 0x0B: b"index", 0x0A: record[8:],
        0x07: body(words(8, 0x180, len(kinds)), *(words(0x180 + 6 * k, kind) for k, kind in enumerate(kinds)),
                   words(0x14, 0, 0, 0x10000, 0x10000, form="i"),
                   words(0x10 + 12 * sizes[carin_layout.LAYER] + 8, 0x0100 if suburbs_listed else 0),
                   *(words(0x10 + sizes[carin_layout.LAYER] * k, at[0x08] | 1, form="I") for k in range(12)), size=2 * PAGE - 8),
        0x24: b"licence", 0x27: b"more",
        0x0D: body(words(12, at[place_table] | 1, form="I"), (16, b"a\1"), words(18, 0x40, 1)), 0x0C: b"\0",
        0x08: body(words(8, 16, 1), words(12, square, form="I")),
        0x11: body(words(12, at[0x10] | 1, form="I"), (16, b"a\1"), words(18, 0x40, 1)), 0x10: b"\0",
        0x0F: body(words(8, 12, dead_ends), *((12 + 12 * k, struct.pack(">IBBHH", 1, 65, 1, 0, 1)) for k in range(dead_ends))),
        0x15: b"countryside" * 600}
    return b"".join(test_carin.unit(at[table], table, content) for table, content in sorted(blocks.items(), key=lambda b: at[b[0]]))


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
        self.assertIsNone(disc.warning)

    def test_the_year_is_the_maps(self):
        img = bytearray(signed_disc())
        img[img.index(b"carindb") - 33 + 18] = 112          # the date in the directory: years since 1900
        self.assertEqual(carin_disc.year(img), 2012)

    def test_a_raw_image_is_the_same_disc(self):
        disc = carin_disc.look(self.file("NAV_DB.BIN", test_carin_image.raw_image(signed_disc())))
        self.assertEqual(disc.img, signed_disc())

    def test_files_that_are_no_map_disc(self):
        self.assertEqual(self.reason(b"holiday snaps" * 9000), carin_disc.NOT_A_MAP_DISC)
        self.assertEqual(self.reason(test_carin.iso_with([(b"SONGS", b"la la")])), carin_disc.NOT_A_MAP_DISC)

    def test_a_disc_openlion_made(self):
        ours = test_carin_signature.map_db()
        place = test_carin.unit(len(ours), 0x10, b"\0" * 8 + test_carin_poi.carin_poi.HQ[3]["name"].lower().encode() + b"\0")
        self.assertEqual(self.reason(signed_disc(ours + place)), carin_disc.OURS)

    def test_a_disc_openlion_made_before_it_marked_them(self):
        img = signed_disc(whole_map())
        with mock.patch.object(carin_disc, "OURS_WITHOUT_THE_MARK", {carin_disc.fingerprint(img)}):
            self.assertEqual(self.reason(img), carin_disc.OURS)

    def test_damaged_copies(self):
        img = signed_disc()
        db = test_carin_signature.map_db()
        cut = bytearray(img)
        struct.pack_into("<I", cut, 16 * 2048 + 80, len(img) // 2048 + 1)
        for what, bad in (("signed block", test_carin_signature.changed(img, b"licence")),
                          ("cut short", bytes(cut)), ("no signature", test_carin.iso_with([(b"BIBLIOGR", V2004), (b"TPD3.DIC", b"x"), (b"carindb", db)])),
                          ("doesn't say what it is", test_carin.iso_with([(b"carindb", db)]))):
            with self.subTest(what):
                self.assertEqual(self.reason(bad), carin_disc.DAMAGED)

    def test_a_scratch_anywhere(self):
        """Most of a map on a disc of 2004 has no check of its own; the software update beside it and the disc's own lists of
        files none at all. So what can't be found has to be warned of."""
        img = signed_disc(whole_map())
        with mock.patch.dict(carin_disc.KNOWN_DISCS, {11175: carin_disc.fingerprint(img)}):
            self.assertIsNone(carin_disc.look(self.file("NAV_DB.iso", img)).warning)
            for at in range(0, max(f.lba * carin.SECTOR + f.size for f in carin.iso_files(img)), 61):
                bad = bytearray(img)
                bad[at] ^= 1
                try:
                    self.assertIn("scratches", carin_disc.look(self.file("NAV_DB.iso", bytes(bad))).warning or "", at)
                except carin_disc.NotUsable:
                    pass

    def test_the_blank_end_of_a_disc_can_be_any_length(self):
        img = signed_disc()
        self.assertEqual(carin_disc.look(self.file("NAV_DB.iso", img + bytes(150 * 2048))).edition.disc_id, 11175)

    def test_garbage_is_never_a_crash(self):
        """A crash would be shown as OpenLion's fault, not the disc's."""
        square = struct.pack(">4HIHHI", 0x14, 1, 0x18, 1, 0x10000, 0x18, 0, 0)
        db = whole_map()
        grid = next(u for u in carin.units(db) if u.table == 0x08)
        db = bytearray(db + test_carin.unit(len(db), 0x09, square))
        struct.pack_into(">I", db, grid.off + 16, len(db) - PAGE | 1)
        img = signed_disc(bytes(db), UNSEEN)
        carin_disc.look(self.file("NAV_DB.iso", img))
        for at in range(16 * 2048, len(img), 97):
            self.try_it(img[:at] + b"\xa5" * 40 + img[at + 40:])
        for end in range(16 * 2048, 17 * 2048, 40):
            self.try_it(img[:end])
        for unit in carin.units(bytes(db)):                 # the signature doesn't cover these, so they are read further
            if unit.table not in carin_country.SIGNED_TABLES:
                start = img.index(db) + unit.off
                for at in range(start, start + 72, 4):
                    for word in (0, 0x101, 0xFFFFFFFF):
                        self.try_it(img[:at] + struct.pack(">I", word) + img[at + 4:])

    def try_it(self, img):
        try:
            carin_disc.look(self.file("NAV_DB.iso", img))
        except carin_disc.NotUsable:
            pass


class NewVersion(SignedByUs):
    """VDO put out many versions of the disc. One we haven't seen is used if the builder can follow it, with a warning."""

    def warning(self, db=None, about=UNSEEN):
        disc = carin_disc.look(self.file("NAV_DB.iso", signed_disc(db or whole_map(), about)))
        self.assertIn("hasn't seen this version", disc.warning)
        self.assertRegex(disc.warning, "raise an issue at https://github.com/hyprninja/OpenLion/issues and offer a copy of your disc")
        return disc.warning

    def refused(self, db):
        """-> (reason, detail for a report)"""
        with self.assertRaises(carin_disc.NotUsable) as refused:
            carin_disc.look(self.file("NAV_DB.iso", signed_disc(db, UNSEEN)))
        self.assertEqual(refused.exception.edition.disc_id, 17000)
        return refused.exception.reason, refused.exception.detail

    def test_another_number_or_another_map_under_a_number_we_know(self):
        for about in (UNSEEN, V2004, b"CD-ID  11175\rDB-CA-REL  28\rBSW-CA-REL 10\r"):
            with self.subTest(about):
                self.warning(about=about)

    def test_a_packed_map(self):
        """As on every disc since 2005."""
        self.assertIn("scratches", self.warning(test_carin.packed(whole_map())))

    def test_a_version_between_two_we_know(self):
        """Each record grew at some time of its own."""
        self.warning(whole_map({**ORDINARY, carin_layout.PLACE: 24, 0x17: 345}))
        self.warning(whole_map({**ORDINARY, carin_layout.COUNTRY: 56, carin_layout.SEARCH_HEADER: 48}))

    def test_records_of_a_size_the_builder_is_not_written_for(self):
        for sizes in ({**ORDINARY, carin_layout.PLACE: 28}, {**ORDINARY, 0x03: 12}):
            reason, detail = self.refused(whole_map(sizes))
            self.assertEqual(reason, carin_disc.UNKNOWN_LAYOUT)
            self.assertIn("sizes of records", detail)

    def test_a_map_without_a_record_the_builder_needs(self):
        db = bytearray(whole_map())
        at = db.index(struct.pack(">HH", carin_layout.SEARCH_HEADER, 40))
        db[at:at + 4] = struct.pack(">HH", 0x90, 40)
        self.assertEqual(self.refused(bytes(db))[0], carin_disc.UNKNOWN_LAYOUT)

    def test_house_numbers_in_a_table_the_search_has_no_room_to_name(self):
        self.warning(whole_map({**ORDINARY, carin_layout.SEARCH_HEADER: 48}, numbers_apart=True))
        self.assertEqual(self.refused(whole_map(numbers_apart=True))[0], carin_disc.UNKNOWN_LAYOUT)

    def test_a_disc_that_lists_suburbs_where_the_builder_has_no_room_to(self):
        roomy = {**ORDINARY, carin_layout.SEARCH_HEADER: 48, carin_layout.PLACE: 24, carin_layout.STREET: 6}
        self.warning(whole_map(roomy, suburbs_listed=True))
        for kind in (carin_layout.SEARCH_HEADER, carin_layout.PLACE, carin_layout.STREET):
            sizes = {**roomy, kind: ORDINARY[kind]}
            self.warning(whole_map(sizes))
            self.assertEqual(self.refused(whole_map(sizes, suburbs_listed=True))[0], carin_disc.UNKNOWN_LAYOUT)

    def test_which_discs_list_suburbs(self):
        for listed, release, expected in ((True, 29, True), (True, 28, False), (False, 29, False)):
            db = bytearray(whole_map(suburbs_listed=listed))
            struct.pack_into(">H", db, 0x1A, release)
            self.assertEqual(carin_layout.Layout.of(bytes(db)).suburbs_listed, expected)

    def test_kinds_of_place_the_builder_has_none_of(self):
        for changes in ({"kinds": KINDS[1:]}, {"kinds": ()}, {"nationwide": 0x36}):
            with self.subTest(changes):
                self.assertEqual(self.refused(whole_map(**changes))[0], carin_disc.UNKNOWN_LAYOUT)
        self.warning(whole_map(kinds=(*(kind for kind in KINDS if kind != 0x17), 0x1E)))     # cash machines go with banks

    def test_a_grid_the_builder_would_make_another_size(self):
        reason, detail = self.refused(whole_map(square=0x8000))
        self.assertEqual(reason, carin_disc.UNKNOWN_LAYOUT)
        self.assertIn("map layer 0", detail)

    def test_a_fault_in_what_a_new_map_keeps(self):
        """It would only be found in the finished disc, after the whole build."""
        db = whole_map()
        square = struct.pack(">4HIHHI", 0x14, 1, 0x18, 1, 0x10000, 0xFFF0, 0, 0)
        self.assertEqual(self.refused(db + test_carin.unit(len(db), 0x09, square))[0], carin_disc.DAMAGED)

    def test_a_block_that_a_new_map_would_leave_out(self):
        """The builder replaces the map from its place index to its background, and makes only the kinds of block it knows."""
        for table in (0x2D, 0x23):
            db = bytearray(whole_map())
            lists = next(u for u in carin.units(bytes(db)) if u.table == 0x0F)
            struct.pack_into(">H", db, lists.off + 4, table)
            reason, detail = self.refused(bytes(db))
            self.assertEqual(reason, carin_disc.UNKNOWN_LAYOUT)
            self.assertIn(f"table {table:#x}", detail)

    def test_a_map_with_no_background(self):
        db = bytearray(whole_map())
        root = next(u for u in carin.units(bytes(db)) if u.table == 0x07)
        for layer in range(5, 12):
            struct.pack_into(">I", db, root.off + 0x10 + 24 * layer, 0xFFFF00)
        self.assertEqual(self.refused(bytes(db))[0], carin_disc.UNKNOWN_LAYOUT)

    def test_a_map_that_does_not_lead_where_it_should(self):
        for db in (whole_map(country=b"austria\0\0"), whole_map(place_table=0x08)):
            self.assertEqual(self.refused(db)[0], carin_disc.UNKNOWN_LAYOUT)

    def test_a_signature_that_does_not_fit(self):
        bad = test_carin_signature.changed(signed_disc(whole_map(), UNSEEN), b"licence")
        with self.assertRaises(carin_disc.NotUsable) as refused:
            carin_disc.look(self.file("NAV_DB.iso", bad))
        self.assertEqual(refused.exception.reason, carin_disc.DAMAGED)

    def test_a_blank_where_a_scratch_was(self):
        db = bytearray(whole_map())
        at = -(-db.index(b"countryside") // carin.SECTOR) * carin.SECTOR
        db[at:at + carin.SECTOR] = bytes(carin.SECTOR)
        self.assertEqual(self.refused(bytes(db))[0], carin_disc.DAMAGED)
        self.warning(test_carin.packed(bytes(db)))          # its checksums are right, so VDO left it blank

    def test_vdos_own_maps_have_a_fault_or_two_and_a_scratched_one_many(self):
        self.warning(whole_map(dead_ends=2))
        self.assertEqual(self.refused(whole_map(dead_ends=30))[0], carin_disc.DAMAGED)

    def test_a_packed_block_that_will_not_unpack(self):
        db = whole_map()
        packed = bytearray(test_carin.unit(len(db), 0x04, bytes(range(256)) * 8, codec=carin.ZLIB))
        packed[60] ^= 0xFF
        self.assertEqual(self.refused(db + bytes(packed))[0], carin_disc.DAMAGED)

    def test_a_disc_whose_number_we_know_can_be_followed(self):
        """So if it can't be, the copy is damaged."""
        with self.assertRaises(carin_disc.NotUsable) as refused:
            carin_disc.look(self.file("NAV_DB.iso", signed_disc(whole_map(place_table=0x08), V2004)))
        self.assertEqual(refused.exception.reason, carin_disc.DAMAGED)

    def test_a_scratched_index_is_not_taken_for_a_new_layout(self):
        db = whole_map()
        index = next(u for u in carin.units(db) if u.table == 0x0D)
        packed = bytearray(test_carin.unit(index.off, 0x0D, db[index.off + 8:index.off + index.size], codec=carin.ZLIB))
        self.warning(db[:index.off] + packed + db[index.off + index.size:])
        packed[20] ^= 0xFF
        self.assertEqual(self.refused(db[:index.off] + packed + db[index.off + index.size:])[0], carin_disc.DAMAGED)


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

    def test_a_version_we_have_not_seen(self):
        code, said = self.run_it(signed_disc(whole_map(), UNSEEN))
        self.assertEqual((code, said["ok"], said["name"], said["disc_id"]), (0, True, "disc number 17000", 17000))
        self.assertTrue(said["warning"])
        self.assertIsNone(self.run_it(signed_disc())[1]["warning"])

    def test_a_layout_we_cannot_follow_says_which_disc(self):
        _code, said = self.run_it(signed_disc(whole_map({**ORDINARY, 0x03: 12}), UNSEEN))
        self.assertEqual((said["reason"], said["disc_id"], said["map_release"]), (carin_disc.UNKNOWN_LAYOUT, 17000, 33))
        self.assertIn("17000", said["error"])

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

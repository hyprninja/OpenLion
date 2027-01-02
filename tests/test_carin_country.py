"""The blocks the disc's signature covers stay VDO's, and the new map's lists are where they say (docs/vz/43)."""
import contextlib
import os
import struct
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from openlion import carin, carin_build as cb, carin_country, carin_iso, carin_kept, carin_layout, carin_poi, carin_search as cs  # noqa: E402
import test_carin  # noqa: E402

PAGE = carin.PAGE
AIRPORT, COURT = 0x34, 0x1A


def unit(at, pages, table, body=b""):
    return struct.pack(">IHH", at | pages, table, 0) + body.ljust(pages * PAGE - 8, b"\0")


def country_record(layout, places, lists, others=()):
    """As on a disc. places: (unit, offset, count); lists: [(kind, unit, offset, count)]; others: [(name, places, lists)]."""
    countries = [("australia", places, lists), *others]
    first = layout.header + 8 * len(countries)
    lists_at = first + layout.country_size * len(countries)
    every_list = [listed for *_country, listed_here in countries for listed in listed_here]
    names = lists_at + 12 * (len(every_list) + 1)
    raw = bytearray(names)
    struct.pack_into(">HHHH", raw, 8, layout.header, len(countries), first, len(countries))
    struct.pack_into(">HH", raw, 0x14, lists_at, len(every_list))
    for k, (kind, unit_id, offset, count) in enumerate(every_list):
        struct.pack_into(">IHHHH", raw, lists_at + 12 * k, unit_id, offset, count, kind, 0)
    for k, (name, where, listed) in enumerate(countries):
        record = first + layout.country_size * k
        struct.pack_into(">HHHH", raw, layout.header + 8 * k, len(raw), 0, 0, record)
        struct.pack_into(">IHH", raw, record, *where)
        struct.pack_into(">HH", raw, record + 0x18, lists_at, len(listed))
        lists_at += 12 * len(listed)
        raw += name.encode() + b"\0"
    return bytes(raw)


class Demands(unittest.TestCase):
    def test_what_the_2004_record_says(self):
        record = country_record(carin_layout.ORIGINAL, (0x1202, 12, 27), [(COURT, 0x1DB2812, 12, 1), (AIRPORT, 0x1DB2812, 24, 8)])
        demands = carin_country.Demands.of(carin_layout.ORIGINAL, record)
        self.assertEqual(demands.places, carin_country.Slice(0x1200, 2, 12, 27))
        self.assertEqual(demands.lists, ((COURT, carin_country.Slice(0x1DB2800, 18, 12, 1)),
                                         (AIRPORT, carin_country.Slice(0x1DB2800, 18, 24, 8))))

    def test_each_country_of_v19_has_its_own_lists(self):
        layout = carin_layout.ORIGINAL
        record = country_record(layout, (0x140A, 12, 27), [(COURT, 0x24F2E15, 12, 1)],
                                [("new zealand", (0x140A, 0x2508, 25), [(AIRPORT, 0x24F2E15, 24, 7)])])
        demands = carin_country.Demands.of(layout, record)
        self.assertEqual((demands.places.offset, [kind for kind, _where in demands.lists]), (12, [COURT]))
        (places, lists), = demands.others
        self.assertEqual(places, carin_country.Slice(0x1400, 10, 0x2508, 25))
        self.assertEqual(lists, ((AIRPORT, carin_country.Slice(0x24F2E00, 21, 24, 7)),))

    def test_a_disc_without_australia_is_refused(self):
        record = country_record(carin_layout.ORIGINAL, (0x140A, 12, 27), []).replace(b"australia", b"austria\0\0")
        with self.assertRaisesRegex(ValueError, "Australia"):
            carin_country.Demands.of(carin_layout.ORIGINAL, record)


class Signed(unittest.TestCase):
    """The disc's DAYTON file signs these blocks, so one changed byte is one too many."""

    def disc(self):
        # the first block leads to the edition; the same word of the root is something else, here the streets
        first, root = bytearray(0x40), bytearray(0x40)
        struct.pack_into(">I", first, carin_country.EDITION - 8, 5 * PAGE | 1)
        struct.pack_into(">I", root, carin_country.EDITION - 8, 4 * PAGE | 1)
        blocks = [(0x12, bytes(first)), (0x07, bytes(root)), (0x0B, b"index"), (0x0A, b"country"), (0x00, b"streets"),
                  (0x05, b"edition"), (0x05, b"filler"), (0x24, b"licence")]
        return b"".join(unit(k * PAGE, 1, table, body) for k, (table, body) in enumerate(blocks))

    def test_only_streets_and_filler_can_change(self):
        old = self.disc()
        changeable = set()
        for block in range(len(old) // PAGE):
            new = bytearray(old)
            new[block * PAGE + 100] ^= 1
            try:
                carin_country.check_signed(old, bytes(new))
            except RuntimeError as why:
                self.assertIn(f"{block * PAGE:#x}", str(why))
            else:
                changeable.add(block)
        self.assertEqual(changeable, {4, 6})

    def test_a_signed_block_missing_from_the_new_disc(self):
        old = self.disc()
        with self.assertRaisesRegex(RuntimeError, "0xe00"):
            carin_country.check_signed(old, old[:-PAGE])


    def test_every_file_but_the_map_stays(self):
        # disc 4 was given another number in BIBLIOGR, and refused
        db, files = test_carin.sample_db(), [(b"BIBLIOGR", b"CD-ID  11175\r"), (b"DAYTON", b"\0\x2a" + bytes(40))]
        old = test_carin.iso_with([*files, (b"carindb", db)])
        carin_country.check_files(old, carin_iso.replace_db(old, db + bytes(5 * carin.SECTOR)))
        for name, other in ((b"BIBLIOGR", b"CD-ID  30086\r"), (b"DAYTON", b"\0\x2a" + bytes(39) + b"x")):
            new = test_carin.iso_with([(n, other if n == name else b) for n, b in files] + [(b"carindb", db)])
            with self.assertRaisesRegex(RuntimeError, name.decode()):
                carin_country.check_files(old, new)


class FinishedDisc(unittest.TestCase):
    """The build gets its disc image from finished_disc and nowhere else, so nothing is written unless every check passes."""
    CHECKS = ("openlion.carin_country.check_signed", "openlion.carin_country.check_lists", "openlion.carin_kept.Kept.check",
              "openlion.carin_country.check_files")

    def finish(self, failing=None):
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(cb, "Factory"))
            for name in self.CHECKS:
                stack.enter_context(mock.patch(name, side_effect=RuntimeError(name) if name == failing else None))
            stack.enter_context(mock.patch.object(carin_iso, "replace_db", return_value=b"the disc"))
            unlink = stack.enter_context(mock.patch.object(cb, "unlink_traffic"))
            kept = carin_kept.Kept()
            disc = cb.finished_disc(b"", mock.Mock(), kept, b"")
            self.assertIs(unlink.call_args[0][2], kept.units)       # New Zealand's traffic places keep their street tiles
            return disc

    def test_each_check_can_stop_it(self):
        self.assertEqual(self.finish(), b"the disc")
        for name in self.CHECKS:
            with self.subTest(name), self.assertRaisesRegex(RuntimeError, name):
                self.finish(failing=name)


class Lists(unittest.TestCase):
    """Two first letters of the place index at 0x1000 and one list of airports at 0x1200, as the country record would say."""
    DEMANDS = carin_country.Demands(carin_country.Slice(0x1000, 1, 12, 2), ((AIRPORT, carin_country.Slice(0x1200, 1, 24, 1)),))

    def disc(self, places=((b"a", 1, 0x1400), (b"b", 0, 0x1000)), airports=((b"s", 1, 0x1600),), at=24, places_table=0x0D, pages=1):
        def index(entries, offset):
            raw = bytearray(PAGE)
            for k, (letter, leaf, target) in enumerate(entries):
                struct.pack_into(">IBBHH", raw, offset + 12 * k, target | 1, letter[0], leaf, 0x20, 1)
            return bytes(raw)
        raws = {0x1000: index(places, 12), 0x1200: index(airports, at)}
        by = {k: types.SimpleNamespace(table=t, pages=pages) for k, t in ((0x1000, places_table), (0x1200, 0x11), (0x1400, 0x0C), (0x1600, 0x10))}
        return types.SimpleNamespace(by=by, raw=lambda unit: raws[unit >> 8 << 8])

    def test_lists_where_the_signed_record_says(self):
        carin_country.check_lists(self.DEMANDS, self.disc())

    def test_a_list_anywhere_else_stops_the_build(self):
        a, b = (b"a", 1, 0x1400), (b"b", 0, 0x1000)
        for wrong in (dict(places=(a,)), dict(places=(b, a)), dict(places=(a, (b"b", 1, 0x1600))), dict(places_table=0x11), dict(pages=2), dict(at=12),
                      dict(airports=((b"s", 1, 0x1400),))):
            with self.subTest(wrong), self.assertRaisesRegex(RuntimeError, "country record"):
                carin_country.check_lists(self.DEMANDS, self.disc(**wrong))

    def test_the_other_countrys_lists_too(self):
        demands = carin_country.Demands(self.DEMANDS.places, (), ((carin_country.Slice(0x1000, 1, 120, 1), ()),))
        with self.assertRaisesRegex(RuntimeError, "country record"):
            carin_country.check_lists(demands, self.disc())


class PlaceIndex(unittest.TestCase):
    def rows(self, *names):
        return sorted((name, "state", None, None, 0) for name in names)

    def test_as_many_first_letters_as_the_record_says(self):
        rows = self.rows("albany", "albury", "bega", "bendigo", "xantippe", "yea", "yass")
        self.assertEqual(cs.first_letters(rows, 5), (rows, []))         # four letters and " *"
        kept, left_out = cs.first_letters(rows, 4)
        self.assertEqual((left_out, len(kept)), (["xantippe"], 6))

    def test_a_letter_short_takes_a_places_other_name(self):
        rows = self.rows("albany", "seventeen seventy")
        kept, left_out = cs.first_letters(rows, 4)
        self.assertEqual(([row[0] for row in kept], left_out), (["1770", "albany", "seventeen seventy"], []))
        self.assertEqual(kept[0][1:], kept[2][1:])
        with self.assertRaisesRegex(RuntimeError, "3 different letters"):
            cs.first_letters(rows, 9)

    def test_the_first_block_goes_where_the_record_says_and_the_rest_after(self):
        names = sorted(a + b + c for a in "abcdefghij" for b in "abcdefghij" for c in "abcdefgh" for _ in range(9))
        writer = cs.TrieWriter(0x0D, "t0d", (0x1200, 2), 100)
        top = writer.add(cs.make_trie(names, 0, len(names), max_leaf=10), lambda run: (("t0c", 0), run[0], run[1] - run[0]))
        self.assertEqual(top, (("t0d", 0), 12, 10))
        self.assertEqual((writer.units[0].pin, writer.units[0].force_zlib), ((0x1200, 2), True))
        self.assertLessEqual(len(writer.units[0].entries), 100)
        self.assertGreater(len(writer.units), 1)
        self.assertFalse(any(hasattr(u, "pin") for u in writer.units[1:]))
        # every name is still reached, through whichever block
        by_key = {u.key: u for u in writer.units}

        def reached(key, offset, count):
            for target, _letter, leaf, at, n in by_key[key].entries[(offset - 12) // 12:][:count]:
                yield from range(at, at + n) if leaf else reached(target, at, n)
        self.assertEqual(sorted(reached(*top)), list(range(len(names))))


class PinnedBlocks(unittest.TestCase):
    def build(self, body):
        db = unit(0, 1, 0x12) + unit(PAGE, 5, 0x00, b"\xee" * 5 * PAGE)[:5 * PAGE] + unit(6 * PAGE, 3, 0x14)
        factory = types.SimpleNamespace(db=db, by={u.off: u for u in carin.units(db)})
        us = [cb.Blob("pinned", 0x0D, lambda addr, h: h + body, 8 + len(body)), cb.Blob("other", 0, lambda addr, h: h + b"x" * 100, 108)]
        us[0].pin, us[0].force_zlib = (2 * PAGE, 2), True
        new, place = cb.assemble(factory, us, [(6 * PAGE, 9 * PAGE)], PAGE)
        return {u.off: u for u in carin.units(new)}, new, place

    def test_a_block_is_put_at_its_address_and_fills_its_pages(self):
        body = b"abc" * 1000                     # 6 pages plain, 1 zipped
        units, new, place = self.build(body)
        self.assertEqual((place["pinned"], units[2 * PAGE].pages), ((2 * PAGE, 2), 2))
        self.assertEqual(carin.decode(new, units[2 * PAGE])[8:].rstrip(b"\0"), body)
        self.assertNotIn(place["other"][0], range(2 * PAGE, 4 * PAGE))

    def test_nothing_of_the_old_disc_is_left_behind_a_block(self):
        units, new, _place = self.build(b"abc" * 1000)
        packed = units[2 * PAGE]
        self.assertEqual(new[packed.off + 8:packed.off + packed.size].rstrip(b"\0").count(b"\xee\xee"), 0)

    def test_a_block_too_big_for_its_place_stops_the_build(self):
        with self.assertRaisesRegex(RuntimeError, "its place on the disc has 2"):
            self.build(b"".join(struct.pack(">I", k * 2654435761 & 0xFFFFFFFF) for k in range(500)))


class NationwideLists(unittest.TestCase):
    def poi(self, name, kind=AIRPORT, terminal=0):
        return carin_poi.Poi(cat=kind, name=name, place="", state="victoria", terminal=terminal, x=1, y=1)

    def test_airports_on_the_letters_with_the_largest_terminals(self):
        pois = [self.poi("perth airport", terminal=50), self.poi("sydney airport", terminal=90), self.poi("port hedland airport", terminal=5),
                self.poi("moree aerodrome", terminal=3), self.poi("moorabbin airport")]
        listed = carin_poi.nationwide(pois, [(AIRPORT, 2)])
        self.assertEqual({p.name for p in listed[AIRPORT]}, {"perth airport", "sydney airport", "port hedland airport"})
        self.assertFalse(any(p is q for p in listed[AIRPORT] for q in pois))    # their own records: a list is one unbroken run

    def test_one_place_a_letter_of_the_other_kinds(self):
        pois = [self.poi(name, COURT) for name in ("bega court", "supreme court", "high court of australia", "ararat court")]
        self.assertEqual([p.name for p in carin_poi.nationwide(pois, [(COURT, 1)])[COURT]], ["high court of australia"])
        self.assertEqual([p.name for p in carin_poi.nationwide(pois, [(COURT, 2)])[COURT]], ["high court of australia", "ararat court"])

    def test_a_kind_no_place_of_ours_has_is_filled_with_fitting_places(self):
        """V19's signed country record speaks of lists of concert halls, cultural centres and natural attractions."""
        theatre, sight = 0x31, 0x14
        pois = [self.poi(name, theatre) for name in ("astor cinema", "wyndham cultural centre", "sydney opera house")] + \
               [self.poi(name, sight) for name in ("aarons lookout", "taronga zoo", "perth zoo")]
        listed = carin_poi.nationwide(pois, [(0x21, 1), (0x22, 1), (0x27, 2)])
        self.assertEqual({kind: [p.name for p in places] for kind, places in listed.items()},
                         {0x21: ["sydney opera house"], 0x22: ["wyndham cultural centre"], 0x27: ["perth zoo", "taronga zoo"]})
        self.assertEqual([p.name for p in carin_poi.nationwide(pois, [(0x27, 3)])[0x27]], ["perth zoo", "taronga zoo", "aarons lookout"])

    def test_every_kind_a_list_can_be_of_has_places_to_choose_from(self):
        """The kinds the signed records of VDO's 2004, V12, V14 and V19 discs have lists of."""
        for kind in (0x14, 0x1A, 0x21, 0x22, 0x23, 0x25, 0x27, 0x28, 0x2B, 0x33, 0x34, 0x35, 0x3C):
            self.assertIn(carin_poi.CHOSEN_FROM.get(kind, (kind, ""))[0], carin_poi.CATEGORY.values(), hex(kind))

    def test_too_few_letters_stops_the_build(self):
        with self.assertRaisesRegex(RuntimeError, "needs 2 first letters, and there are 1"):
            carin_poi.nationwide([self.poi("perth airport", terminal=5)], [(AIRPORT, 2)])


if __name__ == "__main__":
    unittest.main()

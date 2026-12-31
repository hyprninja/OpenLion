"""The whole disc build: what it refuses, what it leaves behind, and what the app is told (make_disc.py).

The made-up disc is signed with the tests' own key. The map itself and the reading of OpenStreetMap are stand-ins: they have
tests of their own, and whole discs are built before a release."""
import contextlib
import hashlib
import io
import json
import os
import sys
import unittest
import zipfile
from concurrent.futures.process import BrokenProcessPool
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import carin, carin_build, carin_check, carin_disc, carin_iso, carin_kept, make_disc, pipeline  # noqa: E402
import test_carin  # noqa: E402
import test_carin_disc  # noqa: E402
import test_carin_signature  # noqa: E402

READ_MAPS = make_disc._read_maps
REAL_FACTORY, REAL_PROBLEMS, REAL_KEPT = carin_build.Factory, carin_check.problems, carin_kept.Kept.of
CONTENTS = {"roads": 3, "house_numbers": 2, "places": 1}


def new_streets(db):
    """The map with other streets, longer than before."""
    out = bytearray(db)
    at = db.find(b"streets")
    if at >= 0:
        out[at:at + 7] = b"avenues"
    return bytes(out) + test_carin.unit(len(db), 0x00, b"more avenues")


class Build(test_carin_disc.SignedByUs):
    def setUp(self):
        super().setUp()
        self.stages, self.factory = [], test_carin_disc.signed_disc()
        self.work, self.out = os.path.join(self.folder, "work"), os.path.join(self.folder, "NAV_DB new.iso")
        self.image = self.file("NAV_DB.iso", self.factory)
        self.pbf, self.gnaf = self.file("australia.osm.pbf", b"roads" * 100), self.file("g-naf.zip", b"numbers" * 100)
        for target, name, stand_in in (
                (make_disc, "_in_own_process", lambda job, *args: job(*args)), (make_disc, "_read_maps", mock.Mock()),
                (carin_build, "Factory", lambda db: mock.Mock(db=db)), (carin_kept.Kept, "of", mock.Mock()),
                (carin_build, "new_map", self.new_map), (carin_check, "problems", mock.Mock(return_value={})),
                (carin_build, "finished_disc", lambda img, _factory, _kept, new: carin_iso.replace_db(img, new))):
            self.stand_in(target, name, stand_in)

    def stand_in(self, target, name, what):
        patch = mock.patch.object(target, name, what)
        patch.start()
        self.addCleanup(patch.stop)

    def new_map(self, factory, _sources, states=None, first=None, stage=None):
        for name in ("network", "streets", "numbers", "pois", "layout"):
            stage(name)
        self.first = first
        return carin_build.NewMap(new_streets(factory.db), CONTENTS)

    def build(self, *options):
        """-> (exit code, [events])"""
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = make_disc.main([self.pbf, self.image, self.work, self.out, "--json", *options])
        self.said = said.getvalue()
        return code, [json.loads(line) for line in self.said.splitlines() if line.startswith("{")]

    def refused(self, *options):
        """A build that has to fail, leaving nothing: what the app is told of it."""
        before = set(os.listdir(self.folder)) - {"work"}
        code, events = self.build(*options)
        self.assertEqual((code, events[-1]["event"], events[-1]["ok"]), (1, "result", False))
        self.assertTrue(events[-1]["error"])
        self.assertEqual(set(os.listdir(self.folder)) - {"work"}, before)
        with open(self.image, "rb") as f:
            self.assertEqual(f.read(), self.factory)
        return events[-1]


class Finished(Build):
    def test_a_new_disc(self):
        code, events = self.build("--addresses", self.gnaf)
        with open(self.out, "rb") as f:
            disc = f.read()
        self.assertEqual(carin.read_db(disc)[1], new_streets(test_carin_signature.map_db()))
        result = events[-1]
        self.assertEqual((code, result["ok"], result["bytes"], result["disc_id"], result["contents"], result["sha256"]),
                         (0, True, len(disc), 11175, CONTENTS, hashlib.sha256(disc).hexdigest()))
        self.assertNotIn(self.folder, self.said)
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(["NAV_DB.iso", "NAV_DB new.iso", "australia.osm.pbf", "g-naf.zip", "work"]))

    def test_the_factory_image_is_only_read(self):
        os.chmod(self.image, 0o444)
        self.assertEqual(self.build()[0], 0)
        with open(self.image, "rb") as f:
            self.assertEqual(f.read(), self.factory)
        os.chmod(self.image, 0o644)

    def test_progress_goes_through_the_stages_in_order(self):
        _code, events = self.build()
        self.assertEqual(events[0]["event"], "start")
        listed = [s["id"] for s in events[0]["stages"]]
        self.assertTrue(all(s["label"] and s["weight"] > 0 for s in events[0]["stages"]))
        self.assertEqual([e["stage"] for e in events if e["event"] == "stage"], listed)

    def test_streets_go_past_the_licence_only_on_the_discs_they_do_not_fit_on(self):
        self.build()
        self.assertEqual(self.first, make_disc.MELBOURNE)
        discs = [carin_disc.Disc(b"", carin.Edition(number, 34, 11), warning)
                 for number, warning in ((11175, None), (15210, None), (19408, None), (21373, None), (17000, "new"), (21373, "new"))]
        self.assertEqual([disc for disc in discs if not make_disc.streets_first(disc)], [discs[3]])

    def test_a_version_we_have_not_seen_is_built_with_its_warning(self):
        self.assertIsNone(self.build()[1][-1]["warning"])
        os.remove(self.out)
        self.factory = test_carin_disc.signed_disc(test_carin_disc.whole_map(), test_carin_disc.UNSEEN)
        self.image = self.file("NAV_DB.iso", self.factory)
        same = carin_build.NewMap(test_carin_disc.whole_map(), CONTENTS)
        with mock.patch.object(carin_build, "Factory", REAL_FACTORY), mock.patch.object(carin_check, "problems", REAL_PROBLEMS), \
             mock.patch.object(carin_kept.Kept, "of", REAL_KEPT), mock.patch.object(carin_build, "new_map", return_value=same):
            result = self.build()[1][-1]
        self.assertTrue(result["ok"], result)
        self.assertIn("nobody has tried it", result["warning"])

    def test_a_leftover_of_a_stopped_build_is_cleared(self):
        for trouble in (RuntimeError("this one fails too"), None):
            self.file("NAV_DB new.iso.partial", b"half a disc")
            with mock.patch.object(carin_build, "new_map", side_effect=trouble or self.new_map):
                self.assertEqual(self.build()[0], 1 if trouble else 0)
            self.assertNotIn("NAV_DB new.iso.partial", os.listdir(self.folder))

    def test_a_folder_in_any_language(self):
        folder = os.path.join(self.folder, "Käyttäjä 地図")
        os.mkdir(folder)
        self.out = os.path.join(folder, "Neue Karte.iso")
        self.assertEqual(self.build()[0], 0)
        self.assertEqual(os.listdir(folder), ["Neue Karte.iso"])


class RefusedBeforeBuilding(Build):
    """Nothing is read or built, so the owner hears of it at once."""

    def refused(self, *options):
        with mock.patch.object(carin_build, "new_map", side_effect=AssertionError("built")), \
             mock.patch.object(make_disc, "_read_maps", side_effect=AssertionError("read the downloads")):
            result = super().refused(*options)
        self.assertNotEqual(result["error_type"], "AssertionError")
        return result

    def other_disc(self, img):
        self.factory = img
        self.image = self.file("NAV_DB.iso", img)

    def test_discs_that_cannot_be_used(self):
        db = test_carin_signature.map_db()
        ours = db + test_carin.unit(len(db), 0x10, b"\0openlion hq\0")
        bigger = {**test_carin_disc.ORDINARY, 0x03: 12}
        for reason, img in ((carin_disc.UNKNOWN_LAYOUT, test_carin_disc.signed_disc(test_carin_disc.whole_map(bigger), test_carin_disc.UNSEEN)),
                            (carin_disc.OURS, test_carin_disc.signed_disc(ours)), (carin_disc.NOT_A_MAP_DISC, b"photos" * 9000),
                            (carin_disc.DAMAGED, test_carin_signature.changed(self.factory, b"licence"))):
            with self.subTest(reason):
                self.other_disc(img)
                self.assertEqual(self.refused()["reason"], reason)

    def test_an_image_is_never_written_over(self):
        self.file("NAV_DB new.iso", b"yesterday's good disc")
        self.assertIn("already exists", self.refused()["error"])
        with open(self.out, "rb") as f:
            self.assertEqual(f.read(), b"yesterday's good disc")

    def test_a_download_that_is_not_there(self):
        self.assertIn("G-NAF", self.refused("--addresses", os.path.join(self.folder, "gone.zip"))["error"])
        self.pbf = os.path.join(self.folder, "gone.pbf")
        self.assertIn("OpenStreetMap", self.refused()["error"])

    def test_a_folder_that_is_not_there(self):
        self.out = os.path.join(self.folder, "gone", "NAV_DB new.iso")
        self.assertIn("folder for the new disc", self.refused()["error"])

    def test_a_factory_image_that_is_not_there(self):
        self.image = os.path.join(self.folder, "gone.iso")
        code, events = self.build()
        self.assertEqual(code, 1)
        self.assertIn("Choose it again", events[-1]["error"])

    def test_a_factory_image_with_the_name_of_a_leftover(self):
        self.image = self.file("NAV_DB new.iso.partial", self.factory)
        self.assertIn("Choose another name", self.refused()["error"])

    def test_too_little_room_on_the_disk(self):
        with mock.patch.object(make_disc.shutil, "disk_usage", return_value=mock.Mock(free=50_000_000)):
            self.assertRegex(self.refused()["error"], r"needs about [\d.]+ GB free")


class FailedHalfway(Build):
    def test_every_step_that_can_fail(self):
        for target, name in ((make_disc, "_read_maps"), (carin_build, "new_map"), (carin_build, "finished_disc")):
            for trouble in (RuntimeError("no"), MemoryError(), BrokenProcessPool("gone"), OSError(28, "No space left on device", self.out)):
                with self.subTest(name, trouble=trouble), mock.patch.object(target, name, side_effect=trouble):
                    self.refused()

    def test_a_disk_that_fills_up_while_the_disc_is_written(self):
        real = open

        class Full:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.f.close()

            def write(self, content):
                self.f.write(content[:1000])
                raise OSError(28, "No space left on device")

        def almost_full(path, mode="r", *args, **kw):
            f = real(path, mode, *args, **kw)
            return Full(f) if str(path).endswith(".partial") and "w" in mode else f
        with mock.patch.object(carin_disc, "open", almost_full, create=True):
            self.assertIn("disk is full", self.refused()["error"])

    def test_a_disk_that_does_not_keep_what_is_written(self):
        with mock.patch.object(carin_disc, "_read_back", return_value=b"something else"):
            self.assertIn("read back", self.refused()["error"])

    def test_a_finished_disc_that_fails_a_check(self):
        right = carin_build.finished_disc
        spoiled = {"signature": b"licence", "number": b"CD-ID"}
        for what, part in spoiled.items():
            with self.subTest(what), mock.patch.object(carin_build, "finished_disc",
                                                       lambda *args, part=part: test_carin_signature.changed(right(*args), part)):
                self.assertEqual(self.refused()["stage"], "finish")
        with mock.patch.object(carin_check, "problems", return_value={"partner_tile_missing": 3}):
            self.assertIn("partner_tile_missing", self.refused()["detail"])

    def test_the_app_is_told_where_it_failed(self):
        def stops(_factory, _sources, states=None, first=None, stage=None):
            stage("network")
            stage("streets")
            raise RuntimeError("a tile is too big")
        with mock.patch.object(carin_build, "new_map", stops):
            result = self.refused()
        self.assertEqual((result["stage"], result["error_type"]), ("streets", "RuntimeError"))
        self.assertIn("a tile is too big", result["traceback"])

    def test_no_home_folder_in_what_is_said(self):
        with mock.patch.dict(os.environ, {"HOME": self.folder, "USERPROFILE": self.folder}):
            for trouble in (RuntimeError(f"can't read {self.folder}/work/x"), OSError(13, "Permission denied", self.folder + "/x")):
                with mock.patch.object(carin_build, "new_map", side_effect=trouble):
                    self.refused()
                self.assertNotIn(self.folder, self.said)

    def test_a_windows_home_folder_however_it_is_written(self):
        with mock.patch.object(make_disc.os.path, "expanduser", return_value="C:\\Users\\Jane Citizen"):
            for path in ("C:\\Users\\Jane Citizen\\x.pickle", repr("C:\\Users\\Jane Citizen\\x.pickle"), "C:/Users/Jane Citizen/x.pickle"):
                self.assertNotIn("Jane", make_disc._without_home(path))


    def test_a_killed_build_does_not_claim_to_know_its_stage(self):
        for trouble in (BrokenProcessPool("gone"), MemoryError()):
            with mock.patch.object(make_disc, "_in_own_process", side_effect=trouble):
                result = self.refused()
            self.assertIsNone(result["stage"])
            self.assertIn("ran out of memory", result["error"])


class ReadingGoesWrong(Build):
    def failed_read(self, trouble, of_gnaf=False):
        """What the app is told when the read of one download raises this."""
        def read(_job, jobs):
            for job in jobs:
                if (job[0] == pipeline.GNAF) == of_gnaf:
                    raise trouble
                yield job[0], "AU", 1.0, 1
        pool, plan = mock.MagicMock(), make_disc.resources.make_plan("low")
        pool.return_value.__enter__.return_value.map = read
        with mock.patch.object(make_disc.futures, "ProcessPoolExecutor", pool), \
             mock.patch.object(make_disc, "_read_maps", lambda *args: READ_MAPS(*args[:3], plan)):
            result = self.refused("--addresses", self.gnaf)
        self.assertEqual(result["stage"], "read")
        self.assertTrue(result["detail"])
        return result

    def test_a_damaged_download_is_named(self):
        for trouble, of_gnaf in ((RuntimeError("PBF error: unexpected EOF"), False),
                                 (RuntimeError("failed to uncompress data: data error"), False),
                                 (zipfile.BadZipFile("File is not a zip file"), True), (ValueError("x: no G-NAF ADDRESS_DETAIL tables"), True)):
            with self.subTest(trouble):
                bad = os.path.basename(self.gnaf if of_gnaf else self.pbf)
                self.assertEqual(self.failed_read(trouble, of_gnaf)["error"], f"{bad} can't be read. Download it again.")

    def test_a_good_download_is_not_blamed(self):
        for trouble, said in ((RuntimeError("Could not resize file: No space left"), "disk is full"),
                              (BrokenProcessPool("gone"), "ran out of memory"),
                              (MemoryError("std::bad_alloc"), "ran out of memory"), (ValueError("a fault of ours"), "Please report this")):
            with self.subTest(trouble):
                result = self.failed_read(trouble)
                self.assertIn(said, result["error"])
                self.assertTrue(result["traceback"])

    def test_a_state_there_is_none_of(self):
        with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            self.build("--states", "VIC,XYZ")
        self.assertIn("TAS", said.getvalue())


class OwnProcess(unittest.TestCase):
    """The map is built in a process of its own, so that its memory is handed back."""

    def test_what_it_returns_and_raises(self):
        self.assertEqual(make_disc._in_own_process(divmod, 17, 5), (3, 2))
        with self.assertRaises(ZeroDivisionError):
            make_disc._in_own_process(divmod, 1, 0)

    def test_a_process_that_is_killed(self):
        with self.assertRaises(BrokenProcessPool):
            make_disc._in_own_process(os._exit, 9)


class Reads(test_carin_disc.SignedByUs):
    def test_only_what_the_disc_needs_is_read_and_only_once(self):
        """The iQ build keeps the same files, so either build can use what the other has read."""
        plan = make_disc.resources.make_plan("low")
        asked = []

        class Pool:
            def __init__(self, **_kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def map(self, job, jobs):
                asked.extend(jobs)
                return iter([(name, code, 1.0, 1) for name, code, *_rest in jobs])
        with mock.patch.object(make_disc.futures, "ProcessPoolExecutor", Pool), contextlib.redirect_stdout(io.StringIO()), \
             mock.patch.object(make_disc, "_in_own_process", return_value=([], [])):
            both = make_disc._read_maps("australia.osm.pbf", "g-naf.zip", self.folder, plan)
            self.assertEqual({job[0] for job in asked}, {"roads6", "boundaries4", "pois3", "addr1", "gnaf1"})
            self.assertEqual({job[3] for job in asked}, {pipeline.AU_BBOX})
            for name in ("roads6", "boundaries4", "pois3", "addr1"):
                pipeline.save_cache(os.path.join(self.folder, f"{name}_AU.pickle"), name)
            asked.clear()
            osm_only = make_disc._read_maps("australia.osm.pbf", None, self.folder, plan)
        self.assertEqual(asked, [])
        self.assertEqual([len(sources.addresses) for sources in (both, osm_only)], [2, 1], "house numbers: OSM's, and G-NAF's if it's there")


if __name__ == "__main__":
    unittest.main()

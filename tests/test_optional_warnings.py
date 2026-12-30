"""Speed cameras, and school zones with level crossings, can each be left off the card."""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import alerts, gov_cameras, gov_nz, make_card, pipeline  # noqa: E402


class Placing(unittest.TestCase):
    """What the roads stage hands to the points of interest."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = tmp.name

    def left_from_an_earlier_build(self, name):
        path = os.path.join(self.out, name)
        pipeline.save_cache(path, [{"cat": "camera"}])
        return path

    def test_cameras_left_off_replace_an_earlier_builds(self):
        path = self.left_from_an_earlier_build(pipeline.CAMERAS_FILE)
        pipeline._place_cameras(types.SimpleNamespace(out=self.out, speed_cameras=False), None)
        self.assertEqual(pipeline.load_cache(path), [])

    def test_road_alerts_left_off_replace_an_earlier_builds(self):
        path = self.left_from_an_earlier_build(pipeline.ALERTS_FILE)
        pipeline._place_alerts(types.SimpleNamespace(out=self.out, road_alerts=False), None)
        self.assertEqual(pipeline.load_cache(path), [])


class MapsWereBuilt(make_card.Failed):
    """Ends make_card.run where the slow map building would start."""


class Downloads(unittest.TestCase):
    """make_card only fetches the lists it will use, and tells the app only about those."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.factory = os.path.join(self.dir, "navigation")
        os.makedirs(os.path.join(self.factory, "db_aunz", "db"))
        self.extracts = []
        for code in ("AU", "NZ"):
            path = os.path.join(self.dir, code + ".osm.pbf")
            with open(path, "wb") as f:
                f.write(b"extract")
            self.extracts.append(f"{code}={path}")

    def run_make_card(self, **options):
        """-> (names of the lists fetched, the events printed, pipeline.run's options)."""
        fetched, printed = [], io.StringIO()

        def fetcher(name):
            return lambda *a, **kw: fetched.append(name) or {}
        with mock.patch.object(gov_cameras, "fetch", fetcher("cameras")), \
                mock.patch.object(alerts, "fetch", fetcher("alerts")), \
                mock.patch.object(gov_nz, "fetch", fetcher("linz")), \
                mock.patch.object(pipeline, "run", side_effect=MapsWereBuilt("stop")) as build, \
                contextlib.redirect_stdout(printed):
            code = make_card.run(self.extracts, self.factory, os.path.join(self.dir, "work"),
                                 os.path.join(self.dir, "new"), as_json=True,
                                 camera_dir=os.path.join(self.dir, "cameras"),
                                 gov_dir=os.path.join(self.dir, "gov"), **options)
        self.assertEqual(code, 1)
        events = [json.loads(line) for line in printed.getvalue().splitlines() if line.startswith("{")]
        return fetched, events, build.call_args.kwargs

    def test_everything_by_default(self):
        fetched, events, options = self.run_make_card()
        self.assertEqual(fetched, ["cameras", "alerts", "linz"])
        self.assertIn("cameras", [e["event"] for e in events])
        self.assertTrue(options["speed_cameras"] and options["road_alerts"])

    def test_without_speed_cameras(self):
        fetched, events, options = self.run_make_card(speed_cameras=False)
        self.assertEqual(fetched, ["alerts", "linz"])
        self.assertNotIn("cameras", [e["event"] for e in events])
        self.assertFalse(options["speed_cameras"])
        self.assertTrue(options["road_alerts"])

    def test_without_road_alerts_new_zealands_addresses_still_come(self):
        fetched, events, options = self.run_make_card(road_alerts=False)
        self.assertEqual(fetched, ["cameras", "linz"])
        sources = [s["id"] for e in events if e["event"] == "gov_data" for s in e["sources"]]
        self.assertEqual(sources, ["NZ_addresses", "NZ_suburbs"])
        self.assertFalse(options["road_alerts"])
        self.assertTrue(options["speed_cameras"])


if __name__ == "__main__":
    unittest.main()

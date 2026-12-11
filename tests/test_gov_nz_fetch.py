"""LINZ downloads (gov_nz.py): a layer streams in OBJECTID order with a bounded number of
pages in flight, a cut-short page fails, and failed queries back off before retrying.
No network: _get / urlopen are replaced.

  python -m unittest discover -s tests -p "test_*.py"
"""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import gov_nz  # noqa: E402


class FakeLayer:
    """A layer of n features with OBJECTIDs 1..n, served a page at a time."""

    def __init__(self, n, cut_page=None):
        self.n, self.cut_page = n, cut_page
        self.lock = threading.Lock()
        self.started = self.consumed = self.peak = 0

    def get(self, url, params):
        if "outStatistics" in params:
            return {"features": [{"attributes": {"lo": 1, "hi": self.n}}]}
        lo = int(params["where"].split("OBJECTID >= ")[1].split(" ")[0])
        hi = int(params["where"].split("OBJECTID < ")[1].rstrip(")"))
        with self.lock:
            self.started += 1
            self.peak = max(self.peak, self.started - self.consumed)
        d = {"features": [{"attributes": {"id": i}} for i in range(lo, hi)]}
        if self.cut_page is not None and lo == 1 + self.cut_page * gov_nz.PAGE:
            d["exceededTransferLimit"] = True
        return d


class All(unittest.TestCase):
    def run_layer(self, layer):
        with mock.patch.object(gov_nz, "_get", layer.get), mock.patch.object(gov_nz, "PAGE", 10):
            for f in gov_nz._all("u", ["id"]):
                if f["attributes"]["id"] % 10 == 0:     # last feature of a page
                    with layer.lock:
                        layer.consumed += 1
                yield f["attributes"]["id"]

    def test_streams_in_order_with_bounded_pages(self):
        layer = FakeLayer(1000)
        self.assertEqual(list(self.run_layer(layer)), list(range(1, 1001)))
        self.assertEqual(layer.started, 100)
        self.assertLessEqual(layer.peak, 2 * gov_nz.WORKERS + 1)

    def test_cut_short_page_fails(self):
        layer = FakeLayer(1000, cut_page=3)
        got = []
        with self.assertRaisesRegex(RuntimeError, "cut short"):
            for i in self.run_layer(layer):
                got.append(i)
        self.assertEqual(got, list(range(1, 31)))       # pages before the bad one, nothing after
        self.assertLess(layer.started, 100)


class Retry(unittest.TestCase):
    def test_backs_off_then_raises(self):
        waits = []
        with mock.patch.object(gov_nz.urllib.request, "urlopen", side_effect=OSError("down")), \
                mock.patch.object(gov_nz.time, "sleep", waits.append):
            with self.assertRaises(OSError):
                gov_nz._get("https://linz.example/layer", {})
        self.assertEqual(waits, [2, 4, 8])

    def test_recovers(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"features": []}'
        waits = []
        with mock.patch.object(gov_nz.urllib.request, "urlopen", side_effect=[OSError("busy"), ok]), \
                mock.patch.object(gov_nz.time, "sleep", waits.append):
            self.assertEqual(gov_nz._get("https://linz.example/layer", {}), {"features": []})
        self.assertEqual(waits, [2])


if __name__ == "__main__":
    unittest.main()

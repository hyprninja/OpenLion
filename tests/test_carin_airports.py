"""Airports with a code, and where their terminals stand (carin_airports.py)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import carin_airports  # noqa: E402

SQUARE = ((0, 0), (0, 20), (10, 20), (10, 0))


def extract(folder):
    """An OSM file with two terminals, one of two outlines, and things that aren't one."""
    nodes, ways = [], []

    def way(number, west, south, tags=""):
        ids = []
        for dx, dy in SQUARE:
            ids.append(len(nodes) + 1)
            nodes.append(f'<node id="{ids[-1]}" lon="{(west + dx) / 1e5:.5f}" lat="{(south + dy) / 1e5:.5f}"/>')
        refs = "".join(f'<nd ref="{i}"/>' for i in ids + ids[:1])
        ways.append(f'<way id="{number}">{refs}{tags}</way>')

    def tag(**tags):
        return "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags.items())

    way(10, 14500000, -3700000, tag(aeroway="terminal"))
    way(11, 14600000, -3800000)                                     # outlines of one terminal
    way(12, 14600100, -3800000)
    way(13, 14700000, -3900000, tag(aeroway="hangar"))
    way(14, 14700000, -3900000, tag(aeroway="aerodrome", iata="MEL", name="Melbourne Airport"))
    way(15, 14700000, -3900000, tag(aeroway="aerodrome", name="Farm Strip"))
    relations = [f'<relation id="20"><member type="way" ref="11" role="outer"/><member type="way" ref="12" role="outer"/>'
                 f'<member type="node" ref="1" role="label"/>{tag(type="multipolygon", aeroway="terminal")}</relation>',
                 f'<relation id="21">{tag(aeroway="aerodrome", iata="ZÜR", name="Zürich")}</relation>']
    path = os.path.join(folder, "town.osm")
    with open(path, "w", encoding="utf-8") as f:
        f.write('<osm version="0.6">' + "".join(nodes + ways + relations) + "</osm>")
    return path


class Airports(unittest.TestCase):
    def test_airports_and_terminals(self):
        with tempfile.TemporaryDirectory() as folder:
            names, terminals = carin_airports.read(extract(folder))
        self.assertEqual(names, {"melbourne airport", "zurich"})
        self.assertEqual(terminals, [(14500005, -3699990, 200), (14600055, -3799990, 110 * 20)])


if __name__ == "__main__":
    unittest.main()

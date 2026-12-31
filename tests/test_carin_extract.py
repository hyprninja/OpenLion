"""The tool that reads an OSM extract for the VY/VZ disc. Synthetic data only."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools", "carin_research")]
import extract_airports  # noqa: E402


def part(number, body):
    """A length-delimited protobuf field."""
    varint = extract_airports.varint_bytes
    return varint(number << 3 | 2) + varint(len(body)) + body


class Airports(unittest.TestCase):
    def test_the_outlines_of_a_terminal(self):
        varint = extract_airports.varint_bytes
        words = ["", "aeroway", "terminal", "hangar", "outer", "label"]

        def relation(number, kind, members):
            ids, last = b"", 0
            for i, _type in members:
                ids, last = ids + varint((i - last) * 2 if i >= last else (last - i) * 2 - 1), i
            return (varint(1 << 3) + varint(number) + part(2, bytes([1])) + part(3, bytes([words.index(kind)]))
                    + part(8, bytes([4] * len(members))) + part(9, ids) + part(10, bytes(t for _i, t in members)))
        rows = [relation(5, "terminal", [(900, 1), (77, 0), (300, 1)]), relation(6, "hangar", [(901, 1)])]
        block = part(1, b"".join(part(1, w.encode()) for w in words)) + part(2, b"".join(part(4, r) for r in rows))
        self.assertEqual(list(extract_airports.outlines(block)), [(5, [900, 300])])


if __name__ == "__main__":
    unittest.main()

"""Road lines, packed: a whole country has too many points to keep each as a Python tuple.

A point is two whole numbers. As a tuple in a list it takes about 120 bytes, here it takes 8. Reading a line gives
a new list of (x, y); changing that list changes nothing here, so a changed line has to be put back.
"""
import itertools
import struct


def pack(points):
    return struct.pack(f"={2 * len(points)}i", *itertools.chain.from_iterable(points)) if points else b""


def unpack(line):
    return list(struct.iter_unpack("=ii", line))


class Lines(list):
    """A list of lines."""

    def __init__(self, lines=()):
        super().__init__(map(pack, lines))

    def __getitem__(self, i):
        return unpack(super().__getitem__(i))

    def __setitem__(self, i, points):
        super().__setitem__(i, pack(points))

    def __iter__(self):
        return map(unpack, super().__iter__())

    def append(self, points):
        super().append(pack(points))


class LineOf(dict):
    """{key: line}."""

    def __getitem__(self, key):
        return unpack(super().__getitem__(key))

    def __setitem__(self, key, points):
        super().__setitem__(key, pack(points))

    def values(self):
        return map(unpack, super().values())

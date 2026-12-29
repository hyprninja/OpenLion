"""Major airports and airport terminals from an OSM extract, for carin_build --airports.

  python tools/carin_research/extract_airports.py EXTRACT.osm.pbf airports.pickle

Writes (names, terminals): the names of the airports with an airport code, as carin_poi
spells them, and each terminal building as (longitude, latitude, size), 1e-5 degrees.
"""
import collections
import pickle
import sys

from extract_ferries import RELATION, WAY, blocks, packed, running, tagged, ways_and_nodes
from openlion import carin_net

WAY_MEMBER = 1


def is_terminal(tags):
    return tags.get("aeroway") == "terminal"


def outlines(block):
    """Terminals mapped as several outlines: [(relation id, its way ids)]."""
    for relation, tags in tagged(block, {RELATION}):
        if is_terminal(tags):
            yield relation[1], [i for i, kind in zip(running(packed(relation[9])), packed(relation[10])) if kind == WAY_MEMBER]


def holds(block, ways):
    """Whether the block has one of these ways: a look for its id as the file writes it."""
    return any(b"\x08" + varint_bytes(way) in block for way in ways)


def varint_bytes(number):
    out = bytearray()
    while number > 0x7F:
        out.append(number & 0x7F | 0x80)
        number >>= 7
    return bytes(out + bytes([number]))


def main(extract, out):
    names = set()
    parts = {way: relation for block in blocks(extract) if b"aeroway" in block
             for relation, ways in outlines(block) for way in ways}

    def terminals(block):
        for _item, tags in tagged(block, {WAY, RELATION}):
            if tags.get("aeroway") == "aerodrome" and "iata" in tags and "name" in tags:
                names.add(carin_net.ascii_name(tags["name"]))
        for way, tags in tagged(block, {WAY}):                  # a building outline
            if is_terminal(tags) or way[1] in parts:
                yield parts.get(way[1], way[1]), tags, running(packed(way[8]))

    ways, places = ways_and_nodes(extract, lambda block: b"aeroway" in block or holds(block, parts), terminals)
    corners = collections.defaultdict(list)
    for building, _tags, ids in ways:
        corners[building] += [places[i] for i in ids if i in places]
    found = []
    for points in corners.values():
        xs, ys = zip(*points)
        found.append(((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2, (max(xs) - min(xs)) * (max(ys) - min(ys))))
    with open(out, "wb") as f:
        pickle.dump((names, found), f)
    print(len(names), "airports with a code;", len(found), "terminals")


if __name__ == "__main__":
    main(*sys.argv[1:])

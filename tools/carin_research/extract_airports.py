"""Major airports and airport terminals from an OSM extract, for carin_build --airports.

  python tools/carin_research/extract_airports.py EXTRACT.osm.pbf airports.pickle

Writes (names, terminals): the names of the airports with an airport code, as carin_poi
spells them, and each terminal building as (longitude, latitude, size), 1e-5 degrees.
Reads the PBF directly (standard library only) and opens just the blocks that mention an
airport, so it takes seconds, not the minutes a full read does.
"""
import bisect
import collections
import os
import pickle
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from openlion import carin_net  # noqa: E402

WAY, RELATION = 3, 4                                    # field numbers in a primitive group
WAY_MEMBER = 1


def fields(buf):
    """Protobuf message -> (field number, value) pairs; bytes for length-delimited ones."""
    pos = 0
    while pos < len(buf):
        key, pos = varint(buf, pos)
        kind = key & 7
        if kind == 0:
            value, pos = varint(buf, pos)
        elif kind == 2:
            size, pos = varint(buf, pos)
            value, pos = buf[pos:pos + size], pos + size
        else:
            size = {1: 8, 5: 4}[kind]
            value, pos = buf[pos:pos + size], pos + size
        yield key >> 3, value


def varint(buf, pos):
    value = shift = 0
    while True:
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7


def packed(buf):
    out, pos = [], 0
    while pos < len(buf):
        value, pos = varint(buf, pos)
        out.append(value)
    return out


def running(values):
    """Delta-coded signed integers -> the integers."""
    total, out = 0, []
    for v in values:
        total += (v >> 1) ^ -(v & 1)
        out.append(total)
    return out


def blocks(path):
    """The extract's unpacked data blocks."""
    with open(path, "rb") as f:
        while True:
            head = f.read(4)
            if not head:
                return
            header = dict(fields(f.read(struct.unpack(">I", head)[0])))
            blob = dict(fields(f.read(header[3])))
            if header[1] == b"OSMData":
                yield zlib.decompress(blob[3]) if 3 in blob else blob[1]


def groups(block):
    return [v for k, v in fields(block) if k == 2]


def strings(block):
    return [v.decode() for k, v in fields(next(v for k, v in fields(block) if k == 1)) if k == 1]


def tagged(block, kinds):
    """(fields, tags) of the block's ways and relations, whichever kinds are asked for."""
    words = strings(block)
    for group in groups(block):
        for kind, body in fields(group):
            if kind not in kinds:
                continue
            body = dict(fields(body))
            text = lambda f: [words[i] for i in packed(body.get(f, b""))]
            yield body, dict(zip(text(2), text(3)))


def dense_nodes(block):
    return [dict(fields(v)) for g in groups(block) for k, v in fields(g) if k == 2]


def first_id(dense):
    return running([varint(dense[1], 0)[0]])[0]


def ways_and_nodes(extract, relevant, find):
    """[what find(block) yields from the relevant blocks: (way id, tags, node ids)] and where
    those nodes are, {node id: (longitude, latitude)} in 1e-5 degrees. relevant(block) is a
    quick look at the raw bytes, so that few blocks have to be read in full."""
    ways, node_blocks = [], []
    for block in blocks(extract):
        dense = dense_nodes(block)
        if dense:
            node_blocks.append((first_id(dense[0]), zlib.compress(block, 1)))
        elif relevant(block):
            ways += find(block)
    wanted = sorted({i for _w, _t, ids in ways for i in ids})
    places = {}
    for k, (start, squeezed) in enumerate(node_blocks):
        end = node_blocks[k + 1][0] if k + 1 < len(node_blocks) else wanted[-1] + 1
        here = set(wanted[bisect.bisect_left(wanted, start):bisect.bisect_left(wanted, end)])
        if not here:
            continue
        for dense in dense_nodes(zlib.decompress(squeezed)):
            rows = zip(running(packed(dense[1])), running(packed(dense[8])), running(packed(dense[9])))
            for node, lat, lon in rows:             # units of 100 nanodegrees
                if node in here:
                    places[node] = (round(lon / 100), round(lat / 100))
    return ways, places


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

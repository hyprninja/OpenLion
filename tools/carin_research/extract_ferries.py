"""Car ferries from an OSM extract, as [(way id, tags, WayPoints)] for carin_build --ferries.

  python tools/carin_research/extract_ferries.py EXTRACT.osm.pbf ferries.pickle

Reads the PBF directly (standard library only) and opens just the blocks that mention a
ferry, so it takes seconds, not the minutes a full read does.
"""
import bisect
import os
import pickle
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from openlion.osm_import import WayPoints  # noqa: E402

CAR_KEYS = ("motorcar", "motor_vehicle", "vehicle")     # most specific first
CAR_YES = ("yes", "designated", "permissive", "destination")
KEEP = ("name", "ref", "oneway")
WAY, RELATION = 3, 4                                    # field numbers in a primitive group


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


def carries_cars(tags):
    return next((tags[k] in CAR_YES for k in CAR_KEYS if k in tags), False)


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


def ferry_ways(block):
    for way, tags in tagged(block, {WAY}):
        if tags.get("route") == "ferry" and carries_cars(tags):
            yield way[1], tags, running(packed(way[8]))


def dense_nodes(block):
    return [dict(fields(v)) for g in groups(block) for k, v in fields(g) if k == 2]


def first_id(dense):
    return running([varint(dense[1], 0)[0]])[0]


def ways_and_nodes(extract, relevant, find, choose=lambda ways: ways):
    """[what find(block) yields from the relevant blocks: (way id, tags, node ids)] and where
    those nodes are, {node id: (longitude, latitude)} in 1e-5 degrees. relevant(block) is a
    quick look at the raw bytes, so that few blocks have to be read in full; choose(ways)
    picks the ones to keep once all are found."""
    ways, node_blocks = [], []
    for block in blocks(extract):
        dense = dense_nodes(block)
        if dense:
            node_blocks.append((first_id(dense[0]), zlib.compress(block, 1)))
        elif relevant(block):
            ways += find(block)
    ways = choose(ways)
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


def main(extract, out):
    ways, places = ways_and_nodes(extract, lambda block: b"ferry" in block, ferry_ways)
    ferries = []
    for way, tags, ids in ways:
        ids = [i for i in ids if i in places]
        kept = {k: v for k, v in tags.items() if k in KEEP}
        kept["route"] = "ferry"
        ferries.append((way, kept, WayPoints(ids, [v for i in ids for v in places[i]])))
        (x0, y0), (x1, y1) = places[ids[0]], places[ids[-1]]
        print(way, kept.get("name", "(no name)"), len(ids), "points", x0 / 1e5, y0 / 1e5, "to", x1 / 1e5, y1 / 1e5)
    with open(out, "wb") as f:
        pickle.dump(ferries, f)
    print(len(ferries), "car ferries")


if __name__ == "__main__":
    main(*sys.argv[1:])

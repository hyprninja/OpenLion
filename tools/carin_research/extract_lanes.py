"""Car-park lanes and driveways that are the only way to or from a street, for carin_build
--lanes.

  python tools/carin_research/extract_lanes.py EXTRACT.osm.pbf roads2_AU.pickle lanes.pickle

An OpenLion build leaves such lanes out. A few hundred streets need them: the drop-off roads
of Melbourne Airport and many a freeway service centre are only joined to the rest of the
road network through a car park. Writes them as [(way id, tags, WayPoints)].
"""
import collections
import pickle
import sys

from extract_ferries import WAY, WayPoints, packed, running, tagged, ways_and_nodes
from openlion import osm_import

OPEN = {None, "yes", "customers", "permissive", "destination", "designated", "public"}
NETWORK = 3000              # junctions; a piece with fewer isn't a road network of its own
MAIN = ("trunk", "primary")


def left_out(block):
    """The lanes of a block that the public may use and an OpenLion build leaves out."""
    for way, tags in tagged(block, {WAY}):
        if (tags.get("highway") == "service" and not osm_import.way_ok(tags) and tags.get("access") in OPEN
                and tags.get("area") != "yes"):
            yield way[1], tags, running(packed(way[8]))


def split(ways, junctions):
    """(from, to, direction, way) for the stretches between junctions."""
    for way in ways:
        ids, direction, start = way[2], osm_import.oneway_dir(way[1]), way[2][0]
        for n in ids[1:]:
            if n in junctions or n == ids[-1]:
                yield start, n, direction, way
                start = n


def pieces(stretches):
    """{junction: a name for the connected piece it is in}."""
    parent = {}

    def find(n):
        parent.setdefault(n, n)
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n
    for a, b, _direction, _way in stretches:
        parent[find(a)] = find(b)
    return {n: find(n) for n in list(parent)}


def there_and_back(stretches):
    """Junctions that can be driven both to and from a road network's main roads."""
    piece = pieces(stretches)
    size = collections.Counter(piece.values())
    starts = {piece[a]: a for a, _b, _d, way in stretches if way[1]["highway"] in MAIN and size[piece[a]] >= NETWORK}
    out = None
    for forwards in (True, False):
        onward = collections.defaultdict(list)
        for a, b, direction, _way in stretches:
            if direction >= 0:
                onward[a if forwards else b].append(b if forwards else a)
            if direction <= 0:
                onward[b if forwards else a].append(a if forwards else b)
        reached, stack = set(starts.values()), list(starts.values())
        while stack:
            for n in onward[stack.pop()]:
                if n not in reached:
                    reached.add(n)
                    stack.append(n)
        out = reached if out is None else out & reached
    return out


def needed(lanes, roads):
    """The lanes that link a road nothing leads to (or from) with the rest of the network."""
    ways = [(way, tags, points.ids) for way, tags, points in roads if osm_import.way_ok(tags)]
    stretches = list(split(ways, osm_import.junction_nodes(roads)))
    joined = there_and_back(stretches)
    cut_off = {n for a, b, _d, _w in stretches for n in (a, b) if n not in joined}
    everywhere = collections.Counter(n for _way, _tags, ids in lanes for n in set(ids))
    corners = {n for n, count in everywhere.items() if count > 1} | joined | cut_off
    piece = pieces(split(lanes, corners))
    useful = {piece[n] for n in piece if n in joined} & {piece[n] for n in piece if n in cut_off}
    return [lane for lane in lanes if piece.get(lane[2][0]) in useful]


def main(extract, roads, out):
    with open(roads, "rb") as f:
        roads = pickle.load(f).ways
    ways, places = ways_and_nodes(extract, lambda block: b"service" in block, left_out, lambda lanes: needed(lanes, roads))
    lanes = []
    for way, tags, ids in ways:
        ids = [i for i in ids if i in places]
        kept = {"highway": "service", **{k: v for k, v in tags.items() if k == "oneway"}}
        lanes.append((way, kept, WayPoints(ids, [v for i in ids for v in places[i]])))
    with open(out, "wb") as f:
        pickle.dump(lanes, f)
    print(f"{len(lanes):,} lanes")


if __name__ == "__main__":
    main(*sys.argv[1:])

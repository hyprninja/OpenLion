"""Major airports and airport terminals from an OSM extract, for carin_build --airports.

  python tools/carin_research/extract_airports.py EXTRACT.osm.pbf airports.pickle

Writes (names, terminals): the names of the airports with an airport code, as carin_poi
spells them, and each terminal building as (longitude, latitude, size), 1e-5 degrees.
"""
import pickle
import sys

from extract_ferries import RELATION, WAY, packed, running, tagged, ways_and_nodes
from openlion import carin_net


def main(extract, out):
    names = set()

    def terminals(block):
        for _item, tags in tagged(block, {WAY, RELATION}):
            if tags.get("aeroway") == "aerodrome" and "iata" in tags and "name" in tags:
                names.add(carin_net.ascii_name(tags["name"]))
        for way, tags in tagged(block, {WAY}):                  # a building outline
            if tags.get("aeroway") == "terminal":
                yield way[1], tags, running(packed(way[8]))

    ways, places = ways_and_nodes(extract, b"aeroway", terminals)
    found = []
    for _way, _tags, ids in ways:
        xs, ys = zip(*(places[i] for i in ids if i in places))
        found.append(((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2, (max(xs) - min(xs)) * (max(ys) - min(ys))))
    with open(out, "wb") as f:
        pickle.dump((names, found), f)
    print(len(names), "airports with a code;", len(found), "terminals")


if __name__ == "__main__":
    main(*sys.argv[1:])

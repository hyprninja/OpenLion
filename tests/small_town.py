"""A made-up town for the tests: a grid of streets in two suburbs of one council in one state."""
import array

from openlion import osm_import, osm_names

WEST, SOUTH = 14496000, -3781000        # near Melbourne, degrees * 1e5
BLOCK = 200                             # about 200 m
STREETS = 9                             # each way; the west half is in Westville, the rest in Mount Martha
MIDDLE = WEST + BLOCK * (STREETS // 2) + BLOCK // 2
EDGE = 150                              # the suburbs reach this far past the last street


def corner(column, row):
    return WEST + BLOCK * column, SOUTH + BLOCK * row


def way(way_id, points, **tags):
    """points: [(node id, (x, y))]"""
    ids, xy = array.array("q"), array.array("i")
    for nid, (x, y) in points:
        ids.append(nid)
        xy.extend((x, y))
    return way_id, osm_import.compact_tags({"highway": "residential", **tags}), osm_import.WayPoints(ids, xy)


def graph(streets=STREETS):
    """The road graph: 'Avenue <column>' runs north, 'Road <row>' runs east (all one street in OSM)."""
    c = osm_import._Collector(None)
    node = lambda column, row: (1 + column * streets + row, corner(column, row))
    c.ways = [way(100 + i, [node(i, r) for r in range(streets)], name=f"Avenue {i}", maxspeed="50")
              for i in range(streets)]
    c.ways += [way(200 + r, [node(i, r) for i in range(streets)], name=f"Road {r}") for r in range(streets)]
    g, _, _ = osm_import.build_graph(c)
    return g


def box(x0, y0, x1, y1):
    return [([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], [])]


def areas():
    x0, y0 = WEST - EDGE, SOUTH - EDGE
    x1, y1 = corner(STREETS - 1, STREETS - 1)
    x1, y1 = x1 + EDGE, y1 + EDGE
    return [osm_names.Area(4, "Victoria", None, box(x0, y0, x1, y1), 1),
            osm_names.Area(6, "City of Town", None, box(x0, y0, x1, y1), 2),
            osm_names.Area(9, "Westville", "3999", box(x0, y0, MIDDLE, y1), 3),
            osm_names.Area(9, "Mount Martha", None, box(MIDDLE, y0, x1, y1), 4)]

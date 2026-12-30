"""Made-up road maps for the route planning tests: junctions on a grid, roads between them, and
a plain walk over the finished graph that shares no code with what it checks."""
import collections
import random

from openlion import osm_import, road_choice
from small_town import way

ORIGIN = (14496000, -3781000)       # near Melbourne, degrees * 1e5
STEP = 100                          # one grid step: 88 m east, 111 m north


def at(east, north):
    return ORIGIN[0] + STEP * east, ORIGIN[1] + STEP * north


def road(way_id, places, **tags):
    """places: [(steps east, steps north)]; two roads through the same place meet there."""
    return way(way_id, [(1 + (e + 5000) * 10000 + n + 5000, at(e, n)) for e, n in places], **tags)


def ferry(way_id, places, **tags):
    return road(way_id, places, highway=osm_import.FERRY, **tags)


def collected(ways=(), ferries=(), lanes=(), restrictions=()):
    c = osm_import._Collector(None)
    c.ways, c.ferries, c.lanes, c.restrictions = list(ways), list(ferries), list(lanes), list(restrictions)
    return c


def chosen(**roads):
    """The way ids road_choice leaves on the map."""
    return {wid for wid, _, _ in road_choice.finish(collected(**roads), own_network=3).ways}


def graph(ways, restrictions=()):
    return osm_import.build_graph(collected(ways, restrictions=restrictions))


def random_map(seed):
    """The graph of a 4 x 4 grid with gaps, one-way roads and turn bans, the same for the same seed."""
    pick = random.Random(seed)
    sides = [((x, y), (x + dx, y + dy)) for x in range(4) for y in range(4) for dx, dy in ((1, 0), (0, 1)) if x + dx < 4 and y + dy < 4]
    ways, roads_at = [], collections.defaultdict(list)
    for way_id, (a, b) in enumerate(sides):
        if pick.random() < 0.8:
            one_way = {"oneway": pick.choice(("yes", "-1"))} if pick.random() < 0.25 else {}
            kind = pick.choice(("motorway", "trunk", "primary", "tertiary", "residential"))
            ways.append(road(way_id, [(9 * a[0], 9 * a[1]), (9 * b[0], 9 * b[1])], highway=kind, name=f"Road {way_id}", **one_way))
            for n in ways[-1][2].ids:
                roads_at[n].append(way_id)
    bans = [(pick.choice(("no_left_turn", "only_straight_on", "no_u_turn")), pick.choice(roads), n, pick.choice(roads))
            for n, roads in roads_at.items() for _ in range(pick.choice((0, 1, 2)))]
    return graph(ways, bans)


def node(g, place):
    return g.node_xy.index(at(*place))


def segment(g, a, b):
    """The road piece between two places."""
    ends = {node(g, a), node(g, b)}
    return next(s for s in range(g.n_segs) if {g.seg_a[s], g.seg_b[s]} == ends)


def rank(g, si, a, b):
    return si[g.seg_info[segment(g, a, b)]] & 7


def drives_on(g, si, level, drive, backwards=False):
    """The drives a car can go on to from this one (or could have come from) on one road level,
    obeying one-way streets and turn bans. A drive is (road piece, the junction it leads to)."""
    s, n = drive
    start = g.seg_a[s] if g.seg_b[s] == n else g.seg_b[s]
    for t in g.node_arms[start if backwards else n]:
        first, last, via = (t, s, start) if backwards else (s, t, n)
        open_ways = si[g.seg_info[t]] >> 8 & 3
        end = via if backwards else g.seg_a[t] if g.seg_b[t] == n else g.seg_b[t]
        banned = (g.seg_restr[first] or (0, 0))[g.seg_b[first] == via] >> g.node_arms[via].index(last) & 1
        if si[g.seg_info[t]] & 7 >= level and open_ways >> (g.seg_a[t] == end) & 1 and not banned:
            yield t, end


def networks(g, si, level):
    """The road level's parts: sets of drives that all lead to one another, ferries included."""
    left = {(s, n) for s in range(g.n_segs) if si[g.seg_info[s]] & 7 >= level
            for n, way in ((g.seg_b[s], 8), (g.seg_a[s], 9)) if si[g.seg_info[s]] >> way & 1}
    out = []
    while left:
        parts = []
        for backwards in (False, True):
            seen = {min(left)}
            todo = list(seen)
            while todo:
                more = [d for d in drives_on(g, si, level, todo.pop(), backwards) if d not in seen]
                seen.update(more)
                todo += more
            parts.append(seen)
        out.append(parts[0] & parts[1])
        left -= out[-1]
    return out

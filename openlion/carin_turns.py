"""Banned turns ("no right turn") for a VY/VZ disc, from OSM turn restrictions.

The disc keeps them in section 10 of every road tile (doc 35). A record belongs to the road
a driver comes from and names the end they leave it by and the road they may not go on to.
The two roads usually meet; on 7,817 of the factory's 30,550 they are a few short roads apart
(a U-turn through the gap in a divided road), and the unit finds the way between them itself.
"""
import collections
import heapq

from . import carin_net as cn

LONGEST_GAP = 70        # metres between the two roads (factory: 69 m or less on 99%)
MOST_BETWEEN = 6        # roads between the two (factory: never more)


def via_nodes(restrictions):
    return {via for _only, _came, via, _to in restrictions if not isinstance(via, tuple)}


def resolve(net, restrictions):
    """OSM restrictions -> {(road, junction it is left by, banned road, junction that is
    entered by)}. restrictions: [(only, from way, via, to way)] from tools/carin_research/
    extract_restrictions.py, via being a node id or a tuple of way ids."""
    segs_of = collections.defaultdict(list)
    for s, way in enumerate(net.way):
        segs_of[way].append(s)
    at = collections.defaultdict(list)
    for s in range(net.n_segs):
        at[net.a[s]].append(s)
        at[net.b[s]].append(s)
    bans = set()
    for only, came_way, via, to_way in restrictions:
        came_roads, to_roads = segs_of.get(came_way, ()), segs_of.get(to_way, ())
        between = {s for way in via for s in segs_of.get(way, ())} if isinstance(via, tuple) else set()
        if isinstance(via, tuple):
            pair = _across(net, came_roads, between, to_roads)
        else:
            pair = _meeting(net, came_roads, net.osm_node.get(via), to_roads)
        if pair is None:
            continue
        came, left, target, entered = pair
        banned = [target]
        if only:
            banned = [s for s in at[entered] if s not in between | {came, target} and drivable_from(net, s, entered)]
        bans.update((came, left, s, entered) for s in banned)
    return bans


def drivable_from(net, s, n):
    """Whether road s can be entered at its junction n."""
    return net.cls[s] >> 4 & 3 in ((0, 1) if net.a[s] == n else (0, 2))


def drivable_to(net, s, n):
    return drivable_from(net, s, far_end(net, s, n))


def far_end(net, s, n):
    return net.b[s] if net.a[s] == n else net.a[s]


def _meeting(net, came_roads, n, to_roads):
    """The one road of each way that meets junction n and can be driven the right way."""
    came = [s for s in came_roads if n in (net.a[s], net.b[s]) and drivable_to(net, s, n)]
    to = [s for s in to_roads if n in (net.a[s], net.b[s]) and drivable_from(net, s, n)]
    if len(came) != 1 or len(to) != 1 or came == to:
        return None
    return came[0], n, to[0], n


def _across(net, came_roads, between, to_roads):
    """As _meeting, for two roads joined by the short roads `between`: the closest pair."""
    onward = collections.defaultdict(list)
    for s in between:
        for n in (net.a[s], net.b[s]):
            if drivable_from(net, s, n):
                onward[n].append(s)
    found = []
    for came in came_roads:
        for left in (net.a[came], net.b[came]):
            if left not in onward or not drivable_to(net, came, left):
                continue
            for entered, metres in _within_reach(net, left, onward).items():
                found += [(metres, came, left, to, entered) for to in to_roads
                          if to != came and to not in between and entered in (net.a[to], net.b[to]) and drivable_from(net, to, entered)]
    return min(found)[1:] if found else None


def _within_reach(net, start, onward):
    """{junction: metres} for the junctions the roads in `onward` lead to from start."""
    best, heap = {}, [(0, 0, start)]
    while heap:
        metres, roads, n = heapq.heappop(heap)
        if n in best:
            continue
        best[n] = metres
        for s in onward.get(n, ()) if roads < MOST_BETWEEN else ():
            total = metres + cn.line_metres(net.points(s))
            if total <= LONGEST_GAP:
                heapq.heappush(heap, (total, roads + 1, far_end(net, s, n)))
    del best[start]
    return best


def settle(net, bans, on_disc):
    """The bans the disc can carry: both roads on it, and never the last way on from a road or
    the last way into one (an OSM mistake, or the way on is over a lane that is left out)."""
    onward, inward = collections.defaultdict(set), collections.defaultdict(set)
    for s in on_disc:
        for n in (net.a[s], net.b[s]):
            if drivable_from(net, s, n):
                onward[n].add(s)
            if drivable_to(net, s, n):
                inward[n].add(s)
    kept = set()
    ways_on, ways_in = {}, {}           # what is left to a road, by the junction it is at
    for ban in sorted(bans):
        came, left, target, entered = ban
        if came not in on_disc or target not in on_disc:
            continue
        if left == entered:
            on = ways_on.setdefault((came, left), onward[left] - {came})
            into = ways_in.setdefault((target, left), inward[left] - {target})
            if on <= {target} or into <= {came}:
                continue
            on.discard(target)
            into.discard(came)
        kept.add(ban)
    return kept

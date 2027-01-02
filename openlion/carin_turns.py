"""Banned turns ("no right turn") for a VY/VZ disc, from OSM turn restrictions.

The disc keeps them in section 10 of every road tile (doc 35). A record belongs to the road
a driver comes from and names the end they leave it by and the road they may not go on to.
The two roads usually meet; on 7,817 of the factory's 30,550 they are a few short roads apart
(a U-turn through the gap in a divided road), and the unit finds the way between them itself:
from the road the driver comes from it looks along the roads that follow for as long as they
are marked as inside a junction, and refuses the route if it meets the banned one (doc 39).
"""
import collections
import heapq

from . import carin_net as cn

LONGEST_GAP = 70        # metres between the two roads (factory: 69 m or less on 99%)
MOST_BETWEEN = 6        # roads between the two (factory: never more)
SLIP_REACH = 100        # metres from the corner within which a slip lane leaves and joins
MOST_IN_SLIP = 3        # roads a slip lane is made of


def signs(bans):
    """turn_bans.read's bans [(kind, from way, via, to way)] as [(only, from way, via, to way)]: only is True for an
    "only this way" sign, False for a "not this way" one."""
    return [(kind.startswith("only_"), came, via, to) for kind, came, via, to in bans]


def via_nodes(restrictions):
    return {via for _only, _came, via, _to in restrictions if not isinstance(via, tuple)}


def resolve(net, restrictions):
    """OSM restrictions -> {(road, junction it is left by, banned road, junction that is
    entered by)}. restrictions: as signs() gives them, via being a node id or a tuple of way ids."""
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
    return {n: metres for n, (metres, _way) in _ways_within_reach(net, start, onward, LONGEST_GAP, MOST_BETWEEN).items()}


def _ways_within_reach(net, start, onward, farthest, most):
    """{junction: (metres, the roads there)}, for ways of at most so many metres and roads."""
    best, heap = {}, [(0, (), start)]
    while heap:
        metres, way, n = heapq.heappop(heap)
        if n in best:
            continue
        best[n] = metres, way
        for s in onward.get(n, ()) if len(way) < most else ():
            total = metres + cn.line_metres(net.points(s))
            if total <= farthest:
                heapq.heappush(heap, (total, (*way, s), far_end(net, s, n)))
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


def roads_out(net, roads):
    """{junction: the roads among these that can be driven away from it}."""
    out = collections.defaultdict(list)
    for s in roads:
        for n in (net.a[s], net.b[s]):
            if drivable_from(net, s, n):
                out[n].append(s)
    return out


def ways_round(net, ban, onward):
    """The ways a driver could be led to the banned road all the same, over roads marked as
    inside a junction. The unit refuses these as well as the turn itself."""
    came, left, target, _entered = ban
    todo = [(left, ())]
    while todo:
        n, way = todo.pop()
        for s in onward.get(n, ()):
            if s == target:
                if way:
                    yield way
            elif s != came and s not in way and net.junction[s] and len(way) < MOST_BETWEEN:
                todo.append((far_end(net, s, n), (*way, s)))


def mark_gaps(net, bans):
    """Mark the roads between the two of a ban as inside a junction, as 7,815 of the factory's
    7,817 are: the unit looks no further than the first road without a mark."""
    onward = roads_out(net, range(net.n_segs))
    for ban in sorted(bans):
        _came, left, target, entered = ban
        if left == entered or next(ways_round(net, ban, onward), None):
            continue
        others = {n: [s for s in onward[n] if s != target] for n in _around(net, left, onward)}
        _metres, way = _ways_within_reach(net, left, others, LONGEST_GAP, MOST_BETWEEN).get(entered, (0, ()))
        for s in way:
            if not net.junction[s]:
                net.put_inside_junction(s)


def for_disc(net, restrictions, log=lambda text: None):
    """The bans to build with, from OSM restrictions, and the gaps they reach across marked."""
    bans = resolve(net, restrictions)
    log(f"banned turns: {len(bans):,} from {len(restrictions):,} signs")
    mark_gaps(net, bans)
    bans = without_slip_lanes(net, bans)
    log(f"banned turns: {len(bans):,} without those a slip lane takes at a crossroads of divided roads")
    return bans


def without_slip_lanes(net, bans):
    """The bans, less those at a crossroads of divided roads where a slip lane takes the turn.
    With the ban, the unit would refuse to go round the middle and back to the same corner,
    which a zoomed-out level without the slip lane sends it to do. Of the factory's 703 such
    corners with a slip lane, 677 carry no ban; its other bans stay, slip lane or not."""
    streets = [s for s in range(net.n_segs) if net.group[s] < cn.LANE_GROUP]
    onward, back = roads_out(net, streets), collections.defaultdict(list)
    for s in streets:
        for n in (net.a[s], net.b[s]):
            if drivable_to(net, s, n):
                back[n].append(s)
    return {ban for ban in bans if ban[1] != ban[3] or not next(ways_round(net, ban, onward), None)
            or not _has_slip_lane(net, ban, onward, back)}


def _has_slip_lane(net, ban, onward, back):
    """Whether a way from the one road to the other cuts the corner."""
    came, corner, target, _entered = ban
    at_corner = {*onward[corner], *back[corner]}
    before = _from_corner(net, came, corner, at_corner, back)
    after = _from_corner(net, target, corner, at_corner, onward)
    for leaves, metres in before.items():
        around = _around(net, leaves, onward, MOST_IN_SLIP)
        lanes = {n: [s for s in onward[n] if s not in at_corner] for n in around}
        ways = _ways_within_reach(net, leaves, lanes, metres + max(after.values()), MOST_IN_SLIP)
        if any(joins in after and length <= metres + after[joins] for joins, (length, _way) in ways.items()):
            return True
    return False


def _from_corner(net, road, corner, at_corner, links):
    """{junction: metres from the corner} along a road and on, within SLIP_REACH."""
    end, metres = far_end(net, road, corner), cn.line_metres(net.points(road))
    around = _around(net, end, links)
    others = {n: [s for s in links[n] if s not in at_corner] for n in around}
    ways = _ways_within_reach(net, end, others, SLIP_REACH - metres, MOST_BETWEEN)
    return {end: metres, **{n: metres + further for n, (further, _way) in ways.items()}}


def _around(net, start, links, most=MOST_BETWEEN):
    """The junctions within so many roads of one."""
    seen, edge = {start}, {start}
    for _ in range(most):
        edge = {far_end(net, s, n) for n in edge for s in links.get(n, ())} - seen
        seen |= edge
    return seen


def reaches(net, links, start, end):
    """Whether one junction is the other, or a few roads from it."""
    return start == end or end in _around(net, start, links)


def show_on_levels(net, bans):
    """Put a banned road on every zoomed-out level that has a way round to it. A level without
    it can't show the ban, and sends the driver a way the street level then refuses: the unit
    searches on and on for another (Melbourne to Geelong, doc 39)."""
    onward = roads_out(net, (s for s in range(net.n_segs) if net.group[s] < cn.LANE_GROUP))
    todo, raised = sorted(bans), 0
    bans_of = collections.defaultdict(list)
    for ban in todo:
        bans_of[ban[0]].append(ban)
    while todo:
        ban = todo.pop()
        came, _left, target, _entered = ban
        firsts = [net.group[way[0]] for way in ways_round(net, ban, onward)]
        level = max(net.group[came], min(firsts)) if firsts else net.group[target]
        if level < net.group[target]:
            net.group[target] = level
            raised += 1
            todo += bans_of[target]
    return raised

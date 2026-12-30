"""The marks on road pieces that turn-by-turn guidance reads, worked out from the finished road graph.

What the factory cards mark, measured on the MY12 and MY17 ones (docs/47_guidance_and_places.md):
the short pieces inside a junction, so that crossing a divided road is one junction and not two; ramps, which
are motorway ones only; roads in a town. Tunnels and long bridges on main roads come from OpenStreetMap's
own tags. No two roads leave a factory junction at the same angle, so none do here.
"""
import collections
import itertools

from . import osm_import
from .graph import Shape
from .mapfile import seginfo_fields

BRIDGE, ROUNDABOUT, TUNNEL, INSIDE_JUNCTION = 1, 2, 3, 5        # landmark, as the unit's own map software names them
MOTORWAY, CONNECTOR, RAMP, FERRY = 0, 5, 6, 9                   # class; a connector is a ramp from motorway to motorway
NO_ADDRESSES = {MOTORWAY, CONNECTOR, RAMP, FERRY}

# ---- tunnels and bridges -----------------------------------------------------

MAIN_ROADS = {"motorway", "trunk", "primary"}
NOT_TUNNELS = {"no", "building_passage", "covered", "culvert"}
LONG_BRIDGE_M = 200


def tunnel_or_bridge(tags, metres):
    """The mark of a way this long, or 0."""
    if tags["highway"].removesuffix("_link") not in MAIN_ROADS:
        return 0
    if tags.get("tunnel", "no") not in NOT_TUNNELS:
        return TUNNEL
    return BRIDGE if tags.get("bridge", "no") != "no" and metres >= LONG_BRIDGE_M else 0


# ---- the angles roads leave a junction at -------------------------------------

SHORT_STEP = 3          # about 3 m: a bend this near a junction only shows how the map rounds
MOST_MOVED = 8          # units: more choices than a junction has roads


def points_from(g, s, n):
    """A road piece's points after its end at junction n, up to its other end."""
    shape = list(g.seg_shape[s] or ())
    return shape + [g.node_xy[g.seg_b[s]]] if g.seg_a[s] == n else shape[::-1] + [g.node_xy[g.seg_a[s]]]


def first_point(g, s, n):
    """The point a road piece heads for from junction n."""
    shape = g.seg_shape[s]
    if g.seg_a[s] == n:
        return shape[0] if shape else g.node_xy[g.seg_b[s]]
    return shape[-1] if shape else g.node_xy[g.seg_a[s]]


def sort_arms(g, n):
    """Clockwise from north."""
    here = g.node_xy[n]
    g.node_arms[n].sort(key=lambda s: (osm_import.bearing(here, first_point(g, s, n)), s))


def part_same_angles(g, stats):
    """Makes every road leave a junction at an angle of its own, moving nothing by more than a few metres."""
    todo = [n for n in range(g.n_nodes) if _same_ways(g, n)]
    stats["junctions with two roads at one angle"] = len(todo)
    left = set()
    while todo:                             # comes to an end: every change leaves fewer than before
        n = todo.pop()
        pairs = _same_ways(g, n)
        changed = next(filter(None, (_part(g, n, s, t) for s, t in pairs)), ())
        todo += changed
        if pairs and not changed:
            left.add(n)
    stats["junctions still with two roads at one angle"] = sum(bool(_same_ways(g, n)) for n in left)


def _same_ways(g, n):
    """The pairs of neighbouring arms that leave in exactly the same direction."""
    arms = g.node_arms[n]
    if len(arms) < 2:
        return []
    ways = _ways(g, n)
    return [(arms[k - 1], arms[k]) for k in range(len(arms)) if _is_same(ways[k - 1], ways[k])]


def _ways(g, n):
    x, y = g.node_xy[n]
    return [(px - x, py - y) for px, py in (first_point(g, s, n) for s in g.node_arms[n])]


def _is_same(a, b):
    """Is there no telling these two steps from a junction apart? A step that stays there has no direction."""
    return not any(a) or not any(b) or a[0] * b[1] == a[1] * b[0] and a[0] * b[0] + a[1] * b[1] > 0


def _part(g, n, s, t):
    """Draws one or both of these roads differently near junction n -> the junctions at their ends, or none if
    nothing helps. A drawing has to leave fewer roads at one angle, counted at both ends: a road's only bend may
    be the first one from either."""
    ends = {end for r in (s, t) for end in (g.seg_a[r], g.seg_b[r])}

    def clashes():
        return sum(_is_same(a, b) for end in ends for a, b in itertools.combinations(_ways(g, end), 2))

    before, drawn = clashes(), {r: g.seg_shape[r] for r in (s, t)}
    for road_bends in _drawings(g, n, s, t):
        for r, bends in road_bends.items():
            _redraw(g, r, n, bends)
        if clashes() < before:
            for end in ends:
                sort_arms(g, end)
            return ends
        g.seg_shape[s], g.seg_shape[t] = drawn[s], drawn[t]
    return set()


def _drawings(g, n, s, t):
    """The ways to draw the two apart, best first, as {road: its bends from n}."""
    ahead = {r: _past_short_steps(g, r, n) for r in (s, t)}
    yield {r: points[:-1] for r, points in ahead.items()}
    here = g.node_xy[n]
    sides = {r: _side(here, points) for r, points in ahead.items()}
    roads = sorted((s, t), key=lambda r: -abs(sides[r]))
    for towards in (1, -1):                 # the side the road goes to later, then the other
        for metres in range(1, MOST_MOVED + 1):
            for r in roads:
                yield {r: _moved(here, ahead[r], metres * (towards if sides[r] >= 0 else -towards))}


def _past_short_steps(g, s, n):
    here, points = g.node_xy[n], points_from(g, s, n)
    return list(itertools.dropwhile(lambda p: max(abs(p[0] - here[0]), abs(p[1] - here[1])) <= SHORT_STEP, points[:-1])) + points[-1:]


def _moved(here, points, right):
    """The bends of a road through these points with the first one moved to the right; a straight road gets one halfway."""
    (x, y), (px, py) = here, points[0]
    if len(points) == 1:
        px, py = (x + px) // 2, (y + py) // 2
    if abs(px - x) > abs(py - y):
        py -= right if px > x else -right
    else:
        px += right if py > y else -right
    return [(px, py)] + points[1:-1]


def _side(here, points):
    """How far a road ends up to the right (+) or left (-) of the direction it starts in."""
    x, y = here
    dx, dy = points[0][0] - x, points[0][1] - y
    bends = ((py - y) * dx - (px - x) * dy for px, py in points)
    return -next((bend for bend in bends if bend), 0)


def _redraw(g, s, n, bends):
    line = [g.node_xy[g.seg_a[s]], *(bends if g.seg_a[s] == n else bends[::-1]), g.node_xy[g.seg_b[s]]]
    shape = osm_import.bends(line)
    g.seg_shape[s] = Shape(shape) if shape else None


# ---- junctions, turning lanes and ramps ---------------------------------------

# How often the MY17 factory card marks a piece found here, where it draws the junction alike: between the
# halves of a divided road 92% (few past 40 m), between those of a named side road that ends here 66% under
# 15 m but 31% under 25 m, between two driveways 20%, a lane cutting a corner 73%
BETWEEN_HALVES_M, SIDE_ROAD_HALVES_M = 40, 15
TURNING_LANE_M = 80
ACROSS, ONWARD, OPPOSITE = 25, 50, 140      # degrees: at least, at most, at least
CORNER = 45                         # the way round by the junction turns at least this much
CORNER_PIECES = 4


def _apart(a, b):
    """The angle between two bearings."""
    return abs((a - b + 180) % 360 - 180)


class _Roads:
    """The graph with what the rules ask about a road piece s at one of its ends n."""

    def __init__(self, g, si_records):
        self.g, self.arms = g, g.node_arms
        records = [seginfo_fields(v) for v in si_records]
        self.cls = bytearray(records[i]["class"] for i in g.seg_info)
        self.landmark = bytearray(records[i]["landmark"] for i in g.seg_info)
        self.open = bytearray(records[i]["drivable_lower"] | records[i]["drivable_upper"] << 1 for i in g.seg_info)

    def ends(self, s):
        return self.g.seg_a[s], self.g.seg_b[s]

    def far(self, s, n):
        a, b = self.ends(s)
        return b if a == n else a

    def one_way(self, s):
        return self.open[s] in (1, 2)

    def leaves(self, s, n):
        return bool(self.open[s] & (1 if self.g.seg_a[s] == n else 2))

    def arrives(self, s, n):
        return bool(self.open[s] & (2 if self.g.seg_a[s] == n else 1))

    def start(self, s):
        """Where a one-way piece starts."""
        return self.g.seg_a[s] if self.open[s] == 1 else self.g.seg_b[s]

    def out(self, s, n):
        """The bearing it leaves n at."""
        return osm_import.bearing(self.g.node_xy[n], first_point(self.g, s, n))

    def across(self, heading, s, n):
        return ACROSS < _apart(heading, self.out(s, n)) < 180 - ACROSS

    def one_way_past(self, s, n):
        """The headings of the one-way roads at n that aren't in line with s: [(road, heading)]."""
        found = ((t, (self.out(t, n) + (0 if self.leaves(t, n) else 180)) % 360) for t in self.arms[n] if t != s and self.one_way(t))
        return [(t, heading) for t, heading in found if self.across(heading, s, n)]

    def one_way_through(self, s, n):
        """The headings of the one-way roads that cross s at n."""
        past = self.one_way_past(s, n)
        return [heading for t, heading in past if self.arrives(t, n)
                and any(self.leaves(u, n) and _apart(onward, heading) < ONWARD for u, onward in past)]


def _between_halves(roads, s):
    """Is this the piece between the two halves of a divided road?"""
    metres = roads.g.seg_len[s] * osm_import.FT
    if metres >= BETWEEN_HALVES_M or any(len(roads.arms[n]) < 3 for n in roads.ends(s)):
        return False

    def opposite(headings_at):
        here, there = (headings_at(n) for n in roads.ends(s))
        return any(_apart(a, b) > OPPOSITE for a in here for b in there)

    def named_past(n):
        return [heading for t, heading in roads.one_way_past(s, n) if any(roads.g.seg_label[t])]

    return opposite(lambda n: roads.one_way_through(s, n)) or metres < SIDE_ROAD_HALVES_M and opposite(named_past)


def _cuts_a_corner(roads, s):
    """Does this lane save the turn at a junction close by?"""
    g, start = roads.g, roads.start(s)
    end, feet = roads.far(s, start), g.seg_len[s]
    if feet * osm_import.FT >= TURNING_LANE_M:
        return False
    longest = 3 * feet + 60 / osm_import.FT
    ways = [(start, 0, {s}, None, 0)]
    for _ in range(CORNER_PIECES + 1):
        onward = []
        for n, so_far, used, heading, turned in ways:
            for t in roads.arms[n]:
                total = so_far + g.seg_len[t]
                if t in used or total > longest:
                    continue
                turn = turned + (_apart(roads.out(t, n), heading) if heading is not None else 0)
                m = roads.far(t, n)
                if m != end:
                    onward.append((m, total, used | {t}, (roads.out(t, m) + 180) % 360, turn))
                elif turn > CORNER:
                    return True
        ways = onward
    return False


def _joins_motorways(roads, ramp):
    """Does this ramp come from motorways only, and lead to motorways only?"""
    for ahead in (True, False):
        start = roads.start(ramp)
        found, seen, todo = set(), {ramp}, [roads.far(ramp, start) if ahead else start]
        while todo:
            n = todo.pop()
            for t in roads.arms[n]:
                if t in seen or not (roads.leaves(t, n) if ahead else roads.arrives(t, n)):
                    continue
                seen.add(t)
                found.add(roads.cls[t])
                if roads.cls[t] == RAMP:
                    todo.append(roads.far(t, n))
        if found - {RAMP} != {MOTORWAY}:
            return False
    return True


# ---- towns -------------------------------------------------------------------

# Junctions in the square of about 1.5 km around a place that make it a town. Agrees with the factory's own
# mark on 87% (MY12) and 89% (MY17) of road pieces; going by speed limit and road type did on 67% and 71%.
TOWN_CELL, TOWN_JUNCTIONS = 500, 70


def _town_cells(g):
    junctions = collections.Counter((x // TOWN_CELL, y // TOWN_CELL) for (x, y), arms in zip(g.node_xy, g.node_arms) if len(arms) >= 3)
    around = collections.Counter()
    for (cx, cy), count in junctions.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                around[cx + dx, cy + dy] += count
    return {cell for cell, count in around.items() if count >= TOWN_JUNCTIONS}


def mark(g, si_records, links, stats):
    """Sets the junction, ramp and town marks of every road piece. links: the pieces OpenStreetMap has as
    some kind of link road."""
    roads, towns = _Roads(g, si_records), _town_cells(g)
    lanes = {s for s in links if roads.cls[s] != RAMP and roads.one_way(s) and not any(g.seg_label[s]) and _cuts_a_corner(roads, s)}
    connectors = {s for s in links if roads.cls[s] == RAMP and roads.one_way(s) and _joins_motorways(roads, s)}
    inside = {s for s in range(g.n_segs) if roads.landmark[s] != ROUNDABOUT and (s in lanes or _between_halves(roads, s))}
    number, changed = {v: i for i, v in enumerate(si_records)}, {}
    for s, record in enumerate(g.seg_info):
        (ax, ay), (bx, by) = (g.node_xy[n] for n in roads.ends(s))
        town = roads.cls[s] != FERRY and ((ax + bx) // 2 // TOWN_CELL, (ay + by) // 2 // TOWN_CELL) in towns
        key = record, town, s in inside, s in connectors
        if key not in changed:
            v = _marked(si_records[record], *key[1:])
            if v not in number:
                number[v] = len(si_records)
                si_records.append(v)
            changed[key] = number[v]
        g.seg_info[s] = changed[key]
    stats.update({"pieces inside a junction": len(inside), "turning lanes": len(lanes), "ramps between motorways": len(connectors)})


def _marked(record, town, in_junction, connector):
    fields = seginfo_fields(record)
    if town:
        fields["urban"] = fields["detailedcity"] = 1
    if in_junction:
        fields["landmark"] = INSIDE_JUNCTION
    if connector:
        fields["class"] = CONNECTOR
    return osm_import.pack_fields(fields)

"""Which roads go on the map, where that depends on the roads around them.

osm_import.way_ok() judges a road by its own tags. This is the rest, done once per country after
the read: car ferries that land on roads, car park lanes a street depends on, unnamed tracks
nothing leads to, and which tolls are road tolls (docs/45_route_planning.md).
"""
import array
import collections
import itertools

from . import connectivity, osm_import

FREIGHT = ("cargo", "freight")
CARS_ALLOWED = {"yes", "designated", "permissive", "destination"}
OWN_NETWORK = 300           # junctions; a road network this big stands on its own
TOLL_ROADS = {"motorway", "trunk", "primary"}


def is_car_ferry(tags):
    if tags.get("route") != "ferry" or any(word in tags.get("name", "").lower() for word in FREIGHT):
        return False
    return next((tags[k] for k in osm_import.CAR_ACCESS_TAGS if k in tags), None) in CARS_ALLOWED


def is_spare_lane(tags):
    """A car park lane or driveway open to the public, which goes in only if a street needs it."""
    return (tags.get("highway") == "service" and tags.get("area") != "yes" and not osm_import.way_ok(tags)
            and osm_import.car_access(tags) in osm_import.OPEN_ACCESS)


def finish(c, own_network=OWN_NETWORK):
    """Settle the ferries, lanes, unnamed roads and tolls of a read; c.ways is then the map's roads."""
    c.ways += _landed(c.ferries, c.ways)
    junctions = osm_import.junction_nodes(c.ways + c.lanes)
    needed = _needed(c.lanes, c.ways, junctions, own_network)
    c.ways += needed
    c.spare_lanes.update(way_id for way_id, _, _ in needed)
    c.ways = _without_loose_unnamed(c.ways, junctions)
    _forget_park_fees(c.ways)
    c.ferries, c.lanes = [], []
    return c


def _landed(ferries, ways):
    """The ferries with a road, or another such ferry, at both ends."""
    stops = {n for _, _, pts in ferries for n in (pts.ids[0], pts.ids[-1])}
    on_road = {n for _, _, pts in ways for n in stops.intersection(pts.ids)}
    while True:
        calls = collections.Counter(n for _, _, pts in ferries for n in set(pts.ids))
        landed = [f for f in ferries if all(n in on_road or calls[n] > 1 for n in (f[2].ids[0], f[2].ids[-1]))]
        if len(landed) == len(ferries):
            return ferries
        ferries = landed


def _needed(lanes, ways, junctions, own_network):
    """The lanes on the ways to and from streets that can't otherwise be both reached and left."""
    joined = _joined(ways, junctions, own_network)
    onward, back = collections.defaultdict(list), collections.defaultdict(list)     # junction -> [(next one, lane or None)]
    cut_off = set()
    for lane, (_, tags, pts) in itertools.chain(((None, way) for way in ways), enumerate(lanes)):
        stops = [n for n in pts.ids if n in junctions]
        if lane is None:
            if joined.issuperset(stops):
                continue
            if "name" in tags or tags["highway"] not in ("service", "track"):
                cut_off.update(n for n in stops if n not in joined)
        direction = osm_import.oneway_dir(tags)
        for a, b in zip(stops, stops[1:]):
            for start, end in ((a, b),) * (direction >= 0) + ((b, a),) * (direction <= 0):
                onward[start].append((end, lane))
                back[end].append((start, lane))
    there, home = _fewest_lanes(joined, onward), _fewest_lanes(joined, back)
    needed = set()
    for n in cut_off & there.keys() & home.keys():
        for came_by in (there, home):
            at = n
            while at not in joined:
                at, lane = came_by[at]
                needed.add(lane)
    return [lanes[i] for i in sorted(needed - {None})]


def _fewest_lanes(joined, links):
    """{junction: (junction before it, lane between them or None)} on the way from the network to
    each junction off it that takes the fewest lanes."""
    came_by, todo = {}, collections.deque()     # in order of lanes used: a road costs none
    for n in joined.intersection(links):
        for m, lane in links[n]:
            (todo.appendleft if lane is None else todo.append)((n, m, lane))
    while todo:
        n, m, lane = todo.popleft()
        if m in joined or m in came_by:
            continue
        came_by[m] = n, lane
        for other, lane in links.get(m, ()):
            (todo.appendleft if lane is None else todo.append)((m, other, lane))
    return came_by


def _joined(ways, junctions, own_network):
    """The junctions that can be driven to and from everywhere else on a road network of its own size."""
    number = {n: k for k, n in enumerate(junctions)}
    starts, ends = array.array("i"), array.array("i")
    for _, tags, pts in ways:
        stops = [number[n] for n in pts.ids if n in junctions]
        direction = osm_import.oneway_dir(tags)
        if direction >= 0:
            starts.extend(stops[:-1])
            ends.extend(stops[1:])
        if direction <= 0:
            starts.extend(stops[1:])
            ends.extend(stops[:-1])
    part, sizes = connectivity.round_trips(*connectivity.leading_on(len(number), starts, ends))
    enough = min(own_network, max(sizes, default=0))
    return {n for n, k in number.items() if sizes[part[k]] >= enough}


def _without_loose_unnamed(ways, junctions):
    """Leaves out each group of roads without a single name or number that nothing leads to."""
    first = {}
    group = connectivity.pieces(len(ways), ((i, first.setdefault(n, i)) for i, (_, _, pts) in enumerate(ways)
                                            for n in junctions.intersection(pts.ids)))
    labelled = {group[i] for i, (_, tags, _) in enumerate(ways) if "name" in tags or "ref" in tags}
    labelled.update(g for g, _ in collections.Counter(group).most_common(1))
    return [way for i, way in enumerate(ways) if group[i] in labelled]


def _forget_park_fees(ways):
    """OSM tags park entry fees and outback permits as tolls too. A toll road is, or belongs to, a
    tolled freeway, highway or main road; what's left are park roads and tracks."""
    tolled = [(tags, pts) for _, tags, pts in ways if tags.get("toll") == "yes"]
    first = {}
    group = connectivity.pieces(len(tolled), ((i, first.setdefault(n, i)) for i, (_, pts) in enumerate(tolled) for n in pts.ids))
    real = {group[i] for i, (tags, _) in enumerate(tolled) if tags["highway"].removesuffix("_link") in TOLL_ROADS}
    for i, (tags, _) in enumerate(tolled):
        if group[i] not in real:
            del tags["toll"]

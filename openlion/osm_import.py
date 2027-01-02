"""OpenStreetMap -> openlion Graph (roads, attributes, speeds, turn restrictions).

Needs the `osmium` package (pyosmium). Map data (c) OpenStreetMap contributors, ODbL.

Pipeline: read routable ways with node locations -> split at junctions (shared or end
nodes) -> one segment per piece, oriented from its smaller-(lon, lat) end -> seginfo
records from tags -> arms ordered clockwise from north -> wrong-way exit masks
-> maxspeed -> turn-restriction relations. Names and address search are a later stage (they need the city model).
"""
import array
import collections
import itertools
import math
import sys

from . import exit_signs, guidance, road_choice, street_names, turn_bans
from .graph import Graph, Shape, shared
from .mapfile import SEGINFO_FIELDS, seginfo_fields as unpack_fields

# private tag put on collected ways: the catalog of the extract they came from
COUNTRY_TAG = "openlion:country"
FERRY = "openlion:ferry"        # the private highway=* value of a car ferry

FT = 0.3048

# highway=* -> (base rank, class). road_rank() refines rank by speed (urban vs rural);
# class follows the factory meaning (0 freeway, 1 highway, 2 arterial, 3 street,
# 6 ramp, 7 track, 8 busway, 9 ferry); links off other roads than motorways
# are streets there (report 47). Base ranks calibrated on inner Melbourne: factory km per rank
# 4/3/2/1 = 19/49/196/68; OSM motorway/trunk/primary+secondary/tertiary = 35/41/210/145.
HIGHWAY = {
    "motorway": (4, 0), "trunk": (3, 1), "primary": (2, 1), "secondary": (2, 2),
    "tertiary": (1, 2), "unclassified": (0, 3), "residential": (0, 3),
    "living_street": (0, 3), "service": (0, 3), "road": (0, 3), "track": (0, 7),
    "busway": (0, 8), FERRY: (0, 9),
    "motorway_link": (None, 6), "trunk_link": (None, 2), "primary_link": (None, 2),
    "secondary_link": (None, 2), "tertiary_link": (None, 3),
}
LINK_RANK = {"motorway_link": 3, "trunk_link": 2, "primary_link": 1, "secondary_link": 1,
             "tertiary_link": 0}
UNSEALED = {"unpaved", "gravel", "dirt", "ground", "earth", "sand", "compacted", "fine_gravel",
            "grass", "mud", "pebblestone"}
NO_ACCESS = {"no", "private"}
OPEN_ACCESS = {None, "yes", "customers", "permissive", "destination", "designated", "public"}
CAR_ACCESS_TAGS = ("motorcar", "motor_vehicle", "vehicle")     # most specific first; each overrules access=*
SPARE_LANES = ("parking_aisle", "drive-through", "driveway")   # service=* kinds left out (but see road_choice.py)


def car_access(tags):
    return next((tags[k] for k in (*CAR_ACCESS_TAGS, "access") if k in tags), None)


def way_ok(tags):
    hw = tags.get("highway")
    if hw not in HIGHWAY:
        return False
    if hw == "service" and tags.get("service") in SPARE_LANES:
        public_driveway = tags["service"] == "driveway" and "name" in tags and car_access(tags) in OPEN_ACCESS
        if not public_driveway:
            return False
    car = next((tags[k] for k in CAR_ACCESS_TAGS if k in tags), None)
    if car in NO_ACCESS or (tags.get("access") in NO_ACCESS and car not in ("yes", "designated")):
        return False
    if tags.get("area") == "yes":
        return False
    return True


def oneway_dir(tags):
    """+1 forward only, -1 backward only, 0 both."""
    ow = tags.get("oneway")
    if ow in ("yes", "true", "1"):
        return 1
    if ow == "-1":
        return -1
    if ow == "no":
        return 0
    if tags.get("highway") in ("motorway",) or tags.get("junction") in ("roundabout", "circular"):
        return 1
    return 0


def parse_speed(v):
    if not v:
        return None
    v = v.strip().lower()
    if ";" in v:
        return min(filter(None, map(parse_speed, v.split(";"))), default=None)
    for unit in ("km/h", "kmh", "kph"):
        if v.endswith(unit):
            v = v[:-len(unit)].strip()
    if v.endswith("mph"):
        try:
            return round(float(v[:-3]) * 1.609)
        except ValueError:
            return None
    try:
        s = int(float(v))
    except ValueError:
        return None
    return s if 5 <= s <= 130 else None


def speed_limit(tags):
    """A road's limit in km/h, or None. The maps hold one for both directions, so where a car's two differ it's
    the lower one."""
    way = oneway_dir(tags)
    both = parse_speed(tags.get("maxspeed"))
    limits = [parse_speed(tags.get(key)) or both
              for key, against in (("maxspeed:forward", -1), ("maxspeed:backward", 1)) if way != against]
    return min(filter(None, limits), default=None)


def road_rank(tags):
    """Rank 0-4 (drives the mg layers). Calibrated twice: inner Melbourne (urban
    trunk/primary = 3/2) and all of Australia (factory rank 4 = ~40k km, which needs
    rural trunk roads): motorway 4; trunk 4 if >= 80 km/h or untagged, else 3;
    primary 3 if >= 80 km/h, else 2; secondary 2; tertiary 1; links one below."""
    hw = tags["highway"]
    rank, _ = HIGHWAY[hw]
    if rank is None:
        return LINK_RANK[hw]
    sp = speed_limit(tags)
    if hw == "trunk":
        return 4 if (sp is None or sp >= 80) else 3
    if hw == "primary":
        return 3 if (sp is not None and sp >= 80) else 2
    return rank


LANDMARK_ROUNDABOUT = 2   # .si landmark value on roundabouts (docs/12_osm_import.md)


def seginfo_fields(tags):
    hw = tags["highway"]
    _, cls = HIGHWAY[hw]
    rank = road_rank(tags)
    f = {n: 0 for n, _, _ in SEGINFO_FIELDS}
    f["rank"], f["class"] = rank, cls
    if hw == FERRY:                 # as on the factory cards: no toll mark, no road surface
        f["detailedcity"] = 1
        return f
    if tags.get("surface") in UNSEALED or hw == "track":
        f["restclass"] = 3
    if tags.get("toll") == "yes":
        f["toll_road"] = 1
    if hw in ("motorway", "trunk", "primary") and oneway_dir(tags) != 0:
        f["dbldig"] = 1
    # The factory data marks roundabout segments with landmark = 2. Without it the
    # unit treats a roundabout as ordinary turns ("turn left, then turn left").
    if tags.get("junction") == "roundabout":
        f["landmark"] = LANDMARK_ROUNDABOUT
    return f


def pack_fields(f):
    v = 0
    for n, o, w in SEGINFO_FIELDS:
        v |= (f[n] & ((1 << w) - 1)) << o
    return v


def length_ft(points):
    d = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        p1, p2 = math.radians(y1 / 1e5), math.radians(y2 / 1e5)
        dl = math.radians((x2 - x1) / 1e5)
        a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        d += 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(a)))
    return max(1, round(d / FT))


def bearing(p, q):
    """Degrees clockwise from north, from p to q (scaled lon/lat units)."""
    dx = (q[0] - p[0]) * math.cos(math.radians(p[1] / 1e5))
    dy = q[1] - p[1]
    return math.degrees(math.atan2(dx, dy)) % 360


# tags the build reads after way_ok() has passed; the rest are dropped at read time
KEEP_TAGS = ("highway", "oneway", "junction", "maxspeed", "maxspeed:forward", "maxspeed:backward", "surface", "toll",
             "name", "ref", "alt_name", "bridge", "tunnel", "destination", "destination:ref", "destination:street", "junction:ref")


class WayPoints:
    """A way's nodes as two compact arrays (node ids, interleaved x/y in deg * 1e5).
    Behaves like the list of (node_id, x, y) tuples it replaces, at ~16 bytes per
    point instead of ~250."""
    __slots__ = ("ids", "xy")

    def __init__(self, ids, xy):
        self.ids = ids      # array('q')
        self.xy = xy        # array('i'), 2 per point

    def __len__(self):
        return len(self.ids)

    def __getitem__(self, k):
        if isinstance(k, slice):
            return [self[i] for i in range(*k.indices(len(self.ids)))]
        if k < 0:
            k += len(self.ids)
        return self.ids[k], self.xy[2 * k], self.xy[2 * k + 1]

    def __iter__(self):
        xy = self.xy
        for k, nid in enumerate(self.ids):
            yield nid, xy[2 * k], xy[2 * k + 1]

    def __reduce__(self):
        return WayPoints, (self.ids, self.xy)


def compact_tags(tags):
    """Keep only KEEP_TAGS; intern the strings (road types and names repeat a lot)."""
    out = {}
    for k in KEEP_TAGS:
        v = tags.get(k)
        if v is not None:
            out[k] = sys.intern(v)
    return out


class _Collector:
    def __init__(self, bbox):
        self.bbox = bbox
        self.ways = []          # (way_id, tags dict (KEEP_TAGS), WayPoints)
        self.ferries, self.lanes = [], []       # the same for road_choice.finish, which empties them
        self.restrictions = []  # (type, from way, via, to way); see turn_bans.read
        self.exits = {}         # node id of a motorway exit -> its number
        self.spare_lanes = set()    # ids of the ways that are driveways or car park lanes, for the VY/VZ disc

    def inside(self, x, y):
        b = self.bbox
        return b is None or (b[0] <= x <= b[2] and b[1] <= y <= b[3])


def _points(way, c):
    """A way's points, or None if it has none on the map. An extract cut out by hand can lack the places of some: then
    it's the longest piece that has them all."""
    pieces = itertools.groupby(way.nodes, lambda nd: nd.location.valid())
    ids, xy = array.array("q"), array.array("i")
    hit = False
    for nd in max((list(nds) for valid, nds in pieces if valid), key=len, default=()):
        x, y = round(nd.location.lon * 1e5), round(nd.location.lat * 1e5)
        hit |= c.inside(x, y)
        ids.append(nd.ref)
        xy.append(x)
        xy.append(y)
    return WayPoints(ids, xy) if hit and len(ids) >= 2 else None


def ferry_tags(tags):
    name, second = street_names.ferry_names(tags.get("name"))
    others = ";".join(n for n in (second, tags.get("alt_name")) if n)
    return {k: v for k, v in (("highway", FERRY), ("name", name), ("ref", tags.get("ref")), ("alt_name", others)) if v}


def read(pbf_path, bbox=None, progress=None, node_index="flex_mem"):
    """Collect routable ways (any node inside bbox, in degrees*1e5) and restrictions, and the
    ferries and spare lanes that road_choice.finish() then chooses from.
    node_index: osmium location storage ("flex_mem", or "sparse_file_array,<path>"
    to keep the node locations on disk; see resources.py)."""
    import osmium
    c = _Collector(bbox)
    import osmium.filter
    # nodes are read (in C++) to fill the location cache; the filters keep all but the motorway
    # exits, and untagged / non-road objects, away from Python
    fp = (osmium.FileProcessor(pbf_path, osmium.osm.NODE | osmium.osm.WAY | osmium.osm.RELATION)
          .with_locations(node_index)
          .with_filter(osmium.filter.TagFilter(("highway", "motorway_junction")).enable_for(osmium.osm.NODE))
          .with_filter(osmium.filter.KeyFilter("highway", "route", "type")))
    n = 0
    for obj in fp:
        tags = {t.k: t.v for t in obj.tags}
        if obj.is_way():
            if way_ok(tags):
                kind = c.ways
                if tags["highway"] == "service" and tags.get("service") in SPARE_LANES:
                    c.spare_lanes.add(obj.id)
            elif road_choice.is_car_ferry(tags):
                kind, tags = c.ferries, ferry_tags(tags)
            elif road_choice.is_spare_lane(tags):
                kind = c.lanes
            else:
                continue
            points = _points(obj, c)
            if points:
                kind.append((obj.id, compact_tags(tags), points))
        elif obj.is_node():
            if "ref" in tags:
                c.exits[obj.id] = tags["ref"]
        elif obj.is_relation():
            c.restrictions += turn_bans.read(tags, [(m.role, m.type, m.ref) for m in obj.members])
        n += 1
        if progress and n % 2_000_000 == 0:
            progress(n, len(c.ways))
    return c


def merge(collected):
    """[(catalog, collector)] -> one collector; ways tagged with their catalog.
    A way in two extracts (they overlap at the edges) is kept once."""
    out = _Collector(None)
    seen = set()
    for catalog, c in collected:
        for wid, tags, pts in c.ways:
            if wid in seen:
                continue
            seen.add(wid)
            tags[COUNTRY_TAG] = catalog
            out.ways.append((wid, tags, pts))
        out.restrictions += c.restrictions
        out.exits.update(c.exits)
    return out


def junction_nodes(ways, buckets=8):
    """Node ids where a way must be split: used twice or more (by one way or several,
    a way's two ends counting double). Counted in hash buckets, so at most 1/buckets
    of the ~25M node references are Python objects at a time."""
    out = set()
    for b in range(buckets):
        seen = set()
        for _, _, pts in ways:
            ids = pts.ids
            for k, nid in enumerate(ids):
                if nid % buckets != b:
                    continue
                if nid in seen or k == 0 or k == len(ids) - 1:
                    out.add(nid)
                seen.add(nid)
    return out


def join_junctions_in_one_spot(ways):
    """OSM junctions under a metre apart land on one point of the card's grid. The road between
    them would then have no length, which no factory road piece has, so they become one junction.
    Changes ways in place -> {node id: id of the junction it became part of}."""
    joined = {}

    def find(nid):
        while nid in joined:
            nid = joined[nid]
        return nid

    touched = []
    for i, (_, _, pts) in enumerate(ways):
        ids, xy = pts.ids, pts.xy
        pairs = [k for k in range(1, len(ids)) if xy[2 * k] == xy[2 * k - 2] and xy[2 * k + 1] == xy[2 * k - 1]]
        for k in pairs:
            a, b = find(ids[k - 1]), find(ids[k])
            if a != b:
                joined[b] = a
        if pairs:
            touched.append((i, set(pairs)))
    joined = {nid: find(nid) for nid in joined}
    for i, repeats in touched:
        wid, tags, pts = ways[i]
        kept = [p for k, p in enumerate(pts) if k not in repeats]
        ways[i] = (wid, tags, WayPoints(array.array("q", [p[0] for p in kept]),
                                        array.array("i", [v for p in kept for v in p[1:]])))
    if joined:
        for _, _, pts in ways:
            for k, nid in enumerate(pts.ids):
                if nid in joined:
                    pts.ids[k] = joined[nid]
    return joined


# The longest bend on the five factory cards has 446 (MY17) to 484 (MY13) points.
MAX_SHAPE_POINTS = 440
MAX_SHAPE_STEP = 32767       # the map stores each step of a curve in 16 bits

# How far east of an oversized junction its second half goes (about 2 m): apart, so that the
# road joining them has a length.
TWIN_STEP = 2


def bends(xy):
    """The points between a road piece's ends, without repeats, and with more of them on a straight
    leg too long for the map (a ferry's; no road has one)."""
    shape, last = [], xy[0]
    for x, y in xy[1:-1]:
        dx, dy = x - last[0], y - last[1]
        steps = -(-max(abs(dx), abs(dy)) // MAX_SHAPE_STEP)
        shape += [(last[0] + dx * k // steps, last[1] + dy * k // steps) for k in range(1, steps + 1)]
        last = x, y
    return shape


def label_of(tags):
    """(name, ref, alt_name) without the names OSM gives ramps, "Pacific Motorway Onramp": no factory card
    lists those among the streets."""
    names = tags.get("name"), tags.get("alt_name")
    if tags["highway"].endswith("_link"):
        names = (";".join(n for n in (text or "").split(";") if not street_names.is_ramp_name(n)) or None for text in names)
    name, second = names
    return name, tags.get("ref"), second


def _drawn_already(g, a, b, shape):
    """The road piece between these junctions along the very same line, or None."""
    return next((s for s in g.node_arms[a] if g.seg_a[s] == a and g.seg_b[s] == b and list(g.seg_shape[s] or ()) == shape), None)


def _in_one(first, second):
    """The record of one road drawn twice: the more important one's, open to every direction either is."""
    chosen = max(first, second, key=lambda v: (v & 7, -(v >> 3 & 15)))
    return chosen | (first | second) & 3 << 8


def _names_in_one(first, second):
    """The label of one road drawn twice: every name and number of either."""
    def joined(*texts):
        return ";".join(dict.fromkeys(n for text in texts if text for n in text.split(";") if n != name)) or None

    name = first[0] or second[0]
    return name, joined(first[1], second[1]), joined(first[2], second[0], second[2])


def roundabouts(g, seginfo):
    """The segments on a roundabout. seginfo: build_graph()'s record list."""
    records = {k for k, v in enumerate(seginfo) if unpack_fields(v)["landmark"] == LANDMARK_ROUNDABOUT}
    return {s for s, k in enumerate(g.seg_info) if k in records}


def build_graph(c, max_shape_points=MAX_SHAPE_POINTS, consume=False, speed_fill=None):
    """Collected OSM data -> (Graph, seginfo record list, stats).
    consume=True empties c.ways as it goes, so the raw ways and the finished graph are
    never in memory together (the pipeline takes what else it needs from them first).
    speed_fill: optional callable(xy, highway) -> km/h or None, asked for road pieces OSM has
    no maxspeed for (gov_speed.Index.lookup). Service roads and ramps are never asked:
    they run beside bigger roads and would pick up those roads' limits."""
    joined = join_junctions_in_one_spot(c.ways)
    junction = junction_nodes(c.ways)
    in_restriction = turn_bans.ways_named(c.restrictions)
    g = Graph()
    g.seg_label = []      # OSM (name, ref, alt_name) per segment, for osm_names
    g.seg_country = []    # catalog (countries.Country.catalog) per segment
    nodes = {}
    si_index, si_records = {}, []
    stats = collections.Counter({"junctions in one spot joined": len(junction & set(joined.values()))})
    segments_of = collections.defaultdict(list)     # osm way id in a turn ban -> its segments
    links, signed = set(), {}       # segments of link roads; segment -> what the sign into it says

    def node(nid, x, y):
        if nid not in nodes:
            nodes[nid] = g.add_node((x, y))
        return nodes[nid]

    for i in range(len(c.ways)):
        wid, tags, pts = c.ways[i]
        if consume:
            c.ways[i] = None
        fields = seginfo_fields(tags)
        if "bridge" in tags or "tunnel" in tags:
            fields["landmark"] = fields["landmark"] or guidance.tunnel_or_bridge(tags, length_ft([p[1:] for p in pts]) * FT)
        rec = pack_fields(fields)
        ow = oneway_dir(tags)
        speed = speed_limit(tags)
        label = shared(label_of(tags))
        drawn = []              # this way's pieces, in order
        # split points: junctions, plus extra cuts to bound shape length / avoid self-loops
        cuts = [0]
        ids = pts.ids
        for k in range(1, len(pts) - 1):
            if ids[k] in junction or k - cuts[-1] >= max_shape_points:
                cuts.append(k)
        cuts.append(len(pts) - 1)
        pieces = list(zip(cuts, cuts[1:]))
        fixed = []
        for i, j in pieces:
            closed = pts[i][0] == pts[j][0]
            away = [k for k in range(i + 1, j) if pts[k][1:] != pts[i][1:]] if closed else None
            if away:     # closed piece: split in the middle
                m = min(away, key=lambda k: abs(k - (i + j) // 2))
                fixed += [(i, m), (m, j)]
            else:
                fixed.append((i, j))
        for i, j in fixed:
            seq = pts[i:j + 1]
            if seq[0][0] == seq[-1][0]:
                stats["dropped zero-length loops"] += 1
                continue
            xy = [(x, y) for _, x, y in seq]
            a, b = node(*seq[0]), node(*seq[-1])
            fwd = True
            if g.node_xy[a] > g.node_xy[b]:
                a, b, xy, fwd = b, a, xy[::-1], False
            shape = bends(xy)
            lower = ow == 0 or (ow == 1) == fwd     # drivable left -> right
            upper = ow == 0 or (ow == -1) == fwd    # drivable right -> left
            v = rec | (int(lower) << 8) | (int(upper) << 9)
            twin = _drawn_already(g, a, b, shape)
            if twin is not None:
                v = _in_one(si_records[g.seg_info[twin]], v)
            if v not in si_index:
                si_index[v] = len(si_records)
                si_records.append(v)
            piece_speed = speed
            hw = tags["highway"]
            if speed is None and speed_fill is not None and hw not in ("service", FERRY) and not hw.endswith("_link"):
                piece_speed = speed_fill(xy, hw)
                stats["speed limit from government data"] += bool(piece_speed)
            adas = shared({"content": 2, "speed_kmh": piece_speed, "lanes": None, "n_limits": 0}) if piece_speed else None
            if twin is not None:
                g.seg_info[twin] = si_index[v]
                g.seg_label[twin] = shared(_names_in_one(g.seg_label[twin], label))
                g.seg_adas[twin] = adas if speed or not g.seg_adas[twin] else g.seg_adas[twin]
                drawn.append(twin)
                stats["roads drawn twice"] += 1
                continue
            s = g.add_segment(a, b, length_ft(xy), si_index[v], None, Shape(shape) if shape else None, [], adas)
            g.seg_label.append(label)
            g.seg_country.append(tags.get(COUNTRY_TAG, 0))
            g.node_arms[a].append(s)
            g.node_arms[b].append(s)
            drawn.append(s)
            stats["segments"] += 1
            stats["with speed limit"] += bool(piece_speed)
        if wid in in_restriction:
            segments_of[wid] += drawn
        if tags["highway"].endswith("_link"):
            links.update(drawn)
        sign = exit_signs.wording(tags) if drawn else None
        if sign:
            signed[drawn[0] if ow == 1 else drawn[-1]] = sign

    for n in range(g.n_nodes):
        guidance.sort_arms(g, n)

    # The format allows at most 8 arms per node. Split bigger junctions: move arms
    # beyond 7 to a twin node beside it, joined by a short two-way connector.
    # The twins are appended to the graph, so a twin that is itself too big gets its turn too.
    parts, connectors = collections.defaultdict(list), set()     # split junction -> the ones it is now; the roads between
    n = 0
    while n < g.n_nodes:
        if len(g.node_arms[n]) > 8:
            arms = g.node_arms[n]
            here = g.node_xy[n]
            beside = (here[0] + TWIN_STEP, here[1])
            # a road ending between the two stays: moved, it would run the wrong way round
            between = [s for s in arms if here < g.node_xy[g.seg_b[s] if g.seg_a[s] == n else g.seg_a[s]] <= beside]
            keep = (between + [s for s in arms if s not in between])[:7]
            move = [s for s in arms if s not in keep]
            twin = g.add_node(beside)
            rank_seg = max(move + keep, key=lambda s: si_records[g.seg_info[s]] & 7)
            v = (si_records[g.seg_info[rank_seg]] & ~(3 << 8)) | (3 << 8)   # same class, two-way
            if v not in si_index:
                si_index[v] = len(si_records)
                si_records.append(v)
            con = g.add_segment(n, twin, length_ft([here, beside]), si_index[v], None, None, [], None)
            g.seg_label.append(shared((None, None, None)))
            g.seg_country.append(g.seg_country[keep[0]])
            for s in move:
                if g.seg_a[s] == n:
                    g.seg_a[s] = twin
                if g.seg_b[s] == n:
                    g.seg_b[s] = twin
            whole = next((w for w, among in parts.items() if n in among), n)
            parts[whole] = (parts[whole] or [n]) + [twin]
            connectors.add(con)
            g.node_arms[n] = keep + [con]
            g.node_arms[twin] = move + [con]
            for m in (n, twin):
                guidance.sort_arms(g, m)
            stats["junctions split (>8 arms)"] += 1
        n += 1
    guidance.part_same_angles(g, stats)
    guidance.mark(g, si_records, links, stats)

    # wrong-way exit masks at each end; a U-turn is one only on a one-way road, as on the factory
    # cards (report 30)
    def can_leave(n, s):
        v = si_records[g.seg_info[s]]
        return bool(v >> 8 & 1) if g.seg_a[s] == n else bool(v >> 9 & 1)

    for s in range(g.n_segs):
        masks = []
        for n in (g.seg_a[s], g.seg_b[s]):
            arms = g.node_arms[n]
            m = 0
            if len(arms) >= 2:
                for k, t in enumerate(arms):
                    if not can_leave(n, t):
                        m |= 1 << k
            masks.append(m)
        g.seg_restr[s] = shared(tuple(masks)) if any(masks) else None

    def node_of(nid):
        return nodes.get(joined.get(nid, nid))

    turn_bans.apply(g, si_records, c.restrictions, segments_of, node_of, stats, parts, connectors)
    exit_signs.place(g, si_records, signed, links, {node_of(nid): ref for nid, ref in c.exits.items()}, stats)
    if consume:
        c.ways = []
    stats["nodes"] = g.n_nodes
    stats["seginfo records"] = len(si_records)
    return g, si_records, stats

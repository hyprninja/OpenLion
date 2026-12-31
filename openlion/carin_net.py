"""OSM roads -> a CARiN road network: junction split, codes, levels, tiles, pieces.

See docs/vz/29_vz_map_disc.md. Coordinates are absolute CARiN units (1.8e-7 degree, lon
offset +30), snapped to the 64-unit grid tiles use, and kept off tile edges.

Codes follow the factory disc (calibrated against OSM, docs/vz/29):
  class  high byte: bit 7 urban, low 7 bits a typical speed in m/s
         low byte:  bits 4-5 direction (0x10 one way A->B, 0x20 one way B->A),
                    low nibble road form (0 motorway, 4 dual carriageway, 1 slip road,
                    0xB rural road, 0xC urban road)
  group  how important the road is, 0 most (GROUPS). The unit drives 0 faster than the rest
         (flags bits 8-10); level 1 holds groups 0-1, level 2 0-2, level 3 0-3, detail
         everything
"""
import collections
import itertools
import math
import sys
import unicodedata

from . import osm_import
from .carin_lines import Lines
from .graph import shared

OX, OY = 0x2A518800, 0xEE924000 - (1 << 32)    # world origin (root bbox) of the 2004 disc; use_world() sets another's
WORLD = 0x18000000
Q = 64                                          # tile coordinate step
EDGE_GRID = 0x6000                              # every tile edge is a multiple of this (the
                                                # smallest tile is 0xC000 x 0x6000)
SMALLEST_EDGE = 64                              # of a street-level grid cell's side

SKIP = {"track", "busway", "service"}
LANE_GROUP = 5          # off the disc, unless carin_connect needs the road to join up streets


def is_street(tags):
    """Tracks, busways and service roads aren't streets, except a service road with a name:
    OSM tags many real streets and laneways so (doc 39). A driveway isn't one, named or not,
    where the road data still marks it (roads2 has none, roads5 drops the mark)."""
    highway = tags.get("highway")
    if highway != "service":
        return highway not in SKIP
    return tags.get("service") not in osm_import.SPARE_LANES and bool(ascii_name(tags.get("name") or ""))


UNIT_DEGREES = 1.8e-7
METRES_PER_DEGREE = 111195


def line_metres(pts):
    """Length of a line of database points in metres."""
    squash = math.cos(math.radians(pts[0][1] * UNIT_DEGREES))
    units = sum(math.hypot((q[0] - p[0]) * squash, q[1] - p[1]) for p, q in zip(pts, pts[1:]))
    return units * UNIT_DEGREES * METRES_PER_DEGREE


def to_carin(x5, y5):
    """deg * 1e5 -> snapped CARiN units, nudged off tile edges."""
    x = (x5 / 1e5 + 30.0) / 1.8e-7
    y = (y5 / 1e5) / 1.8e-7
    x = OX + Q * round((x - OX) / Q)
    y = OY + Q * round((y - OY) / Q)
    if (x - OX) % EDGE_GRID == 0:
        x += Q
    if (y - OY) % EDGE_GRID == 0:
        y += Q
    return x, y


# The factory's strings use a-z, 0-9, space, ' . and a comma in 2 labels (4.9 M bytes, doc 33)
NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789 '.")
MAX_LABEL = 43          # the factory's longest map label


def ascii_name(s):
    """Lower-case ASCII as on the factory disc; & becomes 'and', other characters spaces;
    names longer than the factory's longest label are cut at a word boundary."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = "".join(ch if ch in NAME_CHARS else " " for ch in s)
    s = " ".join(s.split())
    if len(s) > MAX_LABEL:
        s = s[:MAX_LABEL + 1].rsplit(" ", 1)[0] if " " in s[:MAX_LABEL + 1] else s[:MAX_LABEL]
    return s


ROUTE = __import__("re").compile(r"[a-z]{1,2}[0-9]{1,3}")


def route_refs(ref):
    """OSM ref -> route numbers as the factory writes them: a shield code and the number,
    at most 4 characters ('m1', 'a10', 'b100', 'ni87'). Bare numbers and anything else
    (lane counts, URLs, 'acw' ...) have no shield on the factory disc and are left out."""
    out = []
    for part in ref.split(";"):
        r = ascii_name(part).replace(" ", "")
        if len(r) <= 4 and ROUTE.fullmatch(r) and r not in out:
            out.append(r)
    return tuple(out)


FERRY = "ferry"         # stands in for the highway tag of a car ferry


# A road's importance, matched to the kilometres of each group on the genuine discs (doc 39)
LEAST_GROUP = 4
GROUPS = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2,
          "motorway_link": 1, "trunk_link": 1, "primary_link": 2, "secondary_link": 3}
MOTORWAY_TO_MOTORWAY = 0x3      # slip-road form
TURN_LANE_METRES = 200          # links joined together for less, away from any motorway: a turning lane
SLOW_PRIMARY = 60               # km/h: in town, a primary road no faster than this is a secondary one


def road_group(tags, urban, slip_form=None):
    highway = tags["highway"]
    if slip_form == MOTORWAY_TO_MOTORWAY:
        return GROUPS["motorway"]
    if highway == "primary" and urban and (osm_import.parse_speed(tags.get("maxspeed")) or 0) <= SLOW_PRIMARY:
        return GROUPS["secondary"]
    return GROUPS.get(highway, LEAST_GROUP)


# junctions per DENSITY_CELL (~1.5 km square) that make it built-up. Fitted to what the genuine
# 2004 and 2012 discs call in town (doc 41)
URBAN_NODES = 12
DENSITY_CELL = 0xC000


def is_urban(tags, dense):
    sp = osm_import.parse_speed(tags.get("maxspeed"))
    if sp is not None and (sp <= 60 or sp >= 90 and tags["highway"] != "motorway"):
        return sp <= 60
    return dense


# road +0x11, low 4 bits: roundabouts. The factory's rings change type at about 66 m round
# (type 5: 7,316 of 7,814 at or under it; type 6: 3,046 of 3,174 over it; doc 34)
SMALL_ROUNDABOUT, ROUNDABOUT = 5, 6
SMALL_ROUNDABOUT_METRES = 66
# ... and the short roads inside a junction of divided roads (doc 35): the unit announces one
# turn across them, not two
INSIDE_JUNCTION = 9
INSIDE_JUNCTION_METRES = 50
TOLL = 0x40           # class bit the unit's "avoid toll roads" goes by, on all four genuine discs (doc 41)
MINOR = {"residential", "unclassified", "living_street", "road", "service", "track"}
SLIP_TYPE = {0x1: 1, 0x8: 1, 0x2: 2, 0x9: 2, 0x3: 3, 0xA: 3}


def class_code(tags, direction, urban, slip_form=None):
    hw = tags["highway"]
    if hw == FERRY:
        return 0x830E if urban else 0x030E
    sp = osm_import.parse_speed(tags.get("maxspeed"))
    link = hw.endswith("_link")
    if urban:
        speed = {"motorway": 0x20, "trunk": 0x11, "primary": 0x11}.get(hw, 0x0B if hw in (
            "secondary", "tertiary") or link else 0x06)
        if hw == "motorway" and sp and sp < 90:
            speed = 0x16
    elif hw == "tertiary":              # the factory rates minor country roads 0x0B (99%) or
        speed = 0x11                    # 0x11 whatever the sign says, so routes prefer highways
    elif hw in MINOR:
        speed = 0x0B
    else:
        if sp is None:
            sp = {"motorway": 110, "trunk": 100, "primary": 100, "secondary": 90}.get(hw, 80 if link else 70)
        speed = 0x20 if sp >= 110 else 0x1B if sp >= 100 else 0x16 if sp >= 80 else 0x11 if sp >= 60 else 0x0B
    if tags.get("junction") == "roundabout":
        form = 0xC if urban else 0xB
    elif hw == "motorway":
        form = 0x0
    elif link:
        form = slip_form if slip_form is not None else (0xC if urban else 0xB)
    elif direction and hw in ("trunk", "primary", "secondary"):
        form = 0x4
    else:
        form = 0xC if urban or hw in MINOR else 0xB
    dbits = 0x10 if direction > 0 else 0x20 if direction < 0 else 0
    code = factory_class(((0x80 if urban else 0) | speed) << 8 | dbits | form)
    return code | TOLL if tags.get("toll") == "yes" else code


# Every road class code on the factory disc (all four levels): high byte -> low bytes.
# A generated code outside this set is moved to the nearest one the unit is known to use.
# The toll bit goes on afterwards: the 2012 disc has it on many codes the original doesn't (doc 41).
FACTORY_CLASSES = {
    0x03: (0x3C, 0x3E, 0x0E), 0x0B: (0x1C, 0x0C),
    0x11: (0x11, 0x12, 0x13, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x21, 0x22, 0x23, 0x24,
           0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x0B, 0x0D),
    0x16: (0x10, 0x11, 0x12, 0x13, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x20, 0x21, 0x22, 0x23,
           0x24, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x0B, 0x0D),
    0x1B: (0x10, 0x11, 0x12, 0x13, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x20, 0x21, 0x22, 0x23, 0x24,
           0x28, 0x29, 0x2B, 0x03, 0x0A, 0x0B),
    0x20: (0x10, 0x14, 0x1B, 0x20, 0x24, 0x2B, 0x0B),
    0x83: (0x3C, 0x0E),
    0x86: (0x01, 0x11, 0x12, 0x13, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x21, 0x22, 0x23, 0x28,
           0x29, 0x2A, 0x2B, 0x2C, 0x2D, 0x4C, 0x51, 0x52, 0x5C, 0x61, 0x62, 0x6C, 0x0C, 0x0D),
    0x8B: (0x11, 0x12, 0x13, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x21, 0x22, 0x23, 0x24, 0x28,
           0x29, 0x2A, 0x2B, 0x2C, 0x2D, 0x4C, 0x51, 0x52, 0x53, 0x59, 0x5C, 0x61, 0x62, 0x63,
           0x68, 0x6C, 0x08, 0x0A, 0x0B, 0x0C, 0x0D),
    0x91: (0x14, 0x1C, 0x24, 0x2C, 0x04, 0x54, 0x64),
    0x96: (0x10, 0x20),
    0x9B: (0x11, 0x12, 0x13, 0x19, 0x1A, 0x1C, 0x21, 0x22, 0x23, 0x2A, 0x2C, 0x52, 0x53, 0x62, 0x63),
    0xA0: (0x10, 0x14, 0x1B, 0x20, 0x24, 0x2B, 0x04, 0x50, 0x5B, 0x60, 0x6B, 0x0B),
}


def factory_class(code):
    """The code itself if the factory uses it, else the closest one it does use. Direction
    never changes (a two-way road stays two-way), except that a slip road with no direction
    becomes one-way forwards; the road's form is kept before its speed; speeds only move to
    the nearest one of the same urban/rural kind."""
    hi, lo = code >> 8, code & 0xFF
    if lo in FACTORY_CLASSES.get(hi, ()):
        return code
    dbits, form = lo & 0x30, lo & 0x0F
    if form in SLIP_TYPE and not dbits:
        dbits = 0x10
    # a slip road keeps its slip type (entry 1/8, exit 2/9, connector 3/A) before anything else
    forms = {0x0: (0x0, 0x4, 0xB, 0xC), 0x4: (0x4, 0xC, 0xB),
             0x1: (0x1, 0x8, 0xC, 0xB), 0x8: (0x8, 0x1, 0xC, 0xB),
             0x2: (0x2, 0x9, 0xC, 0xB), 0x9: (0x9, 0x2, 0xC, 0xB),
             0x3: (0x3, 0xA, 0xC, 0xB), 0xA: (0xA, 0x3, 0xC, 0xB),
             0xB: (0xB, 0xC, 0x4), 0xC: (0xC, 0xB, 0x4)}.get(form, (form, 0xC, 0xB))
    urban = hi & 0x80
    speeds = sorted((h for h in FACTORY_CLASSES if (h & 0x80) == urban),
                    key=lambda h: (abs((h & 0x7F) - (hi & 0x7F)), h))
    for f in forms:
        for h in speeds:
            if (dbits | f) in FACTORY_CLASSES[h]:
                return h << 8 | dbits | f
    raise ValueError(f"no factory class near {code:#06x}")


class Net:
    """nodes: x, y (lists); segs: a, b, shape (list of (x, y) between), group, cls,
    name, ref, oneway (relative to a->b), urban."""

    def __init__(self):
        self.x, self.y = [], []
        self.a, self.b, self.shape = [], [], Lines()
        self.group, self.cls, self.name, self.refs, self.urban = [], [], [], [], []
        self.hw, self.x24 = [], []
        self.way = []               # OSM way id
        self.osm_node = {}          # OSM node id -> junction, for the nodes build_net was asked to remember
        self.bans = set()           # banned turns (carin_turns)
        self.junction = []          # 0, SMALL_ROUNDABOUT, ROUNDABOUT or INSIDE_JUNCTION
        self.stranded = set()       # streets that can't be both reached and left (carin_connect)

    def add_node(self, x, y):
        self.x.append(x)
        self.y.append(y)
        return len(self.x) - 1

    def add_seg(self, a, b, shape, tags, direction, way=None):
        self.a.append(a)
        self.b.append(b)
        self.shape.append(shape)
        self.group.append(LEAST_GROUP)          # these two are finished by finish()
        self.cls.append((tags, direction))
        self.hw.append(tags.get("highway", ""))
        self.way.append(way)
        self.name.append(sys.intern(ascii_name(tags.get("name", ""))))
        self.refs.append(shared(route_refs(tags.get("ref", ""))))

    def finish(self):
        """Urban or rural from junction density, then the class codes."""
        dens = collections.Counter()
        deg = collections.Counter(n for s, (tags, _way) in enumerate(self.cls) if is_street(tags) for n in (self.a[s], self.b[s]))
        for n, d in deg.items():
            if d >= 3:
                dens[((self.x[n] - OX) // DENSITY_CELL, (self.y[n] - OY) // DENSITY_CELL)] += 1
        forms, turn_lanes = self.slip_forms(), self.turn_lanes()
        self.junction = self.roundabouts()
        for s, (tags, direction) in enumerate(self.cls):
            n = self.a[s]
            dense = dens[((self.x[n] - OX) // DENSITY_CELL, (self.y[n] - OY) // DENSITY_CELL)] >= URBAN_NODES
            urban = is_urban(tags, dense)
            self.urban.append(urban)
            form = None if s in turn_lanes else forms.get(s)
            self.group[s] = (LANE_GROUP if not is_street(tags) else LEAST_GROUP if s in turn_lanes
                             else road_group(tags, urban, form))
            self.cls[s] = class_code(tags, direction, urban, form)
            # word +24, bits 8-9: the slip-road type, 100% of the factory's slip roads
            self.x24.append(SLIP_TYPE.get(self.cls[s] & 0xF, 0) << 8)
        self.mark_inside_junctions()

    def mark_inside_junctions(self):
        """A short road with both ends on divided roads: at least two of their one-way halves
        meet it there. 98-99% of the factory's such roads are marked. The factory marks others too, at
        ordinary crossings, by a rule not worked out; guidance doesn't miss them (doc 41)."""
        halves = collections.Counter()
        divided = [self.cls[s] & 0xF == 4 and self.cls[s] & 0x30 != 0 and self.group[s] < LANE_GROUP
                   for s in range(self.n_segs)]
        for s in range(self.n_segs):
            if divided[s]:
                halves.update((self.a[s], self.b[s]))
        for s in range(self.n_segs):
            if (not self.junction[s] and min(halves[self.a[s]], halves[self.b[s]]) - divided[s] >= 2
                    and line_metres(self.points(s)) < INSIDE_JUNCTION_METRES):
                self.put_inside_junction(s)

    def put_inside_junction(self, s):
        """Mark a road as inside a junction. OSM has many of these as links, but there they are
        ordinary roads: 2 of the factory's 75,491 have a slip road's form (docs/vz/42)."""
        self.junction[s] = INSIDE_JUNCTION
        code = self.cls[s]
        if code & 0xF in SLIP_TYPE:
            ordinary = 0xC if self.urban[s] else 0xB
            self.cls[s] = factory_class(code & ~(TOLL | 0xF) | ordinary) | code & TOLL
            self.x24[s] = 0

    def roundabouts(self):
        """Junction type of every road: the roads of one roundabout share a type, set by how
        far it is round."""
        ends = collections.defaultdict(list)
        rings = [s for s, (tags, _d) in enumerate(self.cls) if tags.get("junction") == "roundabout"]
        for s in rings:
            ends[self.a[s]].append(s)
            ends[self.b[s]].append(s)
        out = [0] * len(self.a)
        for first in rings:
            if out[first]:
                continue
            ring, stack = {first}, [first]
            while stack:
                s = stack.pop()
                near = [o for n in (self.a[s], self.b[s]) for o in ends[n] if o not in ring]
                ring.update(near)
                stack += near
            metres = sum(line_metres(self.points(s)) for s in ring)
            for s in ring:
                out[s] = SMALL_ROUNDABOUT if metres <= SMALL_ROUNDABOUT_METRES else ROUNDABOUT
        return out

    def turn_lanes(self):
        """The links that only cut a corner. OSM has 4,452 in greater Melbourne, and 40 longer links away
        from the motorways. The factory has 34 slip roads there: its turning lanes are ordinary streets of the
        least group (docs/vz/42)."""
        ends = collections.defaultdict(list)
        links = {s for s, highway in enumerate(self.hw) if highway.endswith("_link")}
        for s, highway in enumerate(self.hw):
            if s in links or highway == "motorway":
                ends[self.a[s]].append(s)
                ends[self.b[s]].append(s)
        found, todo = set(), set(links)
        while todo:
            joined = {todo.pop()}
            stack = list(joined)
            while stack:
                s = stack.pop()
                near = {o for n in (self.a[s], self.b[s]) for o in ends[n]} - joined
                joined |= near
                stack += near & links
            todo -= joined
            if joined <= links and sum(line_metres(self.points(s)) for s in joined) < TURN_LANE_METRES:
                found |= joined
        return found

    def points(self, s):
        """The road's whole line, junction to junction."""
        a, b = self.a[s], self.b[s]
        return [(self.x[a], self.y[a])] + self.shape[s] + [(self.x[b], self.y[b])]

    def slip_forms(self):
        """OSM *_link roads -> the factory's slip-road form from where they lead (doc 32):
        1 onto a motorway, 2 off one, 3 motorway to motorway; 8, 9, A the same for a
        divided road; None (an ordinary road) when neither end meets one."""
        ends = collections.defaultdict(list)
        for s in range(len(self.a)):
            ends[self.a[s]].append(s)
            ends[self.b[s]].append(s)
        link = lambda s: self.hw[s].endswith("_link")
        divided = lambda s: (not link(s) and self.cls[s][1] != 0
                             and self.hw[s] in ("trunk", "primary", "secondary"))

        def reach(n, came):
            """Kinds of road met walking along links from node n (away from seg came)."""
            seen, kinds = {came}, set()
            stack = [n]
            for _ in range(200):
                if not stack:
                    break
                n = stack.pop()
                for o in ends[n]:
                    if o in seen:
                        continue
                    seen.add(o)
                    if link(o):
                        stack.append(self.b[o] if self.a[o] == n else self.a[o])
                    elif self.hw[o] == "motorway":
                        kinds.add("m")
                    elif divided(o):
                        kinds.add("d")
            return kinds
        out = {}
        for s in range(len(self.a)):
            if not link(s):
                continue
            direction = self.cls[s][1]
            up, down = (self.a[s], self.b[s]) if direction >= 0 else (self.b[s], self.a[s])
            ku, kd = reach(up, s), reach(down, s)
            if "m" in ku or "m" in kd:
                out[s] = 0x3 if "m" in ku and "m" in kd else 0x1 if "m" in kd else 0x2
            elif "d" in ku or "d" in kd:
                out[s] = 0xA if "d" in ku and "d" in kd else 0x8 if "d" in kd else 0x9
        return out

    @property
    def n_segs(self):
        return len(self.a)


# the database's world box in deg * 1e5 (Cocos Islands fall outside it, to the west)
def world_box():
    return (round((OX * 1.8e-7 - 30) * 1e5) + 1, round(OY * 1.8e-7 * 1e5) + 1,
            round(((OX + WORLD) * 1.8e-7 - 30) * 1e5) - 1, round((OY + WORLD) * 1.8e-7 * 1e5) - 1)


WORLD_5 = world_box()


def use_world(world, street_cell):
    """Work in the square (x, y, size) another disc's grids cover, with its street-level grid cell.
    Called once, before anything is placed: a point's position is rounded to that square's steps."""
    global OX, OY, WORLD, WORLD_5, EDGE_GRID
    OX, OY, WORLD = world
    WORLD_5 = world_box()
    EDGE_GRID = street_cell // SMALLEST_EDGE


# Longer OSM roads get pass-through nodes. The unit counts a road's points, both ends included,
# in one byte, and the factory's longest roads stop exactly there (doc 36)
MAX_SEG_SHAPE = 253
LONGEST_ROAD = 65000    # metres; the length field holds 65,535 and the factory's longest is 65,496
LONGEST_STRETCH = 30000     # metres between the pass-through nodes of a long road or ferry
MOORING = 5000 / (UNIT_DEGREES * METRES_PER_DEGREE)     # a ferry's end to the nearest road

SCRAP_ROADS = 2         # a terminal's own lanes, cut off from the town's streets


def stretches(pts):
    """A road's points in runs short enough for one record, each starting where the last ends."""
    ends_apart = max(abs(pts[0][0] - pts[-1][0]), abs(pts[0][1] - pts[-1][1])) * UNIT_DEGREES * METRES_PER_DEGREE
    if len(pts) <= 20 and ends_apart < LONGEST_STRETCH / 2:
        return [pts]
    if len(pts) <= MAX_SEG_SHAPE and line_metres(pts) <= LONGEST_STRETCH:
        return [pts]
    runs, metres = [[pts[0]]], 0
    for p, q in zip(pts, pts[1:]):
        step = line_metres([p, q])
        if len(runs[-1]) > 1 and (metres + step > LONGEST_STRETCH or len(runs[-1]) > MAX_SEG_SHAPE):
            runs.append([p])
            metres = 0
        runs[-1].append(q)
        metres += step
    return runs


def build_net(ways, bbox=None, progress=None, coverage=None, ferries=(), lanes=(), via=(), consume=False):
    """ways: [(wid, tags, WayPoints)] from the roads cache. bbox in deg*1e5 (x0,y0,x1,y1).
    Ways reaching outside the database's world box are left out, and so are ways entirely
    outside `coverage` (deg*1e5 box: where the factory has street-level data; it has none
    on Christmas, Norfolk or Lord Howe Island). ferries: car ferries, as ways
    (tools/carin_research/extract_ferries.py). lanes: service lanes and tracks, kept off the
    disc (LANE_GROUP) until carin_connect.join_streets takes the few it needs. via: the
    OSM nodes to remember the junction numbers of, in net.osm_node (for carin_turns). consume: empty ways and
    lanes, so that they and the finished network are never in memory together."""
    keep = []
    boats = [(w[0], {"highway": FERRY}, w[2]) for w in ferries]
    streets = [w for w in ways if is_street(w[1]) and osm_import.way_ok(w[1])]
    street_ways = {w[0] for w in streets}       # lanes may list them again
    for w in itertools.chain(streets, (w for w in lanes if w[0] not in street_ways and osm_import.way_ok(w[1])), boats):
        tags, pts = w[1], w[2]
        xy = pts.xy
        xs, ys = xy[0::2], xy[1::2]
        if min(xs) < WORLD_5[0] or max(xs) > WORLD_5[2] or min(ys) < WORLD_5[1] or max(ys) > WORLD_5[3]:
            continue
        if bbox:
            if max(xs) < bbox[0] or min(xs) > bbox[2] or max(ys) < bbox[1] or min(ys) > bbox[3]:
                continue
        if coverage:
            if max(xs) < coverage[0] or min(xs) > coverage[2] or max(ys) < coverage[1] or min(ys) > coverage[3]:
                continue
        keep.append(w)
    del streets, street_ways
    if consume:
        ways.clear()
        lanes.clear()
    junctions = osm_import.junction_nodes(keep)
    net = Net()
    nid = {}

    def node(osm_id, x5, y5):
        k = nid.get(osm_id)
        if k is None:
            k = nid[osm_id] = net.add_node(*to_carin(x5, y5))
        return k

    crossings = []              # the segments of each ferry
    for i in range(len(keep)):
        way, tags, pts = keep[i]
        keep[i] = None
        first_seg = net.n_segs
        direction = osm_import.oneway_dir(tags)
        ids, xy = pts.ids, pts.xy
        n = len(ids)
        start = 0
        for k in range(1, n):
            if ids[k] in junctions or k == n - 1:
                a = node(ids[start], xy[2 * start], xy[2 * start + 1])
                b = node(ids[k], xy[2 * k], xy[2 * k + 1])
                shape = [to_carin(xy[2 * j], xy[2 * j + 1]) for j in range(start + 1, k)]
                if a == b:          # closed loop between one junction: split in two
                    if not shape:
                        start = k
                        continue
                    m = len(shape) // 2
                    mid = net.add_node(*shape[m])
                    halves = [(a, shape[:m], mid), (mid, shape[m + 1:], b)]
                else:
                    halves = [(a, shape, b)]
                for a, shape, b in halves:
                    runs = stretches([(net.x[a], net.y[a])] + shape + [(net.x[b], net.y[b])])
                    for run in runs[:-1]:
                        mid = net.add_node(*run[-1])
                        net.add_seg(a, mid, run[1:-1], tags, direction, way)
                        a = mid
                    net.add_seg(a, b, runs[-1][1:-1], tags, direction, way)
                start = k
        if tags["highway"] == FERRY:
            crossings.append(range(first_seg, net.n_segs))
        if progress and i % 200000 == 0:
            progress(f"net: {i:,}/{len(keep):,} ways")
    moor_ferries(net, crossings)
    merged = drop_zero_length(net)
    part_shared_points(net)
    net.finish()
    net.osm_node = {n: merged(nid[n]) for n in via if n in nid}
    return net


def joined_junctions(net, roads, scrap):
    """Junctions of these roads, without those in a connected piece of up to `scrap` roads."""
    parent = {}

    def find(n):
        parent.setdefault(n, n)
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n
    for s in roads:
        parent[find(net.a[s])] = find(net.b[s])
    size = collections.Counter(find(net.a[s]) for s in roads)
    return {n for n in list(parent) if size[find(n)] > scrap}


def moor_ferries(net, crossings):
    """Join each ferry to the roads. Many end at a jetty whose service road isn't on the
    disc, or on a boarding lane that joins nothing else: a last ferry leg runs to the nearest
    junction of a real road network. A ferry that reaches none within MOORING is left out."""
    if not crossings:
        return
    roads = joined_junctions(net, [s for s in range(net.n_segs) if net.hw[s] != FERRY], SCRAP_ROADS)
    calls = collections.Counter(n for c in crossings if c for n in {net.a[c[0]], net.b[c[-1]]})
    loose = {n for n in calls if n not in roads and calls[n] == 1}
    near = {n: (MOORING, None) for n in loose}
    cell = lambda n: (net.x[n] // MOORING, net.y[n] // MOORING)
    around = collections.defaultdict(list)
    for n in loose:
        cx, cy = cell(n)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                around[(cx + i, cy + j)].append(n)
    for r in roads:
        for n in around.get(cell(r), ()):
            near[n] = min(near[n], (math.hypot(net.x[r] - net.x[n], net.y[r] - net.y[n]), r))
    gone = set()
    for c in crossings:
        ends = {net.a[c[0]], net.b[c[-1]]} & loose if c else ()
        if any(near[n][1] is None for n in ends):
            gone.update(c)
            continue
        for n in ends:
            net.add_seg(n, near[n][1], [], {"highway": FERRY}, 0)
    remove_segs(net, gone)


def remove_segs(net, gone):
    for name in ("a", "b", "shape", "group", "cls", "name", "refs", "hw", "way"):
        col = getattr(net, name)
        setattr(net, name, type(col)(v for s, v in enumerate(col) if s not in gone))


def drop_zero_length(net):
    """Two junctions that snap to the same point with nothing between them make a road of
    no length, which the factory never has: such pairs become one node. Returns the function
    that gives a node's new number."""
    parent = list(range(len(net.x)))

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n
    zero = set()
    for s in range(len(net.a)):
        a, b = net.a[s], net.b[s]
        if len(set(net.points(s))) == 1:
            zero.add(s)
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
    if not zero:
        return find
    keep = [s for s in range(len(net.a)) if s not in zero]
    for name in ("a", "b"):
        col = getattr(net, name)
        setattr(net, name, [find(col[s]) for s in keep])
    for name in ("shape", "group", "cls", "name", "refs", "hw", "way"):
        col = getattr(net, name)
        setattr(net, name, type(col)(col[s] for s in keep))
    # a road that now starts and ends at the merged node: gone if it has no shape, else
    # split in two at its middle point (the factory has no road whose ends meet)
    drop = set()
    for s in range(len(net.a)):
        if net.a[s] != net.b[s]:
            continue
        drop.add(s)
        sh = net.shape[s]
        if sh:
            m = len(sh) // 2
            mid = net.add_node(*sh[m])
            for a, b, part in ((net.a[s], mid, sh[:m]), (mid, net.b[s], sh[m + 1:])):
                net.a.append(a)
                net.b.append(b)
                net.shape.append(part)
                for name in ("group", "cls", "name", "refs", "hw", "way"):
                    getattr(net, name).append(getattr(net, name)[s])
    if drop:
        remove_segs(net, drop)
    return find


def part_shared_points(net):
    """Two junctions that aren't joined but snap to one point (a bridge over a crossroads)
    need a marker on the factory disc that isn't fully decoded. Moving one of them by a grid
    step or two (1-3 m) avoids needing it. About 30 nationwide."""
    taken = set()
    steps = [(i, j) for r in (1, 2, 3) for i in range(-r, r + 1) for j in range(-r, r + 1) if max(abs(i), abs(j)) == r]
    every = {(net.x[n], net.y[n]) for ends in (net.a, net.b) for n in ends}
    for n in sorted(set(net.a) | set(net.b)):
        here = (net.x[n], net.y[n])
        if here in taken:
            here = next(p for p in ((here[0] + i * Q, here[1] + j * Q) for i, j in steps) if p not in every)
            every.add(here)
            net.x[n], net.y[n] = here
        taken.add(here)


# ---- quadtree tiles ------------------------------------------------------------

class Level:
    def __init__(self, num, table, max_group, cell, max_size, min_size, detail, budget):
        self.num, self.table, self.max_group = num, table, max_group
        self.cell, self.max_size, self.min_size = cell, max_size, min_size
        self.detail, self.budget = detail, budget
        self.leaves = {}          # (x0, y0, w, h) -> Tile build record
        self.cells = {}           # (cx, cy) -> list of leaf keys


def seg_weight(net, s, detail):
    return (32 if detail else 26) + 6 * len(net.shape[s]) + 20 + (24 if detail else 0)


def cells_on_line(x1, y1, x2, y2, m):
    """Grid cells (size m) a straight edge touches (Amanatides-Woo walk)."""
    cx, cy = x1 // m, y1 // m
    ex, ey = x2 // m, y2 // m
    out = [(cx, cy)]
    dx, dy = x2 - x1, y2 - y1
    sx = 1 if dx > 0 else -1
    sy = 1 if dy > 0 else -1
    tx = ((cx + (sx > 0)) * m - x1) / dx if dx else math.inf
    ty = ((cy + (sy > 0)) * m - y1) / dy if dy else math.inf
    ddx = m / abs(dx) if dx else math.inf
    ddy = m / abs(dy) if dy else math.inf
    for _ in range(abs(ex - cx) + abs(ey - cy) + 2):
        if (cx, cy) == (ex, ey):
            break
        if tx <= ty:
            if tx == ty:     # through a corner: count both side cells too
                out.append((cx + sx, cy))
                out.append((cx, cy + sy))
                cy += sy
                ty += ddy
            cx += sx
            tx += ddx
        else:
            cy += sy
            ty += ddy
        out.append((cx, cy))
    return out


# Tiles are split the way the factory splits them: a square into two halves stacked one
# above the other (each twice as wide as tall), and such a half into two squares side by
# side. Every factory tile is a square or a 2:1 rectangle aligned to its own short side
# (7,220 squares, 2,378 rectangles); four-way splits made twice as many, half-full tiles.
# A tile is (x0, y0, w, h).

def halves(rect):
    x0, y0, w, h = rect
    if w == h:
        return (x0, y0, w, h // 2), (x0, y0 + h // 2, w, h // 2)
    return (x0, y0, w // 2, h), (x0 + w // 2, y0, w // 2, h)


MOST_ACROSS = 64        # no tile's side is under a 64th of its grid cell's, on any of the four discs


def can_split(rect, min_size, cell=0):
    """The smallest tile is min_size wide and min_size / 2 tall, or min_size square where
    that would be too small for the grid cell."""
    _x0, _y0, w, h = rect
    return h >= min_size and h // 2 >= cell // MOST_ACROSS if w == h else w // 2 >= min_size


# The factory's largest counts per tile (tools/carin_envelope.py): shape points 1,532 on
# the street level, 494-702 on levels 1-3; places (suburb records) 12 including the blank
# and the fence, so 10 real ones.
SHAPE_CAP = {6: 1500, 3: 690, 2: 690, 1: 450}
PLACE_CAP = 10
# roads and neighbouring tiles of a coarse tile. The factory's most: 510, 562, 632 roads and
# 6, 7, 8 neighbours. A coarse tile can't be split below the finer tile inside it, so level 2
# keeps to level 1's limit and level 3 nearly does
ROAD_CAP = {1: 505, 2: 505, 3: 540}
NEIGHBOUR_CAP = {1: 6, 2: 7, 3: 8}
# A coarse tile's child list (s8) is a slot grid: (w / slot) x (h / slot) slots, slot =
# the shortest side of any finer tile under it (header 0x5C). The factory never has more
# than 256 slots on level 3 or 128 on levels 1 and 2, so a coarse tile also splits when
# the finer tiles under it would need more.
SLOT_CAP = {3: 256, 2: 128, 1: 128}


def make_tiles(lines, lv, cover=(), places=None, finer_min=None, finer=None, too_big=frozenset()):
    """KD-tree leaves for a level from the weight of each polyline's points.
    cover: extra points that must fall inside some leaf even with no roads there (the
    centres of the finer level's tiles, so every finer tile has a parent, as on the
    factory disc). too_big: tiles to split whatever they hold."""
    pts = collections.defaultdict(float)     # (x // m, y // m) -> weight
    shp = collections.Counter()              # shape points per cell
    plc = collections.defaultdict(set)       # place ids per cell (street level)
    m = lv.min_size // 2                     # the smallest tile's short side
    for x, y in cover:
        pts[((x - OX) // m, (y - OY) // m)] += 0.001
    # calibrated on the Victoria build: about 50 bytes a road on the street level
    # (record, node, name entries), 38 on overview levels, 6 a shape point
    base = 52 if lv.detail else 38
    road_cap = ROAD_CAP.get(lv.num)
    roads_in = collections.defaultdict(set)     # roads touching each cell (coarse levels)
    for li, allp in enumerate(lines):
        w = (base + 6 * (len(allp) - 2)) / len(allp)
        for x, y in allp:
            pts[((x - OX) // m, (y - OY) // m)] += w
        for x, y in allp[1:-1]:
            shp[((x - OX) // m, (y - OY) // m)] += 1
        if places is not None and places[li] is not None:
            x, y = allp[len(allp) // 2]
            plc[((x - OX) // m, (y - OY) // m)].add(places[li])
        # every cell a road passes over must end up inside a tile
        for (x1, y1), (x2, y2) in zip(allp, allp[1:]):
            for cell in cells_on_line(x1 - OX, y1 - OY, x2 - OX, y2 - OY, m):
                pts[cell] += 0.001
                if road_cap:
                    roads_in[cell].add(li)

    by_top = collections.defaultdict(dict)
    k = lv.max_size // m
    for (i, j), v in pts.items():
        by_top[(i // k, j // k)][(i, j)] = v

    leaves = []
    # nesting: a coarse tile is never split through a finer tile, so every finer tile lies
    # inside one coarse tile (factory: all 6,442 street tiles inside their parent)
    fin = collections.defaultdict(list)
    for r in finer or ():
        fin[((r[0] - OX) // lv.max_size, (r[1] - OY) // lv.max_size)].append(r)

    def cuts(rect):
        x0, y0, w, h = rect
        for fx, fy, fw, fh in fin.get(((x0 - OX) // lv.max_size, (y0 - OY) // lv.max_size), ()):
            if fx < x0 + w and x0 < fx + fw and fy < y0 + h and y0 < fy + fh:
                if (w == h and fh > h // 2) or (w != h and fw > w // 2):
                    return True
        return False

    shape_cap = SHAPE_CAP.get(lv.num, 1500)

    slot_cap = SLOT_CAP.get(lv.num)

    def fits(cellpts, rect):
        if rect in too_big:
            return False
        if road_cap and len(set().union(*(roads_in.get(c, ()) for c in cellpts))) > road_cap:
            return False
        if sum(cellpts.values()) > lv.budget:
            return False
        if finer_min and slot_cap:
            v = min((finer_min[c] for c in cellpts if c in finer_min), default=None)
            if v and (rect[2] // v) * (rect[3] // v) > slot_cap:
                return False
        if sum(shp.get(c, 0) for c in cellpts) > shape_cap:
            return False
        if places is not None:
            seen = set()
            for c in cellpts:
                seen |= plc.get(c, set())
                if len(seen) > PLACE_CAP:
                    return False
        return True

    def split(rect, cellpts):
        if not cellpts:
            return
        if fits(cellpts, rect) or not can_split(rect, lv.min_size, lv.cell) or cuts(rect):
            leaves.append(rect)
            return
        for half in halves(rect):
            hx, hy, hw, hh = half
            gx, gy = (hx - OX) // m, (hy - OY) // m
            nx, ny = hw // m, hh // m
            sub = {c: v for c, v in cellpts.items() if gx <= c[0] < gx + nx and gy <= c[1] < gy + ny}
            split(half, sub)

    for (ti, tj), cellpts in by_top.items():
        split((OX + ti * lv.max_size, OY + tj * lv.max_size, lv.max_size, lv.max_size), cellpts)
    return leaves


class Locator:
    """Point -> leaf tile, for one level's leaves (a partition of the covered area)."""

    def __init__(self, leaves, max_size, min_size):
        self.max, self.min = max_size, min_size
        self.leaves = set(leaves)

    def find(self, x, y):
        ti, tj = (x - OX) // self.max, (y - OY) // self.max
        rect = (OX + ti * self.max, OY + tj * self.max, self.max, self.max)
        while True:
            if rect in self.leaves:
                return rect
            if not can_split(rect, self.min):
                return None
            a, b = halves(rect)
            rect = a if (a[0] <= x < a[0] + a[2] and a[1] <= y < a[1] + a[3]) else b


def clip(points, loc):
    """Polyline (snapped abs points) -> [(tile, [points])] pieces, consecutive pieces
    meeting at a crossing point on the shared edge (snapped to the 64 grid).

    A crossing is always computed from the original segment it lies on (not from the last
    crossing), so the same segment crossing the same edge line gives the same point on
    every tiling of the street level."""
    out = []
    cur = loc.find(*points[0])
    piece = [points[0]]
    for a, q in zip(points, points[1:]):
        while True:
            x0, y0, w, h = cur
            x1, y1 = x0 + w, y0 + h
            if x0 <= q[0] < x1 and y0 <= q[1] < y1:
                piece.append(q)
                break
            dx, dy = q[0] - a[0], q[1] - a[1]
            t = 1.0
            if dx > 0:
                t = min(t, (x1 - a[0]) / dx)
            elif dx < 0:
                t = min(t, (x0 - a[0]) / dx)
            if dy > 0:
                t = min(t, (y1 - a[1]) / dy)
            elif dy < 0:
                t = min(t, (y0 - a[1]) / dy)
            cx, cy = a[0] + dx * t, a[1] + dy * t
            # snap: the axis that hit the edge is exact, the other to the 64 grid
            ex = x1 if dx > 0 and abs(cx - x1) < 1e-6 * w + 1 else x0 if dx < 0 and abs(cx - x0) < 1e-6 * w + 1 else None
            ey = y1 if dy > 0 and abs(cy - y1) < 1e-6 * h + 1 else y0 if dy < 0 and abs(cy - y0) < 1e-6 * h + 1 else None
            cx = ex if ex is not None else OX + Q * round((cx - OX) / Q)
            cy = ey if ey is not None else OY + Q * round((cy - OY) / Q)
            cx = min(max(cx, x0), x1)
            cy = min(max(cy, y0), y1)
            c = (int(cx), int(cy))
            grazed = len(piece) == 1 and c == piece[0]   # only touched this tile at a corner
            if not grazed:
                piece.append(c)
                out.append((cur, piece))
            # next tile: step a little past the crossing along the segment
            n = math.hypot(dx, dy)
            nxt = loc.find(int(c[0] + (1 if dx > 0 else -1 if dx < 0 else 0) * max(1, abs(dx) / n * 4)),
                           int(c[1] + (1 if dy > 0 else -1 if dy < 0 else 0) * max(1, abs(dy) / n * 4)))
            if nxt is None:
                raise ValueError(f"no tile at {c}")
            if nxt == cur:
                # numeric corner case: the far point is in this tile after all
                if not grazed:
                    piece = out.pop()[1][:-1]
                piece.append(q)
                break
            cur = nxt
            piece = [c]
    out.append((cur, piece))
    return out

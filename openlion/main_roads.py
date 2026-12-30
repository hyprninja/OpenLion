"""Joining up the main roads, so that a route can run on them from end to end.

The unit plans a long trip on the wider road levels (mg1 to mg4), which hold only the roads of
that rank and up. On the factory cards each level is one network per landmass, for a driver who
obeys every one-way street and turn ban. Ranks taken from OpenStreetMap alone leave gaps: a
highway that is a plain street through a town, a carriageway that ends short of the next one, a
main road that can only be entered by a small street because the turn is banned. The widest
level alone came out in over a thousand pieces.

Here the streets that close those gaps move up to the level that needs them, and scraps not
worth a detour move down. Only ranks change; no road is added or taken away. Tasmania's roads
are joined to the mainland's by the ferry, which moves up with them (docs/45_route_planning.md).

It works on drives, not junctions, so that a banned turn is a step that isn't there. A drive is
a road piece travelled one way: 2 x piece from its a end, 2 x piece + 1 from its b end.
"""
import array
import collections
import heapq

from . import connectivity
from .mapfile import seginfo_fields
from .osm_import import FT

FERRY_CLASS, TRACK_CLASS, BUSWAY_CLASS = 9, 7, 8
UNSEALED_MARK = 3                   # restclass, as osm_import sets it
FEET_PER_KM = 1000 / FT
OWN_NETWORK_KM = 10_000             # a landmass with this much road keeps main roads of its own, ferry or not
# How many times longer a way may be to avoid a lesser road. Weaker preferences (1.2 for the next
# level down) took outback short cuts over dirt roads and left stretches of the main highways out.
NEXT_LEVELS = {1: 3, 2: 6}          # a road one or two levels down
STREET, LANE, LAST_RESORT = 10, 20, 40      # a street, an unnamed one, a track or ferry
UNSEALED = 3                        # times this again
GAP = 3 * FEET_PER_KM               # lesser street worth taking in where two main roads stop short of each other
WORTHWHILE = 3                      # if the way round on main roads is this many times longer


def join(g, si_records, own_network_km=OWN_NETWORK_KM, log=lambda text: None):
    """Change road ranks in place until each level is one network a car can drive into and out of."""
    net = _Network(g, si_records)
    before = bytes(net.rank)
    mains = net.find_landmasses(own_network_km)
    for level in (4, 3, 2, 1):
        main, mains = _join_level(net, level, mains)
        if level > 1:
            _close_gaps(net, level, main)
        up = sum(net.feet[s] for s in range(g.n_segs) if before[s] < level <= net.rank[s])
        down = sum(net.feet[s] for s in range(g.n_segs) if net.rank[s] < level <= before[s])
        log(f"mg{level}: {up / FEET_PER_KM:,.0f} km of road moved up to join it, {down / FEET_PER_KM:,.0f} km moved down")
    net.rank_ferries()
    net.store(si_records)


def legal_moves(g, ways):
    """Every move from one drive to the next that one-way streets and turn bans allow, as two
    arrays, from and to. ways: per road, 1 if it is open from a to b, plus 2 if from b to a."""
    starts, ends = array.array("i"), array.array("i")
    for drive in range(2 * g.n_segs):
        s, backwards = drive >> 1, drive & 1
        if not ways[s] >> backwards & 1:
            continue
        n = g.seg_a[s] if backwards else g.seg_b[s]
        banned = g.seg_restr[s][not backwards] if g.seg_restr[s] else 0
        for k, t in enumerate(g.node_arms[n]):
            way = g.seg_a[t] != n
            if ways[t] >> way & 1 and not banned >> k & 1:
                starts.append(drive)
                ends.append(2 * t + way)
    return starts, ends


class _Network:
    """The road graph as a driver meets it, with the ranks in an array of their own."""

    def __init__(self, g, si_records):
        self.g, self.a, self.b, self.feet = g, g.seg_a, g.seg_b, g.seg_len
        records = [seginfo_fields(v) for v in si_records]
        self.rank = bytearray(records[i]["rank"] for i in g.seg_info)
        self.cls = bytearray(records[i]["class"] for i in g.seg_info)
        self.unsealed = bytearray(records[i]["restclass"] == UNSEALED_MARK for i in g.seg_info)
        self.ways = bytearray(records[i]["drivable_lower"] | records[i]["drivable_upper"] << 1       # 1: a to b, 2: b to a
                              for i in g.seg_info)

        starts, ends = legal_moves(g, self.ways)
        self.next = connectivity.leading_on(2 * g.n_segs, starts, ends)
        self.previous = connectivity.leading_on(2 * g.n_segs, ends, starts)

    def onward(self, drive):
        """The drives a car can go on to."""
        first, to = self.next
        return to[first[drive]:first[drive + 1]]

    def back(self, drive):
        """The drives a car can have come from."""
        first, to = self.previous
        return to[first[drive]:first[drive + 1]]

    def drives(self, roads):
        return [2 * s + way for s in roads for way in (0, 1) if self.ways[s] >> way & 1]

    def find_landmasses(self, own_network_km):
        """Finds the networks that have main roads of their own; self.land then gives each drive's.
        A road that isn't in both directions cut off from them can be joined to any level; the others
        are streets from here on. -> a None for each landmass (see _join_level)."""
        drives = self.drives(range(self.g.n_segs))
        part, _ = connectivity.round_trips(*self.next)
        feet = collections.Counter()
        for drive in drives:
            feet[part[drive]] += self.feet[drive >> 1] / 2
        own = [p for p, length in feet.most_common() if length >= own_network_km * FEET_PER_KM] or [p for p, _ in feet.most_common(1)]
        number = {p: k for k, p in enumerate(own)}
        self.land = array.array("b", (number.get(p, -1) for p in part))
        for s in range(self.g.n_segs):
            if self.rank[s] and self.land[2 * s] < 0 and self.land[2 * s + 1] < 0:
                self.rank[s] = 0
        return [None] * len(own)

    def level_drives(self, level):
        """The drives on a level that can be joined."""
        return [drive for drive in self.drives(s for s in range(self.g.n_segs) if self.rank[s] >= level)
                if self.land[drive] >= 0]

    def costs(self, level):
        """What each road counts for on the way to a level: more if it isn't on the level yet."""
        return array.array("d", (feet * self._detour(s, level) for s, feet in enumerate(self.feet)))

    def _detour(self, s, level):
        if self.cls[s] == FERRY_CLASS:
            return LAST_RESORT
        if self.rank[s] >= level:
            return 1
        if self.rank[s]:
            detour = NEXT_LEVELS.get(level - self.rank[s], NEXT_LEVELS[2])
        elif self.cls[s] in (TRACK_CLASS, BUSWAY_CLASS):
            detour = LAST_RESORT
        else:
            detour = STREET if any(self.g.seg_label[s]) else LANE
        return detour * (UNSEALED if self.unsealed[s] else 1)

    def missing(self, s, level):
        """Feet of road the level would have to take in; a ferry is no road."""
        return self.feet[s] if self.rank[s] < level and self.cls[s] != FERRY_CLASS else 0

    def rank_ferries(self):
        """A ferry is as important as the lesser of the roads it joins, or more if it joined a level."""
        by_place = collections.defaultdict(list)
        ferries = [s for s in range(self.g.n_segs) if self.cls[s] == FERRY_CLASS]
        for s in ferries:
            by_place[self.a[s]].append(s)
            by_place[self.b[s]].append(s)
        ashore = {n: max((self.rank[s] for s in self.g.node_arms[n] if self.cls[s] != FERRY_CLASS), default=None) for n in by_place}
        done = set()
        for first in ferries:
            if first in done:
                continue
            legs = [first]
            done.add(first)
            for s in legs:              # a ferry's legs hang together where no road lands
                for n in (self.a[s], self.b[s]):
                    more = [t for t in by_place[n] if t not in done] if ashore[n] is None else []
                    done.update(more)
                    legs += more
            landings = [ashore[n] for s in legs for n in (self.a[s], self.b[s]) if ashore[n] is not None]
            for s in legs:
                self.rank[s] = max(self.rank[s], min(landings, default=0))

    def store(self, si_records):
        """Write the ranks back: a road whose rank changed points at a record with the new one."""
        number = {v: i for i, v in enumerate(si_records)}
        for s, i in enumerate(self.g.seg_info):
            v = si_records[i] & ~7 | self.rank[s]
            if v not in number:
                number[v] = len(si_records)
                si_records.append(v)
            self.g.seg_info[s] = number[v]


def _join_level(net, level, mains):
    """Join the level's roads to its main network on each landmass, or move them down. mains: a
    drive on the next wider level's main network per landmass, or None -> (1 per drive on this
    level's, a drive on each)."""
    while True:             # a street that moved up for one direction may need joining in the other
        drives = net.level_drives(level)
        main, mains = _main_networks(net, level, drives, mains)
        off = [drive for drive in drives if not main[drive]]
        if not off:
            return main, mains
        _join_pieces(net, level, main, drives, _pieces(net, off))       # each time the network grows or the level shrinks


def _join_pieces(net, level, main, drives, pieces):
    cost, needed = net.costs(level), set()
    nearest = list(zip(*(_from_network(net, main, drives, pieces, step, cost) for step in (net.onward, net.back))))
    order = sorted((sum(_gap(net, main, way, level) for way in ways), k) for k, ways in enumerate(nearest))
    for _, k in order:                          # outwards, so that a far road finds the gaps on its way closed already
        piece, ways = pieces[k], nearest[k]
        round_trip = sum(_gap(net, main, way, level) for way in ways)
        length = sum(net.feet[drive >> 1] / net.ways[drive >> 1].bit_count() for drive in piece)
        spare = not any(main[drive ^ 1] or drive >> 1 in needed for drive in piece)     # else the road's other direction needs it
        if spare and round_trip / 2 > length:
            _move_down(net, level, main, piece)     # a scrap shorter than what would join it
            continue
        links = (_fewest_ways(net, piece, ways[0], main, net.back, net.onward, cost, level)
                 | _fewest_ways(net, piece, ways[1], main, net.onward, net.back, cost, level))
        for drive in links:
            net.rank[drive >> 1] = max(net.rank[drive >> 1], level)
            needed.add(drive >> 1)
        for drive in links.union(piece):
            main[drive] = 1                     # joined both ways: part of the network from here on


def _move_down(net, level, main, drives):
    for s in {drive >> 1 for drive in drives}:
        if not (main[2 * s] or main[2 * s + 1]):
            net.rank[s] = level - 1


def _main_networks(net, level, drives, mains):
    """The biggest part of the level on each landmass where every drive leads to every other (the
    one that holds the wider level's network, if there is one): (1 per drive in it, a drive of each)."""
    on_level = bytearray(2 * net.g.n_segs)
    for drive in drives:
        on_level[drive] = 1
    starts, ends = array.array("i"), array.array("i")
    for drive in drives:
        for other in net.onward(drive):
            if on_level[other]:
                starts.append(drive)
                ends.append(other)
    part, sizes = connectivity.round_trips(*connectivity.leading_on(len(on_level), starts, ends))
    best = list(mains)
    for drive in drives:
        land = net.land[drive]
        if mains[land] is None and (best[land] is None or sizes[part[drive]] > sizes[part[best[land]]]):
            best[land] = drive
    chosen = {part[drive] for drive in best if drive is not None}
    main = bytearray(2 * net.g.n_segs)
    for drive in drives:
        main[drive] = part[drive] in chosen
    return main, best


def _pieces(net, drives):
    """These drives in groups that hang together, whichever way they lead."""
    number = {drive: k for k, drive in enumerate(drives)}
    piece = connectivity.pieces(len(drives), ((k, number[other]) for drive, k in number.items()
                                              for other in (drive ^ 1, *net.onward(drive)) if other in number))
    out = collections.defaultdict(list)
    for drive, k in number.items():
        out[piece[k]].append(drive)
    return list(out.values())


def _from_network(net, main, drives, pieces, step, cost):
    """For each piece, the drives on the cheapest way between it and a main network, from the piece on."""
    piece_of = {drive: k for k, piece in enumerate(pieces) for drive in piece}
    best, came_by = array.array("d", [float("inf")]) * len(main), array.array("i", [-1]) * len(main)
    heap, ways = [], {}
    for drive in drives:
        if main[drive]:
            best[drive] = 0
            heap.append((0, drive))
    while heap and len(ways) < len(pieces):
        so_far, drive = heapq.heappop(heap)
        if so_far > best[drive]:
            continue
        k = piece_of.get(drive)
        if k is not None and k not in ways:
            way, at = [], drive
            while at >= 0:
                way.append(at)
                at = came_by[at]
            ways[k] = way
        for other in step(drive):
            total = so_far + cost[other >> 1]
            if total < best[other]:
                best[other], came_by[other] = total, drive
                heapq.heappush(heap, (total, other))
    return [ways[k] for k in range(len(pieces))]


def _nearest(start, step, arrived, cost):
    """The drives on the cheapest way from this one to one that has arrived."""
    best, came_by, heap = {start: 0}, {start: None}, [(0, start)]
    while True:             # it is on a landmass's road network, so there is a way
        so_far, drive = heapq.heappop(heap)
        if so_far > best[drive]:
            continue
        if arrived(drive):
            way = []
            while drive is not None:
                way.append(drive)
                drive = came_by[drive]
            return way
        for other in step(drive):
            total = so_far + (0 if arrived(other) else cost[other >> 1])
            if other not in best or total < best[other]:
                best[other], came_by[other] = total, drive
                heapq.heappush(heap, (total, other))


def _off_network(main, way):
    """The part of a way before it meets the main network, which may have grown since."""
    for drive in way:
        if main[drive]:
            return
        yield drive


def _gap(net, main, way, level):
    return sum(net.missing(drive >> 1, level) for drive in _off_network(main, way))


def _fewest_ways(net, piece, nearest, main, towards, onward, cost, level):
    """The drives that carry traffic from the main network to all of a piece: the nearest way, then
    more for what the level's own roads don't reach from there, starting with those nothing else on
    the level leads to. (With the two steps swapped: from all of the piece to the network.)"""
    out, served = set(), set()

    def serve(way):
        out.update(way)
        for drive in way:               # everything the level's own roads reach from here
            if drive not in served and not main[drive]:
                served.add(drive)
                way += [other for other in onward(drive) if net.rank[other >> 1] >= level]

    serve(list(_off_network(main, nearest)))
    for first in _upstream_first(piece, onward):
        if first not in served:
            way = _nearest(first, towards, lambda drive: main[drive] or drive in served, cost)
            serve([drive for drive in way if not main[drive]])
    return out


def _upstream_first(piece, onward):
    """Drives in the order a depth-first walk finishes them, last first: a drive that leads to
    others without a way back comes before them."""
    inside, seen, finished = set(piece), set(), []
    for root in sorted(piece):
        if root in seen:
            continue
        seen.add(root)
        work = [(root, onward(root))]
        while work:
            drive, links = work[-1]
            for other in links:
                if other in inside and other not in seen:
                    seen.add(other)
                    work.append((other, onward(other)))
                    break
            else:
                finished.append(drive)
                work.pop()
    return finished[::-1]


def _close_gaps(net, level, main):
    """A main road that stops at a short stretch of lesser street, with the next main road on the far
    side: take in the stretch, unless staying on main roads is about as short."""
    def lesser(drive):
        return net.rank[drive >> 1] < level and net.cls[drive >> 1] != FERRY_CLASS

    main_roads = {drive >> 1 for drive, on in enumerate(main) if on}
    roads_at = collections.Counter(n for s in main_roads for n in (net.a[s], net.b[s]))
    for drive in net.drives(sorted(main_roads)):
        if not main[drive] or roads_at[(net.a if drive & 1 else net.b)[drive >> 1]] > 1:
            continue
        way = _short_cut(net, drive, lesser, lambda other, own=drive ^ 1: main[other] and other != own, GAP)
        if not way:
            continue
        streets, far_side = way[:-1], way[-1]
        gap = sum(net.feet[other >> 1] for other in streets)
        if _short_cut(net, drive, main.__getitem__, far_side.__eq__, gap * WORTHWHILE) or not _way_back(net, streets, main):
            continue
        for other in streets:
            net.rank[other >> 1] = level
            for each in net.drives([other >> 1]):
                main[each] = 1


def _way_back(net, streets, main):
    """Whether the other direction of these streets, where it is allowed, leads from main road to main road."""
    back = [drive ^ 1 for drive in reversed(streets) if net.ways[drive >> 1] == 3]
    return not back or (len(back) == len(streets) and any(main[other] for other in net.back(back[0]))
                        and any(main[other] for other in net.onward(back[-1]))
                        and all(b in net.onward(a) for a, b in zip(back, back[1:])))


def _short_cut(net, start, allowed, arrived, limit):
    """The drives on the shortest way from start over allowed drives to one that has arrived, that
    one last and start left out; [] if there are more than limit feet in between."""
    best, came_by, heap = {start: 0}, {}, [(0, start)]
    while heap:
        so_far, drive = heapq.heappop(heap)
        if drive != start and arrived(drive):
            way = []
            while drive != start:
                way.append(drive)
                drive = came_by[drive]
            return way[::-1]
        for other in net.onward(drive):
            there = arrived(other)
            total = so_far + (0 if there else net.feet[other >> 1])
            if (there or allowed(other)) and total <= limit and total < best.get(other, limit + 1):
                best[other], came_by[other] = total, drive
                heapq.heappush(heap, (total, other))
    return []

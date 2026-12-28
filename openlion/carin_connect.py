"""Joining up the road networks of a VY/VZ disc.

On the factory disc the roads of level 1, of level 2 and (but for three scraps) of level 3
each form one connected network, Tasmania included by ferry, so a route can run on the main
roads from end to end. Road importance in OSM has gaps: a highway that is a plain street
through a town, a carriageway that stops short of the next one. Picked by importance alone,
level 1 came out in 1,223 pieces (doc 34). Here the streets that close those gaps move up to
the level that needs them, and roads nothing can reach move down to the street level.

The street level is one network too: only 166 of the factory's 1,161,715 streets can't be both
reached and left. Ours left out service lanes and tracks, and with them the only way to or from
22,163 streets. join_streets puts back the lanes that are needed and no others.
"""
import collections
import heapq

from . import carin_net as cn

STREET_GROUP = 4                    # on the street level only
SQUARE = 0x300000                   # the biggest tile of levels 1-3
DETOUR = {2: 1.2, 3: 1.5}           # how much longer a way may be to avoid a lesser road
MINOR_DETOUR = {"tertiary": 2, "tertiary_link": 2, "service": 6, "track": 10}
STREET_DETOUR = 3
GAP = 3000                          # metres of lesser street worth taking in at a dead end
WORTHWHILE = 3                      # if the way round on main roads is this many times longer


def join_levels(net, log=lambda text: None):
    metres = [cn.line_metres(net.points(s)) for s in range(net.n_segs)]
    leaving, entering = _directed(net)
    for top in (1, 2, 3):
        raised = _fill_empty_squares(net, top) if top + 1 < STREET_GROUP else 0
        joined, lowered = _join(net, top, metres, leaving, entering)
        closed = _close_gaps(net, top, metres, leaving, entering)
        log(f"level {top}: {raised + joined + closed:,} roads moved up to join the network, {lowered:,} moved down")


def join_streets(net, wanted=lambda s: True, log=lambda text: None):
    """The street level: the zoomed-out levels' roads, every street that is wanted (on a
    state disc, the state's own) and whatever lane or neighbouring street joins them up."""
    for s in range(net.n_segs):
        if net.group[s] == STREET_GROUP and not wanted(s):
            net.group[s] = cn.LANE_GROUP
    metres = [cn.line_metres(net.points(s)) for s in range(net.n_segs)]
    leaving, entering = _directed(net)
    joined, cut_off = _join(net, STREET_GROUP, metres, leaving, entering)
    log(f"street level: {joined:,} lanes and border streets added to join up streets; "
        f"{cut_off:,} streets nothing leads to")


def thin_unnamed(net, given):
    """Take unnamed streets off the disc, except those that other streets depend on, which
    are returned. The ways to a street that can't be both reached and left stay too."""
    hard_to_reach = {n for s in net.stranded if net.group[s] <= STREET_GROUP for n in (net.a[s], net.b[s])}
    unnamed = {s for s in given if hard_to_reach.isdisjoint((net.a[s], net.b[s]))}
    for s in unnamed:
        net.group[s] = cn.LANE_GROUP
    metres = [cn.line_metres(net.points(s)) for s in range(net.n_segs)]
    _join(net, STREET_GROUP, metres, *_directed(net, lambda s: net.group[s] <= STREET_GROUP or s in unnamed))
    return given - {s for s in unnamed if net.group[s] > STREET_GROUP}


def _directed(net, usable=lambda s: True):
    """Per junction, the (junction, road) pairs that can be driven to, and from."""
    leaving = [[] for _ in net.x]
    entering = [[] for _ in net.x]
    for s in filter(usable, range(net.n_segs)):
        a, b, one_way = net.a[s], net.b[s], net.cls[s] >> 4 & 3
        if one_way != 2:
            leaving[a].append((b, s))
            entering[b].append((a, s))
        if one_way != 1:
            leaving[b].append((a, s))
            entering[a].append((b, s))
    return leaving, entering


def _squares(net, s):
    return {((x - cn.OX) // SQUARE, (y - cn.OY) // SQUARE) for x, y in net.points(s)}


def _fill_empty_squares(net, top):
    """Where a level has no road at all but the next one has, that next road is the main
    road of its country."""
    held = {q for s in range(net.n_segs) if net.group[s] <= top for q in _squares(net, s)}
    raised = [s for s in range(net.n_segs) if net.group[s] == top + 1 and not _squares(net, s) <= held]
    for s in raised:
        net.group[s] = top
    return len(raised)


def _join(net, top, metres, leaving, entering):
    """Make the level's roads one network that can be driven both to and from everywhere."""
    level = [s for s in range(net.n_segs) if net.group[s] <= top]
    main = _largest_loop(net, level, leaving)
    outside = [s for s in level if not (net.a[s] in main and net.b[s] in main)]
    ends = {n for s in outside for n in (net.a[s], net.b[s])}

    def cost(s):
        if net.group[s] <= top:
            return metres[s]
        return metres[s] * DETOUR.get(net.group[s], MINOR_DETOUR.get(net.hw[s], STREET_DETOUR))
    missing = lambda s: metres[s] if net.group[s] > top else 0
    there, gap_there = _cheapest(main, ends, leaving, cost, missing)
    back, gap_back = _cheapest(main, ends, entering, cost, missing)
    joined = lowered = 0
    needed = set()
    on_level = lambda s: net.group[s] <= top
    for piece in _pieces(net, outside):
        linked = [s for s in piece if all(n in there and n in back for n in (net.a[s], net.b[s]))]
        stranded = set(piece).difference(linked)
        named = any(net.name[s] or net.refs[s] for s in stranded)
        for s in stranded:              # an unnamed scrap is no use to anyone on the street level
            net.group[s] = STREET_GROUP if top < STREET_GROUP or named else cn.LANE_GROUP
        lowered += len(stranded)
        if top == STREET_GROUP:
            net.stranded |= stranded
        if not linked:
            continue
        junctions = {n for s in linked for n in (net.a[s], net.b[s])}
        round_trip = min(gap_there[n] for n in junctions) + min(gap_back[n] for n in junctions)
        if top < STREET_GROUP and round_trip / 2 > sum(metres[s] for s in linked) and needed.isdisjoint(linked):
            for s in linked:                # a scrap shorter than what would join it
                net.group[s] = top + 1
            lowered += len(linked)
            continue
        links = (_fewest_ways(net, linked, main, there, leaving, on_level)
                 | _fewest_ways(net, linked, main, back, entering, on_level))
        extra = [s for s in links if net.group[s] > top]
        for s in extra:
            net.group[s] = top
        joined += len(extra)
        needed |= links
    return joined, lowered


def _close_gaps(net, top, metres, leaving, entering):
    """A main road that stops at a short stretch of lesser street, with the next main road on
    the far side: take in the stretch, unless staying on main roads is about as short."""
    on_level = lambda s: net.group[s] <= top
    roads_at = collections.Counter(n for s in range(net.n_segs) if on_level(s) for n in (net.a[s], net.b[s]))
    closed = 0
    for end in sorted(n for n, count in roads_at.items() if count == 1):
        for links in (leaving, entering):
            way = _nearest(end, links, metres, lambda s: not on_level(s), roads_at, GAP)
            if way is None:
                continue
            gap, far_end, streets = way
            if _nearest(end, links, metres, on_level, {far_end}, gap * WORTHWHILE) is None:
                for s in streets:
                    net.group[s] = top
                    roads_at.update((net.a[s], net.b[s]))
                closed += len(streets)
    return closed


def _nearest(start, links, metres, allowed, targets, limit):
    """(metres, junction, roads) of the shortest way over allowed roads to a target."""
    heap, came_by, settled = [(0, start)], {start: None}, set()
    best = {start: 0}
    while heap:
        so_far, n = heapq.heappop(heap)
        if n in settled:
            continue
        settled.add(n)
        if n != start and n in targets:
            end, roads = n, []
            while came_by[n]:
                n, road = came_by[n]
                roads.append(road)
            return so_far, end, roads
        for other, s in links[n]:
            total = so_far + metres[s]
            if total <= limit and allowed(s) and total < best.get(other, limit + 1):
                best[other] = total
                came_by[other] = (n, s)
                heapq.heappush(heap, (total, other))
    return None


def _pieces(net, roads):
    """Roads grouped into connected pieces, the one with the most roads first."""
    at = collections.defaultdict(list)
    for s in roads:
        at[net.a[s]].append(s)
        at[net.b[s]].append(s)
    out, seen = [], set()
    for first in roads:
        if first in seen:
            continue
        seen.add(first)
        piece = [first]
        for s in piece:
            for o in at[net.a[s]] + at[net.b[s]]:
                if o not in seen:
                    seen.add(o)
                    piece.append(o)
        out.append(piece)
    return sorted(out, key=len, reverse=True)


def _fewest_ways(net, piece, main, came_by, onward, on_level):
    """Roads that carry traffic from the main network to all of a piece, starting with the
    junctions nothing else on the level leads to: one way in often serves the lot."""
    junctions = {n for s in piece for n in (net.a[s], net.b[s])}
    out, reached = set(), set()
    for n in _upstream_first(junctions, onward, on_level):
        if n in reached:
            continue
        walk = [n]
        while n not in main:
            n, road = came_by[n]
            out.add(road)
            walk.append(n)
        for n in walk:                  # everything the level's own roads reach from here
            if n in reached or n in main:
                continue
            reached.add(n)
            walk += [other for other, s in onward[n] if on_level(s)]
    return out


def _upstream_first(junctions, onward, on_level):
    """Junctions in the order a depth-first walk finishes them, last first: a junction that
    leads to others without a way back comes before them."""
    seen, finished = set(), []
    for root in sorted(junctions):
        if root in seen:
            continue
        seen.add(root)
        work = [(root, iter(onward[root]))]
        while work:
            n, links = work[-1]
            for other, s in links:
                if other in junctions and other not in seen and on_level(s):
                    seen.add(other)
                    work.append((other, iter(onward[other])))
                    break
            else:
                finished.append(n)
                work.pop()
    return finished[::-1]


def _cheapest(sources, wanted, links, cost, missing):
    """Cheapest ways from the sources, for every junction settled before the last wanted one:
    ({junction: (previous junction, road)}, {junction: metres of the way not on the level})."""
    best = dict.fromkeys(sources, 0)
    came_by = {n: None for n in sources}
    gap = dict.fromkeys(sources, 0)
    heap = [(0, n) for n in sources]
    heapq.heapify(heap)
    left = len(wanted.difference(sources))
    settled = set()
    while heap and left:
        so_far, n = heapq.heappop(heap)
        if n in settled:
            continue
        settled.add(n)
        left -= n in wanted and n not in sources
        for other, s in links[n]:
            total = so_far + cost(s)
            if other not in best or total < best[other]:
                best[other] = total
                came_by[other] = (n, s)
                gap[other] = gap[n] + missing(s)
                heapq.heappush(heap, (total, other))
    return {n: came_by[n] for n in settled}, gap


def _largest_loop(net, roads, leaving):
    """The junctions of the biggest part of the level where every junction can be driven to
    from every other (Tarjan's strongly connected components, without recursion)."""
    on = set(roads)
    order, low, stack, waiting = {}, {}, [], set()
    largest = set()
    for root in {n for s in roads for n in (net.a[s], net.b[s])}:
        if root in order:
            continue
        work = [(root, iter(leaving[root]))]
        order[root] = low[root] = len(order)
        stack.append(root)
        waiting.add(root)
        while work:
            n, links = work[-1]
            for other, s in links:
                if s not in on:
                    continue
                if other not in order:
                    order[other] = low[other] = len(order)
                    stack.append(other)
                    waiting.add(other)
                    work.append((other, iter(leaving[other])))
                    break
                if other in waiting:
                    low[n] = min(low[n], order[other])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[n])
                if low[n] == order[n]:
                    part = set()
                    while n not in part:
                        part.add(stack.pop())
                    waiting -= part
                    if len(part) > len(largest):
                        largest = part
    return largest

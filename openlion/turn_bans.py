"""Turn bans: which OpenStreetMap ones count for a car, and how the map stores them.

As on the factory cards (report 30), a ban at one junction is a bit in the road's mask of
forbidden exits. A ban on a drive over three or more roads, such as a U-turn across the link in
a median, is a record in the turn list, stored from its first road and, backwards, from its last.
"""
import collections
import itertools
import re

from .graph import shared
from .mapwrite import TURN_RES_MAX_ARMS

CARS = {"motorcar", "motor_vehicle", "vehicle"}
# older ways to give a ban's hours; the newer one is "no_left_turn @ (07:00-09:00)"
HOURS = ("hour_on", "hour_off", "day_on", "day_off", "opening_hours", "restriction_hours")
CONDITION = re.compile(r"([^@()]*)@\s*(\([^)]*\)|[^;]*)")       # "no_left_turn @ (Mo-Fr 07:00-09:00; PH off)"
TIME = re.compile(r"\d:\d\d|\b(Mo|Tu|We|Th|Fr|Sa|Su|PH|SH|sunrise|sunset)\b")      # and not (length>12.5)


def read(tags, members):
    """An OSM relation as bans [(kind, from way, via, to way)]: via is a node id, or a tuple of way
    ids. members: [(role, "n" / "w" / "r", id)]. Nothing comes of a ban that holds at certain
    hours only or that cars are exempt from: the map can't say so, and would ban the turn always."""
    kind = tags.get("restriction:motorcar") or tags.get("restriction") or ""
    part_time = any(_at_certain_hours(tags, k) & {"none", kind} for k in ("restriction", "restriction:motorcar"))
    part_time |= bool(_at_certain_hours(tags, "except") & (CARS | {"yes"}))
    exempt = tags.get("except", "").replace(",", ";").replace(" ", "").split(";")
    if (tags.get("type") != "restriction" or not kind.startswith(("no_", "only_")) or "@" in kind
            or CARS.intersection(exempt) or part_time or any(k in tags for k in HOURS)):
        return []
    ways = lambda role: [i for r, t, i in members if (r, t) == (role, "w")]     # noqa: E731
    nodes = [i for r, t, i in members if (r, t) == ("via", "n")]
    via = nodes[0] if len(nodes) == 1 else tuple(ways("via"))
    return [(kind, frm, via, to) for frm, to in itertools.product(ways("from"), ways("to"))] if via else []


def _at_certain_hours(tags, key):
    """What the tag says for certain hours only: {"bus", "motorcar"} of "bus;motorcar @ (Sa,Su)"."""
    return {word for words, when in CONDITION.findall(tags.get(key + ":conditional", "")) if TIME.search(when)
            for word in re.split(r"[;,\s]+", words)}


def ways_named(bans):
    """The ids of all ways the bans mention."""
    return {w for _, frm, via, to in bans for w in (frm, to, *(via if isinstance(via, tuple) else ()))}


def apply(g, si_records, bans, pieces, junction, stats, parts, connectors):
    """Put the bans on the graph. pieces: {way id: its segments}; junction: node id -> graph node or None.
    parts: {junction that had too many roads: the junctions it was split into}; connectors: the roads between
    those. A ban that would leave a driver no way on is dropped."""
    roads = _Roads(g, si_records, parts, connectors)
    at_once, chains = collections.defaultdict(set), collections.defaultdict(set)
    for kind, frm, via, to in bans:
        if isinstance(via, tuple):
            drive = roads.drive_over(pieces.get(frm, ()), {s for w in via for s in pieces.get(w, ())}, pieces.get(to, ()))
        else:
            drive = roads.drive_through(pieces.get(frm, ()), junction(via), pieces.get(to, ()))
        if drive is None:
            stats["restrictions skipped (no such turn)"] += 1
            continue
        segs, nodes = drive
        # "only" closes the other exits all through the last junction, which can be several
        reached = max(k for k, s in enumerate(segs[:-1]) if s not in connectors)
        for k in [len(nodes) - 1] if kind.startswith("no_") else range(reached, len(nodes)):
            arms, on = g.node_arms[nodes[k]], segs[k + 1]
            banned = {on} if kind.startswith("no_") else set(arms) - {on}
            (chains if k else at_once)[segs[:k + 1], nodes[:k + 1]].update(arms.index(s) for s in banned)
    for ((came,), (n,)), exits in at_once.items():
        roads.ban_exits(came, n, exits, stats)
    for (segs, nodes), exits in chains.items():
        roads.ban_chain(segs, nodes, exits, stats)


class _Roads:
    """The graph as a driver meets it."""

    def __init__(self, g, si_records, parts, connectors):
        self.g, self.si, self.parts, self.connectors = g, si_records, parts, connectors

    def leaves(self, s, n):
        """Can a car drive out of junction n along s?"""
        return bool(self.si[self.g.seg_info[s]] >> (8 if self.g.seg_a[s] == n else 9) & 1)

    def arrives(self, s, n):
        return bool(self.si[self.g.seg_info[s]] >> (8 if self.g.seg_b[s] == n else 9) & 1)

    def mask(self, s, n):
        """The forbidden exits of junction n for a car arriving on s, one bit per arm."""
        return (self.g.seg_restr[s] or (0, 0))[self.g.seg_b[s] == n]

    def far_end(self, s, n):
        return self.g.seg_b[s] if self.g.seg_a[s] == n else self.g.seg_a[s]

    def drive_through(self, came, n, to):
        """((road in, road out), (junction,)) if exactly one pair of these roads fits, else None. At a split
        junction the connectors between the two roads are in there too."""
        ends = lambda s: (self.g.seg_a[s], self.g.seg_b[s])     # noqa: E731
        parts = self.parts.get(n, [n])
        came = [(s, p) for p in parts for s in came if p in ends(s) and self.arrives(s, p)]
        to = [(s, p) for p in parts for s in to if p in ends(s) and self.leaves(s, p)]
        if not len(came) == len(to) == 1:
            return None
        (first, start), (last, end) = came[0], to[0]
        drives = [((first,), (start,))]
        for segs, nodes in drives:
            if nodes[-1] == end:
                return segs + (last,), nodes
            drives += [(segs + (s,), nodes + (self.far_end(s, nodes[-1]),))
                       for s in self.g.node_arms[nodes[-1]] if s in self.connectors and s not in segs]

    def drive_over(self, came, via, to):
        """((first road, ... last road), (junctions between them)) of the shortest drive over the via
        roads, or None if there is none, or more than one place to start or end."""
        found = []
        for first in came:
            for start in (self.g.seg_a[first], self.g.seg_b[first]):
                if self.arrives(first, start):
                    found += self._onward(first, start, via, to)
        return found[0] if len(found) == 1 else None

    def _onward(self, first, start, via, to):
        todo, seen = collections.deque([((first,), (start,))]), {start}
        while todo:
            segs, nodes = todo.popleft()
            n = nodes[-1]
            exits = [s for s in self.g.node_arms[n] if s not in segs and self.leaves(s, n)]
            last = [s for s in exits if s in to]
            if last and any(s in via for s in segs[1:]):
                return [(segs + (s,), nodes) for s in last]
            for s in exits:
                if (s in via or s in self.connectors) and self.far_end(s, n) not in seen:
                    seen.add(self.far_end(s, n))
                    todo.append((segs + (s,), nodes + (self.far_end(s, n),)))
        return []

    def _all_banned(self, n, mask):
        return mask == (1 << len(self.g.node_arms[n])) - 1

    def ban_exits(self, came, n, exits, stats):
        mask = self.mask(came, n)
        wanted = mask | sum(1 << k for k in exits)
        if self._all_banned(n, wanted):
            stats["restrictions dropped (no way on)"] += 1
            return
        stats["turn restrictions"] += (wanted ^ mask).bit_count()
        left, right = self.g.seg_restr[came] or (0, 0)
        self.g.seg_restr[came] = shared((left, wanted) if self.g.seg_b[came] == n else (wanted, right))

    def ban_chain(self, segs, nodes, exits, stats):
        """segs: the roads up to the last junction; exits: the arms banned there after that drive."""
        g = self.g
        arms = [g.node_arms[n].index(s) for s, n in zip(segs[1:], nodes)]
        masks = [self.mask(s, n) for s, n in zip(segs, nodes)]
        if any(mask >> arm & 1 for arm, mask in zip(arms, masks)):
            return                      # a car can't get that far anyway
        back = g.node_arms[nodes[-1]].index(segs[-1])
        exits = {k for k in exits if k != back and not masks[-1] >> k & 1}
        only_way = all(self._all_banned(n, mask | 1 << arm) for n, mask, arm in zip(nodes, masks, arms))
        if only_way and self._all_banned(nodes[-1], masks[-1] | sum(1 << k for k in exits)):
            stats["restrictions dropped (no way on)"] += 1
            return
        if len(nodes) > TURN_RES_MAX_ARMS:
            stats["restrictions skipped (too long)"] += 1
            return
        for k in sorted(exits):
            drive = segs + (g.node_arms[nodes[-1]][k],)
            backwards = [g.node_arms[n].index(s) for s, n in zip(drive[-2::-1], nodes[::-1])]
            g.turns.append({"seg": drive[0], "via": nodes[0], "arms": arms + [k], "direction": 0})
            g.turns.append({"seg": drive[-1], "via": nodes[-1], "arms": backwards, "direction": 1})
            stats["turn restrictions over other roads"] += 1

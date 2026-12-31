"""Banned turns on a VY/VZ disc: reading them from OSM, matching them to roads, writing them
into the tiles. Synthetic data only."""
import gc
import os
import struct
import sys
import unittest
import weakref

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests"), os.path.join(ROOT, "tools", "carin_research")]
from openlion import carin_build as cb, carin_net as cn, carin_connect, carin_tile as ct, carin_turns  # noqa: E402
import extract_restrictions as er  # noqa: E402
import test_carin_build  # noqa: E402


NORTH, EAST, SOUTH, WEST = 11, 12, 13, 14           # ways into the crossroads at node 1
MIDDLE = cn.to_carin(test_carin_build.Network.X, test_carin_build.Network.Y)         # where that is


def crossroads(**tags):
    """Four streets meeting at node 1; tags: {"way11": {...}} to change one of them."""
    ends = {NORTH: (0, 700), EAST: (700, 0), SOUTH: (0, -700), WEST: (-700, 0)}
    way = test_carin_build.Network().way
    return [way(w, (w + 100, *ends[w]), (1, 0, 0), **dict({"name": f"street {w}"}, **tags.get(f"way{w}", {})))
            for w in ends]


def divided():
    """A divided road, eastbound (21, 22) and westbound (23, 24), with a gap (25) between."""
    way = test_carin_build.Network().way
    one = dict(highway="primary", oneway="yes", name="divided road")
    return [way(21, (1, -900, 0), (2, 0, 0), **one), way(22, (2, 0, 0), (3, 900, 0), **one),
            way(23, (4, 900, 20), (5, 0, 20), **one), way(24, (5, 0, 20), (6, -900, 20), **one),
            way(25, (2, 0, 0), (5, 0, 20), name="gap"), way(26, (5, 0, 20), (7, 0, 900), name="side street")]


def bans_of(ways, *restrictions):
    """[(from way, banned way)] and the network."""
    net = cn.build_net(ways, via=carin_turns.via_nodes(restrictions))
    bans = carin_turns.resolve(net, restrictions)
    return net, sorted((net.way[came], net.way[to]) for came, _n, to, _m in bans), bans


class Matching(unittest.TestCase):
    def test_a_ban_names_the_road_left_and_the_road_not_to_enter(self):
        net, ways, bans = bans_of(crossroads(), (False, WEST, 1, NORTH))
        self.assertEqual(ways, [(WEST, NORTH)])
        (_came, left, _to, entered), = bans
        self.assertEqual((net.x[left], net.y[left]), MIDDLE)
        self.assertEqual(left, entered)

    def test_only_this_way_bans_every_other_way_on(self):
        _net, ways, _bans = bans_of(crossroads(), (True, WEST, 1, EAST))
        self.assertEqual(ways, [(WEST, NORTH), (WEST, SOUTH)])

    def test_turns_a_one_way_street_already_rules_out_are_not_banned_again(self):
        # north runs towards the crossroads only; none of the factory's bans is against the arrow
        inwards = {"way11": {"oneway": "yes"}}
        self.assertEqual(bans_of(crossroads(**inwards), (False, WEST, 1, NORTH))[1], [])
        self.assertEqual(bans_of(crossroads(**inwards), (True, WEST, 1, EAST))[1], [(WEST, SOUTH)])
        outwards = {"way14": {"oneway": "-1"}}
        self.assertEqual(bans_of(crossroads(**outwards), (False, WEST, 1, NORTH))[1], [])

    def test_a_road_is_never_banned_from_itself(self):
        # 0 of 30,550 on the factory
        self.assertEqual(bans_of(crossroads(), (False, WEST, 1, WEST))[1], [])

    def test_a_road_running_through_the_junction_is_ambiguous(self):
        way = test_carin_build.Network().way
        through = way(30, (2, -700, 0), (1, 0, 0), (3, 700, 0))
        side = way(31, (1, 0, 0), (4, 0, 700))
        self.assertEqual(bans_of([through, side], (False, 30, 1, 31))[1], [])

    def test_missing_roads_and_junctions_are_ignored(self):
        self.assertEqual(bans_of(crossroads(), (False, WEST, 1, 99), (False, 99, 1, WEST), (False, WEST, 77, NORTH),
                                 (False, WEST, (98, 99), NORTH), (True, WEST, 1, 99))[1], [])

    def test_u_turn_through_the_gap_in_a_divided_road(self):
        net, ways, bans = bans_of(divided(), (False, 21, (25,), 24))
        self.assertEqual(ways, [(21, 24)])
        (came, left, to, entered), = bans
        self.assertEqual((left, entered), (net.b[came], net.a[to]))
        self.assertNotEqual(left, entered)

    def test_only_this_way_across_a_gap(self):
        self.assertEqual(bans_of(divided(), (True, 21, (25,), 26))[1], [(21, 24)])

    def test_two_roads_too_far_apart_are_left_out(self):
        # the factory's are at most 69 m apart on 99%; here the gap is 200 m
        way = test_carin_build.Network().way
        far = [way(1, (1, -900, 0), (2, 0, 0)), way(2, (2, 0, 0), (3, 0, 200)), way(3, (3, 0, 200), (4, 900, 200)),
               way(4, (2, 0, 0), (5, 900, 0)), way(5, (3, 0, 200), (6, -900, 200))]
        self.assertEqual(bans_of(far, (False, 1, (2,), 5))[1], [])


class Settling(unittest.TestCase):
    def settle(self, ways, *restrictions, without=()):
        net, _ways, bans = bans_of(ways, *restrictions)
        on_disc = {s for s in range(net.n_segs) if net.way[s] not in without}
        return sorted((net.way[c], net.way[t]) for c, _n, t, _m in carin_turns.settle(net, bans, on_disc))

    def test_both_roads_must_be_on_the_disc(self):
        ban = (False, WEST, 1, NORTH)
        self.assertEqual(self.settle(crossroads(), ban), [(WEST, NORTH)])
        self.assertEqual(self.settle(crossroads(), ban, without={NORTH}), [])
        self.assertEqual(self.settle(crossroads(), ban, without={WEST}), [])

    def test_a_road_always_keeps_one_way_on(self):
        bans = [(False, WEST, 1, to) for to in (NORTH, EAST, SOUTH)]
        self.assertEqual(len(self.settle(crossroads(), *bans)), 2)
        # "only straight on", but the road straight on isn't on the disc
        self.assertEqual(len(self.settle(crossroads(), (True, WEST, 1, EAST), without={EAST})), 1)

    def test_a_road_always_keeps_one_way_in(self):
        bans = [(False, came, 1, NORTH) for came in (WEST, EAST, SOUTH)]
        self.assertEqual(len(self.settle(crossroads(), *bans)), 2)


class WaysRound(unittest.TestCase):
    """A main road is not cut off from the zoomed-out levels by a turn that is banned there."""

    def network(self, *restrictions, north=9000, block=200, wide=400):
        # the highway (1-2-3) and the only way to the main road north (4) is a turn at node 2.
        # Beyond it the north road ends in a loop, so a driver can come back
        way, main = test_carin_build.Network().way, dict(highway="primary")
        ways = [way(1, (1, -9000, 0), (2, 0, 0), **main), way(2, (2, 0, 0), (3, 9000, 0), **main),
                way(3, (2, 0, 0), (4, 0, north / 3), name="north road", **main),
                way(4, (4, 0, north / 3), (5, 0, north), name="north road", **main),
                way(5, (3, 9000, 0), (6, 9900, 0), **main), way(6, (1, -9000, 0), (7, -9900, 0), **main),
                way(7, (2, 0, 0), (8, wide, -block), name="round the block"),
                way(8, (8, wide, -block), (9, 2 * wide, 0), name="round the block"),
                way(9, (9, 2 * wide, 0), (4, 0, north / 3), name="back street"),
                way(10, (8, wide, -block), (10, wide, -block - 700), name="another street")]
        net, _ways, net.bans = bans_of(ways, *restrictions)
        carin_connect.join_levels(net)
        carin_connect.join_turns(net, net.bans)
        return {net.name[s] for s in range(net.n_segs) if net.group[s] <= 1}

    def test_nothing_moves_without_bans(self):
        self.assertEqual(self.network(), {"test street", "north road"})

    def test_a_ban_with_another_way_on_the_level_moves_nothing(self):
        self.assertEqual(self.network((False, 1, 2, 3)), {"test street", "north road"})

    def test_the_way_round_moves_up(self):
        both = [(False, 1, 2, 3), (False, 2, 2, 3)]
        self.assertEqual(self.network(*both), {"test street", "north road", "round the block", "back street"})

    def test_a_scrap_shorter_than_the_way_round_moves_down_instead(self):
        # as join_levels does: a 300 m stub isn't worth 1.3 km of lesser streets on the level
        both = [(False, 1, 2, 3), (False, 2, 2, 3)]
        self.assertEqual(self.network(*both, north=300), {"test street"})
        # a longer road stays, however far the way round
        self.assertIn("north road", self.network(*both, north=1500, block=2000))
        # and so does a short one, when the way round is shorter still
        self.assertIn("north road", self.network(*both, north=800, block=50, wide=50))

    def test_a_ban_across_a_gap_moves_nothing(self):
        # the unit still offers the two turns the ban is made of one at a time
        net, _ways, net.bans = bans_of(divided(), (False, 21, (25,), 24))
        before = list(net.group)
        carin_connect.join_turns(net, net.bans)
        self.assertEqual([(left == entered) for _c, left, _b, entered in net.bans], [False])
        self.assertEqual(net.group, before)

    def test_both_halves_of_a_roundabout_come_with_a_two_way_road(self):
        # the ring is a lesser street, and one half of it, enough for one direction, is on the level already
        way, main = test_carin_build.Network().way, dict(highway="primary")
        ring = dict(highway="tertiary", junction="roundabout", oneway="yes", name="ring")
        net = cn.build_net([
            way(1, (1, -9000, 0), (2, -20, 0), **main), way(2, (3, 20, 0), (4, 9000, 0), **main),
            way(3, (2, -20, 0), (5, 0, -20), (3, 20, 0), **ring), way(4, (3, 20, 0), (6, 0, 20), (2, -20, 0), **ring),
            way(5, (5, 0, -20), (7, 0, -900), name="side street"), way(6, (6, 0, 20), (8, 0, 900), name="side street"),
            way(7, (1, -9000, 0), (9, 0, 9000), (4, 9000, 0), **main)])
        for s in range(net.n_segs):
            if net.group[s] == 2 or net.way[s] == 3:
                net.group[s] = 1
        carin_connect.join_turns(net, [])
        level = [s for s in range(net.n_segs) if net.group[s] <= 1]
        self.assertEqual(sorted(net.way[s] for s in level if net.name[s] == "ring"), [3, 3, 4, 4])
        self.assertNotIn("side street", {net.name[s] for s in level})
        drives = carin_connect._Drives(net, set())
        self.assertEqual({d for d in range(2 * net.n_segs) if d >> 1 in level and drives.legal(d)},
                         drives.main_network(level, 1))

    def test_a_long_road_out_is_joined_at_its_far_end_not_dropped_at_its_start(self):
        # the first 300 m alone aren't worth the 3 km loop of lesser streets there. The 70 km beyond
        # them are, and one turning place at the far end serves the lot
        way, main = test_carin_build.Network().way, dict(highway="primary")
        net = cn.build_net([
            way(1, (1, -9000, 0), (2, 0, 0), (3, 9000, 0), **main), way(2, (1, -9000, 0), (20, 0, -900), (3, 9000, 0), **main),
            way(3, (2, 0, 0), (4, 0, 300), name="road out", **main), way(4, (4, 0, 300), (5, 0, 70000), name="road out", **main),
            way(5, (4, 0, 300), (6, 1000, 1300), (4, 0, 300), name="near loop"),
            way(6, (5, 0, 70000), (7, 200, 70200), (8, 0, 70400), (5, 0, 70000), name="far loop")])
        for s in range(net.n_segs):
            net.group[s] = 1 if net.hw[s] == "primary" else 4
        carin_connect.join_turns(net, [])
        level = [s for s in range(net.n_segs) if net.group[s] <= 1]
        self.assertEqual({net.name[s] for s in level}, {"test street", "road out", "far loop"})
        drives = carin_connect._Drives(net, set())
        self.assertEqual({d for d in range(2 * net.n_segs) if d >> 1 in level and drives.legal(d)},
                         drives.main_network(level, 1))

    def test_a_road_that_ends_in_dead_ends_brings_the_shortest_along(self):
        way, main = test_carin_build.Network().way, dict(highway="primary")
        net = cn.build_net([
            way(1, (1, -9000, 0), (2, 0, 0), (3, 9000, 0), **main), way(2, (1, -9000, 0), (20, 0, -900), (3, 9000, 0), **main),
            way(3, (2, 0, 0), (4, 0, 9000), name="road out", **main),
            way(5, (4, 0, 9000), (5, 500, 9000), name="long dead end"), way(6, (4, 0, 9000), (6, -200, 9000), name="dead end")])
        for s in range(net.n_segs):
            net.group[s] = 1 if net.hw[s] == "primary" else 4
        carin_connect.join_turns(net, [])
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] <= 1}, {"test street", "road out", "dead end"})

    def beside_a_ring(self, *more, lanes=()):
        """A main ring that can be driven both ways, with more joined on at node 2."""
        way, main = test_carin_build.Network().way, dict(highway="primary")
        net = cn.build_net([way(1, (1, -9000, 0), (2, 0, 0), (3, 9000, 0), **main),
                            way(2, (1, -9000, 0), (20, 0, -900), (3, 9000, 0), **main),
                            way(9, (1, -9000, 0), (30, -12000, 0), **main), *more], lanes=list(lanes))
        for s in range(net.n_segs):
            if net.group[s] <= carin_connect.STREET_GROUP:
                net.group[s] = 1 if net.hw[s] == "primary" else 4
        return net

    def test_a_scrap_that_a_road_left_on_the_level_hangs_on_stays(self):
        # nothing comes back from the one-way road beyond it, so that one stays as it is
        way, main = test_carin_build.Network().way, dict(highway="primary")
        net = self.beside_a_ring(
            way(3, (2, 0, 0), (4, 0, 500), name="near", **main), way(4, (4, 0, 500), (8, 0, 5500), name="far", oneway="yes", **main),
            way(6, (4, 0, 500), (6, -6000, 500), (7, -6000, 6500), (4, 0, 500), name="long loop"))
        carin_connect.join_turns(net, [])
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] <= 1}, {"test street", "near", "far"})

    def test_a_short_dead_end_is_better_than_a_long_loop(self):
        way = test_carin_build.Network().way
        net = self.beside_a_ring(
            way(3, (2, 0, 0), (4, 0, 400), name="road out", highway="primary"), way(5, (4, 0, 400), (5, 200, 400), name="dead end"),
            way(6, (4, 0, 400), (6, -6000, 400), (7, -6000, 6400), (4, 0, 400), name="long loop"))
        carin_connect.join_turns(net, [])
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] <= 1}, {"test street", "road out", "dead end"})

    def test_a_dead_end_is_tried_when_the_loop_costs_too_much(self):
        way = test_carin_build.Network().way
        net = self.beside_a_ring(
            way(3, (2, 0, 0), (4, 0, 400), name="road out", highway="primary"), way(5, (4, 0, 400), (5, 200, 400), name="dead end"),
            way(6, (4, 0, 400), (6, -290, 400), (7, -290, 700), (4, 0, 400), name="loop"))
        carin_connect.join_turns(net, [])
        self.assertEqual({net.name[s] for s in range(net.n_segs) if net.group[s] <= 1}, {"test street", "road out", "dead end"})

    def test_a_lane_added_later_at_a_dead_end_is_allowed_for(self):
        # with the lane on the disc the road no longer ends there, and the unit won't turn round
        way = test_carin_build.Network().way
        net = self.beside_a_ring(way(3, (2, 0, 0), (4, 0, 9000), name="road out", highway="primary"),
                                 way(6, (5, 0, 9300), (6, 0, 9600), name="behind the lane"),
                                 lanes=[way(5, (4, 0, 9000), (5, 0, 9300), highway="service", name="")])
        net.bans = []
        cb.join_up(net, lambda s: ("testville", "test state"), None)
        level = [s for s in range(net.n_segs) if net.group[s] <= 1]
        drives = carin_connect._Drives(net, set())
        self.assertIn("road out", {net.name[s] for s in level})
        self.assertEqual({d for d in range(2 * net.n_segs) if d >> 1 in level and drives.legal(d)},
                         drives.main_network(level, 1))

    def test_the_unit_turns_round_only_where_no_street_at_all_goes_on(self):
        # its own route planner, on both the factory disc and ours (doc 36)
        way = test_carin_build.Network().way
        net = cn.build_net([way(1, (1, -900, 0), (2, 0, 0), highway="primary"), way(2, (2, 0, 0), (3, 900, 0))])
        drives = carin_connect._Drives(net, set())
        main, = (s for s in range(net.n_segs) if net.way[s] == 1)
        towards_the_street = 2 * main + (net.x[net.b[main]] < net.x[net.a[main]])
        self.assertEqual(drives.onward(towards_the_street, 1), [])
        self.assertEqual(drives.back(towards_the_street ^ 1, 1), [])
        self.assertEqual(drives.onward(towards_the_street ^ 1, 1), [towards_the_street])
        self.assertEqual(drives.back(towards_the_street, 1), [towards_the_street ^ 1])

    def test_every_step_on_is_a_step_back(self):
        # one-way roads, dead ends and a banned turn, each seen from both sides
        def turns(ways, *restrictions):
            net, _ways, bans = bans_of(ways, *restrictions)
            drives = carin_connect._Drives(net, {(came, banned, left) for came, left, banned, _entered in bans})
            legal = [d for d in range(2 * net.n_segs) if drives.legal(d)]
            on = {(d, after) for d in legal for after in drives.onward(d)}
            self.assertEqual(on, {(before, d) for d in legal for before in drives.back(d)})
            return {(net.way[d >> 1], net.way[after >> 1]) for d, after in on}
        banned = turns(crossroads(), (False, WEST, 1, NORTH))
        self.assertIn((WEST, EAST), banned)
        self.assertNotIn((WEST, NORTH), banned)
        self.assertIn((WEST, WEST), banned)         # turning round at the end of the street
        one_way = turns(divided())
        self.assertIn((21, 22), one_way)
        self.assertNotIn((22, 21), one_way)


def divided_crossroads(slip=False, east="primary", gap=20):
    """Two divided roads crossing, seen from the driver who comes from the north on 31 and may not turn left
    into 42 (eastbound). The four short roads between the halves (51-54) run round the middle. slip: a
    slip lane (61) from 30 to 43 cuts the corner. Traffic keeps left."""
    way = test_carin_build.Network().way
    one = dict(oneway="yes")
    ns, ew = dict(one, highway="primary", name="north road"), dict(one, highway=east, name="east road")
    ne, se, sw, nw = (1, gap, gap), (2, gap, 0), (3, 0, 0), (4, 0, gap)
    north, off = (10, gap, gap + 40), (11, gap + 40, gap)
    return [way(30, (12, gap, 900), north, **ns), way(31, north, ne, **ns), way(42, ne, off, **ew),
            way(43, off, (13, 900, gap), **ew), way(33, se, (14, gap, -900), **ns),
            way(34, (15, 0, -900), sw, **ns), way(35, nw, (16, 0, 900), **ns),
            way(44, (17, 900, 0), se, **ew), way(45, sw, (18, -900, 0), **ew), way(46, (19, -900, gap), nw, **ew),
            way(51, ne, se, **ns), way(52, se, sw, **ew), way(53, sw, nw, **ns), way(54, nw, ne, **ew)] + (
            [way(61, north, off, highway=f"{east}_link", oneway="yes")] if slip else [])


class RoundTheMiddle(unittest.TestCase):
    """The unit refuses a banned road not only at the corner but over any marked roads that follow it
    (rpmod 0x47910, doc 39), so both must hold on every level a route can take."""
    NO_LEFT = (False, 31, 1, 42)

    def test_a_slip_lane_makes_the_corner_ban_needless(self):
        # factory: 677 of the 703 such corners with a slip lane carry no ban
        net, ways, bans = bans_of(divided_crossroads(slip=True), self.NO_LEFT)
        self.assertEqual(ways, [(31, 42)])
        self.assertEqual(carin_turns.without_slip_lanes(net, bans), set())

    def test_without_a_slip_lane_the_ban_stays(self):
        net, _ways, bans = bans_of(divided_crossroads(), self.NO_LEFT)
        self.assertEqual(carin_turns.without_slip_lanes(net, bans), bans)

    def test_a_slip_lane_at_a_plain_crossroads_leaves_the_ban(self):
        # factory: 16,970 of its bans have a slip lane beside them; only the round-the-middle ones go
        way = test_carin_build.Network().way
        ways = [way(1, (2, 0, 900), (3, 0, 40)), way(2, (3, 0, 40), (1, 0, 0)), way(3, (1, 0, 0), (4, 40, 0)),
                way(4, (4, 40, 0), (5, 900, 0)), way(5, (1, 0, 0), (6, 0, -900)), way(6, (3, 0, 40), (4, 40, 0))]
        net, _ways, bans = bans_of(ways, (False, 2, 1, 3))
        self.assertEqual(carin_turns.without_slip_lanes(net, bans), bans)

    def test_a_long_way_round_is_no_slip_lane(self):
        way = test_carin_build.Network().way
        ways = divided_crossroads() + [way(61, (10, 20, 60), (20, 400, 400)), way(62, (20, 400, 400), (11, 60, 20))]
        net, _ways, bans = bans_of(ways, self.NO_LEFT)
        self.assertEqual(carin_turns.without_slip_lanes(net, bans), bans)

    def test_the_gap_a_ban_reaches_across_is_marked(self):
        # factory: 7,815 of 7,817 are across marked roads only; without the mark the unit lets the turn through
        way = test_carin_build.Network().way
        plain = [way(1, (1, -900, 0), (2, 0, 0)), way(2, (2, 0, 0), (3, 0, 30)), way(3, (3, 0, 30), (4, -900, 30)),
                 way(4, (2, 0, 0), (5, 900, 0)), way(5, (3, 0, 30), (6, 900, 30))]
        net, ways, bans = bans_of(plain, (False, 1, (2,), 3))
        self.assertEqual(ways, [(1, 3)])
        self.assertEqual({net.junction[s] for s in range(net.n_segs)}, {0})
        carin_turns.mark_gaps(net, bans)
        self.assertEqual([net.way[s] for s in range(net.n_segs) if net.junction[s] == cn.INSIDE_JUNCTION], [2])

    def test_a_roundabout_keeps_its_own_mark(self):
        way = test_carin_build.Network().way
        ring = dict(junction="roundabout", oneway="yes")
        ways = [way(1, (1, -900, 0), (2, 0, 0)), way(2, (2, 0, 0), (3, 0, 30), **ring),
                way(3, (3, 0, 30), (2, 0, 0), **ring), way(4, (3, 0, 30), (4, 900, 30))]
        net, ways, bans = bans_of(ways, (False, 1, (2,), 4))
        self.assertEqual(ways, [(1, 4)])
        carin_turns.mark_gaps(net, bans)
        self.assertNotIn(cn.INSIDE_JUNCTION, net.junction)

    def test_a_banned_road_is_on_every_level_a_route_could_come_round_to_it(self):
        # the main road and the middle on level 1, the banned road on level 3 only: level 1 would send a car
        # round the middle, and the unit then finds no way to drive that (Geelong, doc 39)
        net, _ways, bans = bans_of(divided_crossroads(east="tertiary"), self.NO_LEFT)
        seg = {way: s for s, way in enumerate(net.way)}
        for s in range(net.n_segs):
            net.junction[s] = cn.INSIDE_JUNCTION if net.way[s] in (51, 52, 53, 54) else 0
            net.group[s] = 3 if net.way[s] in (42, 43, 44, 45, 46) else 1
        carin_turns.show_on_levels(net, bans)
        self.assertEqual(net.group[seg[42]], 1)
        self.assertEqual({net.group[seg[w]] for w in (43, 44, 45, 46)}, {3})

    def test_only_levels_that_have_the_way_round_need_the_banned_road(self):
        net, _ways, bans = bans_of(divided_crossroads(east="tertiary"), self.NO_LEFT)
        seg = {way: s for s, way in enumerate(net.way)}
        for middle, expected in ((2, 2), (3, 3), (4, 3)):
            for s in range(net.n_segs):
                net.junction[s] = cn.INSIDE_JUNCTION if net.way[s] in (51, 52, 53, 54) else 0
                net.group[s] = middle if net.way[s] in (51, 52, 53, 54) else 3 if net.way[s] in (42, 43) else 1
            carin_turns.show_on_levels(net, bans)
            self.assertEqual(net.group[seg[42]], expected)

    def test_a_road_moved_up_shows_the_bans_at_its_other_end(self):
        # no entry from "in" to "first", nor from "first" to "second", each with a ring to come round by:
        # once "first" is on level 1, level 1 needs "second" too
        way = test_carin_build.Network().way
        ring = [way(20 + n, *([(n, x, 0), (n + 10, x, 30)][::step]), oneway="yes", highway="primary", name=f"ring {n}{step}")
                for n, x in ((2, 0), (3, 900)) for step in (1, -1)]
        ways = [way(1, (1, -900, 0), (2, 0, 0), name="in"), way(2, (2, 0, 0), (3, 900, 0), name="first"),
                way(3, (3, 900, 0), (4, 1800, 0), name="second")] + ring
        net, _ways, bans = bans_of(ways, (False, 1, 2, 2), (False, 2, 3, 3))
        self.assertEqual(len(bans), 2)
        for s in range(net.n_segs):
            on_ring = net.way[s] > 20
            net.junction[s], net.group[s] = cn.INSIDE_JUNCTION if on_ring else 0, 1 if on_ring or net.way[s] == 1 else 3
        carin_turns.show_on_levels(net, bans)
        self.assertEqual({net.way[s]: net.group[s] for s in range(net.n_segs) if net.way[s] < 20}, {1: 1, 2: 1, 3: 1})

    def test_the_builder_marks_gaps_and_leaves_out_needless_bans(self):
        way = test_carin_build.Network().way
        net = cn.build_net(divided_crossroads(slip=True), via={1})
        self.assertEqual(carin_turns.for_disc(net, [self.NO_LEFT]), set())
        gap = [way(1, (1, -900, 0), (2, 0, 0)), way(2, (2, 0, 0), (3, 0, 30)), way(3, (3, 0, 30), (4, -900, 30)),
               way(4, (2, 0, 0), (5, 900, 0)), way(5, (3, 0, 30), (6, 900, 30))]
        net = cn.build_net(gap)
        self.assertEqual(len(carin_turns.for_disc(net, [(False, 1, (2,), 3)])), 1)
        self.assertEqual([net.way[s] for s in range(net.n_segs) if net.junction[s] == cn.INSIDE_JUNCTION], [2])

    def test_joining_up_shows_the_bans_on_every_level(self):
        way, main = test_carin_build.Network().way, dict(highway="primary")
        ring = dict(main, oneway="yes")
        net, _ways, net.bans = bans_of(
            [way(1, (1, -900, 0), (2, 0, 0), name="in", **main), way(2, (2, 0, 0), (3, 900, 0), name="on", **main),
             way(3, (2, 0, 0), (4, 0, 900), name="banned", highway="residential"),
             way(21, (2, 0, 0), (5, 0, -30), name="ring", **ring), way(22, (5, 0, -30), (2, 0, 0), name="ring back", **ring)],
            (False, 1, 2, 3))
        for s in range(net.n_segs):
            net.junction[s] = cn.INSIDE_JUNCTION if net.way[s] > 20 else 0
        cb.join_up(net, lambda s: ("testville", "test state"), None)
        self.assertEqual({way: net.group[s] for s, way in enumerate(net.way)}, {1: 1, 2: 1, 3: 1, 21: 1, 22: 1})


class InTheTiles(unittest.TestCase):
    """What the unit reads back: for each level, (road left, end it is left by, banned road)."""

    def written(self, ways, *restrictions):
        net, _ways, net.bans = bans_of(ways, *restrictions)
        carin_turns.mark_gaps(net, net.bans)
        labels = lambda s: ("testville", "test state")
        _levels, tiles, node_levels = cb.build_levels(net, labels, test_carin_build.FakeFactory())
        for rec in tiles.values():
            rec.prepare(net, labels, node_levels)
            rec.partner_off = lambda key, rect: 0
        number = {key: (k + 1) << 8 | 1 for k, key in enumerate(sorted(tiles))}
        key_of = {n: key for key, n in number.items()}
        found = {}
        for key, rec in tiles.items():
            rs = ct.road_size(key[0] == 6)
            raw = rec.logical(net, lambda k: number.get(k, 0), bytes(8))
            tile = ct.parse(raw, key[0] == 6)
            self.assertEqual(ct.write(tile, raw[:8]), raw)
            first = [struct.unpack_from(">H", tile.roads, rs * i + 18)[0] for i in range(tile.nroads + 1)]
            self.assertEqual(first[-1], tile.offsets[10] + 8 * tile.n10)
            for i, p in enumerate(rec.pieces):
                for at in range(first[i], first[i + 1], 8):
                    where, road, end = struct.unpack_from(">IHH", raw, at)
                    target = tiles[key_of[where]]
                    self.assertEqual(key_of[where][0], key[0])
                    banned = target.pieces[(road - target.offs[4]) // rs]
                    a_first = (net.x[net.a[p.seg]], net.y[net.a[p.seg]]) == (p.pts[0] if not p.flip else p.pts[-1])
                    self.assertTrue(a_first)
                    found.setdefault(key[0], []).append((net.way[p.seg], p.pts[-1 if end else 0], net.way[banned.seg]))
        return {level: sorted(rows) for level, rows in found.items()}

    def test_the_record_says_which_end_and_which_road(self):
        rows = self.written(crossroads(), (False, WEST, 1, NORTH), (False, EAST, 1, SOUTH))
        self.assertEqual(rows, {6: [(EAST, MIDDLE, SOUTH), (WEST, MIDDLE, NORTH)]})

    def test_a_ban_is_on_every_level_that_has_both_roads(self):
        # factory: 12,667 of 12,667 on level 3, 7,565 of 7,565 on level 2, 3,758 of 3,758 on level 1
        main = {f"way{w}": {"highway": "primary"} for w in (WEST, NORTH)}
        rows = self.written(crossroads(**main), (False, WEST, 1, NORTH), (False, WEST, 1, SOUTH))
        self.assertEqual(rows[6], [(WEST, MIDDLE, NORTH), (WEST, MIDDLE, SOUTH)])
        coarse = {level: found for level, found in rows.items() if level != 6}
        self.assertTrue(coarse)
        # the two main roads would otherwise be drawn as one, with no junction to ban a turn at
        self.assertEqual(set(map(tuple, coarse.values())), {((WEST, MIDDLE, NORTH),)})

    def test_tiles_done_with_leave_memory_at_once(self):
        # both ways between two roads, so that a tile's banned turns lead back to it
        net, _ways, net.bans = bans_of(crossroads(), (False, WEST, 1, NORTH), (False, NORTH, 1, WEST))
        gc.collect()
        gc.disable()
        try:
            _levels, tiles, _node_levels = cb.build_levels(net, lambda s: ("testville", "test state"),
                                                           test_carin_build.FakeFactory())
            self.assertTrue(any(rec.bans for rec in tiles.values()))
            there = [weakref.ref(rec) for rec in tiles.values()]
            cb.let_go(tiles)
            del _levels, tiles, _node_levels
            self.assertEqual([ref() for ref in there], [None] * len(there))
        finally:
            gc.enable()

    def test_a_u_turn_is_banned_across_the_gap(self):
        rows = self.written(divided(), (False, 21, (25,), 24))
        self.assertEqual([(came, to) for came, _at, to in rows[6]], [(21, 24)])

    def test_the_roads_of_a_ban_across_a_gap_stay_apart_from_the_gap(self):
        # nothing else meets the road where the gap starts, so the two would be drawn as one road
        way = test_carin_build.Network().way
        road = dict(name="divided road", oneway="yes")
        ways = [way(21, (1, -900, 0), (2, 0, 0), **road), way(25, (2, 0, 0), (5, 0, 20), **road),
                way(24, (5, 0, 20), (6, -900, 20), **road), way(26, (5, 0, 20), (7, 0, 900), name="side street")]
        rows = self.written(ways, (False, 21, (25,), 24))
        self.assertEqual([(came, to) for came, _at, to in rows[6]], [(21, 24)])

    def test_a_road_that_comes_round_to_its_own_start_is_not_banned_from_itself(self):
        # a one-way loop whose two ends are a few metres apart: on the disc it is one road
        way = test_carin_build.Network().way
        loop = [way(1, (1, 0, 20), (2, 400, 300), (3, 0, 600), name="loop", oneway="yes"),
                way(2, (3, 0, 600), (4, -400, 300), (5, 0, 0), name="loop", oneway="yes"), way(3, (5, 0, 0), (1, 0, 20))]
        self.assertEqual(self.written(loop + [way(4, (5, 0, 0), (6, 900, 0)), way(5, (1, 0, 20), (7, 900, 20))],
                                      (False, 2, (3,), 1)), {})

    def test_a_u_turn_a_level_has_no_gap_for_cuts_no_road_there(self):
        net, _ways, net.bans = bans_of(divided(), (False, 21, (25,), 24))
        labels = lambda s: ("testville", "test state")
        count = {}
        for bans in (net.bans, set()):
            net.bans = bans
            _levels, tiles, _nodes = cb.build_levels(net, labels, test_carin_build.FakeFactory())
            count[len(bans)] = [sum(len(r.pieces) for k, r in tiles.items() if k[0] == lv) for lv in (3, 6)]
        self.assertEqual(count[1], count[0])

    def test_a_ban_across_a_gap_is_on_every_level_that_has_the_gap(self):
        # nothing else meets the road where the gap starts, so the two would be drawn as one road
        way = test_carin_build.Network().way
        road = dict(name="divided road", oneway="yes", highway="secondary")
        ways = [way(21, (1, -9000, 0), (2, 0, 0), **road), way(25, (2, 0, 0), (5, 0, 20), **road),
                way(24, (5, 0, 20), (6, -9000, 20), **road), way(26, (5, 0, 20), (7, 0, 9000), name="side street")]
        rows = self.written(ways, (False, 21, (25,), 24))
        self.assertEqual({level: [(came, to) for came, _at, to in found] for level, found in rows.items()},
                         {level: [(21, 24)] for level in (2, 3, 6)})

    def test_a_road_carries_at_most_three(self):
        way = test_carin_build.Network().way
        star = [way(1, (1, -900, 0), (2, 0, 0))] + [
            way(10 + k, (2, 0, 0), (10 + k, 900, 200 * k), name=f"street {k}") for k in range(6)]
        rows = self.written(star, *[(False, 1, 2, 10 + k) for k in range(5)])
        self.assertEqual(len(rows[6]), 3)

    def test_no_bans_leave_the_tile_as_it_was(self):
        self.assertEqual(self.written(crossroads()), {})


class Reading(unittest.TestCase):
    def test_which_signs_count(self):
        rule = lambda **tags: er.rule(dict({"type": "restriction"}, **tags))
        self.assertIs(rule(restriction="no_right_turn"), False)
        self.assertIs(rule(restriction="only_straight_on"), True)
        self.assertIs(rule(**{"restriction": "no_left_turn", "except": "bus;bicycle"}), False)
        for tags in ({"restriction:conditional": "no_right_turn @ (07:00-09:00)"}, {"restriction:hgv": "no_left_turn"},
                     {"restriction": "no_u_turn", "except": "motorcar"}, {"restriction": "no_u_turn", "except": "bus,motor_vehicle"},
                     {"restriction": "no_right_turn @ (07:00-09:00)"},
                     {"restriction": "no_left_turn", "hour_on": "07:00", "hour_off": "09:00"}, {"restriction": "give_way"}):
            self.assertIsNone(rule(**tags), tags)
        self.assertIsNone(er.rule({"restriction": "no_right_turn"}))

    def test_members_become_ways_and_a_junction(self):
        def varint(n):
            out = bytearray()
            while n > 0x7F:
                out.append(n & 0x7F | 0x80)
                n >>= 7
            return bytes(out + bytes([n]))
        part = lambda number, body: varint(number << 3 | 2) + varint(len(body)) + body
        zigzag = lambda n: n * 2 if n >= 0 else -n * 2 - 1
        words = ["", "type", "restriction", "no_right_turn", "from", "via", "to"]

        def relation(members):
            ids, last = b"", 0
            for _role, i, _kind in members:
                ids, last = ids + varint(zigzag(i - last)), i
            return (varint(1 << 3) + varint(5) + part(2, bytes([1, 2])) + part(3, bytes([2, 3]))
                    + part(8, bytes(words.index(r) for r, _i, _k in members)) + part(9, ids)
                    + part(10, bytes(k for _r, _i, k in members)))
        rows = [relation([("from", 900, 1), ("via", 77, 0), ("to", 800, 1)]),
                relation([("to", 800, 1), ("via", 5, 1), ("via", 6, 1), ("from", 900, 1)]),
                relation([("from", 900, 1), ("to", 800, 1)])]
        block = part(1, b"".join(part(1, w.encode()) for w in words)) + part(2, b"".join(part(4, r) for r in rows))
        self.assertEqual(list(er.restrictions(block)), [(False, 900, 77, 800), (False, 900, (5, 6), 800)])


if __name__ == "__main__":
    unittest.main()

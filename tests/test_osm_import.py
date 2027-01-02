"""Which OpenStreetMap roads go on the map, and the graph built from them: closed roads,
one-way streets, speed limits, turn bans and junctions with more arms than the format allows."""
import array
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import graph, tiler  # noqa: E402
from openlion import osm_import as osm  # noqa: E402

CENTRE = (14496000, -3781000)       # Melbourne, degrees * 1e5
BLOCK = 200                         # about 200 m
FACTORY_SHAPE_POINTS = 446          # the longest bend on the MY17 card; the other cards go to 449-484
NORTH, EAST, SOUTH, WEST = range(4)     # arm order at a four-way junction: clockwise from north


def around(k, arms=4):
    """The k-th of `arms` points on a circle around the centre, clockwise from north."""
    a = 2 * math.pi * k / arms
    return round(CENTRE[0] + BLOCK * math.sin(a)), round(CENTRE[1] + BLOCK * math.cos(a))


def way(way_id, points, **tags):
    """points: [(node id, (x, y))]. Tags as read() leaves them (KEEP_TAGS only)."""
    ids, xy = array.array("q"), array.array("i")
    for nid, (x, y) in points:
        ids.append(nid)
        xy.extend((x, y))
    return way_id, osm.compact_tags({"highway": "residential", **tags}), osm.WayPoints(ids, xy)


def junction(arms=4, restrictions=(), **tags_by_way):
    """Way 100+k runs from node 1 (the centre) to node 10+k, one per arm."""
    c = osm._Collector(None)
    c.ways = [way(100 + k, [(1, CENTRE), (10 + k, around(k, arms))], **tags_by_way.get(f"w{100 + k}", {}))
              for k in range(arms)]
    c.restrictions = list(restrictions)
    return osm.build_graph(c)


def node_at(g, xy):
    return g.node_xy.index(xy)


def drivable(g, records, seg):
    """(left -> right, right -> left)"""
    v = records[g.seg_info[seg]]
    return bool(v >> 8 & 1), bool(v >> 9 & 1)


class ClosedRoads(unittest.TestCase):
    def test_roads_closed_to_cars_are_left_out(self):
        for key in ("access", "vehicle", "motor_vehicle", "motorcar"):
            for value in ("no", "private"):
                self.assertFalse(osm.way_ok({"highway": "residential", key: value}), (key, value))

    def test_open_roads_are_kept(self):
        for tags in ({}, {"access": "yes"}, {"motor_vehicle": "yes"}, {"motor_vehicle": "designated"},
                     {"motor_vehicle": "destination"}, {"access": "customers"}, {"vehicle": "permissive"}):
            self.assertTrue(osm.way_ok({"highway": "residential", **tags}), tags)

    def test_the_most_specific_tag_decides(self):
        cases = (
            ({"access": "no", "motor_vehicle": "yes"}, True),
            ({"access": "private", "motorcar": "designated"}, True),
            ({"access": "yes", "motor_vehicle": "no"}, False),
            ({"vehicle": "no", "motor_vehicle": "yes"}, True),
            ({"motor_vehicle": "yes", "motorcar": "no"}, False),
            ({"motor_vehicle": "no", "motorcar": "yes"}, True),
            ({"motor_vehicle": "no", "bus": "designated"}, False),      # a bus-only street
            ({"access": "no", "motor_vehicle": "destination"}, False),  # as before: only a plain yes reopens it
        )
        for tags, kept in cases:
            self.assertEqual(osm.way_ok({"highway": "unclassified", **tags}), kept, tags)

    def test_things_that_are_not_roads(self):
        for tags in ({}, {"highway": "footway"}, {"highway": "construction"}, {"highway": "service", "service": "driveway"},
                     {"highway": "residential", "area": "yes"}):
            self.assertFalse(osm.way_ok(tags), tags)


class Speeds(unittest.TestCase):
    def test_parse_speed(self):
        for text, want in (("50", 50), ("50 km/h", 50), ("100;80", 80), ("30 mph", 48), ("5", 5), ("130", 130),
                           (None, None), ("", None), ("walk", None), ("none", None), ("4", None), ("131", None)):
            self.assertEqual(osm.parse_speed(text), want, text)


    def test_either_order_of_two_limits_is_the_lower_one(self):
        for text in ("80;60", "60;80", "60; 80", "60 km/h;80 km/h"):
            self.assertEqual(osm.parse_speed(text), 60, text)
        self.assertEqual(osm.parse_speed("signals;60"), 60)

    def test_a_limit_for_each_direction(self):
        """The map holds one limit for a road, so the lower of the two is never too fast."""
        each = {"maxspeed:forward": "60", "maxspeed:backward": "80"}
        for tags, want in ((each, 60), ({**each, "maxspeed": "100"}, 60), ({"maxspeed:forward": "80", "maxspeed:backward": "60"}, 60),
                           ({"maxspeed": "80", "maxspeed:forward": "60"}, 60), ({"maxspeed": "60", "maxspeed:backward": "80"}, 60),
                           ({"maxspeed:backward": "70"}, 70), ({"maxspeed": "50"}, 50), ({}, None),
                           ({**each, "oneway": "yes"}, 60), ({**each, "oneway": "-1"}, 80)):
            self.assertEqual(osm.speed_limit(tags), want, tags)

    def test_the_lower_limit_is_on_the_map(self):
        g, _, _ = junction(w101={"maxspeed:forward": "60", "maxspeed:backward": "80"})
        self.assertEqual([a["speed_kmh"] for a in g.seg_adas if a], [60])


class Node:
    """A node of a way as osmium gives it; place None when the extract doesn't have it."""
    def __init__(self, ref, place):
        self.ref, self.location = ref, self
        self.lon, self.lat = (v / 1e5 for v in place or (0, 0))
        self.valid = lambda: place is not None


class CutOutExtracts(unittest.TestCase):
    """A road that leaves an area cut out by hand can lack the places of the nodes outside."""

    def points(self, *places):
        nodes = [Node(k, place and (CENTRE[0] + place, CENTRE[1])) for k, place in enumerate(places)]
        pts = osm._points(type("Way", (), {"nodes": nodes}), osm._Collector(None))
        return pts and list(pts.ids)

    def test_the_part_that_is_there_stays(self):
        self.assertEqual(self.points(1, 2, 3, None), [0, 1, 2])
        self.assertEqual(self.points(None, 2, 3, None), [1, 2])
        self.assertEqual(self.points(1, 2, None, 4, 5, 6), [3, 4, 5])
        self.assertEqual(self.points(1, 2, 3), [0, 1, 2])

    def test_less_than_a_road(self):
        for places in ((1, None), (None, None), (1, None, 3), ()):
            self.assertIsNone(self.points(*places), places)


class OneWay(unittest.TestCase):
    def test_direction_follows_the_way_not_the_storage_order(self):
        """Segments are stored west to east, so an eastward and a westward one-way street differ."""
        for tags, east, west in (({}, (True, True), (True, True)),
                                 ({"oneway": "yes"}, (True, False), (False, True)),
                                 ({"oneway": "-1"}, (False, True), (True, False))):
            g, records, _ = junction(w101=tags, w103=tags)
            by_far_end = {g.node_xy[g.seg_a[s] if g.node_xy[g.seg_b[s]] == CENTRE else g.seg_b[s]]: s
                          for s in range(g.n_segs)}
            self.assertEqual(drivable(g, records, by_far_end[around(EAST)]), east, tags)
            self.assertEqual(drivable(g, records, by_far_end[around(WEST)]), west, tags)

    def test_no_exit_into_a_one_way_street_the_wrong_way(self):
        g, _, _ = junction(w101={"oneway": "-1"})       # east arm: towards the centre only
        centre = node_at(g, CENTRE)
        south = g.node_arms[centre][SOUTH]
        left, right = g.seg_restr[south]
        mask = left if g.seg_a[south] == centre else right
        self.assertTrue(mask >> EAST & 1)
        self.assertFalse(mask >> NORTH & 1)


def banned_turns(g, n):
    """(from arm, to arm) of every exit forbidden at a junction, U-turns left out."""
    bans = []
    for a, s in enumerate(g.node_arms[n]):
        mask = (g.seg_restr[s] or (0, 0))[g.seg_b[s] == n]
        bans += [(a, b) for b in range(8) if b != a and mask >> b & 1]
    return bans


class TurnBans(unittest.TestCase):
    """The factory keeps a plain ban in the road's mask of forbidden exits. A record in the turn
    list means something else: a ban on three or more roads driven one after the other."""

    def banned(self, *restrictions):
        g, _, _ = junction(restrictions=restrictions)
        self.assertEqual(g.turns, [])
        return banned_turns(g, node_at(g, CENTRE))

    def test_a_junction_without_bans(self):
        self.assertEqual(self.banned(), [])

    def test_the_road_keeps_its_other_end_free(self):
        g, _, _ = junction(restrictions=[("no_right_turn", 102, 1, 101)])
        for n in range(g.n_nodes):
            if g.node_xy[n] != CENTRE:
                self.assertEqual(banned_turns(g, n), [])

    def test_a_ban_and_a_one_way_street_add_up(self):
        g, _, _ = junction(w103={"oneway": "-1"}, restrictions=[("no_right_turn", 102, 1, 101)])
        south = [t for t in banned_turns(g, node_at(g, CENTRE)) if t[0] == SOUTH]
        self.assertEqual(south, [(SOUTH, EAST), (SOUTH, WEST)])

    def test_no_turn_bans_that_turn_only(self):
        self.assertEqual(self.banned(("no_right_turn", 102, 1, 101)), [(SOUTH, EAST)])

    def test_only_turn_bans_the_other_turns(self):
        self.assertEqual(self.banned(("only_straight_on", 102, 1, 100)), [(SOUTH, EAST), (SOUTH, WEST)])

    def test_the_same_ban_twice_is_stored_once(self):
        self.assertEqual(self.banned(("no_right_turn", 102, 1, 101), ("no_entry", 102, 1, 101)), [(SOUTH, EAST)])

    def test_bans_on_roads_that_are_not_on_the_map_are_ignored(self):
        self.assertEqual(self.banned(("no_left_turn", 102, 1, 999), ("no_left_turn", 102, 77, 103)), [])


def u_turns_banned(g, n):
    """The arms of a junction that can't be left again by the road just driven in on."""
    return [a for a, s in enumerate(g.node_arms[n]) if (g.seg_restr[s] or (0, 0))[g.seg_b[s] == n] >> a & 1]


class UTurns(unittest.TestCase):
    """The factory allows a U-turn at 99 of 100 ordinary junctions (report 30)."""

    def banned(self, *restrictions, **tags_by_way):
        g, _, _ = junction(restrictions=restrictions, **tags_by_way)
        return u_turns_banned(g, node_at(g, CENTRE))

    def test_two_way_roads_allow_them(self):
        self.assertEqual(self.banned(), [])

    def test_two_way_roads_have_no_mask_at_all(self):
        g, _, _ = junction()
        self.assertEqual(set(g.seg_restr), {None})

    def test_never_the_wrong_way_up_a_one_way_street(self):
        self.assertEqual(self.banned(w101={"oneway": "-1"}), [EAST])        # towards the junction
        self.assertEqual(self.banned(w101={"oneway": "yes"}), [])           # away from it: nobody arrives here

    def test_a_no_u_turn_sign_bans_it_on_that_road_only(self):
        self.assertEqual(self.banned(("no_u_turn", 102, 1, 102)), [SOUTH])

    def test_a_sign_allowing_one_direction_bans_it(self):
        self.assertEqual(self.banned(("only_straight_on", 102, 1, 100)), [SOUTH])

    def test_a_ban_on_another_turn_leaves_it_allowed(self):
        self.assertEqual(self.banned(("no_right_turn", 102, 1, 101)), [])

    def test_a_split_big_junction_allows_them(self):
        g, _, _ = junction(arms=9)
        self.assertEqual([u_turns_banned(g, n) for n in range(g.n_nodes)], [[]] * g.n_nodes)


def drives_allowed(g, place):
    """{(road in, road out)} a car may drive at a junction that may be split over several places, however it gets
    through, by walking the finished graph: each mask and each chain in the turn list counts."""
    chains = set()
    for t in g.turns:
        if t["direction"] == 0:
            n, chain = t["via"], [t["seg"]]
            for arm in t["arms"]:
                chain.append(g.node_arms[n][arm])
                n = g.seg_b[chain[-1]] if g.seg_a[chain[-1]] == n else g.seg_a[chain[-1]]
            chains.add(tuple(chain))
    parts = [n for n in range(g.n_nodes) if 0 <= g.node_xy[n][0] - place[0] <= 10 and g.node_xy[n][1] == place[1]]
    inside = {s for n in parts for s in g.node_arms[n] if g.seg_a[s] in parts and g.seg_b[s] in parts}
    allowed = set()
    for n in parts:
        for came in set(g.node_arms[n]) - inside:
            todo = [((came,), n)]
            for drive, at in todo:
                mask = (g.seg_restr[drive[-1]] or (0, 0))[g.seg_b[drive[-1]] == at]
                for k, s in enumerate(g.node_arms[at]):
                    further = drive + (s,)
                    if s in drive[1:] or mask >> k & 1 or any(further[-len(c):] == c for c in chains):
                        continue
                    if s in inside:
                        todo.append((further, g.seg_b[s] if g.seg_a[s] == at else g.seg_a[s]))
                    else:
                        allowed.add((came, s))
    return allowed


class BansAtSplitJunctions(unittest.TestCase):
    """Nine or more roads are more than a junction holds, so it's split. Its bans go with it."""

    def roads(self, arms, *restrictions):
        g, _, stats = junction(arms=arms, restrictions=restrictions)
        ends = {g.node_xy[n]: s for s in range(g.n_segs) for n in (g.seg_a[s], g.seg_b[s]) if len(g.node_arms[n]) == 1}
        return g, [ends[around(k, arms)] for k in range(arms)], stats

    def test_every_ban_between_two_roads_is_kept(self):
        for arms in (8, 9, 11, 16):
            g, road, _ = self.roads(arms)
            free = drives_allowed(g, CENTRE)
            self.assertEqual(len({(a, b) for a, b in free if a != b}), arms * (arms - 1))
            for a in range(arms):
                for b in range(arms):
                    if a != b:
                        g, road, stats = self.roads(arms, ("no_left_turn", 100 + a, 1, 100 + b))
                        self.assertEqual(stats["restrictions skipped (no such turn)"], 0)
                        self.assertEqual(free - drives_allowed(g, CENTRE), {(road[a], road[b])}, (arms, a, b))

    def test_a_sign_allowing_one_direction(self):
        for arms in (8, 9, 11, 16):
            for a in range(arms):
                g, road, _ = self.roads(arms, ("only_straight_on", 100 + a, 1, 100 + (a + 3) % arms))
                left = {b for c, b in drives_allowed(g, CENTRE) if c == road[a] and b != c}
                self.assertEqual(left, {road[(a + 3) % arms]}, (arms, a))

    def test_all_of_them_at_once(self):
        """Every second road is closed to every other one, which still leaves each of them a way on."""
        for arms in (9, 11):
            bans = {(a, b) for a in range(arms) for b in range(arms) if a != b and (a + b) % 2}
            g, road, stats = self.roads(arms, *(("no_left_turn", 100 + a, 1, 100 + b) for a, b in bans))
            self.assertEqual(stats["restrictions skipped (no such turn)"] + stats["restrictions dropped (no way on)"], 0)
            self.assertEqual({(a, b) for a, b in drives_allowed(g, CENTRE) if a != b},
                             {(road[a], road[b]) for a in range(arms) for b in range(arms) if a != b and (a, b) not in bans})

    def test_a_u_turn_over_a_link_that_ends_at_one(self):
        """Way 200 comes in beyond the link, way 300, whose other end is the big junction."""
        for to in range(9):
            c = osm._Collector(None)
            c.ways = [way(100 + k, [(1, CENTRE), (10 + k, around(k, 9))]) for k in range(9)]
            start, beyond = (CENTRE[0] + 40, CENTRE[1] - 700), (CENTRE[0] + 400, CENTRE[1] - 700)
            c.ways += [way(300, [(1, CENTRE), (50, start)]), way(200, [(50, start), (51, beyond)]),
                       way(201, [(50, start), (52, (start[0], start[1] - 300))])]
            c.restrictions = [("no_u_turn", 200, (300,), 100 + to)]
            g, _, stats = osm.build_graph(c)
            self.assertEqual(stats["restrictions skipped (no such turn)"], 0, to)
            self.assertEqual(stats["turn restrictions over other roads"], 1, to)


class BigJunctions(unittest.TestCase):
    def test_eight_arms_stay_one_junction(self):
        g, _, stats = junction(arms=8)
        self.assertEqual((g.n_nodes, g.n_segs), (9, 8))
        self.assertEqual(stats["junctions split (>8 arms)"], 0)

    def test_more_than_eight_arms_are_split_and_stay_joined(self):
        for arms in (9, 15, 20):
            g, records, stats = junction(arms=arms)
            self.assertGreater(stats["junctions split (>8 arms)"], 0)
            self.assertLessEqual(max(map(len, g.node_arms)), 8)
            reached, todo = {0}, [0]
            while todo:
                n = todo.pop()
                for s in g.node_arms[n]:
                    for m in (g.seg_a[s], g.seg_b[s]):
                        if m not in reached:
                            reached.add(m)
                            todo.append(m)
            self.assertEqual(len(reached), g.n_nodes, f"{arms} arms")
            self.assertEqual(no_length(g), [], f"{arms} arms")


def no_length(g):
    """Road pieces that start and end in one spot without going anywhere. No factory card has one."""
    return [s for s in range(g.n_segs) if g.node_xy[g.seg_a[s]] == g.node_xy[g.seg_b[s]] and not g.seg_shape[s]]


class JunctionsInOneSpot(unittest.TestCase):
    """OSM junctions under a metre apart land on one point of the card's grid."""
    TWIN = 2                 # a second junction in the centre's spot

    def crossing(self, *through, restrictions=()):
        """Way 100 runs west to east through the centre; way 101 leaves the centre northwards,
        way 102 leaves the twin southwards."""
        c = osm._Collector(None)
        c.ways = [way(100, [(13, around(WEST)), *through, (11, around(EAST))]),
                  way(101, [(1, CENTRE), (10, around(NORTH))]),
                  way(102, [(self.TWIN, CENTRE), (12, around(SOUTH))])]
        c.restrictions = list(restrictions)
        return osm.build_graph(c)

    def test_they_become_one_junction(self):
        g, _, stats = self.crossing((1, CENTRE), (self.TWIN, CENTRE))
        self.assertEqual(no_length(g), [])
        self.assertEqual((g.n_nodes, g.n_segs), (5, 4))
        self.assertEqual(len(g.node_arms[node_at(g, CENTRE)]), 4)
        self.assertEqual(stats["junctions in one spot joined"], 1)

    def test_with_a_bend_point_between_them(self):
        g, _, _ = self.crossing((1, CENTRE), (50, CENTRE), (self.TWIN, CENTRE))
        self.assertEqual(no_length(g), [])
        self.assertEqual((g.n_nodes, g.n_segs), (5, 4))

    def test_turn_bans_at_either_junction_still_apply(self):
        for via, frm, to, ban in ((1, 100, 101, None), (self.TWIN, 102, 101, (SOUTH, NORTH))):
            g, _, _ = self.crossing((1, CENTRE), (self.TWIN, CENTRE), restrictions=[("no_left_turn", frm, via, to)])
            bans = banned_turns(g, node_at(g, CENTRE))
            self.assertEqual(bans, [ban] if ban else [])        # way 100 passes through: ambiguous, as before

    def test_a_road_wholly_in_one_spot_is_left_out(self):
        c = osm._Collector(None)
        c.ways = [way(100, [(1, CENTRE), (2, CENTRE)]), way(101, [(1, CENTRE), (10, around(NORTH))]),
                  way(102, [(2, CENTRE), (12, around(SOUTH))])]
        g, _, _ = osm.build_graph(c)
        self.assertEqual((g.n_nodes, g.n_segs, no_length(g)), (3, 2, []))
        self.assertEqual(len(g.node_arms[node_at(g, CENTRE)]), 2)       # still joined

    def test_a_bridge_over_a_road_is_not_joined_to_it(self):
        c = osm._Collector(None)
        c.ways = [way(100, [(13, around(WEST)), (1, CENTRE), (11, around(EAST))]),
                  way(101, [(10, around(NORTH)), (2, CENTRE), (12, around(SOUTH))])]
        g, _, _ = osm.build_graph(c)
        self.assertEqual((g.n_nodes, g.n_segs), (4, 2))

    def test_a_loop_back_to_the_twin_keeps_its_length(self):
        c = osm._Collector(None)
        c.ways = [way(100, [(1, CENTRE), (20, CENTRE), (21, around(NORTH)), (22, around(EAST)), (self.TWIN, CENTRE), (1, CENTRE)]),
                  way(101, [(1, CENTRE), (12, around(SOUTH))])]
        g, _, _ = osm.build_graph(c)
        self.assertEqual(no_length(g), [])
        self.assertEqual(g.n_segs, 3)
        self.assertTrue(all(g.seg_a[s] != g.seg_b[s] for s in range(g.n_segs)))


class Shapes(unittest.TestCase):
    def test_a_closed_loop_is_cut_in_two(self):
        c = osm._Collector(None)
        c.ways = [way(100, [(1, CENTRE)] + [(10 + k, around(k)) for k in (NORTH, EAST, SOUTH)] + [(1, CENTRE)])]
        g, _, _ = osm.build_graph(c)
        self.assertEqual(g.n_segs, 2)
        self.assertTrue(all(g.seg_a[s] != g.seg_b[s] for s in range(g.n_segs)))

    def test_a_long_bend_has_no_more_points_than_on_a_factory_card(self):
        c = osm._Collector(None)
        c.ways = [way(100, [(k + 1, (CENTRE[0] + k, CENTRE[1] + k % 7)) for k in range(1500)])]
        g, _, _ = osm.build_graph(c)
        self.assertLessEqual(max(len(g.seg_shape[s]) for s in range(g.n_segs)), FACTORY_SHAPE_POINTS)

    def test_a_long_straight_ferry_leg_fits_the_map_file(self):
        """One step of a curve is a 16-bit number, about 0.33 degrees; Auckland to Great Barrier Island is longer."""
        x, y = CENTRE
        for legs in ([(0, 0), (34000, 100), (34100, 200)], [(0, 0), (100, 0), (200, -80000), (300, -80100)]):
            c = osm._Collector(None)
            c.ways = [way(1, [(k + 1, (x + dx, y + dy)) for k, (dx, dy) in enumerate(legs)], highway=osm.FERRY)]
            g, _, _ = osm.build_graph(c)
            self.assertLessEqual({(x + dx, y + dy) for dx, dy in legs[1:-1]}, set(g.seg_shape[0]))      # its own bends stay
            back = graph.extract(tiler.tile(g, 0, bytes(0x5E)))
            self.assertEqual(list(back.seg_shape[0]), list(g.seg_shape[0]))

    def test_segments_run_from_the_smaller_end(self):
        g, _, _ = junction(arms=8)
        for s in range(g.n_segs):
            self.assertLess(g.node_xy[g.seg_a[s]], g.node_xy[g.seg_b[s]])

    def test_nothing_to_build(self):
        g, records, _ = osm.build_graph(osm._Collector(None))
        self.assertEqual((g.n_nodes, g.n_segs, records), (0, 0, []))


if __name__ == "__main__":
    unittest.main()

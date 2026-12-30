"""Each of the wider road levels is one network that can be driven into and out of (main_roads.py)."""
import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import layers, main_roads, mapfile  # noqa: E402
from made_up_roads import ferry, graph, networks, node, random_map, rank, road, segment  # noqa: E402

HIGHWAY = {"highway": "trunk", "name": "Great Highway"}         # level 4


def joined(ways, **options):
    g, si, _ = graph(ways)
    main_roads.join(g, si, **options)
    return g, si


class OneNetwork(unittest.TestCase):
    def check(self, g, si, count=1):
        for level in (1, 2, 3, 4):
            self.assertEqual(len(networks(g, si, level)), count, f"level {level}")

    def test_a_town_that_breaks_a_highway(self):
        """The highway is a plain street through the town: the street moves up, a side street doesn't."""
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(2, [(30, 0), (32, 0), (35, 0)], name="Main Street"),
                road(3, [(35, 0), (60, 0)], **HIGHWAY), road(4, [(32, 0), (32, 5)], name="Side Street"),
                road(5, [(30, 0), (30, 5), (35, 5), (35, 0)], name="Back Street")]
        g, si, _ = graph(ways)
        self.assertEqual(len(networks(g, si, 4)), 2)                    # as OpenStreetMap has it
        main_roads.join(g, si)
        self.check(g, si)
        self.assertEqual((rank(g, si, (30, 0), (32, 0)), rank(g, si, (32, 0), (35, 0))), (4, 4))
        self.assertEqual((rank(g, si, (32, 0), (32, 5)), rank(g, si, (30, 0), (35, 0))), (0, 0))

    def test_only_the_level_changes(self):
        """Class, one-way marks and the rest of a road's description stay as they were."""
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(2, [(30, 0), (35, 0)], name="Main Street", maxspeed="50"),
                road(3, [(35, 0), (60, 0)], **HIGHWAY)]
        g, si, _ = graph(ways)
        before = [mapfile.seginfo_fields(si[i]) for i in g.seg_info]
        count = (g.n_nodes, g.n_segs)
        main_roads.join(g, si)
        self.assertEqual((g.n_nodes, g.n_segs), count)                  # no road is deleted
        for old, i in zip(before, g.seg_info):
            new = mapfile.seginfo_fields(si[i])
            self.assertEqual({**old, "rank": 0}, {**new, "rank": 0})

    def test_a_short_scrap_far_from_the_rest_moves_down(self):
        g, si = joined([road(1, [(0, 0), (30, 0), (60, 0)], **HIGHWAY), road(2, [(30, 0), (30, 80)], name="Long Lane"),
                        road(3, [(30, 80), (33, 80)], highway="trunk", name="Old Highway")])
        self.check(g, si)
        self.assertEqual(rank(g, si, (30, 80), (33, 80)), 0)
        self.assertEqual(rank(g, si, (30, 0), (30, 80)), 0)

    def test_towns_along_a_highway_are_weighed_one_at_a_time(self):
        """The last stretch is shorter than all the towns before it together, but those are joined
        for the stretches in between: only the last town counts against it."""
        ways, east = [road(1, [(-300, 0), (0, 0)], **HIGHWAY)], 0
        for k in range(8):
            ways += [road(10 + k, [(east, 0), (east + 8, 0)], name=f"Town {k} Street"),
                     road(30 + k, [(east + 8, 0), (east + 20, 0)], **HIGHWAY)]
            east += 20
        g, si = joined(ways)
        self.assertEqual({v & 7 for v in (si[i] for i in g.seg_info)}, {4})

    def test_a_one_way_carriageway_gets_its_way_back(self):
        """A carriageway that ends in the street grid can be driven into, never out of."""
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(2, [(30, 0), (60, 0)], oneway="yes", **HIGHWAY),
                road(3, [(60, 0), (60, 2), (30, 2), (30, 0)], name="Return Street")]
        g, si, _ = graph(ways)
        self.assertGreater(len(networks(g, si, 4)), 1)
        main_roads.join(g, si)
        self.check(g, si)
        back = segment(g, (60, 0), (30, 0))
        self.assertEqual(si[g.seg_info[back]] & 7, 4)

    def test_a_road_nothing_leads_out_of_moves_down(self):
        ways = [road(1, [(0, 0), (30, 0), (60, 0)], **HIGHWAY),
                road(2, [(30, 0), (30, 40)], highway="trunk", oneway="yes", name="Trap Road")]
        g, si = joined(ways)
        self.check(g, si)
        self.assertEqual(rank(g, si, (30, 0), (30, 40)), 0)

    def test_a_named_street_is_taken_before_a_car_park_lane(self):
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(3, [(36, 0), (60, 0)], **HIGHWAY),
                road(4, [(30, 0), (36, 0)], highway="service"),
                road(5, [(30, 0), (30, 1), (36, 1), (36, 0)], name="Main Street")]
        g, si, _ = graph(ways)
        lane, street = sorted((s for s in range(g.n_segs)
                               if {g.seg_a[s], g.seg_b[s]} == {node(g, (30, 0)), node(g, (36, 0))}),
                              key=lambda s: g.seg_len[s])
        main_roads.join(g, si)
        self.assertEqual((si[g.seg_info[lane]] & 7, si[g.seg_info[street]] & 7), (0, 4))

    def test_a_sealed_road_is_taken_before_a_dirt_short_cut(self):
        ways = [road(1, [(-300, 0), (0, 0)], **HIGHWAY), road(3, [(60, 0), (400, 0)], **HIGHWAY),
                road(4, [(0, 0), (60, 0)], highway="secondary", surface="gravel", name="Station Track Road"),
                road(5, [(0, 0), (0, 30), (60, 30), (60, 0)], highway="secondary", name="Range Road")]
        g, si = joined(ways)
        dirt, sealed = sorted((s for s in range(g.n_segs)
                               if {g.seg_a[s], g.seg_b[s]} == {node(g, (0, 0)), node(g, (60, 0))}),
                              key=lambda s: g.seg_len[s])
        self.assertEqual((si[g.seg_info[dirt]] & 7, si[g.seg_info[sealed]] & 7), (2, 4))

    def test_two_dead_ends_a_short_street_apart_are_joined(self):
        """Joined already, but only by a detour many times longer than the street between them."""
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(2, [(30, 0), (34, 0)], name="Gap Street"),
                road(3, [(34, 0), (60, 0)], **HIGHWAY),
                road(4, [(0, 0), (0, 90), (60, 90), (60, 0)], **HIGHWAY)]
        g, si = joined(ways)
        self.assertEqual(rank(g, si, (30, 0), (34, 0)), 4)

    def test_a_gap_is_left_open_if_its_way_back_is_banned(self):
        """Taking the street in would put a direction on the level that nothing on it can reach."""
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(2, [(30, 0), (34, 0)], name="Gap Street"),
                road(3, [(34, 0), (60, 0)], **HIGHWAY),
                road(4, [(0, 0), (0, 90), (60, 90), (60, 0)], **HIGHWAY)]
        bans = [("no_straight_on", 3, ways[1][2].ids[1], 2), ("no_u_turn", 2, ways[1][2].ids[1], 2)]
        g, si, _ = graph(ways, bans)
        main_roads.join(g, si)
        self.check(g, si)

    def test_a_road_with_one_direction_cut_off_is_joined_not_left(self):
        """It can't move down either: its other direction is part of the network."""
        ways = [road(1, [(0, 0), (30, 0), (60, 0)], **HIGHWAY), road(2, [(30, 0), (30, 4)], highway="trunk", name="Spur Highway"),
                road(3, [(30, 4), (60, 0)], highway="trunk", oneway="yes", name="Way Back Highway"),
                road(4, [(60, 0), (60, 40), (30, 4)], name="Long Street")]
        end = ways[1][2].ids[-1]
        g, si, _ = graph(ways, [("no_u_turn", 2, end, 2)])
        self.assertGreater(len(networks(g, si, 4)), 1)
        main_roads.join(g, si)
        self.check(g, si)

    def test_random_maps(self):
        """Whatever a map looks like: on every level, all that can be reached at all is one network."""
        for seed in (*range(300), 25210):       # the last needs joining four times over
            g, si, _ = random_map(seed)
            main_roads.join(g, si)
            reachable = max(networks(g, si, 0), key=lambda drives: sum(g.seg_len[s] for s, _ in drives), default=set())
            for level in (1, 2, 3, 4):
                self.assertLessEqual(sum(bool(part & reachable) for part in networks(g, si, level)), 1, (seed, level))

    def test_nothing_to_join(self):
        g, si, _ = graph([])
        main_roads.join(g, si)
        self.assertEqual((g.n_segs, si), (0, []))

    def test_streets_only(self):
        g, si = joined([road(1, [(0, 0), (4, 0)], name="A Street")])
        self.assertEqual([v & 7 for v in si], [0])


class TurnBans(unittest.TestCase):
    """A banned turn can cut a main road off too. The network has to hold for a driver who obeys the signs."""
    TOWN = [road(1, [(-300, 0), (0, 0)], **HIGHWAY), road(2, [(0, 0), (0, 300)], **HIGHWAY),
            road(3, [(0, 0), (300, 0)], **HIGHWAY),
            road(4, [(-3, 0), (-3, 3), (0, 3)], name="Corner Street")]

    def ways(self):
        """The same with a junction where the corner street leaves each highway."""
        return [road(1, [(-300, 0), (-3, 0), (0, 0)], **HIGHWAY), road(2, [(0, 0), (0, 3), (0, 300)], **HIGHWAY),
                self.TOWN[2], self.TOWN[3]]

    def bans(self, *kinds):
        centre = self.TOWN[1][2].ids[0]
        return [(kind, frm, centre, to) for kind, frm, to in kinds]

    def test_the_way_round_a_banned_turn_moves_up(self):
        """Way 2 can't be reached from either other highway at the junction itself."""
        g, si, _ = graph(self.ways(), self.bans(("no_left_turn", 1, 2), ("no_right_turn", 3, 2)))
        self.assertGreater(len(networks(g, si, 4)), 1)
        main_roads.join(g, si)
        self.assertEqual(len(networks(g, si, 4)), 1)
        self.assertEqual(rank(g, si, (-3, 0), (0, 3)), 4)

    def test_without_the_ban_the_corner_street_stays_a_street(self):
        g, si, _ = graph(self.ways())
        main_roads.join(g, si)
        self.assertEqual(rank(g, si, (-3, 0), (0, 3)), 0)

    def test_a_main_road_with_no_legal_way_in_moves_down(self):
        ways = [road(1, [(-300, 0), (0, 0)], **HIGHWAY), road(3, [(0, 0), (300, 0)], **HIGHWAY),
                road(2, [(0, 300), (0, 0)], oneway="no", **HIGHWAY)]
        g, si, _ = graph(ways, self.bans(("no_left_turn", 1, 2), ("no_right_turn", 3, 2), ("no_u_turn", 2, 2)))
        main_roads.join(g, si)
        self.assertEqual(rank(g, si, (0, 0), (0, 300)), 0)
        self.assertEqual(rank(g, si, (-300, 0), (0, 0)), 4)


class Islands(unittest.TestCase):
    MAINLAND = [road(1, [(-300, 0), (80, 0)], **HIGHWAY)]
    ISLAND = [road(2, [(180, 0), (190, 0)], name="Pier Road"),
              road(3, [(190, 0), (270, 0)], highway="trunk", name="Island Highway")]
    BOAT = ferry(4, [(80, 0), (180, 0)], name="Night Ferry")

    def test_a_ferry_to_an_island_with_main_roads_is_one(self):
        """Tasmania: the ferry and the street from the pier join the level its highways are on."""
        g, si = joined(self.MAINLAND + self.ISLAND + [self.BOAT])
        for level in (1, 2, 3, 4):
            self.assertEqual(len(networks(g, si, level)), 1)
        self.assertEqual(rank(g, si, (80, 0), (180, 0)), 4)
        self.assertEqual(rank(g, si, (180, 0), (190, 0)), 4)

    def test_if_the_ferry_vanishes_a_big_island_keeps_its_main_roads(self):
        g, si = joined(self.MAINLAND + self.ISLAND, own_network_km=5)
        self.assertEqual(rank(g, si, (190, 0), (270, 0)), 4)
        self.assertEqual(len(networks(g, si, 4)), 2)

    def test_a_small_island_without_a_ferry_has_streets_only(self):
        g, si = joined(self.MAINLAND + self.ISLAND, own_network_km=50)
        self.assertEqual(rank(g, si, (190, 0), (270, 0)), 0)
        self.assertEqual(len(networks(g, si, 4)), 1)

    def boat_rank(self, ways):
        g, si = joined(ways)
        return next(si[i] & 7 for i in g.seg_info if si[i] >> 3 & 15 == main_roads.FERRY_CLASS)

    def test_a_ferry_counts_for_the_lesser_of_the_roads_it_joins(self):
        ways = [road(1, [(0, 0), (80, 0)], highway="primary", name="Bay Highway"),
                road(2, [(80, 0), (80, 40), (180, 40), (180, 0)], highway="primary", name="Bay Highway"),
                self.BOAT]
        self.assertEqual(self.boat_rank(ways), 2)
        ways[1] = road(2, [(80, 0), (80, 40), (180, 40), (180, 0)], highway="tertiary", name="Bay Road")
        self.assertEqual(self.boat_rank(ways + [road(3, [(180, 0), (400, 0)], highway="tertiary", name="Point Road")]), 1)

    def test_a_ferry_never_stands_in_for_a_road_round_the_bay(self):
        """'Avoid ferries' has to work on every level: the road round is taken, not the boat."""
        ways = [road(1, [(-300, 0), (80, 0)], **HIGHWAY), road(2, [(180, 0), (500, 0)], **HIGHWAY),
                road(3, [(80, 0), (80, 40), (180, 40), (180, 0)], name="Bay Street"), self.BOAT]
        g, si = joined(ways)
        round_the_bay = max((s for s in range(g.n_segs)
                             if {g.seg_a[s], g.seg_b[s]} == {node(g, (80, 0)), node(g, (180, 0))}),
                            key=lambda s: g.seg_len[s])
        self.assertEqual(si[g.seg_info[round_the_bay]] & 7, 4)


class OnTheLevels(unittest.TestCase):
    def test_each_level_file_holds_the_joined_network(self):
        ways = [road(1, [(0, 0), (30, 0)], **HIGHWAY), road(2, [(30, 0), (35, 0)], name="Main Street"),
                road(3, [(35, 0), (60, 0)], **HIGHWAY)]
        g, si = joined(ways)
        for level in (1, 2, 3, 4):
            self.assertEqual(layers.derive(g, level, si).n_segs, 3)


if __name__ == "__main__":
    unittest.main()

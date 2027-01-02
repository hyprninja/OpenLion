"""Turn bans: which signs count, bans across a short link road, and never a road with no way on
(turn_bans.py)."""
import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import graph as graphs, layers, mapfile, schema, tiler, turn_bans  # noqa: E402
from made_up_roads import graph, node, road, segment  # noqa: E402

MEMBERS = [("from", "w", 1), ("via", "n", 7), ("to", "w", 2)]


def read(members=MEMBERS, **tags):
    return turn_bans.read({"type": "restriction", **{k.replace("__", ":"): v for k, v in tags.items()}}, members)


class WhichSignsCount(unittest.TestCase):
    def test_an_all_day_ban_on_cars(self):
        self.assertEqual(read(restriction="no_left_turn"), [("no_left_turn", 1, 7, 2)])
        self.assertEqual(read(restriction="only_straight_on"), [("only_straight_on", 1, 7, 2)])
        self.assertEqual(read(restriction__motorcar="no_u_turn"), [("no_u_turn", 1, 7, 2)])

    def test_a_part_time_ban_is_never_permanent(self):
        for tags in ({"restriction": "no_left_turn @ (07:00-09:00)"}, {"restriction__conditional": "no_left_turn @ (07:00-09:00)"},
                     {"restriction": "no_left_turn", "hour_on": "07:00", "hour_off": "09:00"},
                     {"restriction": "no_left_turn", "day_on": "Monday"},
                     {"restriction": "no_left_turn", "opening_hours": "Mo-Fr 07:00-09:00"},
                     {"restriction": "no_u_turn", "restriction_hours": "Mo-Fr 08:00-09:30,14:30-16:00; SH off; PH off"}):
            self.assertEqual(read(**tags), [], tags)

    def test_a_ban_that_exempts_cars_is_not_one(self):
        for exempt in ("motorcar", "bus;motorcar", "motor_vehicle", "vehicle", "psv, motorcar"):
            self.assertEqual(read(restriction="no_left_turn", **{"except": exempt}), [], exempt)
        for exempt in ("bus", "psv;bicycle", "hgv"):
            self.assertEqual(len(read(restriction="no_left_turn", **{"except": exempt})), 1, exempt)

    def test_a_ban_that_is_lifted_at_certain_hours_is_part_time(self):
        self.assertEqual(read(restriction="no_left_turn", restriction__conditional="none @ (19:00-07:00)"), [])
        self.assertEqual(read(restriction__motorcar="no_left_turn", restriction__motorcar__conditional="none @ (Sa,Su)"), [])
        self.assertEqual(len(read(restriction="no_u_turn", restriction__conditional="no_left_turn @ (07:00-09:00)")), 1)

    def test_a_ban_whose_hours_are_given_beside_it_is_part_time(self):
        """As on relation 20361069: the same ban once without hours and once with them."""
        hours = "no_right_turn @ (Mo-Fr 15:00-19:00)"
        self.assertEqual(read(restriction="no_right_turn", restriction__conditional=hours), [])
        self.assertEqual(read(restriction__motorcar="no_right_turn", restriction__motorcar__conditional=hours), [])
        self.assertEqual(len(read(restriction="no_right_turn", restriction__hgv__conditional=hours)), 1)

    def test_a_ban_that_exempts_cars_at_certain_hours_is_part_time(self):
        """As on relation 17811815, where everyone may turn in the morning."""
        for exempt in ("yes @ (Mo-Fr 06:00-10:00)", "motorcar @ (Sa,Su)", "bus;motor_vehicle @ (19:00-07:00)", "bus,motorcar @ (Sa,Su)",
                       "bus @ (Mo-Fr 06:00-10:00; PH off); motorcar @ (Su)"):
            self.assertEqual(read(restriction="no_left_turn", **{"except": "bus", "except:conditional": exempt}), [], exempt)
        for exempt in ("bus @ (Mo-Fr 06:00-10:00)", "no @ (Mo-Fr 06:00-10:00)", "bus @ (Sa); hgv @ (Su)"):
            self.assertEqual(len(read(restriction="no_left_turn", **{"except:conditional": exempt})), 1, exempt)

    def test_a_condition_that_is_not_a_time_lifts_nothing(self):
        for exempt in ("yes @ (emergency)", "motorcar @ (destination)", "motorcar @ (trailer); bus @ (Mo-Fr 06:00-10:00)"):
            self.assertEqual(len(read(restriction="no_left_turn", **{"except:conditional": exempt})), 1, exempt)
        self.assertEqual(len(read(restriction="no_left_turn", restriction__conditional="no_left_turn @ (weight>4.5)")), 1)

    def test_a_sign_for_cars_overrules_the_general_one(self):
        self.assertEqual(read(restriction="no_left_turn", restriction__motorcar="none"), [])
        self.assertEqual(read(restriction="no_left_turn", restriction__motorcar="no_u_turn"), [("no_u_turn", 1, 7, 2)])

    def test_a_ban_on_trucks_only_is_not_one(self):
        self.assertEqual(read(restriction__hgv="no_left_turn"), [])

    def test_a_ban_across_other_roads_names_them(self):
        members = [("from", "w", 1), ("via", "w", 5), ("via", "w", 6), ("to", "w", 2)]
        self.assertEqual(read(members, restriction="no_u_turn"), [("no_u_turn", 1, (5, 6), 2)])

    def test_every_road_a_no_entry_sign_faces(self):
        members = [("from", "w", 1), ("from", "w", 3), ("via", "n", 7), ("to", "w", 2)]
        self.assertEqual(read(members, restriction="no_entry"), [("no_entry", 1, 7, 2), ("no_entry", 3, 7, 2)])

    def test_unfinished_or_unknown_relations_are_ignored(self):
        self.assertEqual(read(MEMBERS[:2], restriction="no_left_turn"), [])
        self.assertEqual(read([MEMBERS[0], MEMBERS[2]], restriction="no_left_turn"), [])
        self.assertEqual(read(restriction="give_way"), [])
        self.assertEqual(turn_bans.read({"type": "multipolygon", "restriction": "no_left_turn"}, MEMBERS), [])


# Two one-way carriageways with a link across the median:
#   way 1 east along north=0 (pieces before and after the link), way 2 west along north=1,
#   way 5 the link at east=10. A cross street, way 3, leaves the far side of the link northwards.
EASTBOUND = road(1, [(0, 0), (10, 0), (20, 0)], highway="primary", oneway="yes", name="Parade")
WESTBOUND = road(2, [(20, 1), (10, 1), (0, 1)], highway="primary", oneway="yes", name="Parade")
LINK = road(5, [(10, 0), (10, 1)], name="Median")
CROSS = road(3, [(10, 1), (10, 9)], name="Cross Street")
NO_U_TURN = ("no_u_turn", 1, (5,), 2)


def drives(g):
    """{(first road ... last road)} of the bans on a chain, and the same of those stored backwards."""
    out = ([], [])
    for t in g.turns:
        n, chain = t["via"], [t["seg"]]
        for arm in t["arms"]:
            s = g.node_arms[n][arm]
            chain.append(s)
            n = g.seg_b[s] if g.seg_a[s] == n else g.seg_a[s]
        out[t["direction"]].append(tuple(chain if t["direction"] == 0 else reversed(chain)))
    return out


class AcrossALink(unittest.TestCase):
    def banned(self, ways, *bans):
        g, si, stats = graph(ways, bans)
        return g, drives(g), stats

    def test_a_u_turn_across_a_median(self):
        g, (first, last), _ = self.banned([EASTBOUND, WESTBOUND, LINK, CROSS], NO_U_TURN)
        chain = (segment(g, (0, 0), (10, 0)), segment(g, (10, 0), (10, 1)), segment(g, (10, 1), (0, 1)))
        self.assertEqual((first, last), ([chain], [chain]))       # from both ends, as the factory stores it
        self.assertEqual(sorted(t["direction"] for t in g.turns), [0, 1])

    def test_the_link_stays_open_for_every_other_turn(self):
        """No mask changes: only the whole manoeuvre is banned."""
        ways = [EASTBOUND, WESTBOUND, LINK, CROSS]
        self.assertEqual(graph(ways, [NO_U_TURN])[0].seg_restr, graph(ways)[0].seg_restr)

    def test_the_same_ban_twice_is_stored_once(self):
        g, _, _ = self.banned([EASTBOUND, WESTBOUND, LINK, CROSS], NO_U_TURN, ("no_left_turn", 1, (5,), 2))
        self.assertEqual(len(g.turns), 2)

    def test_across_two_links(self):
        ways = [EASTBOUND, road(2, [(20, 2), (10, 2), (0, 2)], highway="primary", oneway="yes", name="Parade"), LINK,
                road(6, [(10, 1), (10, 2)], name="Median"), road(3, [(10, 2), (10, 9)], name="Cross Street"),
                road(4, [(10, 1), (15, 1)], name="Tram Stop Road")]
        _, (first, last), _ = self.banned(ways, ("no_u_turn", 1, (5, 6), 2))
        self.assertEqual([len(c) for c in first + last], [4, 4])

    def test_only_one_way_on_bans_the_others(self):
        g, (first, _), _ = self.banned([EASTBOUND, WESTBOUND, LINK, CROSS], ("only_straight_on", 1, (5,), 3))
        self.assertEqual([c[-1] for c in first], [segment(g, (10, 1), (0, 1))])     # the other exits are one-way or the link

    def test_a_ban_the_signs_already_make_impossible_is_not_stored(self):
        ways = [EASTBOUND, WESTBOUND, road(5, [(10, 1), (10, 0)], name="Median", oneway="yes"), CROSS]
        self.assertEqual(self.banned(ways, NO_U_TURN)[0].turns, [])

    def test_a_chain_longer_than_a_record_holds_is_counted_not_stored(self):
        links = [road(50 + k, [(10, k), (10, k + 1)], name="Median") for k in range(6)]
        side = [road(60 + k, [(10, k), (15, k)], name="Side Street") for k in range(1, 6)]
        far = road(2, [(20, 6), (10, 6), (0, 6)], highway="primary", oneway="yes", name="Parade")
        g, _, stats = self.banned([EASTBOUND, far] + links + side, ("no_u_turn", 1, tuple(range(50, 56)), 2))
        self.assertEqual(g.turns, [])
        self.assertEqual(stats["restrictions skipped (too long)"], 1)

    def test_roads_that_are_not_on_the_map_or_dont_meet(self):
        for ban in (("no_u_turn", 1, (99,), 2), ("no_u_turn", 99, (5,), 2), ("no_u_turn", 1, (5,), 99),
                    ("no_u_turn", 1, (3,), 2)):
            self.assertEqual(self.banned([EASTBOUND, WESTBOUND, LINK, CROSS], ban)[0].turns, [], ban)

    def test_a_level_keeps_a_ban_only_if_all_its_junctions_are_on_it(self):
        """The arms are counted at each junction, and only the level's own junctions have them all."""
        g, si, _ = graph([EASTBOUND, WESTBOUND, LINK, CROSS], [NO_U_TURN])
        self.assertEqual(len(layers.derive(g, 2, si).turns), 2)
        self.assertEqual(drives(layers.derive(g, 2, si))[0][0].__len__(), 3)
        lesser = road(2, [(20, 1), (10, 1), (0, 1)], oneway="yes", name="Parade")
        g, si, _ = graph([EASTBOUND, lesser, LINK, CROSS], [NO_U_TURN])
        self.assertEqual(len(g.turns), 2)
        self.assertEqual(layers.derive(g, 2, si).turns, [])

    def test_it_reads_back_from_a_finished_map_file(self):
        self.addCleanup(schema.use, schema.active())
        schema.use(schema.V521)
        g, _, _ = graph([EASTBOUND, WESTBOUND, LINK, CROSS], [NO_U_TURN])
        data = tiler.tile(g, 0, bytes(0x5E), {"max_nodes": 3, "max_segs": 40, "max_bytes": 32000})
        self.assertGreater(mapfile.MapFile(data).pcl_cnt, 1)
        back = graphs.extract(data)
        place = lambda g, chain: [{g.node_xy[g.seg_a[s]], g.node_xy[g.seg_b[s]]} for s in chain]    # noqa: E731
        self.assertEqual([place(back, c) for side in drives(back) for c in side],
                         [place(g, c) for side in drives(g) for c in side])


class AWayOn(unittest.TestCase):
    """A driver who follows the map must never reach a point where every way on is banned."""
    ARRIVE = road(1, [(0, 0), (10, 0)], name="Arrival Road", oneway="yes")

    def exits(self, ways, bans, frm=(0, 0), junction=(10, 0)):
        g, _, stats = graph(ways, bans)
        s, n = segment(g, frm, junction), node(g, junction)
        mask = (g.seg_restr[s] or (0, 0))[g.seg_b[s] == n]
        return [k for k in range(len(g.node_arms[n])) if not mask >> k & 1], stats

    def test_the_last_way_on_is_never_banned(self):
        ways = [self.ARRIVE, road(2, [(10, 0), (20, 0)], name="Ahead Road")]
        exits, stats = self.exits(ways, [("no_straight_on", 1, "?", 2)])
        self.assertEqual(len(exits), 1)
        via = ways[0][2].ids[-1]
        exits, stats = self.exits(ways, [("no_straight_on", 1, via, 2)])
        self.assertEqual(len(exits), 1)
        self.assertEqual(stats["restrictions dropped (no way on)"], 1)

    def test_two_bans_that_close_every_way_together(self):
        ways = [self.ARRIVE, road(2, [(10, 0), (20, 0)], name="Ahead Road"), road(3, [(10, 0), (10, 9)], name="Left Road")]
        via = ways[0][2].ids[-1]
        self.assertEqual(len(self.exits(ways, [("no_straight_on", 1, via, 2)])[0]), 1)
        self.assertEqual(len(self.exits(ways, [("no_straight_on", 1, via, 2), ("no_left_turn", 1, via, 3)])[0]), 2)

    def test_turning_back_is_a_way_on_where_it_is_allowed(self):
        """As on the factory cards (257 such junctions on the MY12)."""
        ways = [road(1, [(0, 0), (10, 0)], name="Arrival Road"), road(2, [(10, 0), (20, 0)], name="Ahead Road")]
        via = ways[0][2].ids[-1]
        g, _, _ = graph(ways, [("no_straight_on", 1, via, 2)])
        n, s = node(g, (10, 0)), segment(g, (0, 0), (10, 0))
        self.assertEqual(g.seg_restr[s][1], 1 << g.node_arms[n].index(segment(g, (10, 0), (20, 0))))

    def test_a_ban_across_a_link_that_is_the_only_way_on(self):
        """Every way out of the link is banned to a driver who can only go into the link."""
        west = road(2, [(10, 1), (0, 1)], highway="primary", oneway="yes", name="Parade")
        first = road(1, [(0, 0), (10, 0)], highway="primary", oneway="yes", name="Parade")
        link = road(5, [(10, 0), (10, 1)], name="Median", oneway="yes")
        g, _, stats = graph([first, west, link], [NO_U_TURN])
        self.assertEqual(g.turns, [])
        self.assertEqual(stats["restrictions dropped (no way on)"], 1)
        g, _, _ = graph([EASTBOUND, west, link], [NO_U_TURN])       # here the driver can go straight on instead
        self.assertEqual(len(g.turns), 2)

    def test_a_side_street_on_the_way_is_a_way_on(self):
        """Two links in a row: the driver must take the first, but can turn off before the last."""
        ways = [road(1, [(0, 0), (10, 0)], oneway="yes", name="Parade"), road(2, [(10, 2), (0, 2)], oneway="yes", name="Parade"),
                road(5, [(10, 0), (10, 1)], oneway="yes", name="Median"), road(6, [(10, 1), (10, 2)], oneway="yes", name="Median")]
        ban = ("no_u_turn", 1, (5, 6), 2)
        self.assertEqual(graph(ways, [ban])[0].turns, [])
        self.assertEqual(len(graph(ways + [road(4, [(10, 1), (15, 1)], name="Tram Stop Road")], [ban])[0].turns), 2)


if __name__ == "__main__":
    unittest.main()

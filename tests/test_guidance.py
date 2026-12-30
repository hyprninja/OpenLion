"""The marks turn-by-turn guidance reads: pieces inside a junction, turning lanes, motorway ramps,
road angles, towns, tunnels and long bridges (docs/47_guidance_and_places.md)."""
import os
import random
import sys
import types
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import card_rules, guidance, mapfile, osm_import, street_names, tiler  # noqa: E402
from made_up_roads import collected  # noqa: E402
from small_town import way  # noqa: E402

ORIGIN = (14496000, -3781000)
EAST_M, NORTH_M = 0.879, 1.112          # metres in one map unit here


def at(east, north):
    """A place in metres from the origin."""
    return ORIGIN[0] + round(east / EAST_M), ORIGIN[1] + round(north / NORTH_M)


def road(way_id, places, **tags):
    """places: [(metres east, metres north)]; two roads through the same place meet there."""
    return way(way_id, [(hash(at(*p)), at(*p)) for p in places], **tags)


def built(*ways):
    return osm_import.build_graph(collected(ways))


def piece(g, a, b):
    ends = {at(*a), at(*b)}
    return next(s for s in range(g.n_segs) if {g.node_xy[g.seg_a[s]], g.node_xy[g.seg_b[s]]} == ends)


def marks(network, a, b):
    g, si, _ = network
    return mapfile.seginfo_fields(si[g.seg_info[piece(g, a, b)]])


ONE_WAY = {"oneway": "yes"}


def divided_crossing(gap, same_way=False):
    """A two-way street north to south over an east-west road in two halves, gap metres apart."""
    far = [(300, gap), (0, gap), (-300, gap)]
    return built(road(1, [(-300, 0), (0, 0), (300, 0)], highway="primary", **ONE_WAY),
                 road(2, far[::-1] if same_way else far, highway="primary", **ONE_WAY),
                 road(3, [(0, -300), (0, 0), (0, gap), (0, gap + 300)], highway="tertiary"))


class Numbers(unittest.TestCase):
    def test_the_marks_are_the_factorys(self):
        """As the map software on the card names them (dbal_dll.dll)."""
        self.assertEqual((guidance.BRIDGE, guidance.ROUNDABOUT, guidance.TUNNEL, guidance.INSIDE_JUNCTION), (1, 2, 3, 5))
        self.assertEqual((guidance.MOTORWAY, guidance.CONNECTOR, guidance.RAMP, guidance.FERRY), (0, 5, 6, 9))


class InsideAJunction(unittest.TestCase):
    def test_the_piece_between_the_two_halves_is_part_of_the_junction(self):
        network = divided_crossing(20)
        self.assertEqual(marks(network, (0, 0), (0, 20))["landmark"], guidance.INSIDE_JUNCTION)
        for a, b in (((0, 0), (0, -300)), ((0, 20), (0, 320)), ((0, 0), (300, 0)), ((-300, 0), (0, 0))):
            self.assertEqual(marks(network, a, b)["landmark"], 0, (a, b))

    def test_only_up_to_forty_metres(self):
        self.assertEqual(marks(divided_crossing(38), (0, 0), (0, 38))["landmark"], guidance.INSIDE_JUNCTION)
        self.assertEqual(marks(divided_crossing(43), (0, 0), (0, 43))["landmark"], 0)

    def test_two_one_way_streets_the_same_way_are_two_junctions(self):
        self.assertEqual(marks(divided_crossing(20, same_way=True), (0, 0), (0, 20))["landmark"], 0)

    def test_ordinary_streets_close_together_are_two_junctions(self):
        network = built(road(1, [(-300, 0), (0, 0), (300, 0)]), road(2, [(-300, 20), (0, 20), (300, 20)]),
                        road(3, [(0, -300), (0, 0), (0, 20), (0, 300)]))
        self.assertEqual(marks(network, (0, 0), (0, 20))["landmark"], 0)

    def side_road_in_two_halves(self, gap, **tags):
        network = built(road(1, [(-300, 0), (0, 0), (gap, 0), (300, 0)], highway="secondary"),
                        road(2, [(0, 0), (0, -300)], **ONE_WAY, **tags), road(3, [(gap, -300), (gap, 0)], **ONE_WAY, **tags))
        return marks(network, (0, 0), (gap, 0))["landmark"]

    def test_a_divided_side_road_that_ends_here_counts_up_to_fifteen_metres(self):
        self.assertEqual(self.side_road_in_two_halves(13, name="Park Avenue"), guidance.INSIDE_JUNCTION)
        self.assertEqual(self.side_road_in_two_halves(18, name="Park Avenue"), 0)

    def test_the_way_in_and_out_of_a_car_park_does_not(self):
        self.assertEqual(self.side_road_in_two_halves(13, highway="service"), 0)

    def test_a_roundabout_keeps_its_own_mark(self):
        ring = [(0, 0), (10, 10), (0, 20), (-10, 10), (0, 0)]
        network = built(road(1, ring, junction="roundabout"), road(2, [(-300, 0), (0, 0), (300, 0)], **ONE_WAY),
                        road(3, [(300, 20), (0, 20), (-300, 20)], **ONE_WAY))
        for s in range(network[0].n_segs):
            f = mapfile.seginfo_fields(network[1][network[0].seg_info[s]])
            self.assertNotEqual(f["landmark"], guidance.INSIDE_JUNCTION)
        self.assertEqual(sum(mapfile.seginfo_fields(network[1][i])["landmark"] == 2 for i in network[0].seg_info), 2)

    def test_a_turning_lane_that_is_a_roundabout_keeps_it_too(self):
        self.assertEqual(marks(corner(30, junction="roundabout"), (-30, 0), (0, -30))["landmark"], guidance.ROUNDABOUT)

    def test_the_closed_end_of_a_divided_road_does_not(self):
        """No other road there: the short piece is where the road turns back on itself."""
        network = built(road(1, [(0, 0), (13, 0)], name="Park Avenue"), road(2, [(0, 0), (0, -300)], name="Park Avenue", **ONE_WAY),
                        road(3, [(13, -300), (13, 0)], name="Park Avenue", **ONE_WAY))
        self.assertEqual(marks(network, (0, 0), (13, 0))["landmark"], 0)


def corner(size, highway="primary_link", oneway="yes", **tags):
    """A lane that leaves an eastbound street early to turn south into a side street."""
    return built(road(1, [(-300, 0), (-size, 0), (0, 0), (300, 0)], highway="primary"),
                 road(2, [(0, 0), (0, -size), (0, -300)], highway="secondary"),
                 road(3, [(-size, 0), (0, -size)], highway=highway, oneway=oneway, **tags))


class TurningLanes(unittest.TestCase):
    def test_a_lane_that_cuts_a_corner_is_part_of_the_junction(self):
        f = marks(corner(30), (-30, 0), (0, -30))
        self.assertEqual((f["landmark"], f["class"]), (guidance.INSIDE_JUNCTION, 2))

    def test_a_long_one_is_a_road(self):
        self.assertEqual(marks(corner(54), (-54, 0), (0, -54))["landmark"], guidance.INSIDE_JUNCTION)       # 76 m
        self.assertEqual(marks(corner(59), (-59, 0), (0, -59))["landmark"], 0)       # 83 m

    def test_a_two_way_one_is_a_road(self):
        self.assertEqual(marks(corner(30, oneway="no"), (-30, 0), (0, -30))["landmark"], 0)

    def test_one_off_a_motorway_is_a_ramp(self):
        f = marks(corner(30, highway="motorway_link"), (-30, 0), (0, -30))
        self.assertEqual((f["landmark"], f["class"]), (0, guidance.RAMP))

    def test_one_beside_a_straight_road_is_a_road(self):
        network = built(road(1, [(-300, 0), (0, 0), (60, 0), (300, 0)], highway="primary"),
                        road(2, [(0, 0), (30, 8), (60, 0)], highway="primary_link", **ONE_WAY))
        g, si, _ = network
        self.assertEqual([mapfile.seginfo_fields(si[i])["landmark"] for i in g.seg_info], [0] * 4)

    def test_one_with_a_street_name_is_a_road(self):
        self.assertEqual(marks(corner(30, name="Barker Road"), (-30, 0), (0, -30))["landmark"], 0)

    def test_one_with_a_ramp_name_still_counts(self):
        self.assertEqual(marks(corner(30, name="High Street Slip Lane"), (-30, 0), (0, -30))["landmark"], guidance.INSIDE_JUNCTION)

    def test_a_short_link_with_no_corner_to_cut_is_a_road(self):
        network = built(road(1, [(-300, 0), (0, 0)], highway="primary"), road(2, [(0, 0), (30, 0)], highway="primary_link", **ONE_WAY),
                        road(3, [(30, 0), (300, 0)], highway="primary"))
        self.assertEqual(marks(network, (0, 0), (30, 0))["landmark"], 0)

    def test_an_ordinary_one_way_street_is_a_road(self):
        self.assertEqual(marks(corner(30, highway="residential"), (-30, 0), (0, -30))["landmark"], 0)


class Ramps(unittest.TestCase):
    def test_only_motorway_links_are_ramps(self):
        for highway, wanted in (("motorway_link", 6), ("trunk_link", 2), ("primary_link", 2), ("secondary_link", 2), ("tertiary_link", 3)):
            self.assertEqual(osm_import.seginfo_fields({"highway": highway})["class"], wanted, highway)

    def test_a_link_keeps_its_place_in_the_road_levels(self):
        for highway, wanted in (("motorway_link", 3), ("trunk_link", 2), ("primary_link", 1), ("secondary_link", 1), ("tertiary_link", 0)):
            self.assertEqual(osm_import.road_rank({"highway": highway}), wanted, highway)

    def ramp(self, start, end):
        """Two roads 400 m apart and a one-way ramp in two pieces from the first to the second."""
        return built(road(1, [(-500, 0), (0, 0), (500, 0)], highway=start, **ONE_WAY),
                     road(2, [(-500, 400), (400, 400), (900, 400)], highway=end, **ONE_WAY),
                     road(3, [(0, 0), (200, 200)], highway="motorway_link", **ONE_WAY),
                     road(4, [(200, 200), (400, 400)], highway="motorway_link", **ONE_WAY))

    def classes(self, network):
        return [marks(network, *ends)["class"] for ends in (((0, 0), (200, 200)), ((200, 200), (400, 400)))]

    def test_a_ramp_from_motorway_to_motorway_is_a_connector(self):
        self.assertEqual(self.classes(self.ramp("motorway", "motorway")), [guidance.CONNECTOR] * 2)

    def test_an_exit_and_an_entry_are_plain_ramps(self):
        self.assertEqual(self.classes(self.ramp("motorway", "primary")), [guidance.RAMP] * 2)
        self.assertEqual(self.classes(self.ramp("primary", "motorway")), [guidance.RAMP] * 2)

    def test_a_ramp_that_also_leads_to_a_street_is_a_plain_ramp(self):
        network = built(road(1, [(-500, 0), (0, 0), (500, 0)], highway="motorway", **ONE_WAY),
                        road(2, [(-500, 400), (400, 400), (900, 400)], highway="motorway", **ONE_WAY),
                        road(3, [(0, 0), (200, 200)], highway="motorway_link", **ONE_WAY),
                        road(4, [(200, 200), (400, 400)], highway="motorway_link", **ONE_WAY),
                        road(5, [(200, 200), (600, 200)], highway="motorway_link", **ONE_WAY),
                        road(6, [(600, 0), (600, 200), (600, 390)], highway="primary"))
        self.assertEqual(self.classes(network), [guidance.RAMP, guidance.CONNECTOR])


    def test_a_two_way_ramp_that_leads_to_a_street_counts_too(self):
        network = built(road(1, [(-500, 0), (0, 0), (500, 0)], highway="motorway", **ONE_WAY),
                        road(2, [(-500, 400), (400, 400), (900, 400)], highway="motorway", **ONE_WAY),
                        road(3, [(0, 0), (200, 200)], highway="motorway_link", **ONE_WAY),
                        road(4, [(200, 200), (400, 400)], highway="motorway_link", **ONE_WAY),
                        road(5, [(200, 200), (600, 200)], highway="motorway_link"),
                        road(6, [(600, 0), (600, 200), (600, 390)], highway="primary"))
        self.assertEqual(self.classes(network), [guidance.RAMP] * 2)


class RampNames(unittest.TestCase):
    def test_which_names_are_a_ramps(self):
        for name in ("Pacific Motorway Onramp", "Warrigal Road Off Ramp", "M5 Motorway Eastbound On-ramp", "West Gate Out-Todd Ramp Of",
                     "Pennant Hills Road Exit", "Reid Highway Entry", "U-Turn Bay", "U Turn Bay", "Queens Road Slip Road",
                     "Stud Road slip lane", "Turning Lane", "Rest Area Offframp", "Exit 87 Southport Burleigh Road", "Entry to The Ring Road", "The Lakes Way Turnoff"):
            self.assertTrue(street_names.is_ramp_name(name), name)
        for name in ("Barker Road", "Rampion Hills Road", "Grampian Drive", "The Entrance Road", "Link Road", "Exita Street",
                     "Turners Lane", "Entryway Court", "Cramp Road", "Cramp Gully Road", "Tramp Street", "Boat Ramp Road", "Port Entry Road", "The Exit Drive", "", None):
            self.assertFalse(street_names.is_ramp_name(name), name)

    def label(self, highway, **tags):
        g, _, _ = built(road(1, [(0, 0), (300, 0)], highway=highway, **tags))
        return tuple(g.seg_label[0])

    def test_a_links_ramp_name_is_left_off_and_its_street_name_kept(self):
        self.assertEqual(self.label("motorway_link", name="Pacific Motorway Onramp"), (None, None, None))
        self.assertEqual(self.label("trunk_link", name="Barker Road"), ("Barker Road", None, None))
        self.assertEqual(self.label("motorway_link", name="Gateway Offramp", ref="M1", alt_name="Old Coast Road"),
                         (None, "M1", "Old Coast Road"))
        self.assertEqual(self.label("motorway_link", name="Old Coast Road", alt_name="Gateway Offramp;Shore Road"),
                         ("Old Coast Road", None, "Shore Road"))

    def test_a_street_name_beside_a_ramps_in_one_tag_is_kept(self):
        self.assertEqual(self.label("motorway_link", name="Gateway Offramp;Old Coast Road"), ("Old Coast Road", None, None))

    def test_a_street_keeps_its_name_whatever_it_is(self):
        self.assertEqual(self.label("residential", name="Boat Ramp"), ("Boat Ramp", None, None))


class Angles(unittest.TestCase):
    def angles(self, g, place):
        n = g.node_xy.index(at(*place))
        return [round(osm_import.bearing(g.node_xy[n], guidance.first_point(g, s, n)), 6) for s in g.node_arms[n]]

    def assert_apart(self, g, place):
        found = self.angles(g, place)
        self.assertEqual(len(found), len(set(found)))
        self.assertEqual(found, sorted(found))

    def test_two_roads_that_start_with_the_same_short_step(self):
        """Both bend about 1 m from the junction, one then north-east and one south-east."""
        g, _, _ = built(road(1, [(0, 0), (1, 0), (200, 200)]), road(2, [(0, 0), (2, 0), (200, -200)]), road(3, [(-200, 0), (0, 0)]))
        self.assert_apart(g, (0, 0))
        north_east, south_east = self.angles(g, (0, 0))[:2]
        self.assertAlmostEqual(north_east, 45, delta=2)
        self.assertAlmostEqual(south_east, 135, delta=2)

    def test_the_other_end_of_a_road_too(self):
        g, _, _ = built(road(1, [(-200, 200), (-1, 0), (0, 0)]), road(2, [(-200, -200), (-2, 0), (0, 0)]))
        self.assert_apart(g, (0, 0))

    def test_two_roads_side_by_side_for_a_while(self):
        """No bend to leave out: they are drawn on one line for 60 m, then part."""
        g, _, _ = built(road(1, [(0, 0), (60, 0), (200, 100)]), road(2, [(0, 0), (50, 0), (200, -100)]))
        self.assert_apart(g, (0, 0))
        far_ends = [g.node_xy[g.seg_b[s]] for s in g.node_arms[g.node_xy.index(at(0, 0))]]
        self.assertEqual(far_ends, [at(200, 100), at(200, -100)])

    def test_two_straight_roads_on_one_line(self):
        g, _, _ = built(road(1, [(0, 0), (100, 0)]), road(2, [(0, 0), (200, 0)]))
        self.assert_apart(g, (0, 0))

    def nudged(self, *others):
        """Two straight roads on one line, 100 and 200 m long -> the graph, the piece that got a bend, its far end."""
        g, _, _ = built(road(1, [(0, 0), (100, 0)]), road(2, [(0, 0), (200, 0)]), *others)
        s = next(s for s in range(2) if g.seg_shape[s])
        return g, s, g.node_xy[g.seg_b[s]]

    def test_the_far_end_is_put_right_too(self):
        """The new bend halfway is also the first thing a driver sees from the other end."""
        g, s, far = self.nudged()
        bend = g.seg_shape[s][0]

        def metres(x, y):
            return (x - ORIGIN[0]) * EAST_M, (y - ORIGIN[1]) * NORTH_M

        for times, side in ((2, 2), (4, 2)):        # on the very line of the bend; between it and the old line
            to = far[0] + times * (bend[0] - far[0]), far[1] + side * (bend[1] - far[1])
            g, _, _ = self.nudged(road(3, [metres(*far), metres(*to)]))
            self.assert_apart(g, metres(*far))
            self.assert_apart(g, (0, 0))

    def test_any_tangle_of_overlapping_roads_comes_apart(self):
        """Short roads on a small grid, so that many share a line, a bend or a whole stretch. Junctions stay put."""
        pick, seen = random.Random(5), 0
        for size, roads in ((9, 5), (12, 7)) * 750:
            places = sorted({(pick.randrange(size), pick.randrange(size)) for _ in range(roads + 3)})
            ways = []
            for k in range(roads):
                points = [(ORIGIN[0] + x, ORIGIN[1] + y) for x, y in pick.sample(places, pick.choice((2, 2, 3, 4)))]
                if pick.random() < 0.2:             # its end mapped twice
                    points.insert(-1, points[-1])
                ends = 0, len(points) - 1
                ways.append(way(k, [(hash(p) if j in ends else hash((k, j)), p) for j, p in enumerate(points)]))
            g, _, stats = osm_import.build_graph(collected(ways))
            seen += stats["junctions with two roads at one angle"]
            self.assertEqual(stats["junctions still with two roads at one angle"], 0)
            for n in range(g.n_nodes):
                self.assertIn((g.node_xy[n][0] - ORIGIN[0], g.node_xy[n][1] - ORIGIN[1]), places)
                self.assertFalse(card_rules.at_one_angle(g.node_xy[n], [guidance.first_point(g, s, n) for s in g.node_arms[n]]))
        self.assertGreater(seen, 500)

    def test_a_bend_further_off_is_moved_and_not_left_out(self):
        g, _, _ = built(road(1, [(0, 0), (6, 0), (200, 200)]), road(2, [(0, 0), (8, 0), (200, -200)]))
        self.assert_apart(g, (0, 0))
        self.assertEqual([len(g.seg_shape[s] or ()) for s in range(2)], [1, 1])

    def test_two_long_straight_ferries_from_one_terminal(self):
        """A bend halfway on a leg this long is further than one step of the map file reaches."""
        x, y = ORIGIN
        for south in (1, -1):
            ways = [way(k, [(1, (x, y)), (k, (x, y - south * length))], highway=osm_import.FERRY) for k, length in ((2, 70000), (3, 90000))]
            g, _, _ = built(*ways)
            tiler.tile(g, 0, bytes(0x5E))
            n = g.node_xy.index((x, y))
            self.assertFalse(card_rules.at_one_angle((x, y), [guidance.first_point(g, s, n) for s in g.node_arms[n]]))

    def test_a_road_is_never_bent_onto_a_junction(self):
        def units(*places):
            return [(hash((px, py)), (ORIGIN[0] + px, ORIGIN[1] + py)) for px, py in places]
        g, _, _ = built(way(1, units((4, 7), (2, 2))), way(2, units((2, 2), (4, 7), (5, 7))), way(3, units((5, 2), (4, 4))))
        for s in range(g.n_segs):
            line = [g.node_xy[g.seg_a[s]], *(g.seg_shape[s] or ()), g.node_xy[g.seg_b[s]]]
            self.assertTrue(all(p != q for p, q in zip(line, line[1:])), line)

    def test_only_one_of_the_two_is_changed_if_that_does_it(self):
        g, _, _ = built(road(1, [(0, 0), (1, 0), (60, 0), (200, 100)]), road(2, [(0, 0), (2, 0), (50, 0), (200, -100)]))
        self.assert_apart(g, (0, 0))
        self.assertEqual(sorted(len(g.seg_shape[s]) for s in range(2)), [1, 2])

    def test_a_road_straight_through_a_junction_stays_straight(self):
        g, _, _ = built(road(1, [(-200, 0), (0, 0), (200, 0)]), road(2, [(0, 0), (0, -200)]))
        self.assertEqual([list(shape or ()) for shape in g.seg_shape], [[], [], []])

    def test_other_roads_are_drawn_as_before(self):
        g, _, _ = built(road(1, [(0, 0), (1, 0), (200, 200)]), road(2, [(0, 0), (0, -200)]))
        self.assertEqual(list(g.seg_shape[piece(g, (0, 0), (200, 200))]), [at(1, 0)])

    def test_a_road_drawn_twice_is_kept_once_with_its_name(self):
        for names in (({"name": "Coast Road"}, {}), ({}, {"name": "Coast Road"})):
            g, si, stats = built(road(1, [(0, 0), (100, 50), (200, 0)], highway="tertiary", **names[0]),
                                 road(2, [(0, 0), (100, 50), (200, 0)], **names[1]), road(3, [(-200, 0), (0, 0)]))
            self.assertEqual(stats["roads drawn twice"], 2)     # split where the two meet, at the bend
            self.assertEqual(g.n_segs, 3)
            s = piece(g, (0, 0), (100, 50))
            self.assertEqual(g.seg_label[s][0], "Coast Road")
            self.assertEqual(mapfile.seginfo_fields(si[g.seg_info[s]])["rank"], 1)      # the more important of the two

    def test_both_names_of_a_road_drawn_twice_can_be_found(self):
        g, _, _ = built(road(1, [(0, 0), (200, 0)], name="Coast Road", alt_name="Old Road"),
                        road(2, [(0, 0), (200, 0)], name="Shore Road", ref="B70"))
        self.assertEqual([tuple(label) for label in g.seg_label], [("Coast Road", "B70", "Old Road;Shore Road")])

    def test_no_name_or_number_of_a_road_drawn_twice_is_lost(self):
        for first, second, wanted in (
                ({"name": "Coast Road", "ref": "M1"}, {"name": "Shore Road", "ref": "A8"}, ("Coast Road", "M1;A8", "Shore Road")),
                ({"ref": "M1"}, {"ref": "A8"}, (None, "M1;A8", None)), ({"ref": "M1"}, {"ref": "M1"}, (None, "M1", None)),
                ({"alt_name": "Old Road"}, {"name": "Shore Road", "alt_name": "New Road"}, ("Shore Road", None, "Old Road;New Road")),
                ({"name": "Coast Road"}, {"name": "Coast Road", "alt_name": "Old Road"}, ("Coast Road", None, "Old Road"))):
            g, _, _ = built(road(1, [(0, 0), (200, 0)], **first), road(2, [(0, 0), (200, 0)], **second))
            self.assertEqual([tuple(label) for label in g.seg_label], [wanted])

    def test_a_road_drawn_twice_keeps_the_speed_limit_either_copy_has(self):
        for first, second in (({"maxspeed": "80"}, {}), ({}, {"maxspeed": "80"})):
            g, _, _ = built(road(1, [(0, 0), (200, 0)], **first), road(2, [(0, 0), (200, 0)], **second))
            self.assertEqual([adas["speed_kmh"] for adas in g.seg_adas], [80])

    def test_openstreetmaps_limit_beats_the_governments_there_too(self):
        g, _, _ = osm_import.build_graph(collected([road(1, [(0, 0), (200, 0)]), road(2, [(0, 0), (200, 0)], maxspeed="80")]),
                                         speed_fill=lambda xy, highway: 60)
        self.assertEqual([adas["speed_kmh"] for adas in g.seg_adas], [80])

    def test_two_halves_drawn_on_one_line_are_a_two_way_road(self):
        for second in ({"oneway": "-1"}, {}):
            g, si, _ = built(road(1, [(0, 0), (200, 0)], **ONE_WAY), road(2, [(0, 0), (200, 0)], **second))
            f = mapfile.seginfo_fields(si[g.seg_info[0]])
            self.assertEqual((g.n_segs, f["drivable_lower"], f["drivable_upper"]), (1, 1, 1))

    def test_a_turn_ban_on_either_copy_still_counts(self):
        ways = [road(1, [(0, 0), (200, 0)]), road(2, [(0, 0), (200, 0)]), road(3, [(200, 0), (400, 0)]), road(4, [(200, 0), (200, 200)])]
        for copy in (1, 2):
            g, _, _ = osm_import.build_graph(collected(ways, restrictions=[("no_left_turn", copy, ways[3][2].ids[0], 4)]))
            n = g.node_xy.index(at(200, 0))
            s = piece(g, (0, 0), (200, 0))
            arm = g.node_arms[n].index(piece(g, (200, 0), (200, 200)))
            self.assertTrue(g.seg_restr[s] and g.seg_restr[s][1] >> arm & 1)

    def test_two_roads_between_the_same_junctions_stay_two(self):
        g, _, _ = built(road(1, [(0, 0), (100, 50), (200, 0)]), road(2, [(0, 0), (100, -50), (200, 0)]))
        self.assertEqual(g.n_segs, 2)


def grid(streets, spacing=100, **tags):
    """streets x streets crossings, spacing metres apart."""
    line = [spacing * k for k in range(-1, streets + 1)]
    return ([road(100 + k, [(spacing * k, y) for y in line], **tags) for k in range(streets)]
            + [road(200 + k, [(x, spacing * k) for x in line], **tags) for k in range(streets)])


class Towns(unittest.TestCase):
    def in_town(self, streets, **tags):
        f = marks(built(*grid(streets, **tags)), (300, 300), (300, 400))
        self.assertEqual(f["urban"], f["detailedcity"])
        return f["urban"]

    def test_many_junctions_around_make_a_town(self):
        self.assertEqual(self.in_town(10), 1)                       # 100 junctions in 1 km square

    def test_a_few_streets_do_not(self):
        self.assertEqual(self.in_town(6), 0)                        # 36

    def test_from_seventy_junctions(self):
        for junctions, wanted in ((69, False), (70, True)):
            places = [(10 * k, 0) for k in range(junctions)] + [(5, 5)]
            g = types.SimpleNamespace(node_xy=places, node_arms=[(1, 2, 3)] * junctions + [(1, 2)])
            self.assertEqual((0, 0) in guidance._town_cells(g), wanted, junctions)

    def test_a_ferry_in_a_town_is_no_town_road(self):
        f = marks(built(*grid(10), road(1, [(310, 310), (390, 390)], highway=osm_import.FERRY)), (310, 310), (390, 390))
        self.assertEqual((f["urban"], f["detailedcity"]), (0, 1))

    def test_a_fast_road_through_a_town_is_in_town(self):
        self.assertEqual(self.in_town(10, highway="primary", maxspeed="80"), 1)

    def test_a_slow_street_in_the_country_is_not(self):
        f = marks(built(road(1, [(0, 0), (500, 0)], maxspeed="50")), (0, 0), (500, 0))
        self.assertEqual((f["urban"], f["detailedcity"]), (0, 0))

    def test_a_bend_is_no_junction(self):
        """Places where a road only bends or changes its name don't make a town."""
        ways = [road(k * 100 + j, [(100 * j, 20 * k), (100 * j + 100, 20 * k)]) for k in range(15) for j in range(10)]
        self.assertEqual(marks(built(*ways), (300, 40), (400, 40))["urban"], 0)

    def test_a_ferry_is_marked_as_before(self):
        f = marks(built(road(1, [(0, 0), (500, 0)], highway=osm_import.FERRY)), (0, 0), (500, 0))
        self.assertEqual((f["urban"], f["detailedcity"]), (0, 1))


class TunnelsAndBridges(unittest.TestCase):
    def mark(self, length, **tags):
        return marks(built(road(1, [(0, 0), (length, 0)], **tags)), (0, 0), (length, 0))["landmark"]

    def test_tunnels_on_main_roads(self):
        for highway in ("motorway", "trunk", "primary", "motorway_link"):
            self.assertEqual(self.mark(60, highway=highway, tunnel="yes"), guidance.TUNNEL, highway)
        for highway in ("secondary", "residential", "service"):
            self.assertEqual(self.mark(60, highway=highway, tunnel="yes"), 0, highway)

    def test_what_is_no_tunnel(self):
        for value in ("no", "building_passage", "covered", "culvert"):
            self.assertEqual(self.mark(60, highway="primary", tunnel=value), 0, value)

    def test_long_bridges_on_main_roads(self):
        self.assertEqual(self.mark(210, highway="primary", bridge="yes"), guidance.BRIDGE)
        self.assertEqual(self.mark(210, highway="primary", bridge="viaduct"), guidance.BRIDGE)
        self.assertEqual(self.mark(190, highway="primary", bridge="yes"), 0)
        self.assertEqual(self.mark(210, highway="tertiary", bridge="yes"), 0)
        self.assertEqual(self.mark(210, highway="primary", bridge="no"), 0)

    def test_from_two_hundred_metres(self):
        tags = {"highway": "primary", "bridge": "yes"}
        self.assertEqual([guidance.tunnel_or_bridge(tags, metres) for metres in (199.9, 200)], [0, guidance.BRIDGE])

    def test_a_roundabout_in_a_tunnel_keeps_its_own_mark(self):
        self.assertEqual(self.mark(60, highway="primary", tunnel="yes", junction="roundabout"), guidance.ROUNDABOUT)

    def test_the_whole_bridge_counts_not_each_piece(self):
        network = built(road(1, [(0, 0), (150, 0), (300, 0)], highway="primary", bridge="yes"), road(2, [(150, 0), (150, 300)]))
        self.assertEqual(marks(network, (0, 0), (150, 0))["landmark"], guidance.BRIDGE)

    def test_a_junction_on_a_bridge_is_still_a_junction(self):
        network = built(road(1, [(-300, 0), (0, 0), (300, 0)], highway="primary", bridge="yes", **ONE_WAY),
                        road(2, [(300, 20), (0, 20), (-300, 20)], highway="primary", bridge="yes", **ONE_WAY),
                        road(3, [(0, -300), (0, 0), (0, 20), (0, 300)], highway="primary", bridge="yes"))
        self.assertEqual(marks(network, (0, 0), (0, 20))["landmark"], guidance.INSIDE_JUNCTION)


if __name__ == "__main__":
    unittest.main()

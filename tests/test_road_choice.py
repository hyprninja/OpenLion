"""Which ferries, lanes, unnamed tracks and tolls go on the map (road_choice.py)."""
import os
import sys
import tempfile
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import mapfile, osm_import, pipeline, road_choice  # noqa: E402
from made_up_roads import chosen, collected, ferry, road, segment  # noqa: E402

# a mainland that can be driven all over, and an island east of it
MAINLAND = [road(1, [(0, 0), (4, 0)], name="South Street"), road(2, [(4, 0), (4, 4)], name="East Street"),
            road(3, [(4, 4), (0, 4), (0, 0)], name="West Street")]
ISLAND = road(10, [(50, 0), (54, 0)], name="Island Road")


def ferry_tags(**tags):
    return {"route": "ferry", **tags}


class CarFerries(unittest.TestCase):
    def test_a_ferry_is_a_car_ferry_only_when_cars_are_let_on(self):
        for tags in ({"motor_vehicle": "yes"}, {"motorcar": "yes", "access": "no"}, {"vehicle": "designated"},
                     {"motorcar": "yes", "motor_vehicle": "no"}, {"motor_vehicle": "permissive"}):
            self.assertTrue(road_choice.is_car_ferry(ferry_tags(**tags)), tags)

    def test_passenger_and_private_ferries_stay_out(self):
        for tags in ({}, {"foot": "yes"}, {"access": "yes"}, {"motor_vehicle": "no"}, {"motor_vehicle": "private"},
                     {"motorcar": "no", "motor_vehicle": "yes"}, {"ferry": "yes"}):
            self.assertFalse(road_choice.is_car_ferry(ferry_tags(**tags)), tags)
        self.assertFalse(road_choice.is_car_ferry({"route": "road", "motor_vehicle": "yes"}))

    def test_freight_runs_stay_out(self):
        for name in ("Hamilton Island-Shute Harbour cargo", "Island Freight Service"):
            self.assertFalse(road_choice.is_car_ferry(ferry_tags(motor_vehicle="yes", name=name)), name)
        self.assertTrue(road_choice.is_car_ferry(ferry_tags(motor_vehicle="yes", name="Fraser Venture Barge")))

    def test_a_ferry_needs_a_road_at_both_ends(self):
        self.assertIn(20, chosen(ways=MAINLAND + [ISLAND], ferries=[ferry(20, [(4, 0), (50, 0)])]))
        self.assertNotIn(20, chosen(ways=MAINLAND + [ISLAND], ferries=[ferry(20, [(4, 0), (40, 0)])]))
        self.assertNotIn(20, chosen(ways=MAINLAND + [ISLAND], ferries=[ferry(20, [(30, 0), (40, 0)])]))

    def test_ferries_that_share_a_stop_carry_each_other(self):
        legs = [ferry(20, [(4, 0), (20, 0)]), ferry(21, [(20, 0), (50, 0)]), ferry(22, [(20, 0), (20, 30)])]
        kept = chosen(ways=MAINLAND + [ISLAND], ferries=legs)
        self.assertLessEqual({20, 21}, kept)
        self.assertNotIn(22, kept)                      # its other end lies loose in the water

    def test_a_chain_of_ferries_to_nowhere_goes_altogether(self):
        legs = [ferry(20, [(4, 0), (20, 0)]), ferry(21, [(20, 0), (30, 0)]), ferry(22, [(30, 0), (40, 0)])]
        self.assertTrue(chosen(ways=MAINLAND, ferries=legs).isdisjoint({20, 21, 22}))

    def test_a_ferry_is_marked_as_the_factory_marks_them(self):
        """Class 9, both ways, nothing else, and no speed limit even where a speed file offers one."""
        ways = MAINLAND + [ISLAND, ferry(20, [(4, 0), (50, 0)], name="Island Ferry")]
        g, si, _ = osm_import.build_graph(collected(ways), speed_fill=lambda xy, highway: 60)
        s = segment(g, (4, 0), (50, 0))
        marks = {k: v for k, v in mapfile.seginfo_fields(si[g.seg_info[s]]).items() if v}
        self.assertEqual(marks, {"class": 9, "drivable_lower": 1, "drivable_upper": 1, "detailedcity": 1})
        self.assertIsNone(g.seg_adas[s])


class Driveways(unittest.TestCase):
    def ok(self, **tags):
        return osm_import.way_ok({"highway": "service", **tags})

    def test_a_named_driveway_open_to_the_public_goes_in(self):
        self.assertTrue(self.ok(service="driveway", name="Homestead Drive"))
        for access in ("yes", "customers", "permissive", "destination"):
            self.assertTrue(self.ok(service="driveway", name="Homestead Drive", access=access), access)

    def test_other_driveways_and_lanes_stay_out(self):
        self.assertFalse(self.ok(service="driveway"))
        for access in ("private", "no", "delivery", "residents"):
            self.assertFalse(self.ok(service="driveway", name="Homestead Drive", access=access), access)
        for kind in ("parking_aisle", "drive-through"):
            self.assertFalse(self.ok(service=kind, name="Level 1"), kind)


class CarParkLanes(unittest.TestCase):
    """A few streets, such as airport drop-off roads, are only joined up through a car park."""
    CUT_OFF = road(10, [(10, 0), (14, 0)], name="Terminal Drive")

    def lane(self, way_id, places, **tags):
        return road(way_id, places, highway="service", **tags)

    def test_only_open_lanes_come_into_question(self):
        for tags, open_ in (({"service": "parking_aisle"}, True), ({"service": "driveway"}, True),
                            ({"service": "parking_aisle", "access": "customers"}, True),
                            ({"service": "parking_aisle", "access": "private"}, False),
                            ({"service": "driveway", "motor_vehicle": "no"}, False),
                            ({"service": "parking_aisle", "area": "yes"}, False), ({}, False)):
            self.assertEqual(road_choice.is_spare_lane({"highway": "service", **tags}), open_, tags)

    def test_a_lane_a_street_depends_on_goes_in(self):
        lanes = [self.lane(20, [(4, 0), (7, 0)]), self.lane(21, [(7, 0), (10, 0)])]
        self.assertLessEqual({20, 21}, chosen(ways=MAINLAND + [self.CUT_OFF], lanes=lanes))
        spare = road_choice.finish(collected(ways=MAINLAND + [self.CUT_OFF], lanes=lanes), own_network=3).spare_lanes
        self.assertEqual(spare, {20, 21})                       # told apart from the streets, for the VY/VZ disc

    def test_a_one_way_street_out_needs_the_lane_back(self):
        way_in = road(11, [(4, 0), (10, 0)], name="Terminal Entry", oneway="yes")
        lanes = [self.lane(20, [(14, 0), (14, 4), (4, 4)])]
        self.assertIn(20, chosen(ways=MAINLAND + [self.CUT_OFF, way_in], lanes=lanes))

    def test_lanes_nobody_depends_on_stay_out(self):
        lanes = [self.lane(20, [(0, 0), (4, 4)]),               # between two streets that are joined anyway
                 self.lane(21, [(0, 4), (-3, 4)]),              # a dead end
                 self.lane(22, [(14, 0), (20, 0)]),             # leads on from the cut-off road, not to it
                 self.lane(23, [(80, 80), (84, 80)])]           # touches nothing
        self.assertTrue(chosen(ways=MAINLAND + [self.CUT_OFF], lanes=lanes).isdisjoint({20, 21, 22, 23}))


class UnnamedRoads(unittest.TestCase):
    def test_unnamed_roads_that_nothing_leads_to_are_left_off(self):
        tracks = [road(30, [(80, 80), (84, 80)], highway="track"), road(31, [(84, 80), (84, 84)], highway="track")]
        self.assertEqual(chosen(ways=MAINLAND + tracks), {1, 2, 3})

    def test_one_name_or_number_keeps_the_whole_group(self):
        for label in ({"name": "Lost Track"}, {"ref": "T1"}):
            tracks = [road(30, [(80, 80), (84, 80)], highway="track"),
                      road(31, [(84, 80), (84, 84)], highway="track", **label)]
            self.assertLessEqual({30, 31}, chosen(ways=MAINLAND + tracks), label)

    def test_unnamed_roads_joined_to_others_stay(self):
        self.assertIn(30, chosen(ways=MAINLAND + [road(30, [(4, 4), (8, 8)], highway="track")]))

    def test_a_ferry_joins_an_unnamed_island(self):
        island = road(30, [(50, 0), (54, 0)], highway="track")
        self.assertIn(30, chosen(ways=MAINLAND + [island], ferries=[ferry(20, [(4, 0), (50, 0)])]))
        self.assertNotIn(30, chosen(ways=MAINLAND + [island]))

    def test_the_biggest_network_stays_even_without_a_single_name(self):
        ways = [road(1, [(0, 0), (4, 0)]), road(2, [(4, 0), (4, 4)]), road(3, [(80, 80), (84, 80)])]
        self.assertEqual(chosen(ways=ways), {1, 2})

    def test_nothing_to_choose_from(self):
        self.assertEqual(chosen(), set())


class Tolls(unittest.TestCase):
    def tolled(self, *ways):
        c = road_choice.finish(collected(ways), own_network=3)
        return {wid for wid, tags, _ in c.ways if osm_import.seginfo_fields(tags)["toll_road"]}

    def test_a_toll_road_counts(self):
        for highway in ("motorway", "trunk", "primary", "motorway_link", "trunk_link", "primary_link"):
            self.assertEqual(self.tolled(road(1, [(0, 0), (4, 0)], highway=highway, name="CityLink", toll="yes")),
                             {1}, highway)

    def test_a_park_fee_or_permit_does_not(self):
        for highway in ("secondary", "tertiary", "unclassified", "residential", "service", "track"):
            self.assertEqual(self.tolled(road(1, [(0, 0), (4, 0)], highway=highway, name="Park Road", toll="yes")),
                             set(), highway)

    def test_a_small_tolled_street_that_is_part_of_a_toll_road_counts(self):
        """Batman Avenue, Go Between Bridge: small streets, but on the toll road's own network."""
        self.assertEqual(self.tolled(road(1, [(0, 0), (4, 0)], highway="trunk", name="Batman Avenue", toll="yes"),
                                     road(2, [(4, 0), (8, 0)], highway="tertiary", name="Batman Avenue", toll="yes"),
                                     road(3, [(8, 0), (9, 0)], highway="tertiary", name="Free Street"),
                                     road(4, [(9, 0), (12, 0)], highway="tertiary", name="Park Road", toll="yes")),
                         {1, 2})


OSM_FILE = """<osm version="0.6">
 <node id="1" lat="-37.80" lon="144.90"/><node id="2" lat="-37.80" lon="144.91"/><node id="3" lat="-37.81" lon="144.91"/>
 <node id="4" lat="-37.90" lon="144.95"/><node id="5" lat="-37.90" lon="144.96"/><node id="6" lat="-37.82" lon="144.91"/>
 <node id="7" lat="-37.70" lon="144.70"/><node id="8" lat="-37.70" lon="144.71"/>
 <way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="primary"/><tag k="name" v="Main Road"/></way>
 <way id="11"><nd ref="2"/><nd ref="3"/><tag k="highway" v="residential"/><tag k="name" v="Pier Street"/></way>
 <way id="12"><nd ref="3"/><nd ref="4"/><tag k="route" v="ferry"/><tag k="motor_vehicle" v="yes"/><tag k="name" v="Bay Ferry"/>
  <tag k="toll" v="yes"/><tag k="maxspeed" v="40"/><tag k="oneway" v="yes"/><tag k="surface" v="gravel"/></way>
 <way id="13"><nd ref="4"/><nd ref="5"/><tag k="highway" v="residential"/><tag k="name" v="Bay Road"/><tag k="toll" v="yes"/><tag k="service" v="driveway"/></way>
 <way id="14"><nd ref="3"/><nd ref="5"/><tag k="route" v="ferry"/><tag k="foot" v="yes"/></way>
 <way id="15"><nd ref="1"/><nd ref="3"/><tag k="highway" v="service"/><tag k="service" v="parking_aisle"/></way>
 <way id="18"><nd ref="1"/><nd ref="3"/><tag k="highway" v="service"/><tag k="service" v="driveway"/><tag k="name" v="Bay Hotel"/></way>
 <way id="16"><nd ref="7"/><nd ref="8"/><tag k="highway" v="track"/></way>
 <way id="17"><nd ref="1"/><nd ref="3"/><tag k="route" v="hiking"/></way>
 <relation id="20"><member type="way" ref="10" role="from"/><member type="node" ref="2" role="via"/>
  <member type="way" ref="11" role="to"/><tag k="type" v="restriction"/><tag k="restriction" v="no_right_turn"/></relation>
 <relation id="21"><member type="way" ref="10" role="from"/><member type="node" ref="2" role="via"/>
  <member type="way" ref="11" role="to"/><tag k="type" v="restriction"/><tag k="restriction" v="no_right_turn"/>
  <tag k="except" v="motorcar"/></relation>
</osm>"""


class FromAnExtract(unittest.TestCase):
    """The same choices made on an OpenStreetMap file, read the way a build reads it."""

    def test_read_and_finish(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "small.osm")
            with open(path, "w", encoding="utf-8") as f:
                f.write(OSM_FILE)
            c = pipeline._read("roads6", "AU", path, None, "flex_mem")
        self.assertEqual({wid: tags["highway"] for wid, tags, _ in c.ways},
                         {10: "primary", 11: "residential", 12: osm_import.FERRY, 13: "residential", 18: "service"})
        self.assertEqual(c.spare_lanes, {18})                   # not 13, a street with a stray tag
        tags = {wid: tags for wid, tags, _ in c.ways}
        self.assertNotIn("toll", tags[13])
        self.assertEqual(tags[12], {"highway": osm_import.FERRY, "name": "Bay Ferry"})
        self.assertEqual(c.restrictions, [("no_right_turn", 10, 2, 11)])
        self.assertEqual((c.ferries, c.lanes), ([], []))        # not kept in the cache file

        g, _, _ = osm_import.build_graph(c)
        self.assertEqual(g.n_segs, 5)


if __name__ == "__main__":
    unittest.main()

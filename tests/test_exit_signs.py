"""Exit signs: what the sign over a ramp says, which road piece it goes on, and how it is stored."""
import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import exit_signs, mapfile, osm_import, schema, tiler  # noqa: E402
from made_up_roads import collected  # noqa: E402
from test_guidance import ONE_WAY, at, piece, road  # noqa: E402

SIGN = {"destination": "Dandenong;Frankston", "destination:ref": "M3", "destination:street": "Wellington Road", "junction:ref": "15"}
MOTORWAY = road(1, [(-900, 0), (0, 0), (900, 0)], highway="motorway", **ONE_WAY)
ENGLISH = 10


class Wording(unittest.TestCase):
    def test_roads_places_and_exit_number(self):
        self.assertEqual(exit_signs.wording(SIGN), (("M3", "WELLINGTON ROAD"), ("DANDENONG", "FRANKSTON"), "15"))

    def test_a_road_without_a_sign(self):
        self.assertIsNone(exit_signs.wording({"highway": "motorway_link"}))
        self.assertIsNone(exit_signs.wording({"destination": " ; ", "destination:ref": "UR15"}))
        self.assertIsNone(exit_signs.wording({"junction:ref": "15"}))       # a number alone says nothing about where it goes

    def test_text_the_format_uses_itself_is_cleaned_out(self):
        self.assertEqual(exit_signs.wording({"destination": "Airport/Côte d'Azur ^$ East"})[1], ("AIRPORT COTE D'AZUR EAST",))

    def test_digits_the_card_has_no_letters_for(self):
        for ref in ("M１", "A١"):
            self.assertIsNone(exit_signs.wording({"destination:ref": ref}))

    def test_repeats_are_said_once(self):
        roads, places, _ = exit_signs.wording({"destination": "City;City;M1", "destination:ref": "M1;M1"})
        self.assertEqual((roads, places), (("M1",), ("CITY",)))

    def test_exit_numbers_are_numbers(self):
        for ref, wanted in (("15", "15"), ("W5", "W5"), ("82a", "82A"), ("Greta Road", ""), ("123456789", ""), ("AB١٢٣CD", ""), (None, "")):
            self.assertEqual(exit_signs.exit_number(ref), wanted, ref)

    def test_a_long_sign_is_cut_at_a_whole_name(self):
        names = ["Upper Long Name Number %d" % k for k in range(20)]
        places = exit_signs.wording({"destination": ";".join(names)})[1]
        self.assertEqual(places, tuple(n.upper() for n in names[:5]))


def built(*ways, exits=None):
    c = collected(ways)
    c.exits = {hash(at(*place)): ref for place, ref in (exits or {}).items()}
    return osm_import.build_graph(c)[0]


class Placing(unittest.TestCase):
    def test_on_the_ramp_where_it_leaves_the_motorway(self):
        g = built(MOTORWAY, road(2, [(0, 0), (200, 100), (400, 300)], highway="motorway_link", **ONE_WAY, **SIGN),
                  road(3, [(200, 100), (400, 0)], highway="motorway_link", **ONE_WAY))
        self.assertEqual(list(g.seg_signs), [piece(g, (0, 0), (200, 100))])

    def test_the_direction_is_the_ramps(self):
        """0 for a road stored in its driving direction, 1 for the other way, as on the factory cards."""
        for end, one_way, wanted in (((400, 300), "yes", 0), ((-400, 300), "yes", 1)):
            g = built(MOTORWAY, road(2, [(0, 0), end], highway="motorway_link", oneway=one_way, **SIGN))
            self.assertEqual([sign[0] for sign in g.seg_signs.values()], [wanted])
        g = built(MOTORWAY, road(2, [(400, 300), (0, 0)], highway="motorway_link", oneway="-1", **SIGN))
        self.assertEqual([sign[0] for sign in g.seg_signs.values()], [0])

    def test_a_ramp_in_two_pieces_has_it_on_the_first_one_driven(self):
        side_road = road(3, [(200, 100), (400, 0)], highway="service")
        for places, one_way in (([(0, 0), (200, 100), (400, 300)], "yes"), ([(400, 300), (200, 100), (0, 0)], "-1")):
            g = built(MOTORWAY, road(2, places, highway="motorway_link", oneway=one_way, **SIGN), side_road)
            self.assertEqual(list(g.seg_signs), [piece(g, (0, 0), (200, 100))])

    def test_a_sign_mapped_further_along_goes_back_to_the_fork(self):
        g = built(MOTORWAY, road(2, [(0, 0), (200, 100)], highway="motorway_link", **ONE_WAY),
                  road(3, [(200, 100), (400, 300)], highway="motorway_link", **ONE_WAY, **SIGN))
        self.assertEqual(list(g.seg_signs), [piece(g, (0, 0), (200, 100))])

    def test_the_sign_nearest_the_fork_wins(self):
        for first, second in ((2, 3), (3, 2)):
            g = built(MOTORWAY, road(first, [(0, 0), (200, 100)], highway="motorway_link", destination="City", **ONE_WAY),
                      road(second, [(200, 100), (400, 300)], highway="motorway_link", destination="Airport", **ONE_WAY))
            self.assertEqual([sign[3] for sign in g.seg_signs.values()], [("CITY",)])

    def test_no_sign_where_there_is_nothing_to_choose(self):
        entry = built(MOTORWAY, road(2, [(-400, 300), (0, 0)], highway="motorway_link", **ONE_WAY, **SIGN))
        self.assertEqual(entry.seg_signs, {})       # starts at a dead end
        after = built(road(1, [(-900, 0), (0, 0)], highway="motorway", **ONE_WAY), road(2, [(-400, 300), (0, 0)], highway="motorway_link", **ONE_WAY),
                      road(3, [(0, 0), (900, 0)], highway="motorway", **ONE_WAY, **SIGN))
        self.assertEqual(after.seg_signs, {})       # where two roads join into one

    def test_no_sign_on_a_two_way_road(self):
        g = built(MOTORWAY, road(2, [(0, 0), (400, 300)], highway="primary", **SIGN))
        self.assertEqual(g.seg_signs, {})

    def test_the_motorway_past_the_exit_can_have_one_too(self):
        g = built(road(1, [(-900, 0), (0, 0)], highway="motorway", **ONE_WAY), road(3, [(0, 0), (900, 0)], highway="motorway", **ONE_WAY, destination="Geelong"),
                  road(2, [(0, 0), (400, 300)], highway="motorway_link", **ONE_WAY, **SIGN), exits={(0, 0): "15"})
        self.assertEqual({sign[1:] for sign in g.seg_signs.values()},
                         {("", (), ("GEELONG",)), ("15", ("M3", "WELLINGTON ROAD"), ("DANDENONG", "FRANKSTON"))})

    def test_the_exit_number_can_come_from_the_junction(self):
        sign = {"destination": "Dandenong"}
        for exits, wanted in (({(0, 0): "W5"}, "W5"), ({(0, 0): "Greta Road"}, ""), ({}, "")):
            g = built(MOTORWAY, road(2, [(0, 0), (400, 300)], highway="motorway_link", **ONE_WAY, **sign), exits=exits)
            self.assertEqual([s[1] for s in g.seg_signs.values()], [wanted])


class TwoCountries(unittest.TestCase):
    def test_the_exit_numbers_of_both_are_kept(self):
        parts = []
        for catalog, exits in ((0, {1: "15"}), (1, {2: "W5"})):
            parts.append((catalog, collected()))
            parts[-1][1].exits = exits
        self.assertEqual(osm_import.merge(parts).exits, {1: "15", 2: "W5"})


class Stored(unittest.TestCase):
    """Read back with the reader that reads the factory cards."""

    def setUp(self):
        self.addCleanup(schema.use, schema.active())

    def signs_on_a_card(self, sch, *ways):
        schema.use(sch)
        g = built(*ways)
        wanted = {tuple(sorted((g.node_xy[g.seg_a[s]], g.node_xy[g.seg_b[s]]))): sign for s, sign in g.seg_signs.items()}
        g.seg_signs = {s: exit_signs.encode(sign, ENGLISH) for s, sign in g.seg_signs.items()}
        found = {}
        data = mapfile.MapFile(tiler.tile(g, 0, bytes(0x5E)))
        for i in range(data.pcl_cnt):
            parcel = mapfile.Parcel(data.parcel(i))
            places, ends = parcel.positions(), parcel.seg_ends()
            for sign in mapfile.signposts(data.parcel(i)):
                found.setdefault(tuple(sorted(places[n] for n in ends[sign["seg"]])), []).append(sign)
        return wanted, found

    def test_every_card_layout_gives_the_sign_back(self):
        ramp = road(2, [(0, 0), (-400, 300)], highway="motorway_link", **ONE_WAY, **SIGN)
        for sch in schema.PARCEL_LAYOUTS:
            with self.subTest(sch.name):
                wanted, found = self.signs_on_a_card(sch, MOTORWAY, ramp)
                self.assertEqual(found.keys(), wanted.keys())
                roads, places = next(iter(found.values()))
                self.assertEqual((roads["attrID"], roads["signLevel"], roads["signType"], roads["exit"], roads["raw_msg"]),
                                 (1, 1, 1, "15", "10^M3/10^WELLINGTON ROAD"))
                self.assertEqual((places["signLevel"], places["signType"], places["text"]), (1, 4, ["DANDENONG", "FRANKSTON"]))

    def test_a_sign_without_roads_has_one_record(self):
        self.assertEqual(len(exit_signs.encode((0, "", (), ("CITY",)), ENGLISH)), 1)

    def test_records_are_the_factorys_byte_for_byte(self):
        """The first sign on the MY17 card: exit 19, level 0, C784 / MORNINGTON. One zero byte ends an
        odd-length text, two an even one."""
        body = exit_signs.encode((0, "19", ("C784",), ("MORNINGTON",)), 9)
        self.assertEqual(body, [b"\x04\x06\x0019\0\0\0\0\0\09^C784\0\0", b"\x10\x0c\x0019\0\0\0\0\0\09^MORNINGTON\0\0"])
        self.assertEqual(exit_signs.encode((1, "", (), ("AB", "C")), 9), [b"\x11\x08\x00" + bytes(8) + b"9^AB/9^C\0\0"])
        self.assertEqual(exit_signs.encode((1, "", (), ("ABC",)), 9), [b"\x11\x05\x00" + bytes(8) + b"9^ABC\0"])


if __name__ == "__main__":
    unittest.main()

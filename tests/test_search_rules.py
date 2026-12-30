"""What an address search finds on a finished card (report 46): route numbers, second names, streets on a
suburb border, house numbers and suburbs that share a name."""
import os
import struct
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import graph, mapwrite, osm_addr, osm_import, osm_names, roads, schema, search, suburb_borders, tiler  # noqa: E402
from openlion.osm_names import Area  # noqa: E402
from small_town import box, way  # noqa: E402
from test_osm_names import HEADER, factory  # noqa: E402

X, Y = 14400000, -3750000
SIGNS = {"M": 0x67, "#": 0x27, "1": 0x17}


def road(number, points, **tags):
    """points: (x, y) from X, Y in units of about a metre; equal points are one junction."""
    return way(number, [(1 + (x + 5000) * 100000 + y + 5000, (X + x, Y + y)) for x, y in points], **tags)


def area(level, name, x0, y0, x1, y1):
    return Area(level, name, None, box(X + x0, Y + y0, X + x1, Y + y1), (level, name, x0))


class Card:
    """A card built from made-up roads, searched the way the unit does."""

    def __init__(self, ways, areas, addresses=(), places=()):
        c = osm_import._Collector(None)
        c.ways = list(ways)
        self.graph, seginfo, _ = osm_import.build_graph(c)
        self.roundabouts = osm_import.roundabouts(self.graph, seginfo)
        points = osm_addr.Addresses()
        for street, number, x, y in addresses:
            points.add(osm_names.normalise(street), X + x, Y + y, [number])
        whole = [area(4, "Victoria", -5000, -5000, 50000, 5000)]
        self.tables, self.stats = osm_names.build(
            self.graph, self.graph.seg_label, whole + list(areas), {**factory(), "sign_codes": SIGNS}, addresses=points,
            roundabouts=self.roundabouts, places=places)
        self.text = {o: t.decode() for o, _, t in roads.parse_strings(self.tables["auz.str"])}
        self.records = {r["offset"] - 0x5E: r for r in roads.iter_roads(self.tables["auz.rd"])}
        self.cities = {c["cityID"]: [self.text[o] for o in c["name_offsets"]] for c in search.parse_cities(self.tables["auz.cty"])}
        self.trees = search.parse_trees(self.tables["auz.rt"])
        self.entries = [struct.unpack("<IB", r) for r in search.records(self.tables["auz.rl"], 5)]

    def suburbs(self):
        return sorted(names[0] for names in self.cities.values())

    def streets(self, suburb):
        """{name listed under the suburb: its road record}"""
        for record in search.records(self.tables["auz.cl"], 10):
            city, name, tree = struct.unpack("<IHi", record)
            if self.cities[city][name] == suburb:
                tree = self.trees[tree]
                return {self.text[self.records[r]["names"][q][0]]: r
                        for r, q in self.entries[tree["listID_start"]:tree["listID_end"] + 1]}
        raise KeyError(suburb)

    def pieces(self, suburb, street):
        """{road piece: its links to that street}"""
        record = self.streets(suburb)[street]
        found = {s: [n for n in links if n[2] == record] for s, links in enumerate(self.graph.seg_names)}
        return {s: links for s, links in found.items() if links}

    def finds(self, suburb, street, number):
        """The road pieces the unit offers for a house number."""
        found = []
        for s, links in self.pieces(suburb, street).items():
            for kind, _, _, stored in links:
                if kind != "abs_addr":
                    code, base, delta = mapwrite.decode_range(kind, stored)
                    parity = mapwrite.HN_SIDE[code][1]
                    if min(base, base + delta) <= number <= max(base, base + delta) and (
                            parity == "mixed" or (parity == "odd") == bool(number & 1)):
                        found.append(s)
        return found

    def shown(self, s):
        """The names on a road piece, first to last."""
        return [self.text[self.records[r]["names"][0][0]] for _, r in sorted({(n[1], n[2]) for n in self.graph.seg_names[s]})]


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(schema.use, schema.active())
        schema.use(schema.V521)


ONE_SUBURB = [area(6, "City of Town", -5000, -5000, 5000, 5000), area(9, "Westville", -5000, -5000, 5000, 5000)]


class RouteNumbersAndSecondNames(Search):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.card = Card([road(1, [(0, 0), (400, 0), (800, 0)], highway="trunk", name="Hume Highway", ref="M31;40;UR15"),
                         road(2, [(400, 0), (400, 400)], name="Dandenong Road", alt_name="Princes Highway;Dandenong Rd", ref="1"),
                         road(3, [(800, 0), (800, 400)], highway="trunk", ref="M80"),
                         road(4, [(0, 0), (0, 400)], name="Milparinka Road", ref="UR05")],
                        ONE_SUBURB, [("Princes Highway", 12, 420, 100), ("Dandenong Road", 14, 420, 200)])

    def test_a_road_is_found_by_its_name_and_its_numbers(self):
        whole_road = set(self.card.pieces("WESTVILLE", "HUME HIGHWAY"))
        self.assertEqual(len(whole_road), 2)
        for number in ("M31", "40"):
            self.assertEqual(set(self.card.pieces("WESTVILLE", number)), whole_road)
        self.assertEqual(len(self.card.pieces("WESTVILLE", "M80")), 1)

    def test_a_road_is_found_by_its_second_name(self):
        self.assertEqual(set(self.card.pieces("WESTVILLE", "PRINCES HIGHWAY")), set(self.card.pieces("WESTVILLE", "DANDENONG ROAD")))

    def test_the_name_comes_first_and_the_numbers_last(self):
        s, = self.card.pieces("WESTVILLE", "DANDENONG ROAD")
        self.assertEqual(self.card.shown(s), ["DANDENONG ROAD", "PRINCES HIGHWAY", "1"])
        for s in self.card.pieces("WESTVILLE", "HUME HIGHWAY"):
            self.assertEqual(self.card.shown(s), ["HUME HIGHWAY", "M31", "40"])

    def test_each_name_on_a_piece_has_its_own_place(self):
        """First, second and so on, whatever its place in the alphabet, and whether or not it has house numbers."""
        card = Card([road(1, [(0, 0), (400, 0)], name="Young Street", alt_name="Old Road", ref="A1")], ONE_SUBURB,
                    [("Old Road", 3, 100, 20), ("Old Road", 4, 100, -20)])
        links, = card.graph.seg_names
        self.assertEqual([(kind, place) for kind, place, _, _ in links],
                         [("abs_addr", 0), ("short_addr", 1), ("short_addr", 1), ("abs_addr", 2)])
        self.assertEqual(card.shown(0), ["YOUNG STREET", "OLD ROAD", "A1"])

    def test_internal_codes_are_not_listed(self):
        self.assertEqual(set(self.card.streets("WESTVILLE")) & {"UR15", "UR05", "M31;40;UR15"}, set())

    def test_numbers_are_marked_as_this_card_marks_them(self):
        streets = self.card.streets("WESTVILLE")
        marks = {name: self.card.records[streets[name]]["roadInfo"] for name in ("M31", "M80", "40", "1", "HUME HIGHWAY", "PRINCES HIGHWAY")}
        self.assertEqual(marks, {"M31": 0x67, "M80": 0x67, "40": 0x27, "1": 0x17, "HUME HIGHWAY": 0x76, "PRINCES HIGHWAY": 0x76})

    def test_house_numbers_go_with_the_name_they_are_filed_under(self):
        self.assertTrue(self.card.finds("WESTVILLE", "PRINCES HIGHWAY", 12))
        self.assertTrue(self.card.finds("WESTVILLE", "DANDENONG ROAD", 14))

    def test_crossings_count_every_record_met(self):
        """The unit reserves room by this number."""
        records = self.card.records
        roads_at = {}
        for s, links in enumerate(self.card.graph.seg_names):
            for n in (self.card.graph.seg_a[s], self.card.graph.seg_b[s]):
                roads_at.setdefault(n, set()).update(link[2] for link in links)
        for r in records:
            met = set().union(*(here for here in roads_at.values() if r in here)) - {r}
            self.assertEqual(records[r]["intersectionCount"], len(met))

    def test_the_marks_come_from_the_card(self):
        names = ["M1", "M2", "M3", "B1", "HIGH STREET", "1"]
        table, offsets = roads.encode_strings(HEADER, [(10, n.encode()) for n in names])
        record = dict(countryID=0, cityID=0, min_long=0, min_lat=0, delta_long=0, delta_lat=0, intersectionCount=0)
        codes = [0x57, 0x57, 0x67, 0x27, 0x76, 0x17]
        card = roads.encode_roads(HEADER, [{**record, "roadInfo": code, "names": [(o, 0)]} for code, o in zip(codes, offsets)])
        self.assertEqual(osm_names.sign_codes(card, table), {"M": 0x57, "B": 0x27, "1": 0x17})


class SuburbBorders(Search):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # the border runs north along x = 1000, in the middle of Border Street
        cls.card = Card([road(1, [(1003, 0), (1003, 300), (1003, 600)], name="Border Street", ref="M31"),
                         road(2, [(0, 300), (800, 300), (1003, 300), (1200, 300)], name="Cross Street"),
                         road(3, [(800, 0), (800, 300)], name="Quiet Street"),
                         road(4, [(1200, 300), (1200, 0)], name="Far Street"), road(5, [(1003, 600), (1003, 900)])],
                        [area(6, "City of Town", -5000, -5000, 5000, 5000), area(9, "Westville", -5000, -5000, 1000, 5000),
                         area(9, "Eastville", 1000, -5000, 5000, 5000)],
                        [("Border Street", 11, 980, 100), ("Border Street", 12, 1025, 100), ("Quiet Street", 5, 820, 100)])

    def test_the_street_is_found_under_both(self):
        for street in ("BORDER STREET", "M31"):
            self.assertEqual(set(self.card.pieces("WESTVILLE", street)), set(self.card.pieces("EASTVILLE", street)))
            self.assertEqual(len(self.card.pieces("WESTVILLE", street)), 2)

    def test_so_are_its_house_numbers(self):
        for suburb in ("WESTVILLE", "EASTVILLE"):
            for number in (11, 12):
                self.assertEqual(len(self.card.finds(suburb, "BORDER STREET", number)), 1, (suburb, number))
            record = self.card.records[self.card.streets(suburb)["BORDER STREET"]]
            self.assertEqual((record["minNumber"], record["maxNumber"]), (11, 12))

    def test_streets_away_from_the_border_stay_in_their_own_suburb(self):
        self.assertNotIn("QUIET STREET", self.card.streets("EASTVILLE"))
        self.assertNotIn("FAR STREET", self.card.streets("WESTVILLE"))
        self.assertEqual(self.card.finds("WESTVILLE", "QUIET STREET", 5), list(self.card.pieces("WESTVILLE", "QUIET STREET")))

    def test_the_name_still_comes_before_the_number(self):
        for s in self.card.pieces("WESTVILLE", "BORDER STREET"):
            self.assertEqual(self.card.shown(s), ["BORDER STREET", "BORDER STREET", "M31", "M31"])

    def test_a_nameless_street_is_in_one_suburb(self):
        for links in self.card.graph.seg_names:
            if self.card.records[links[0][2]]["roadInfo"] == 0:
                self.assertEqual(len(links), 1)

    def test_it_does_not_matter_which_side_the_road_is_on_or_which_way_it_runs(self):
        halves = [area(9, "Westville", -5000, -5000, 1000, 5000), area(9, "Eastville", 1000, -5000, 5000, 5000)]
        for x in (997, 1003):
            for line in ([(x, 0), (x, 600)], [(x, 600), (x, 0)], [(x, 0), (x + 1, 600)], [(x, 0), (x - 1, 600)]):
                card = Card([road(1, line, name="Border Street")], halves)
                self.assertIn("BORDER STREET", card.streets("WESTVILLE"), line)
                self.assertIn("BORDER STREET", card.streets("EASTVILLE"), line)

    def test_a_long_piece_that_follows_the_border_for_a_while(self):
        card = Card([road(1, [(1003, 0), (1003, 200), (1800, 200)], name="Long Street")],
                    [area(9, "Westville", -5000, -5000, 1000, 5000), area(9, "Eastville", 1000, -5000, 5000, 5000)])
        self.assertIn("LONG STREET", card.streets("WESTVILLE"))

    def test_there_is_room_for_only_so_many_suburbs(self):
        strips = [area(9, f"Suburb {k} {side}", 100 * k, 5000 * side, 100 * k + 100, 5000 * side + 5000) for k in range(5) for side in (-1, 0)]
        links, = Card([road(1, [(0, 0), (500, 0)], name="Long Street")], strips).graph.seg_names
        self.assertEqual(len(links), 1 + suburb_borders.MAX_BESIDE)

    def test_a_suburb_with_only_its_border_streets(self):
        """Its roads' midpoints are all next door, but its border street has its houses on it."""
        card = Card([road(1, [(1003, 0), (1003, 600)], name="Border Street")],
                    [area(9, "Westville", -5000, -5000, 1000, 5000), area(9, "Eastville", 1000, -5000, 5000, 5000)])
        self.assertEqual(card.suburbs(), ["EASTVILLE", "WESTVILLE"])
        self.assertIn("BORDER STREET", card.streets("WESTVILLE"))

    def test_the_map_file_keeps_every_link(self):
        for layout in (schema.V521, schema.V521_COMPACT, schema.V53, schema.V521_MAPS53, schema.V521_TRUCK):
            with self.subTest(layout=layout):
                self.addCleanup(schema.use, schema.V521)
                schema.use(layout)
                back = graph.extract(tiler.tile(self.card.graph, 0, HEADER))
                links = lambda g: sorted(sorted((k, r, bytes(x)) for k, _, r, x in names) for names in g.seg_names)    # noqa: E731
                self.assertEqual(links(back), links(self.card.graph))


class HouseNumbers(Search):
    def one_street(self, *addresses, ways=()):
        return Card([road(1, [(0, 0), (400, 0)], name="Frankston - Flinders Road"), *ways], ONE_SUBURB, addresses)

    def test_a_number_finds_its_street_whatever_the_spelling(self):
        card = self.one_street(("Frankston Flinders Road", 5, 100, 20), ("Frankston-Flinders Rd", 9, 200, 20), ("Frankston - Flinders Road", 13, 300, 20))
        for number in (5, 9, 13):
            self.assertTrue(card.finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", number))

    def test_the_exact_spelling_wins(self):
        """Even where the other spelling is closer."""
        card = self.one_street(("Frankston Flinders Road", 5, 100, 20),
                               ways=[road(2, [(0, 0), (0, 150), (400, 150)], name="Frankston Flinders Road")])
        self.assertTrue(card.finds("WESTVILLE", "FRANKSTON FLINDERS ROAD", 5))
        self.assertFalse(card.finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", 5))

    def test_another_spelling_never_pushes_out_the_exact_one(self):
        """A side of a piece holds one run of numbers: 3 stays, though the numbers from 2901 are more."""
        others = [("Frankston Flinders Road", n, n - 2701, 20) for n in (2901, 2903, 2905)]
        card = self.one_street(("Frankston - Flinders Road", 3, 100, 20), *others)
        self.assertTrue(card.finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", 3))
        self.assertTrue(self.one_street(*others).finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", 2903))

    def test_another_spelling_too_far_away_is_another_street(self):
        self.assertEqual(self.one_street(("Frankston Flinders Road", 5, 100, 240)).stats["numbered segments"], 1)
        self.assertEqual(self.one_street(("Frankston Flinders Road", 5, 100, 260)).stats["numbered segments"], 0)

    def test_a_different_name_is_never_joined(self):
        self.assertEqual(self.one_street(("Frankston Road", 5, 100, 20), ("Flinders Frankston Road", 7, 200, 20)).stats["numbered segments"], 0)

    ROUNDABOUT = [road(2, [(400, 0), (420, 20), (440, 0), (420, -20), (400, 0)], name="Frankston - Flinders Road", junction="roundabout")]

    def test_a_number_never_sits_on_a_roundabout_the_street_leads_to(self):
        card = self.one_street(("Frankston - Flinders Road", 21, 402, 30), ("Frankston Flinders Road", 23, 404, 32), ways=self.ROUNDABOUT)
        away = [s for s in card.pieces("WESTVILLE", "FRANKSTON - FLINDERS ROAD") if s not in card.roundabouts]
        for number in (21, 23):
            self.assertEqual(card.finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", number), away)

    def test_numbers_moved_off_a_roundabout_never_push_out_the_streets_own(self):
        for own, moved in (((1,), (2, 4, 6, 8)), ((1, 3), (2901, 2903, 2905))):
            addresses = [("Frankston - Flinders Road", n, 200, 20) for n in own] + [("Frankston - Flinders Road", n, 410, 30) for n in moved]
            card = self.one_street(*addresses, ways=self.ROUNDABOUT)
            for number in own:
                self.assertTrue(card.finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", number), number)

    def test_a_street_without_a_real_name_gets_no_numbers(self):
        card = Card([road(1, [(0, 0), (400, 0)], name="High Street"), road(2, [(0, 100), (400, 100)])], ONE_SUBURB, [("-", 5, 200, 110)])
        self.assertEqual(card.stats["numbered segments"], 0)

    def test_a_roundabout_spelled_differently_from_its_street(self):
        roundabout = [road(2, [(400, 0), (420, 20), (440, 0), (420, -20), (400, 0)], name="Frankston-Flinders Road", junction="roundabout")]
        card = self.one_street(("Frankston-Flinders Road", 21, 402, 30), ways=roundabout)
        self.assertEqual(len(card.finds("WESTVILLE", "FRANKSTON - FLINDERS ROAD", 21)), 1)
        self.assertEqual(card.finds("WESTVILLE", "FRANKSTON-FLINDERS ROAD", 21), [])

    def test_a_number_stays_where_its_street_is_only_a_roundabout(self):
        circus = [road(2, [(400, 0), (420, 20), (440, 0), (420, -20), (400, 0)], name="The Circus", junction="roundabout")]
        self.assertTrue(self.one_street(("The Circus", 3, 420, 30), ways=circus).finds("WESTVILLE", "THE CIRCUS", 3))


class SuburbsThatShareAName(Search):
    def suburbs(self, councils, suburbs):
        ways = [road(k, [(x0 + 100, 0), (x0 + 300, 0)], name="High Street") for k, (_, x0) in enumerate(suburbs)]
        return Card(ways, [area(6, name, x0, -5000, x1, 5000) for name, x0, x1 in councils]
                    + [area(9, name, x0, -5000, x0 + 1000, 5000) for name, x0 in suburbs])

    def test_the_council_tells_them_apart(self):
        card = self.suburbs([("City of Ballarat", 0, 5000), ("Bendigo City Council", 5000, 10000)],
                            [("Ascot", 0), ("Stony Creek", 1000), ("Ascot", 5000), ("Stony Creek", 6000), ("Kerang", 7000)])
        self.assertEqual(card.suburbs(), ["ASCOT (BALLARAT)", "ASCOT (BENDIGO)", "KERANG", "STONY CREEK (BALLARAT)", "STONY CREEK (BENDIGO)"])
        self.assertIn("HIGH STREET", card.streets("ASCOT (BALLARAT)"))
        self.assertIn(["STONY CREEK (BALLARAT)", "CREEK;STONY (BALLARAT)"], list(card.cities.values()))     # the factory's form

    def test_a_long_council_name(self):
        card = self.suburbs([("The Council of the Municipality of Kiama", 0, 10000), ("Snowy Monaro Regional Council", 20000, 30000)],
                            [("Rose Valley", 0), ("Rose Valley", 20000)])
        self.assertEqual(card.suburbs(), ["ROSE VALLEY (KIAMA)", "ROSE VALLEY (SNOWY MONARO)"])

    def test_a_town_nearby_does_where_the_council_cannot(self):
        """No council, or the same one for both."""
        for councils in ([], [("City of Ballarat", 0, 30000)]):
            card = self.suburbs(councils, [("Ascot", 0), ("Kerang", 1000), ("Ascot", 20000), ("Sale", 21000)])
            self.assertEqual(card.suburbs(), ["ASCOT (KERANG)", "ASCOT (SALE)", "KERANG", "SALE"])

    def test_only_the_one_without_a_council_goes_by_its_town(self):
        card = self.suburbs([("City of Ballarat", 0, 5000)], [("Ascot", 0), ("Ascot", 20000), ("Sale", 21000)])
        self.assertEqual(card.suburbs(), ["ASCOT (BALLARAT)", "ASCOT (SALE)", "SALE"])

    def test_a_town_over_its_suburbs_keeps_its_name(self):
        """New Zealand's official list puts Te Rapa in Hamilton; OpenStreetMap has a Hamilton outside every suburb."""
        rapa = area(9, "Te Rapa", 0, -5000, 1000, 5000)
        rapa.town = "Hamilton"
        card = Card([road(k, [(x, 0), (x + 200, 0)], name="High Street") for k, x in enumerate((100, 3100))], [rapa],
                    places=[osm_names.Place("Hamilton", X + 3000, Y, "town", 1, 0)])
        self.assertEqual(card.suburbs(), ["HAMILTON", "HAMILTON (VICTORIA)", "TE RAPA, HAMILTON"])

    def test_a_town_without_roads_of_its_own_is_told_apart_too(self):
        """Rapa belongs to a Hamilton no road is in; the other Hamilton has roads."""
        rapa = area(9, "Rapa", 0, -5000, 1000, 5000)
        rapa.town = "Hamilton"
        card = Card([road(k, [(x, 0), (x + 200, 0)], name="High Street") for k, x in enumerate((100, 30100))],
                    [rapa, area(9, "Hamilton", 1000, 3000, 2000, 5000), area(9, "Hamilton", 30000, -5000, 31000, 5000)])
        self.assertEqual(card.suburbs(), ["HAMILTON", "HAMILTON (VICTORIA)", "RAPA, HAMILTON"])

    def by_a_bigger_place(self, *suburbs):
        """These suburbs with a road each, and Kerang at 9000 with two."""
        suburbs = [*suburbs, ("Kerang", 9000)]
        ways = [road(k, [(x0 + 100, 0), (x0 + 300, 0)], name="High Street") for k, (_, x0) in enumerate(suburbs)]
        ways.append(road(99, [(9100, 500), (9300, 500)], name="Low Street"))
        return Card(ways, [area(9, name, x0, -5000, x0 + 1000, 5000) for name, x0 in suburbs]).suburbs()

    def test_the_biggest_place_nearby(self):
        self.assertEqual(self.by_a_bigger_place(("Ascot", 0), ("Sale", 1000), ("Ascot", 40000), ("Mona", 41000)),
                         ["ASCOT (KERANG)", "ASCOT (MONA)", "KERANG", "MONA", "SALE"])

    def test_the_closest_place_where_the_biggest_is_near_both(self):
        self.assertEqual(self.by_a_bigger_place(("Ascot", 0), ("Sale", 1000), ("Ascot", 18000), ("Mona", 19000)),
                         ["ASCOT (MONA)", "ASCOT (SALE)", "KERANG", "MONA", "SALE"])

    def test_a_place_mapped_twice_is_one_place(self):
        points = [osm_names.Place("Hurleyville", X + x, Y, kind, x, 0) for x, kind in ((0, "locality"), (240, "town"), (9000, "hamlet"))]
        self.assertEqual([p.x - X for p in osm_names.dedupe_places([], points)[1]], [240, 9000])

    def test_a_place_mapped_twice_keeps_the_streets_near_both(self):
        points = [osm_names.Place(name, X + x, Y, kind, x, 0)
                  for name, x, kind in (("Anama", 0, "locality"), ("Anama", 4000, "locality"), ("Cavendish", 2600, "locality"))]
        found = osm_names.Localities([], points)
        self.assertEqual(sorted(p.name for p in found.loc), ["Anama", "Cavendish"])
        self.assertEqual([found.loc[found.find(X + x, Y)].name for x in (100, 2500, 3900)], ["Anama", "Cavendish", "Anama"])

    def test_no_two_ever_look_the_same(self):
        long = "The Very Long Named Suburb Of Great"
        for name in ("Ascot", long):
            shown = self.suburbs([("City of Ballarat", 0, 30000)], [(name, 0), (name, 1000), (name, 2000)]).suburbs()
            self.assertEqual(len(set(shown)), 3, shown)
            self.assertLessEqual(max(map(len, shown)), osm_names.MAXLEN)


if __name__ == "__main__":
    unittest.main()

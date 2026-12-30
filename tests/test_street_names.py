"""street_names.py: route numbers, second names, ferry names and the spellings of one street."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import osm_import, osm_names, street_names  # noqa: E402


class RouteNumbers(unittest.TestCase):
    def test_numbers_as_on_road_signs(self):
        for ref, numbers in {"M1": ["M1"], "A20": ["A20"], "B100;C777": ["B100", "C777"], "40": ["40"], "m1; A8": ["M1", "A8"],
                             "R1": ["R1"], "D5": ["D5"], "6A": ["6A"], "M1;M1": ["M1"],
                             "SH 1": ["SH 1"], "SH1": ["SH 1"], "State Highway 74A": ["SH 74A"], "49:ACW": ["49"]}.items():
            self.assertEqual(street_names.route_numbers(ref), numbers, ref)

    def test_council_and_trail_codes_are_left_out(self):
        for ref in ("UR15", "MR 507", "SR1029", "SR 20", "RLR 10", "RR 7518", "Shire Road 4", "ACW", "C&C", "2wd", "Alt89",
                    "GG2", "A", "B", "OD7", "1234", "http://www.gazette.vic.gov.au/gazette/Gazettes2010/GG2010G010.pdf", "", None):
            self.assertEqual(street_names.route_numbers(ref), [], ref)

    def test_each_kind_of_number_has_its_own_sign(self):
        kinds = {"M1": "M", "A20": "A", "B100": "B", "C777": "C", "40": "#", "1": "1", "6A": "#", "SH 1": "SH", "R1": "R"}
        for number, kind in kinds.items():
            self.assertEqual(street_names.sign_kind(number), kind, number)
        for name in ("HUME HIGHWAY", "2ND AVENUE", "FORESTRY ROAD 40", ""):
            self.assertIsNone(street_names.sign_kind(name), name)


class Names(unittest.TestCase):
    """osm_names.names_of(): every name a road goes by, the one the car shows first."""

    def names(self, *label):
        return list(osm_names.names_of(*label))

    def test_the_name_comes_before_the_number(self):
        self.assertEqual(self.names("Hume Highway", "M31"), ["HUME HIGHWAY", "M31"])
        self.assertEqual(self.names("Hume Highway", None), ["HUME HIGHWAY"])
        self.assertEqual(self.names(None, "M31;A39"), ["M31", "A39"])
        self.assertEqual(self.names(None, None), [""])
        self.assertEqual(self.names("M31", "M31"), ["M31"])

    def test_a_second_name_comes_between(self):
        self.assertEqual(self.names("Dandenong Road", "A1", "Princes Highway"), ["DANDENONG ROAD", "PRINCES HIGHWAY", "A1"])
        self.assertEqual(self.names("Main Road", None, "High Street;Old Road"), ["MAIN ROAD", "HIGH STREET", "OLD ROAD"])

    def test_a_road_with_only_a_second_name_goes_by_it(self):
        self.assertEqual(self.names(None, "C234", "Dimboola-Rainbow Road"), ["DIMBOOLA-RAINBOW ROAD", "C234"])

    def test_the_same_name_written_differently_is_not_a_second_name(self):
        for name, second in (("Mount Alexander Road", "Mt Alexander Road"), ("O'Hea Street", "OHea Street"),
                             ("Harcourt-Sutton Grange Road", "Sutton Grange - Harcourt Road"), ("High Street", "HIGH ST")):
            self.assertEqual(len(self.names(name, None, second)), 1, second)

    def test_a_number_among_the_second_names_is_a_number(self):
        self.assertEqual(self.names("Bruce Road", None, "State Highway 48"), ["BRUCE ROAD", "SH 48"])
        self.assertEqual(self.names("South Road", "SH 45", "State Highway 45"), ["SOUTH ROAD", "SH 45"])

    def test_a_council_code_is_not_a_second_name(self):
        self.assertEqual(self.names("Main Street", None, "UR15;MR 507;Main Road 164;Regional Road 7745;405385"), ["MAIN STREET"])
        self.assertEqual(self.names("Main Street", None, "25th Avenue;Track 13"), ["MAIN STREET", "25TH AVENUE", "TRACK 13"])

    def test_a_road_known_only_by_an_internal_code_keeps_it(self):
        """Without it the road would have no name at all."""
        self.assertEqual(self.names(None, "UR05"), ["UR05"])
        self.assertEqual(self.names("Milparinka Road", "UR05"), ["MILPARINKA ROAD"])

    def test_there_is_room_for_only_so_many(self):
        self.assertEqual(len(self.names("One Road", None, "Two Road;Three Road;Four Road;Five Road")),
                         1 + osm_names.MAX_SECOND_NAMES)

    def test_odd_input(self):
        for label in ((" ", " ", " ; "), ("東京", None, None), ("", "", "")):
            self.assertEqual(self.names(*label), [""])


class Spellings(unittest.TestCase):
    def same(self, a, b):
        return street_names.spelling_key(osm_names.normalise(a)) == street_names.spelling_key(osm_names.normalise(b))

    def test_one_street_written_two_ways(self):
        for a, b in (("Frankston Flinders Road", "Frankston - Flinders Road"), ("Belgrave-Gembrook Road", "Belgrave - Gembrook Road"),
                     ("OHea Street", "O'Hea Street"), ("O Hea Street", "O'Hea Street"), ("May Farm Road", "Mayfarm Road"),
                     ("Mt Alexander Road", "Mount Alexander Road"), ("Shelford Mt Mercer Road", "Shelford-Mount Mercer Road"),
                     ("St Vincents Road", "Saint Vincents Road"), ("St. Vincents Rd", "St Vincents Road"),
                     ("Old St Kilda Road", "Old Saint Kilda Road"), ("High St", "High Street"), ("High St N", "High Street North"),
                     ("Water Fern Dr", "Water Fern Drive"), ("Cobb & Co Lane", "Cobb and Co Lane")):
            self.assertTrue(self.same(a, b), (a, b))

    def test_two_streets(self):
        for a, b in (("High Street", "High Road"), ("High Street", "High Street North"), ("High Street North", "High Street South"),
                     ("Avenue N", "Avenue North"), ("St Johns Road", "Street Johns Road"), ("Lane 1 1", "Lane 11"), ("13/6 Trail", "136 Trail"),
                     ("Mount Road", "Mountain Road"), ("Smith Street", "Smyth Street"), ("Court Street", "Street Court")):
            self.assertFalse(self.same(a, b), (a, b))


class Ferries(unittest.TestCase):
    def test_worded_as_on_the_factory_cards(self):
        for name, wanted in {
                "Geelong - Devonport": ("Geelong-Devonport Ferry", None),
                "Devonport \u2013 Geelong": ("Devonport-Geelong Ferry", None),
                "Bruny Island Ferry": ("Bruny Island Ferry", None),
                "Matakana Island Barge": ("Matakana Island Barge", None),
                "Wymah Punt": ("Wymah Punt", None),
                "Wisemans Ferry Crossing": ("Wisemans Ferry Crossing", None),
                "Kangaroo Island Sealink": ("Kangaroo Island Sealink Ferry", None),
                "Opua - Okiato Vehicular Ferry": ("Opua-Okiato Ferry", None),
                "Cleveland - North Stradbroke Island (Vehicle ferry)": ("Cleveland-North Stradbroke Island Ferry", None),
                "Wellington - Picton (Interislander)": ("Wellington-Picton Ferry", "Interislander Ferry"),
                "Auckland - Great Barrier Island (Tryphena) Vehicular Ferry": ("Auckland-Great Barrier Island Ferry", "Tryphena Ferry"),
                None: (None, None), "": (None, None)}.items():
            self.assertEqual(street_names.ferry_names(name), wanted, name)

    def test_a_long_name_goes_without_the_word_rather_than_with_part_of_it(self):
        self.assertEqual(osm_names.normalise("Cleveland-North Stradbroke Island Ferry"), "CLEVELAND-NORTH STRADBROKE ISLAND")
        self.assertEqual(osm_names.normalise("Geelong-Devonport Ferry"), "GEELONG-DEVONPORT FERRY")

    def test_a_ferry_goes_on_the_map_under_those_names(self):
        self.assertEqual(osm_import.ferry_tags({"route": "ferry", "motor_vehicle": "yes", "name": "Wellington - Picton (Interislander)",
                                                "alt_name": "Cook Strait Ferry"}),
                         {"highway": osm_import.FERRY, "name": "Wellington-Picton Ferry", "alt_name": "Interislander Ferry;Cook Strait Ferry"})
        self.assertEqual(osm_import.ferry_tags({"route": "ferry"}), {"highway": osm_import.FERRY})


class Councils(unittest.TestCase):
    def test_the_place_without_the_kind_of_council(self):
        for name, wanted in {"CITY OF BALLARAT": "BALLARAT", "SINGLETON COUNCIL": "SINGLETON", "CAMPBELLTOWN CITY COUNCIL": "CAMPBELLTOWN",
                             "UPPER HUNTER SHIRE COUNCIL": "UPPER HUNTER", "TAMWORTH REGIONAL COUNCIL": "TAMWORTH",
                             "RURAL CITY OF WANGARATTA": "WANGARATTA", "SHIRE OF YARRA RANGES": "YARRA RANGES",
                             "DISTRICT COUNCIL OF ELLISTON": "ELLISTON", "SURF COAST SHIRE": "SURF COAST",
                             "TOWNSVILLE CITY": "TOWNSVILLE", "FAR NORTH DISTRICT": "FAR NORTH", "AUCKLAND": "AUCKLAND",
                             "THE COUNCIL OF THE SHIRE OF HORNSBY": "HORNSBY", "COUNCIL OF THE CITY OF RYDE": "RYDE",
                             "THE CORPORATION OF THE TOWN OF WALKERVILLE": "WALKERVILLE", "BOROUGH OF QUEENSCLIFFE": "QUEENSCLIFFE",
                             "MUNICIPAL COUNCIL OF ROXBY DOWNS": "ROXBY DOWNS",
                             "THE HILLS SHIRE COUNCIL": "THE HILLS", "CITY OF SYDNEY": "SYDNEY", "CITY": "CITY"}.items():
            self.assertEqual(street_names.council_place(name), wanted, name)


if __name__ == "__main__":
    unittest.main()

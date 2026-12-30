"""openlion/card_rules.py: the parts of the final card check that need no card."""
import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import card_rules, layers, osm_fea, tiler  # noqa: E402
from made_up_roads import graph, road  # noqa: E402

FILES = ["db_aunz/db/auz.mp0", "db_aunz/db/auz.rd", "voices/en_GB/navready.wav"]


class Files(unittest.TestCase):
    def test_the_same_files_pass(self):
        self.assertEqual(card_rules.file_problems(FILES, FILES), [])

    def test_a_missing_file_fails(self):
        self.assertEqual(card_rules.file_problems(FILES[1:], FILES), ["missing: db_aunz/db/auz.mp0"])
        self.assertEqual(len(card_rules.file_problems([], FILES)), 3)

    def test_an_unknown_file_fails(self):
        self.assertEqual(card_rules.file_problems([*FILES, "db_aunz/db/notes.txt"], FILES),
                         ["not on the factory card: db_aunz/db/notes.txt"])

    def test_a_voice_pack_may_add_clips_only_in_its_folder(self):
        added = [*FILES, "voices/en_GB/ol_1.wav", "voices/fr_FR/ol_1.wav"]
        self.assertEqual(card_rules.file_problems(added, FILES, may_add=["voices/en_gb/"]),
                         ["not on the factory card: voices/fr_FR/ol_1.wav"])

    def test_finder_and_explorer_files_are_not_the_cards(self):
        clutter = [".DS_Store", "db_aunz/._db", "voices/Thumbs.db"]
        self.assertEqual(card_rules.file_problems(FILES + clutter, FILES), [])
        self.assertEqual(card_rules.file_problems(FILES, FILES + clutter), [])


class Sizes(unittest.TestCase):
    def test_blocks_up_to_the_factory_maximum_pass(self):
        self.assertEqual(card_rules.size_problems("mp0", [(0, 0), (39_265, 26_502)], card_rules.FACTORY_ROAD_BLOCK), [])

    def test_a_bigger_block_fails(self):
        for block in ((39_266, 100), (100, 26_503)):
            with self.subTest(block):
                found = card_rules.size_problems("mp0", [(1, 1), block], card_rules.FACTORY_ROAD_BLOCK)
                self.assertEqual(len(found), 1)
                self.assertIn("mp0 block 1", found[0])

    def test_the_builder_aims_below_the_limits(self):
        self.assertLess(tiler.DEFAULT_LIMITS["max_bytes"], card_rules.FACTORY_ROAD_BLOCK[0])
        self.assertLess(osm_fea.MAX_PARCEL, card_rules.FACTORY_FEATURE_BLOCK[0])
        self.assertLess(osm_fea.MAX_ZIPPED, card_rules.FACTORY_FEATURE_BLOCK[1])


class RoadNetworks(unittest.TestCase):
    """Every wider road level is one network per landmass for a car that obeys the signs."""
    HIGHWAY = {"highway": "trunk", "name": "Great Highway"}
    WEST, EAST = road(1, [(0, 0), (900, 0)], **HIGHWAY), road(2, [(910, 0), (1800, 0)], **HIGHWAY)      # 79 km each
    STREET = road(3, [(900, 0), (910, 0)], name="Main Street")

    def problems(self, *ways, bans=(), own_network_km=1000):
        g, si, _ = graph(ways, bans)
        streets = card_rules.Streets()
        for s in range(g.n_segs):
            streets.add(g.node_xy[g.seg_a[s]], g.node_xy[g.seg_b[s]], g.seg_len[s])
        return card_rules.level_problems("mg4", layers.derive(g, 4, si), 4, si, *streets.landmasses(own_network_km))[1]

    def test_one_network_passes(self):
        self.assertEqual(self.problems(self.WEST), [])

    def test_a_level_without_roads_passes_in_a_small_area_only(self):
        self.assertEqual(self.problems(self.STREET), [])
        self.assertEqual(self.problems(self.STREET, own_network_km=0.5), ["mg4: a landmass without roads"])

    def test_one_road_with_an_unreachable_direction_passes(self):
        spur = road(2, [(900, 0), (1300, 0)], oneway="yes", **self.HIGHWAY)        # 35 km
        self.assertEqual(self.problems(self.WEST, spur), [])

    def test_a_level_in_pieces_fails(self):
        self.assertEqual(len(self.problems(self.WEST, self.STREET, self.EAST)), 1)

    def test_a_road_that_cant_be_left_again_fails(self):
        trap = road(2, [(900, 0), (2200, 0)], oneway="yes", **self.HIGHWAY)
        self.assertEqual(len(self.problems(self.WEST, trap)), 1)

    def test_a_road_cut_off_by_a_turn_ban_fails(self):
        """No legal way from the west into the east: only the signs say so, the roads do meet."""
        east = road(2, [(900, 0), (1800, 0)], **self.HIGHWAY)
        self.assertEqual(self.problems(self.WEST, east), [])
        side = road(4, [(900, 0), (900, 9)], name="Side Street")
        ban = ("no_straight_on", 1, self.WEST[2].ids[-1], 2)
        self.assertEqual(len(self.problems(self.WEST, east, side, bans=[ban])), 1)

    def test_a_big_landmass_may_have_a_network_of_its_own(self):
        self.assertEqual(self.problems(self.WEST, self.EAST, own_network_km=50), [])

    def test_a_small_island_may_not(self):
        self.assertEqual(len(self.problems(self.WEST, self.EAST)), 1)

    def test_a_ferry_with_a_loose_end(self):
        self.assertTrue(card_rules.loose_ferry([9]))
        self.assertFalse(card_rules.loose_ferry([9, 9]))
        self.assertFalse(card_rules.loose_ferry([3]))


class NoWayOn(unittest.TestCase):
    def test_every_exit_banned_is_a_trap(self):
        self.assertTrue(card_rules.closed_in([False, True, True], 0b111))
        self.assertTrue(card_rules.closed_in([True, True], 0b11))

    def test_one_open_exit_is_enough(self):
        self.assertFalse(card_rules.closed_in([False, True, True], 0b011))
        self.assertFalse(card_rules.closed_in([True, True], 0b10))         # turning back

    def test_a_one_way_road_that_just_ends_is_not_a_ban(self):
        self.assertFalse(card_rules.closed_in([False, False], 0b11))


class Searching(unittest.TestCase):
    def test_suburbs_of_a_state_must_be_told_apart(self):
        self.assertEqual(card_rules.look_alike_problems([("ASCOT", "VICTORIA"), ("ASCOT", "QUEENSLAND"), ("SALE", "VICTORIA")]), [])
        self.assertEqual(card_rules.look_alike_problems([("ASCOT", "VICTORIA"), ("ASCOT", "VICTORIA")]),
                         ["2 suburbs in Victoria are all shown as ASCOT"])

    def lost(self, *pieces, promised):
        numbers = card_rules.HouseNumbers()
        for links in pieces:
            numbers.add_piece(links)
        return numbers.problems(promised, lambda street: f"street {street}")

    def test_house_numbers_are_where_the_street_says(self):
        odd, even = (13, 1, 8), (3, 2, 8)
        whole = [(1, "HIGH STREET", odd), (1, "HIGH STREET", even), (2, "HIGH STREET", odd), (2, "HIGH STREET", even), (3, "M1", None)]
        self.assertEqual(self.lost(whole, [(4, "SIDE STREET", None)], promised={1, 2}), [])
        self.assertEqual(self.lost(whole, [(4, "SIDE STREET", None)], promised={1, 2, 4}), ["street 4 has lost its house numbers"])

    def test_a_border_street_has_them_in_both_suburbs(self):
        odd, even = (13, 1, 8), (3, 2, 8)
        self.assertEqual(self.lost([(1, "HIGH STREET", odd), (1, "HIGH STREET", even), (2, "HIGH STREET", odd)], promised={1, 2}),
                         ["street 2 has house numbers under one suburb only"])


class Guidance(unittest.TestCase):
    def test_two_roads_at_one_angle(self):
        here = (100, 100)
        for points, wanted in (([(110, 100), (120, 100)], True), ([(103, 104), (106, 108), (0, 0)], True),
                               ([(110, 100), (90, 100)], False), ([(110, 100), (120, 101)], False), ([(110, 100)], False), ([], False),
                               ([(100, 100), (90, 100)], True)):
            self.assertEqual(card_rules.at_one_angle(here, points), wanted, points)

    def test_signs(self):
        good = {"attrID": 1, "signLevel": 0, "signType": 4, "exit": "W5", "raw_msg": "10^CITY/10^AIRPORT", "text": ["CITY", "AIRPORT"]}
        east_only = {"drivable_lower": 1, "drivable_upper": 0}
        self.assertTrue(card_rules.sound_sign(good, east_only, 10))
        self.assertTrue(card_rules.sound_sign({**good, "signLevel": 1}, {"drivable_lower": 1, "drivable_upper": 1}, 10))
        spoken = {**good, "raw_msg": '4^CITY$5^*"sI|ti', "text": ["CITY"]}      # with its pronunciation, as on MY12
        self.assertTrue(card_rules.sound_sign(spoken, east_only, 4))
        for change in ({"signLevel": 1}, {"signType": 2}, {"attrID": 2}, {"raw_msg": "4^CITY/10^AIRPORT"}, {"raw_msg": "", "text": [""]},
                       {"raw_msg": "10^CITY/10^", "text": ["CITY", ""]}):
            self.assertFalse(card_rules.sound_sign({**good, **change}, east_only, 10), change)


if __name__ == "__main__":
    unittest.main()

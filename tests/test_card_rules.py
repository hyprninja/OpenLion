"""openlion/card_rules.py: the parts of the final card check that need no card."""
import unittest

from openlion import card_rules, osm_fea, tiler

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


if __name__ == "__main__":
    unittest.main()

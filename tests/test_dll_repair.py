"""dll_repair.py: the optional repair of the MY13 card's map program changes only the known faulty files.
The real files belong to the card, so these tests use made-up ones of the same shape."""
import hashlib
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import build, dll_repair  # noqa: E402

PROGRAM = bytes(range(256)) * 4
OFFSET = 300


def sha256(data):
    return hashlib.sha256(data).hexdigest()


REPAIRED = PROGRAM[:OFFSET] + dll_repair.NEW_CODE + PROGRAM[OFFSET + len(dll_repair.NEW_CODE):]
KNOWN = {path: dll_repair.Repair(OFFSET, sha256(PROGRAM), sha256(REPAIRED)) for path in dll_repair.REPAIRS}


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.card = os.path.join(tmp.name, "navigation")
        self.new_card = os.path.join(tmp.name, "new")
        self.paths = [p.upper() for p in KNOWN]         # the MY13 card's own spelling
        for path in self.paths:
            self.write(path, PROGRAM)

    def write(self, path, data):
        full = os.path.join(self.card, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)

    def test_only_the_faulty_code_changes(self):
        files = dll_repair.install(self.card, KNOWN)
        self.assertEqual(sorted(files), sorted(self.paths))
        for data in files.values():
            self.assertEqual(data, REPAIRED)
            self.assertEqual(len(data), len(PROGRAM))

    def test_the_card_copy_is_not_touched(self):
        dll_repair.install(self.card, KNOWN)
        for path in self.paths:
            with open(os.path.join(self.card, path), "rb") as f:
                self.assertEqual(f.read(), PROGRAM)

    def test_any_other_version_is_refused(self):
        for wrong in (PROGRAM[:-1] + b"x", PROGRAM + b"x", REPAIRED, b""):
            with self.subTest(len(wrong)):
                self.write(self.paths[1], wrong)
                with self.assertRaises(dll_repair.RepairError):
                    dll_repair.install(self.card, KNOWN)

    def test_a_card_without_the_files_is_refused(self):
        os.remove(os.path.join(self.card, self.paths[0]))
        with self.assertRaises(dll_repair.RepairError):
            dll_repair.install(self.card, KNOWN)

    def test_a_result_that_differs_from_the_checked_one_is_refused(self):
        path = next(iter(KNOWN))
        with self.assertRaises(dll_repair.RepairError):
            dll_repair.install(self.card, {**KNOWN, path: KNOWN[path]._replace(repaired=sha256(b"other"))})

    def test_a_build_puts_them_on_the_new_card_only_when_asked(self):
        files = dll_repair.install(self.card, KNOWN)
        report = build.build(self.card, self.new_card, {}, repairs=files)
        self.assertEqual(sorted(report["replaced"]), sorted(self.paths))
        with open(os.path.join(self.new_card, self.paths[0]), "rb") as f:
            self.assertEqual(f.read(), REPAIRED)
        with self.assertRaises(ValueError):
            build.build(self.card, self.new_card + "2", files)          # not map tables

    def test_a_build_accepts_no_other_program_file(self):
        self.write("db_aunz/dbal/other.dll", b"x")
        with self.assertRaises(ValueError):
            build.build(self.card, self.new_card, {}, repairs={"db_aunz/dbal/other.dll": b"y"})


class Code(unittest.TestCase):
    def test_it_replaces_the_same_amount_of_code_with_whole_instructions(self):
        self.assertEqual(len(dll_repair.NEW_CODE), 15 * 4)

    def test_it_gives_the_memory_back_before_the_pointer_is_replaced(self):
        words = struct.unpack("<15I", dll_repair.NEW_CODE)
        give_back, new_pointer = 0xE593F000, 0xE595B024     # ldr pc, [r3]; ldr fp, [r5, #0x24]
        self.assertLess(words.index(give_back), words.index(new_pointer))


class Check(unittest.TestCase):
    def test_the_final_check_wants_exactly_the_repaired_files(self):
        path = next(iter(KNOWN))
        good = {p.upper(): r.repaired for p, r in KNOWN.items()}
        self.assertEqual(dll_repair.problems(good, KNOWN), [])
        self.assertEqual(len(dll_repair.problems({**good, path.upper(): KNOWN[path].factory}, KNOWN)), 1)
        self.assertEqual(len(dll_repair.problems({}, KNOWN)), len(KNOWN))


if __name__ == "__main__":
    unittest.main()

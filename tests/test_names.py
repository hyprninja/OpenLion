"""Every name an engine module uses is defined or imported in it. Python only finds out when it gets there: a disc build once needed 15 minutes to
reach a module that was no longer imported, and tests with stand-ins never did. What a module takes from another isn't
looked at."""
import builtins
import glob
import os
import symtable
import unittest

ENGINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "openlion")
ALWAYS_THERE = set(dir(builtins)) | {"__file__", "__name__", "__package__", "__doc__"}


def unknown_names(code, name="made up"):
    """[(line of the function, name)]"""
    module = symtable.symtable(code, name, "exec")
    scopes, known = [module], set(ALWAYS_THERE)
    for scope in scopes:
        scopes += scope.get_children()
    for scope in scopes:
        known |= {s.get_name() for s in scope.get_symbols()
                  if (scope is module or s.is_declared_global()) and (s.is_assigned() or s.is_imported())}
    return [(scope.get_lineno(), s.get_name()) for scope in scopes for s in scope.get_symbols()
            if s.is_referenced() and s.is_global() and s.get_name() not in known]


class Names(unittest.TestCase):
    def test_the_engine(self):
        for path in sorted(glob.glob(os.path.join(ENGINE, "*.py"))):
            with open(path, encoding="utf-8") as f, self.subTest(os.path.basename(path)):
                self.assertEqual(unknown_names(f.read(), path), [])

    def test_a_name_that_is_gone_is_found(self):
        self.assertEqual(unknown_names("import os\n\ndef build():\n    return os.path, search.build()\n"), [(3, "search")])


if __name__ == "__main__":
    unittest.main()

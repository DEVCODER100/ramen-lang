"""GitHub runs the suite in parts (tools/ci_tests.py): no test file may fall between them."""

import importlib.util
import os
import unittest

from tests.helpers import ROOT

spec = importlib.util.spec_from_file_location("ci_tests", os.path.join(ROOT, "tools", "ci_tests.py"))
ci_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_tests)


class Parts(unittest.TestCase):
    def test_every_test_file_is_in_exactly_one_part(self):
        files = ci_tests.test_files()
        self.assertIn("tests.test_ci_parts", files)
        self.assertIn("tests.boxobox.test_c_fuzz_big", files)
        for count in (1, 2, 3, 4):
            for seconds in ci_tests.SECONDS.values():
                parts = ci_tests.split(files, count, seconds)
                self.assertEqual(sorted(sum(parts, [])), files)

    def test_the_files_are_the_ones_unittest_discovers(self):
        def modules(suite):
            for item in suite:
                if isinstance(item, unittest.TestSuite):
                    yield from modules(item)
                else:
                    yield type(item).__module__
        found = unittest.TestLoader().discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
        missing = {m for m in modules(found) if m.startswith("tests.")} - set(ci_tests.test_files())
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()

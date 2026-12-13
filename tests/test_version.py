"""The version is written in four places. They must say the same."""

import os
import unittest

from ramen import VERSION
from tests.helpers import ROOT


def first_line(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as file:
        return file.readline().strip()


class Version(unittest.TestCase):
    def test_all_places_say_the_same(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as file:
            self.assertIn(f'\nversion = "{VERSION}"\n', file.read())
        self.assertEqual(first_line("README.md"), f"# RAMEN v{VERSION}")
        self.assertEqual(first_line("SPEC.md"), f"# RAMEN language specification (v{VERSION})")


if __name__ == "__main__":
    unittest.main()

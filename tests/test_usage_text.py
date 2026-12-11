"""The usage text of `ramen build` must say what it compiles today (it said "int, float, bool
only" long after strings and lists were added; RESEARCH_LOG H18)."""

import subprocess
import sys
import unittest

from tests.helpers import ROOT


class UsageText(unittest.TestCase):
    def test_build_does_not_say_only_numbers(self):
        done = subprocess.run([sys.executable, "ramen.py", "--help"], cwd=ROOT,
                              capture_output=True, text=True)
        build = done.stdout.split("ramen build")[1].split("ramen test")[0]
        self.assertNotIn("only", build)
        for word in ("strings", "lists", "Option", "Result"):
            self.assertIn(word, build)


if __name__ == "__main__":
    unittest.main()

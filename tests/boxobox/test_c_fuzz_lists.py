"""Random programs with strings and lists through the IR interpreter and the compiled program
(Stage 5). The generator is tests/fuzzgen_lists.py; the seeds are FIXED (0 to 299), so the same
300 programs run every time. stdout, stderr and the exit code must be equal byte for byte.
(Only 300, because these programs are long: 2,000 would add ten minutes to the run on GitHub.)
For many more seeds run `python fuzz_long.py --seeds 20000 --kind lists`.
"""

import os
import subprocess
import sys
import tempfile
import unittest

from tests.boxobox import bigfuzz, fuzzgen_lists, wsl_driver
from tests.helpers import ROOT

SEEDS = range(300)


class ListFuzzShapes(unittest.TestCase):
    def test_the_driver_can_be_imported_without_the_linux_only_modules(self):
        """This file imports the driver, and it is also loaded on Windows."""
        code = ("import sys; sys.modules['resource'] = None; "
                "import tests.boxobox.wsl_driver")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr.decode())

    def test_a_seed_always_makes_the_same_program(self):
        for seed in (0, 1, 77, 299):
            self.assertEqual(fuzzgen_lists.program(seed), fuzzgen_lists.program(seed))
        self.assertNotEqual(fuzzgen_lists.program(0), fuzzgen_lists.program(1))

    @unittest.skipUnless(hasattr(os, "fork"), "the driver needs fork")
    def test_no_program_runs_away(self):
        """H20: seed 201753 doubled a string in a loop until the computer ran out of memory."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.rmn")
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(fuzzgen_lists.program(201753))
            result = wsl_driver.run_ir(path, folder)
        self.assertIsNotNone(result, "it reached the memory or output limit")
        self.assertLess(len(result[0]), 1 << 20)

    @unittest.skipUnless(hasattr(os, "fork"), "the driver needs fork")
    def test_the_driver_stops_a_program_that_runs_away(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.rmn")
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write('fn main() -> None:\n    let mut b = ["ab"]\n'
                           '    while True:\n        b[0] = str(b)\n\nmain()\n')
            self.assertIsNone(wsl_driver.run_ir(path, folder))

    def test_the_programs_have_the_shapes_we_wanted(self):
        text = [fuzzgen_lists.program(seed) for seed in range(2000)]
        for word in (".append(", ".pop(", "range(", "for v0 in", "for w0 in", "for r0 in",
                     "for k0 in range(len(", "] += ", "str(", "keep(", "keep_rows(g)",
                     "grow(kx)", "xs = kx", "é", "🍜", '\\"', "\\\\", ", 150)"):
            with self.subTest(word):
                self.assertGreater(sum(word in program for program in text), 10)


class ListFuzz(unittest.TestCase):
    def test_random_programs_agree_with_the_ir_interpreter(self):
        problem = bigfuzz.problem_here()
        if problem:
            self.skipTest(problem)
        summary = bigfuzz.run_seeds(SEEDS, fuzzgen_lists.program)
        print(f"\nstring and list C fuzz: {summary['count']} programs compiled and run, "
              f"{len(summary['refused'])} refused, {len(summary['wrong'])} disagreements, "
              f"{summary['lines']} lines printed; results: {summary['kinds']}")
        self.assertEqual(summary["wrong"][:2], [])
        self.assertEqual(summary["refused"], [])
        self.assertEqual(summary["count"], len(SEEDS))
        kinds = summary["kinds"]
        self.assertGreater(kinds.get("ok", 0), summary["count"] // 2, kinds)
        # the interpreter never runs out of memory here, so a compiled program that did would
        # already be a disagreement; this says so by name
        self.assertFalse([kind for kind in kinds if "out of memory" in kind], kinds)
        # the common ways to stop (the rare ones have their own tests in
        # test_c_strings_lists.py)
        for start in ("index ", "pop failed: pop index", "pop failed: cannot pop from an empty",
                      "cannot change a value", "cannot change '", "cannot give '"):
            with self.subTest(start):
                self.assertTrue([kind for kind in kinds if kind.startswith(start)], kinds)


if __name__ == "__main__":
    unittest.main()

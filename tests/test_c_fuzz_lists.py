"""Random programs with strings and lists through the IR interpreter and the compiled program
(Stage 5). The generator is tests/fuzzgen_lists.py; the seeds are FIXED (0 to 1999), so the same
2,000 programs run every time. stdout, stderr and the exit code must be equal byte for byte.
For many more seeds run `python fuzz_long.py --seeds 20000 --kind lists`.
"""

import unittest

from tests import bigfuzz, fuzzgen_lists

SEEDS = range(2000)


class ListFuzzShapes(unittest.TestCase):
    def test_a_seed_always_makes_the_same_program(self):
        for seed in (0, 1, 77, 1999):
            self.assertEqual(fuzzgen_lists.program(seed), fuzzgen_lists.program(seed))
        self.assertNotEqual(fuzzgen_lists.program(0), fuzzgen_lists.program(1))

    def test_the_programs_have_the_shapes_we_wanted(self):
        text = [fuzzgen_lists.program(seed) for seed in SEEDS]
        for word in (".append(", ".pop(", "range(", "for v0 in", "for w0 in", "for r0 in",
                     "for k0 in range(len(", "] += ", "str(", "keep(", "keep_rows(g)",
                     "grow(kx)", "xs = kx", "é", "🍜", '\\"', "\\\\", ", 150)"):
            with self.subTest(word):
                self.assertGreater(sum(word in program for program in text), 10)


class ListFuzz(unittest.TestCase):
    def test_2000_programs_agree_with_the_ir_interpreter(self):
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
        # the interpreter has no memory limit, so a program that reached it would already be
        # a disagreement; this says so by name
        self.assertFalse([kind for kind in kinds if "out of memory" in kind], kinds)
        for start in ("index ", "pop failed: pop index", "cannot pop from an empty list",
                      "cannot change a value", "cannot change '", "cannot give '",
                      "range step cannot be 0", "min needs", "too many calls"):
            with self.subTest(start):
                self.assertTrue([kind for kind in kinds if kind.startswith(start)], kinds)


if __name__ == "__main__":
    unittest.main()

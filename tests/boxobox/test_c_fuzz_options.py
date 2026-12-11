"""Random programs with Option and Result through the IR interpreter and the compiled program
(Stage 7). The generator is tests/fuzzgen_options.py; the seeds are FIXED (0 to 299), so the same
300 programs run every time. stdout, stderr and the exit code must be equal byte for byte, and
the compiled programs (built with the memory check) must end holding nothing.
For many more seeds run `python fuzz_long.py --seeds 20000 --kind options`.
"""

import unittest

from tests.boxobox import bigfuzz, fuzzgen_options

SEEDS = range(300)


class OptionFuzzShapes(unittest.TestCase):
    def test_a_seed_always_makes_the_same_program(self):
        for seed in (0, 1, 77, 299):
            self.assertEqual(fuzzgen_options.program(seed), fuzzgen_options.program(seed))
        self.assertNotEqual(fuzzgen_options.program(0), fuzzgen_options.program(1))

    def test_the_programs_have_the_shapes_we_wanted(self):
        text = [fuzzgen_options.program(seed) for seed in range(1000)]
        for word in ("match ", "case Some(", "case None:", "case _:", "case Ok(", "case Err(",
                     'case Some("', "case Some(0", "list[Option[str]]", "list[Result[str, str]]",
                     "Option[list[int]]", "Option[Option[int]]", "Result[str, int]", ".append(",
                     ".pop()", "id_oi(", "for o", " == ", "str(", "é", "🍜", "chain("):
            with self.subTest(word):
                self.assertGreater(sum(word in program for program in text), 20)


class OptionFuzz(unittest.TestCase):
    def test_random_programs_agree_with_the_ir_interpreter(self):
        problem = bigfuzz.problem_here()
        if problem:
            self.skipTest(problem)
        summary = bigfuzz.run_seeds(SEEDS, fuzzgen_options.program)
        print(f"\nOption and Result C fuzz: {summary['count']} programs compiled and run, "
              f"{len(summary['refused'])} refused, {len(summary['wrong'])} disagreements, "
              f"{summary['lines']} lines printed; results: {summary['kinds']}")
        self.assertEqual(summary["wrong"][:2], [])
        self.assertEqual(summary["refused"], [])
        self.assertEqual(summary["count"], len(SEEDS))
        kinds = summary["kinds"]
        self.assertGreater(kinds.get("ok", 0), summary["count"] // 2, kinds)
        self.assertFalse([kind for kind in kinds if "out of memory" in kind], kinds)
        for start in ("index ", "pop failed: cannot pop from an empty", "cannot change '",
                      "integer overflow", "division by zero"):
            with self.subTest(start):
                self.assertTrue([kind for kind in kinds if kind.startswith(start)], kinds)


if __name__ == "__main__":
    unittest.main()

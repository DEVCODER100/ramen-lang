"""Bigger random numeric programs through the IR interpreter and the compiled program (Part 4b,
item 5). The generator is tests/fuzzgen_big.py; the seeds are FIXED (0 to 1999), so the same
2,000 programs run every time. stdout, stderr and the exit code must be equal byte for byte.
The one exception: with RAMEN_SHORT_FUZZ set (GitHub does, on every push) only the first 300 are
built and run; all 2,000 run in the long workflow (.github/workflows/long.yml) and on a developer's
computer.
For many more seeds run `python fuzz_long.py --seeds 20000`.
"""

import os
import unittest

from tests.boxobox import bigfuzz, fuzzgen_big

SEEDS = range(2000)
RUN = SEEDS[:300] if os.environ.get("RAMEN_SHORT_FUZZ") else SEEDS  # the ones built and run


class BigFuzzShapes(unittest.TestCase):
    def test_a_seed_always_makes_the_same_program(self):
        for seed in (0, 1, 77, 1999):
            self.assertEqual(fuzzgen_big.program(seed), fuzzgen_big.program(seed))
        self.assertNotEqual(fuzzgen_big.program(0), fuzzgen_big.program(1))

    def test_the_programs_have_the_shapes_we_wanted(self):
        text = [fuzzgen_big.program(seed) for seed in SEEDS]
        for word in ("while c0 <", "break", "continue", "-> None:", "elif ", "else:", "for i0 in",
                     "if d > 0:", "return\n", "range(0, 2000000)", ", 150)"):
            with self.subTest(word):
                self.assertGreater(sum(word in program for program in text), 10)
        # functions that call each other: some program has a function calling another one
        calls = 0
        for program in text:
            for caller in ("fn f0(", "fn f1("):
                if caller in program:
                    body = program.split(caller)[1].split("\nfn ")[0]
                    calls += any(f"f{n}(" in body or f"p{n}(" in body for n in range(5))
        self.assertGreater(calls, 100)


class BigFuzz(unittest.TestCase):
    def test_the_programs_agree_with_the_ir_interpreter(self):
        problem = bigfuzz.problem_here()
        if problem:
            self.skipTest(problem)
        summary = bigfuzz.run_seeds(RUN)
        print(f"\nbig C fuzz: {summary['count']} programs compiled and run, "
              f"{len(summary['refused'])} refused, {len(summary['wrong'])} disagreements, "
              f"{summary['lines']} lines printed; results: {summary['kinds']}")
        self.assertEqual(summary["wrong"][:2], [])
        self.assertLessEqual(len(summary["refused"]), len(RUN) // 100)
        self.assertGreaterEqual(summary["count"], len(RUN) - len(RUN) // 100)
        kinds = summary["kinds"]
        self.assertGreater(kinds.get("ok", 0), summary["count"] // 2, kinds)
        for kind in ("division by zero", "integer overflow", "range step cannot be 0",
                     "range is too big", "too many calls inside each other"):
            self.assertGreater(kinds.get(kind, 0), 0, kinds)


if __name__ == "__main__":
    unittest.main()

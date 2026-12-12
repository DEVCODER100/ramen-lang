"""RESEARCH_LOG H13: a compiled program printed `:` instead of `10`.

The zig 0.17 C compiler (clang 22.1.8) gave the first parameter of a recursive generated function
the range -3..4 (its `ipsccp` pass), although the recursion passes 10; the pass after it
(`correlated-propagation`) then turned the printing of that number into one digit. It only showed
when the program was in a C file with other programs (the compiler's guess depends on the whole
file). This test builds the same three programs into one C file the way tests/bigfuzz.py does
(random seeds 108152, 108161 and 108186, program numbers 52, 61 and 86) and runs program 52:
its first line must be `10`.
"""

import os
import tempfile
import unittest

from boxobox import cbackend
from boxobox import ctools
from tests.boxobox import bigfuzz, fuzzgen_big
from tests.helpers import ROOT
from tests.boxobox.test_c_fuzz import batch_source

CASES = ((52, 108152), (61, 108161), (86, 108186))


class H13Tests(unittest.TestCase):
    def test_the_number_is_printed_whole(self):
        problem = bigfuzz.problem_here()
        if problem:
            self.skipTest(problem)
        with tempfile.TemporaryDirectory() as folder:
            ctools.copy_runtime(folder)
            parts = []
            for k, seed in CASES:
                path = os.path.join(folder, f"s{seed}.rmn")
                with open(path, "w", encoding="utf-8", newline="\n") as file:
                    file.write(fuzzgen_big.program(seed))
                parts.append((k, cbackend.c_from_file(path, "linux", prefix=f"p{k}_")))
            c_path = os.path.join(folder, "h13.c")
            with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                file.write(batch_source(parts))
            ok, messages = ctools.compile_c(c_path, c_path[:-2], ctools.CHECK_MEMORY, "linux")
            self.assertEqual((ok, messages), (True, ""))
            out, _, _ = ctools.run_in_wsl([ctools.wsl_path(c_path[:-2]), "52"], ROOT)
        self.assertEqual(out.split(b"\n")[:3], [b"10", b"4", b"4"], out[:40])


if __name__ == "__main__":
    unittest.main()

"""Random differential tests of the C backend (CBACKEND.md section 6, item 5).

The SAME 570 numeric programs as tests/test_ir_fuzz.py (the same generators, the same fixed
seeds 77 and 2024, in the same order): 120 random `for ... in range` loops and 450 random int,
float and bool expressions. Each must give exactly what `ramen run --ir` gives: stdout, stderr
and exit code, byte for byte.

To keep it fast, the programs are compiled in batches (100 per C file, each program with its
own prefix, `p17_run`...), and one WSL session runs everything (tests/wsl_driver.py): each
compiled program is a fresh process, so the call counter and the trail start clean.
"""

import json
import os
import random
import tempfile
import unittest

from boxobox import cbackend
from boxobox import ctools
from interpreter import MAX_DEPTH, MAX_LENGTH, MAX_RANGE
from tests.helpers import ROOT
from tests.test_ir_fuzz import BIG, SMALL_FLOATS, bool_expr, float_expr, int_expr, loop_lines

BATCH = 100


def numeric_programs():
    """[(name, source)]: the programs of test_ir_fuzz.test_random_loops_agree and
    test_random_programs_agree, made with the same random numbers in the same order."""
    programs = []
    rng = random.Random(77)
    for number in range(120):
        lines = loop_lines(rng, rng.randint(0, 1), 1)
        programs.append((f"loop{number}", "fn main() -> None:\n" + "\n".join(lines)
                         + "\n\nmain()\n"))
    rng = random.Random(2024)
    for number in range(450):
        ints, floats = ["a", "b"], ["x", "y"]
        lines = [f"    let a = {rng.choice(BIG)}", f"    let b = {rng.choice(BIG)}",
                 f"    let x = {rng.choice(SMALL_FLOATS)}",
                 f"    let y = {rng.choice(SMALL_FLOATS)}"]
        which = number % 3
        make = (int_expr, float_expr)[which % 2] if which < 2 else None
        if which == 2:
            lines.append(f"    print({bool_expr(rng, ints, floats)})")
        else:
            lines.append(f"    print({make(rng, 3, (ints, floats)[which])})")
        programs.append((f"fuzz{number}", "fn main() -> None:\n" + "\n".join(lines)
                         + "\n\nmain()\n"))
    return programs


def batch_source(parts):
    """One C file: the runtime once, then each program's C, then a `main` that runs the
    program whose number is the first argument."""
    cases = "\n".join(f"    case {k}: return p{k}_run();" for k, _ in parts)
    return "\n".join([f"#define RAMEN_MAX_DEPTH {MAX_DEPTH}", f"#define RAMEN_MAX_RANGE {MAX_RANGE}",
                      f"#define RAMEN_MAX_LENGTH {MAX_LENGTH}",
                      '#include "ramen_rt.h"', "", *(text for _, text in parts),
                      "int main(int argc, char **argv) {",
                      "    if (argc < 2)", "        return 2;",
                      "    switch (atoi(argv[1])) {", cases, "    }", "    return 2;", "}", ""])


class CFuzzTests(unittest.TestCase):
    def test_the_driver_gives_the_bytes_of_the_command_line(self):
        """tests/wsl_driver.py must give exactly what `python3 ramen.py run --ir` gives."""
        problem = ctools.wsl_problem()
        if problem:
            self.skipTest(problem)
        paths = [f"tests/native/{name}.rmn" for name in ("div_zero", "fib", "call_site_second",
                                                         "float_specials", "deep_recursion")]
        out, err, code = ctools.run_in_wsl(["python3", "tests/boxobox/wsl_driver.py"], ROOT,
                                           json.dumps([{"ir": p} for p in paths]).encode())
        self.assertEqual((err, code), (b"", 0))
        for path, result in zip(paths, json.loads(out)):
            with self.subTest(path):
                real = ctools.run_in_wsl(["python3", "ramen.py", "run", "--ir", path], ROOT)
                self.assertEqual(result["ir"], [real[0].decode("latin-1"),
                                                real[1].decode("latin-1"), real[2]])

    def test_random_numeric_programs_agree_with_the_ir_interpreter(self):
        if ctools.find_zig() is None:
            self.skipTest("zig is not installed (winget install -e --id zig.zig)")
        problem = ctools.wsl_problem()
        if problem:
            self.skipTest(problem)
        with tempfile.TemporaryDirectory() as folder:
            ctools.copy_runtime(folder)
            jobs, names, refused = [], [], 0
            parts = []
            for name, source in numeric_programs():
                path = os.path.join(folder, name + ".rmn")
                with open(path, "w", encoding="utf-8") as file:
                    file.write(source)
                k = len(names)
                try:
                    parts.append((k, cbackend.c_from_file(path, "linux", prefix=f"p{k}_")))
                except cbackend.NotBuildable:  # the checker refuses a few (min of int, float)
                    refused += 1
                    continue
                names.append((name, path))
            exes = []
            for start in range(0, len(parts), BATCH):
                c_path = os.path.join(folder, f"batch{start // BATCH}.c")
                with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                    file.write(batch_source(parts[start:start + BATCH]))
                ok, messages = ctools.compile_c(c_path, c_path[:-2], ctools.CHECK_MEMORY, "linux")
                self.assertTrue(ok, messages)
                self.assertEqual(messages, "")
                exes.append(c_path[:-2])
            for k, (name, path) in enumerate(names):
                jobs.append({"ir": ctools.wsl_path(path),
                             "exe": [ctools.wsl_path(exes[k // BATCH]), str(k)]})
            out, err, code = ctools.run_in_wsl(["python3", "tests/boxobox/wsl_driver.py"], ROOT,
                                               json.dumps(jobs).encode(), timeout=1800)
            self.assertEqual((err, code), (b"", 0), err.decode("utf-8", "replace")[-2000:])
            results = json.loads(out)
        kinds, wrong = {}, []
        for (name, _), result in zip(names, results):
            if result["exe"] != result["ir"]:
                wrong.append((name, result))
            first = result["ir"][1].split("RuntimeError: ")
            label = first[1].split("\n")[0][:20] if len(first) > 1 else "ok"
            kinds[label] = kinds.get(label, 0) + 1
        print(f"\nC fuzz: {len(names)} programs compiled and run, {refused} refused by the "
              f"checker, {len(wrong)} disagreements; results: {kinds}")
        self.assertEqual(wrong[:3], [])
        self.assertGreaterEqual(len(names), 500)
        self.assertGreater(kinds.get("ok", 0), 250, kinds)


if __name__ == "__main__":
    unittest.main()

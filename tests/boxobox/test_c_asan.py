"""The compiled programs under AddressSanitizer and LeakSanitizer (tests/asan.py).

Every test program of the C backend is built with gcc and the memory checkers, and must still
print exactly what `ramen run --ir` prints: a bad memory access or a leak writes a report to
stderr and changes the exit code, so it fails the comparison. The programs: all of tests/native
that build, the corner programs of test_c_memory.py, every way to stop of
test_c_strings_lists.py, the runtime's own list and string operations, and random programs.
For many more random programs: python fuzz_long.py --kind lists --asan --seeds 2000
"""

import os
import random
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from boxobox import cbackend
from boxobox import ctools
from tests.boxobox import asan, bigfuzz, fuzzgen_lists, fuzzgen_options
from tests.helpers import ROOT
from tests.boxobox.test_c_backend import core_programs
from tests.boxobox.test_c_memory import PROGRAMS
from tests.boxobox.test_c_runtime import SOURCE, append_script, list_script
from tests.boxobox.test_c_strings_lists import FINE, TRAPS

SEEDS = range(200)


class AddressSanitizer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if asan.problem():
            raise unittest.SkipTest(asan.problem())
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder.name
        ctools.copy_runtime(cls.folder)

    def check_one(self, job):
        """Build one .rmn file and compare it with the IR interpreter: None, or what differs."""
        name, path = job
        c_path = os.path.join(self.folder, name + ".c")
        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(cbackend.c_from_file(path, "linux"))
        ok, messages = asan.compile_c(c_path, c_path[:-2])
        if not ok or messages:
            return f"did not compile cleanly:\n{messages[:2000]}"
        folder, short = os.path.split(path)
        wanted = ctools.run_in_wsl(["python3", os.path.join(ROOT, "ramen.py"), "run", "--ir",
                                    short], folder)
        got = ctools.run_in_wsl([*asan.environment(wanted[2] == 0), c_path[:-2]], folder)
        if got != wanted:
            return f"wanted {wanted[:3]!r}\ngot {got[0][:500]!r} {got[1][:3000]!r} {got[2]}"
        return None

    def check_all(self, jobs):
        with ThreadPoolExecutor(bigfuzz.WORKERS) as pool:
            for (name, _), problem in zip(jobs, pool.map(self.check_one, jobs)):
                with self.subTest(name):
                    self.assertIsNone(problem)

    def write(self, name, source):
        path = os.path.join(self.folder, name + ".rmn")
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(source)
        return name, path

    def test_the_programs_of_tests_native(self):
        jobs = [(os.path.basename(path)[:-4], path) for path in core_programs()]
        self.assertGreaterEqual(len(jobs), 46)
        self.check_all(jobs)

    def test_the_memory_corners(self):
        self.check_all([self.write(name, source) for name, source in PROGRAMS.items()])

    def test_every_way_to_stop(self):
        sources = {**{name: source for name, (source, _) in TRAPS.items()}, **FINE}
        self.check_all([self.write(name, source) for name, source in sources.items()])

    def test_the_list_and_string_helpers(self):
        """runtime/test_rt.c with the random list and `+=` scripts of test_c_runtime.py. Many
        scripts end in an error on purpose (and jump out without releasing), so the leak check
        is off here; each script that ends well counts its own blocks."""
        exe = os.path.join(self.folder, "test_rt")
        ok, messages = asan.compile_c(SOURCE, exe)
        self.assertEqual((ok, messages), (True, ""))
        rng = random.Random(7001)
        pairs = []
        for number in range(1500):
            words, want = list_script(rng, strings=number % 2 == 1)
            pairs.append((" ".join([("slist" if number % 2 else "ilist"), *words]), want))
        for _ in range(800):
            words, want = append_script(rng)
            pairs.append((" ".join(["sappend", *words]), want))
        # the lists are printed with repr(), which needs the table of unprintable characters
        setup = [f"unprintable {a} {b}" for a, b in cbackend.unprintable_ranges()]
        text = "\n".join([*setup, *(line for line, _ in pairs)]) + "\n"
        out, err, code = ctools.run_in_wsl([*asan.environment(False), exe], self.folder,
                                           text.encode(), timeout=600)
        self.assertEqual((err, code), (b"", 0), err[:3000])
        self.assertEqual(out.decode().split("\n")[:-1], [want for _, want in pairs])

    def test_random_programs(self):
        problem = bigfuzz.problem_here()
        if problem:
            self.skipTest(problem)
        summary = bigfuzz.run_seeds(SEEDS, fuzzgen_lists.program, sanitize=True)
        print(f"\nAddressSanitizer fuzz: {summary['count']} programs compiled and run, "
              f"{len(summary['wrong'])} disagreements")
        self.assertEqual(summary["wrong"][:1], [])
        self.assertEqual(summary["count"], len(SEEDS))

    def test_random_programs_with_option_and_result(self):
        problem = bigfuzz.problem_here()
        if problem:
            self.skipTest(problem)
        summary = bigfuzz.run_seeds(range(150), fuzzgen_options.program, sanitize=True)
        print(f"\nAddressSanitizer fuzz, Option and Result: {summary['count']} programs "
              f"compiled and run, {len(summary['wrong'])} disagreements")
        self.assertEqual(summary["wrong"][:1], [])
        self.assertEqual(summary["count"], 150)


if __name__ == "__main__":
    unittest.main()

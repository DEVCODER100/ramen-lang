"""A long random test of the C backend: many more programs than the normal test run.

    python fuzz_long.py --seeds 20000            seeds 0 to 19999
    python fuzz_long.py --seeds 5000 --start 100000
    python fuzz_long.py --seeds 20000 --kind lists
    python fuzz_long.py --seeds 20000 --kind options
    python fuzz_long.py --seeds 2000 --kind lists --asan     (Linux, needs gcc: slower)

Each seed makes one random program. `--kind numbers` (the default, tests/boxobox/fuzzgen_big.py):
several functions that call each other, recursion with a depth guard, while loops with break
and continue, nested ifs, `-> None` functions. `--kind lists` (tests/boxobox/fuzzgen_lists.py):
strings and lists, shared and frozen. `--kind options` (tests/boxobox/fuzzgen_options.py): Option and
Result, `match`, lists inside them and the other way round. It runs on `ramen run --ir` and as a compiled program (in WSL on Windows, directly
on Linux) and the stdout, stderr and exit code must be equal byte for byte. Seeds are run in
chunks of 2,000. The compiled programs check that they free all their memory; with --asan they
are built by gcc with AddressSanitizer and LeakSanitizer instead. A disagreement prints the seed and both outputs and saves the program as
fuzz_fail_SEED.rmn, and the exit code is 1. Needs zig (and WSL on Windows). The same seeds make
the same programs, so a failure can be repeated with `--start SEED --seeds 1`.
"""

import argparse
import sys
import time

from tests.boxobox import asan, bigfuzz, fuzzgen_big, fuzzgen_lists, fuzzgen_options

CHUNK = 2000
KINDS = {"numbers": fuzzgen_big.program, "lists": fuzzgen_lists.program,
         "options": fuzzgen_options.program}


def main():
    parser = argparse.ArgumentParser(description="long random test of the C backend")
    parser.add_argument("--seeds", type=int, required=True, help="how many programs")
    parser.add_argument("--start", type=int, default=0, help="the first seed (default 0)")
    parser.add_argument("--kind", choices=KINDS, default="numbers", help="what the programs do")
    parser.add_argument("--asan", action="store_true",
                        help="build with gcc's AddressSanitizer and LeakSanitizer")
    arguments = parser.parse_args()
    make = KINDS[arguments.kind]
    problem = bigfuzz.problem_here() or (asan.problem() if arguments.asan else None)
    if problem:
        print(f"cannot run: {problem}", file=sys.stderr)
        return 2
    began = time.time()
    total = {"count": 0, "refused": 0, "wrong": 0, "kinds": {}}
    for first in range(arguments.start, arguments.start + arguments.seeds, CHUNK):
        last = min(first + CHUNK, arguments.start + arguments.seeds)
        summary = bigfuzz.run_seeds(range(first, last), make, sanitize=arguments.asan)
        total["count"] += summary["count"]
        total["refused"] += len(summary["refused"])
        total["wrong"] += len(summary["wrong"])
        for kind, number in summary["kinds"].items():
            total["kinds"][kind] = total["kinds"].get(kind, 0) + number
        for seed, ir, exe in summary["wrong"]:
            print(f"DISAGREEMENT at seed {seed}\n--- ramen run --ir: {ir}\n--- compiled: {exe}")
            with open(f"fuzz_fail_{seed}.rmn", "w", encoding="utf-8") as file:
                file.write(make(seed))
        print(f"seeds {first} to {last - 1}: {summary['count']} run, "
              f"{len(summary['refused'])} refused, {len(summary['wrong'])} disagreements "
              f"({time.time() - began:.0f} s)", flush=True)
    print(f"\nTOTAL: {total['count']} programs run, {total['refused']} refused, "
          f"{total['wrong']} disagreements; what happened: "
          f"{dict(sorted(total['kinds'].items(), key=lambda item: -item[1]))}")
    return 1 if total["wrong"] else 0


if __name__ == "__main__":
    sys.exit(main())

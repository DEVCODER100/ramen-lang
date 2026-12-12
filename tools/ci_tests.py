"""Run the test files as GitHub does, in parts, and say how long each took.

    python tools/ci_tests.py --part 1/2      the first of two parts
    python tools/ci_tests.py --part 1/1      everything
    python tools/ci_tests.py --list 2        which file is in which part, running nothing

Every test file is in exactly one part (tests/test_ci_parts.py checks that), so the parts
together are the whole suite. They are balanced by the seconds in SECONDS; a file that is not
there counts as 2.
"""

import argparse
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# seconds per file, only used to balance the parts (this script prints the real ones)
SECONDS = {
    "posix": {
        "tests.boxobox.test_c_asan": 180, "tests.boxobox.test_c_differential": 100,
        "tests.boxobox.test_c_fuzz_lists": 150, "tests.boxobox.test_c_fuzz_options": 150,
        "tests.boxobox.test_c_fuzz_big": 90, "tests.boxobox.test_c_runtime": 90,
        "tests.boxobox.test_c_backend": 90, "tests.boxobox.test_c_fuzz": 80,
        "tests.boxobox.test_c_memory": 35, "tests.boxobox.test_c_strings_lists": 35,
        "tests.boxobox.test_c_coverage": 15,
    },
    "nt": {
        "tests.boxobox.test_c_differential": 150, "tests.boxobox.test_c_backend": 120,
        "tests.boxobox.test_c_runtime": 90, "tests.boxobox.test_c_strings_lists": 80,
        "tests.boxobox.test_c_memory": 60, "tests.boxobox.test_c_coverage": 30,
    },
}


def test_files(root=ROOT):
    """The test files as module names, the same files `unittest discover -s tests` finds."""
    modules = []
    for folder, _, names in os.walk(os.path.join(root, "tests")):
        if "__init__.py" not in names:
            continue
        for name in names:
            if name.startswith("test_") and name.endswith(".py"):
                path = os.path.relpath(os.path.join(folder, name), root)
                modules.append(path[:-3].replace(os.sep, "."))
    return sorted(modules)


def split(modules, parts, seconds):
    """`parts` lists of modules: the longest first, each into the part with the least so far."""
    chosen, load = [[] for _ in range(parts)], [0] * parts
    for module in sorted(modules, key=lambda m: (-seconds.get(m, 2), m)):
        lightest = load.index(min(load))
        chosen[lightest].append(module)
        load[lightest] += seconds.get(module, 2)
    return [sorted(part) for part in chosen]


def main():
    parser = argparse.ArgumentParser(description="one part of the test files, with timings")
    parser.add_argument("--part", default="1/1", help="which part of how many, as 1/2")
    parser.add_argument("--list", type=int, help="only show the parts")
    arguments = parser.parse_args()
    seconds = SECONDS.get(os.name, {})
    if arguments.list:
        for number, part in enumerate(split(test_files(), arguments.list, seconds), 1):
            print(f"part {number}:", *part, sep="\n  ")
        return 0
    number, parts = (int(n) for n in arguments.part.split("/"))
    if not 1 <= number <= parts:
        parser.error("--part wants 1/2, 2/2, ...")

    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    taken, failed, ran, skipped = [], [], 0, 0
    for module in split(test_files(), parts, seconds)[number - 1]:
        print(f"\n=== {module}", flush=True)
        began = time.time()
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
        result = unittest.TextTestRunner(verbosity=1).run(suite)
        sys.stdout.flush()
        taken.append((time.time() - began, module))
        ran, skipped = ran + result.testsRun, skipped + len(result.skipped)
        if not result.wasSuccessful():
            failed.append(module)

    print(f"\n=== seconds per file (part {number} of {parts})")
    for spent, module in sorted(taken, reverse=True)[:25]:
        print(f"{spent:8.1f}  {module}")
    print(f"=== part {number} of {parts}: {len(taken)} files, {ran} tests, {skipped} skipped, "
          f"{sum(s for s, _ in taken):.0f} s; failed files: {', '.join(failed) or 'none'}")
    return 1 if failed or not ran else 0


if __name__ == "__main__":
    sys.exit(main())

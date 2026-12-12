"""Runs random programs through `ramen run --ir` and the compiled program, and compares
stdout, stderr and the exit code byte for byte (Part 4b item 5). The compiled programs check
their own memory (ctools.CHECK_MEMORY): one that leaks exits with code 70, which is a
disagreement. The programs come from a
generator: tests/fuzzgen_big.py (numbers) or tests/fuzzgen_lists.py (strings and lists).

Used by tests/test_c_fuzz_big.py and tests/test_c_fuzz_lists.py (fixed seeds, part of the
normal test run) and by
fuzz_long.py (as many seeds as you ask for). The programs are compiled 100 to a C file, each
with its own prefix, and one run of tests/wsl_driver.py (in WSL on Windows, directly on Linux)
runs every one of them, exactly like tests/test_c_fuzz.py.
"""

import json
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from boxobox import cbackend
from boxobox import ctools
from tests.boxobox import asan, fuzzgen_big
from tests.helpers import ROOT
from tests.boxobox.test_c_fuzz import BATCH, batch_source


def problem_here():
    """None when this machine can do the run, else why not."""
    if ctools.find_zig() is None:
        return "zig is not installed (winget install -e --id zig.zig)"
    return ctools.wsl_problem()


def label(result):
    """What happened to the program: `ok` or the error text up to the first `(`."""
    parts = result[1].split("RuntimeError: ")
    return parts[1].split("\n")[0].split(" (")[0] if len(parts) > 1 else (
        "ok" if not result[1] else "other: " + result[1][-60:])


WORKERS = max(1, min(8, (os.cpu_count() or 2) - 1))
# One zig build of 100 programs needs about 1 GB, so they run one after the other (H20), except
# on GitHub's runners, which do nothing else and keep building them side by side.
BUILD_JOBS = int(os.environ.get("RAMEN_BUILD_JOBS")
                 or (WORKERS if os.environ.get("GITHUB_ACTIONS") else 1))


def translate_one(job):
    """(seed, path, C text or None): one program, made and translated in a worker process."""
    seed, k, folder, make = job
    path = os.path.join(folder, f"s{seed}.rmn")
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(make(seed))
    try:
        return seed, path, cbackend.c_from_file(path, "linux", prefix=f"p{k}_")
    except (cbackend.NotBuildable, cbackend.Unsupported):
        return seed, path, None


SANITIZED_BATCH = 20  # gcc with its checkers is slow on a big file, so more, smaller files


def compile_batch(job):
    c_path, first_seed, sanitize = job
    if sanitize:
        ok, messages = asan.compile_c(c_path, c_path[:-2])
    else:
        ok, messages = ctools.compile_c(c_path, c_path[:-2], ctools.CHECK_MEMORY, "linux")
    if not ok or messages:
        raise AssertionError(f"the C of the batch that starts at seed {first_seed} did not "
                             f"compile cleanly:\n{messages}")


def drive(chunk):
    """Run a list of jobs with tests/wsl_driver.py; the results, in the same order."""
    out, err, code = ctools.run_in_wsl(["python3", "tests/boxobox/wsl_driver.py"], ROOT,
                                       json.dumps(chunk).encode(), timeout=3000)
    if (err, code) != (b"", 0):
        raise AssertionError(err.decode("utf-8", "replace")[-2000:])
    return json.loads(out)


def run_seeds(seeds, make=fuzzgen_big.program, sanitize=False):
    """Run every seed of the generator `make` (seed -> program text). Returns {"count", "refused": [seeds], "wrong": [(seed, ir, exe)],
    "kinds": {what happened: how many}, "lines": printed lines}. A program the checker or the C
    backend refuses is counted in `refused`. The work is spread over several processes. With
    `sanitize` the programs are built with gcc's AddressSanitizer instead (tests/asan.py), and
    those that end well are also checked for leaks."""
    size = SANITIZED_BATCH if sanitize else BATCH
    seeds = list(seeds)
    with tempfile.TemporaryDirectory() as folder:
        ctools.copy_runtime(folder)
        with ProcessPoolExecutor(WORKERS) as pool:
            jobs = [(seed, k, folder, make) for k, seed in enumerate(seeds)]
            made = list(pool.map(translate_one, jobs, chunksize=20))
        kept = [(k, seed, path, text) for k, (seed, path, text) in enumerate(made) if text]
        refused = [seed for seed, _, text in made if text is None]
        batches = [kept[i:i + size] for i in range(0, len(kept), size)]
        c_files = []
        for number, batch in enumerate(batches):
            c_path = os.path.join(folder, f"batch{number}.c")
            with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                file.write(batch_source([(k, text) for k, _, _, text in batch]))
            c_files.append((c_path, batch[0][1], sanitize))
        with ThreadPoolExecutor(BUILD_JOBS) as pool:
            list(pool.map(compile_batch, c_files))
        jobs = [[{"ir": ctools.wsl_path(path), "exe": [ctools.wsl_path(c_path[:-2]), str(k)],
                  "sanitized": sanitize}
                 for k, _, path, _ in batch] for batch, (c_path, *_) in zip(batches, c_files)]
        with ThreadPoolExecutor(WORKERS) as pool:
            answers = list(pool.map(drive, jobs))
    summary = {"count": len(kept), "refused": refused, "wrong": [], "kinds": {}, "lines": 0}
    for batch, results in zip(batches, answers):
        for (k, seed, _, _), result in zip(batch, results):
            if result["exe"] != result["ir"]:
                summary["wrong"].append((seed, result["ir"], result["exe"]))
            kind = label(result["ir"])
            summary["kinds"][kind] = summary["kinds"].get(kind, 0) + 1
            summary["lines"] += result["ir"][0].count("\n")
    return summary

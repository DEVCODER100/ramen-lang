"""Run the tests and the long random runs in small chunks, one at a time, under a memory limit.

    python tools/run_chunked.py tests                        one chunk per test file
    python tools/run_chunked.py tests --only test_frozen     only the files whose name has this
    python tools/run_chunked.py random --root ../BOXoBOX --seeds 2000 --kind lists [--start N] [--asan]
    python tools/run_chunked.py compare                      compare.py
    ... --fresh            forget earlier results and run again
    ... --root DIR         another project with the same layout (BOXoBOX)

Every chunk is its own Python process, so its memory is returned when it exits. Every chunk runs
in its own systemd scope with a hard limit (default 4 GB, no swap): if it needs more, the kernel
kills a process inside the scope only, not this program and not the app it was started from. A
chunk in which anything was killed for memory FAILS, whatever its tests said. Only one chunk
runs at a time on this computer (a lock file). Results go to .chunk_results/; on restart,
chunks already finished FOR THE SAME CODE are not run again. Nothing but short lines is printed;
the full output of a chunk is in .chunk_results/<chunk>.log.

Linux only. Without systemd it falls back to `ulimit -v`, which limits each process by itself.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.abspath(__file__)
RESULTS = ".chunk_results"
SEEDS_PER_CHUNK = 200  # two builds of 100 programs: about 1 GB with one zig at a time
OUT_OF_MEMORY = "OUT OF MEMORY: a process in this chunk was killed at the {limit} limit"


def gigabytes(limit):
    return int(limit.rstrip("Gg")) * 1024 ** 3


# ----- inside a chunk (these run in the child processes) -----

def run_tests(module, report):
    """One test file, in this process; the counts go to the file `report`."""
    import unittest
    sys.path.insert(0, os.getcwd())
    suite = unittest.defaultTestLoader.loadTestsFromName(module)
    result = unittest.TextTestRunner(stream=sys.stderr, verbosity=1).run(suite)
    failed = len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses)
    skipped = len(result.skipped)
    text = "".join(f"{test}\n{trace}\n" for test, trace in result.failures + result.errors)
    with open(report, "w", encoding="utf-8") as file:
        json.dump({"passed": result.testsRun - failed - skipped, "failed": failed,
                   "skipped": skipped, "failure": text[-4000:]}, file)
    return 0 if result.wasSuccessful() else 1


def measure(report, command):
    """Run `command` and write what the whole memory group used to the file `report`."""
    code = subprocess.run(command).returncode
    with open("/proc/self/cgroup", encoding="ascii") as file:
        group = "/sys/fs/cgroup" + file.read().strip().split(":", 2)[2]
    facts = {"code": code, "peak": 0, "oom": 0}
    try:
        with open(os.path.join(group, "memory.peak"), encoding="ascii") as file:
            facts["peak"] = int(file.read())
        with open(os.path.join(group, "memory.events"), encoding="ascii") as file:
            facts["oom"] = int(dict(line.split() for line in file)["oom_kill"])
    except (OSError, KeyError, ValueError):
        pass
    with open(report, "w", encoding="utf-8") as file:
        json.dump(facts, file)
    return 0


# ----- the runner -----

def systemd_works(limit):
    if not shutil.which("systemd-run"):
        return False
    return subprocess.run(scope("ramen-chunk-probe-%d" % os.getpid(), limit) + ["true"],
                          capture_output=True).returncode == 0


def scope(unit, limit):
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}",
            "-p", f"MemoryMax={limit}", "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue",
            "--"]


def run_limited(command, root, log, limit, use_systemd, timeout, number):
    """Run one chunk; returns (exit code, peak bytes, killed for memory, timed out)."""
    unit = f"ramen-chunk-{os.getpid()}-{number}"
    facts_path = log + ".facts"
    if use_systemd:
        full = scope(unit, limit) + [sys.executable, HERE, "--measure", facts_path] + command
    else:
        kilobytes = gigabytes(limit) // 1024
        full = ["bash", "-c", f'ulimit -v {kilobytes}; exec "$@"', "bash"] + command
    timed_out = False
    with open(log, "wb") as output:
        child = subprocess.Popen(full, cwd=root, stdout=output, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            child.wait(timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as stopped:
            if use_systemd:
                subprocess.run(["systemctl", "--user", "kill", "--signal=KILL", unit + ".scope"],
                               capture_output=True)
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            if isinstance(stopped, KeyboardInterrupt):
                raise
            timed_out = True
    code, peak, oom = child.returncode, 0, False
    if use_systemd and os.path.exists(facts_path):
        with open(facts_path, encoding="utf-8") as file:
            facts = json.load(file)
        os.remove(facts_path)
        code, peak, oom = facts["code"], facts["peak"], facts["oom"] > 0
    elif use_systemd:  # the measuring process itself did not finish
        oom = not timed_out and code in (-9, 137)
    else:
        peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
        with open(log, "rb") as file:
            file.seek(max(0, os.path.getsize(log) - 20000))
            oom = code != 0 and (code in (-9, 137) or b"MemoryError" in file.read())
    return code, peak, oom, timed_out


def tail(path, lines=25, limit=2500):
    with open(path, "rb") as file:
        file.seek(max(0, os.path.getsize(path) - limit))
        return "\n".join(file.read().decode("utf-8", "replace").splitlines()[-lines:])


def code_state(root):
    """A short name for the code as it is now: the commit and every uncommitted change."""
    digest = hashlib.sha256()
    for arguments in (["rev-parse", "HEAD"], ["diff", "HEAD"]):
        digest.update(subprocess.run(["git"] + arguments, cwd=root, capture_output=True).stdout)
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=root,
                         capture_output=True).stdout
    for name in filter(None, new.split(b"\0")):
        path = os.path.join(os.fsencode(root), name)
        if os.path.isfile(path) and not name.startswith(RESULTS.encode()):
            with open(path, "rb") as file:
                digest.update(name + file.read())
    return digest.hexdigest()[:16]


def test_chunks(root, python, folder, only):
    modules = []
    for base, _, names in os.walk(os.path.join(root, folder)):
        for name in names:
            if name.startswith("test_") and name.endswith(".py"):
                path = os.path.relpath(os.path.join(base, name), root)
                modules.append(path[:-3].replace(os.sep, "."))
    chosen = sorted(m for m in modules if only is None or only in m)
    return [(m, [python, HERE, "--run-tests", m]) for m in chosen]


def random_chunks(python, arguments):
    if not os.path.isfile(os.path.join(arguments.root, "fuzz_long.py")):
        sys.exit("random: there is no fuzz_long.py here. The random programs test the compiler: "
                 "add --root path/to/BOXoBOX")
    chunks = []
    end = arguments.start + arguments.seeds
    for first in range(arguments.start, end, arguments.chunk):
        count = min(arguments.chunk, end - first)
        command = [python, "fuzz_long.py", "--seeds", str(count), "--start", str(first),
                   "--kind", arguments.kind] + (["--asan"] if arguments.asan else [])
        name = f"random-{arguments.kind}{'-asan' if arguments.asan else ''}-{first}-{count}"
        chunks.append((name, command))
    return chunks


def read_counts(name, log, report, code):
    """What passed, failed and was skipped in a chunk that has ended."""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "failure": ""}
    if name.startswith("random-"):
        found = re.search(rb"TOTAL: (\d+) programs run, (\d+) refused, (\d+) disagreements",
                          open(log, "rb").read())
        if found:
            run, refused, wrong = map(int, found.groups())
            counts.update(passed=run - wrong, failed=wrong, skipped=refused)
    elif name == "compare":
        lines = open(log, "rb").read().splitlines()
        counts["passed"] = sum(1 for line in lines if line.startswith(b"same"))
    elif os.path.exists(report):
        with open(report, encoding="utf-8") as file:
            counts.update(json.load(file))
        os.remove(report)
    nothing = not (counts["passed"] or counts["failed"] or counts["skipped"])
    if (code != 0 or nothing) and not counts["failed"]:
        counts["failed"] = 1
        counts["failure"] = f"exit code {code}; the end of its output:\n{tail(log)}"
    elif counts["failed"] and not counts["failure"]:
        counts["failure"] = tail(log)
    return counts


def main():
    if sys.argv[1:2] == ["--run-tests"]:
        return run_tests(sys.argv[2], os.environ["CHUNK_REPORT"])
    if sys.argv[1:2] == ["--measure"]:
        return measure(sys.argv[2], sys.argv[3:])

    parser = argparse.ArgumentParser(description="tests in small chunks under a memory limit")
    parser.add_argument("job", choices=["tests", "random", "compare"])
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(HERE)))
    parser.add_argument("--tests", help="the folder with the tests (default: boxtests or tests)")
    parser.add_argument("--only", help="only test files whose module name has this text")
    parser.add_argument("--seeds", type=int, help="random: how many programs")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--kind", choices=["numbers", "lists", "options"], default="numbers")
    parser.add_argument("--asan", action="store_true")
    parser.add_argument("--chunk", type=int, default=SEEDS_PER_CHUNK, help="seeds per chunk")
    parser.add_argument("--memory", default="4G", help="the hard limit of one chunk, in GB")
    parser.add_argument("--timeout", type=int, default=3600, help="seconds for one chunk")
    parser.add_argument("--fresh", action="store_true", help="forget earlier results")
    arguments = parser.parse_args()

    root = os.path.abspath(arguments.root)
    python = os.path.join(root, ".venv", "bin", "python")
    python = python if os.path.exists(python) else sys.executable
    if not shutil.which("zig"):  # without it many tests are skipped without a word
        os.environ["PATH"] = os.path.expanduser("~/.local/bin") + os.pathsep + os.environ["PATH"]
    if not shutil.which("zig"):
        print("WARNING: zig is not on the PATH; tests that build programs will be skipped")

    if arguments.job == "tests":
        folder = arguments.tests or (
            "boxtests" if os.path.isdir(os.path.join(root, "boxtests")) else "tests")
        chunks = test_chunks(root, python, folder, arguments.only)
    elif arguments.job == "random":
        if not arguments.seeds:
            parser.error("random needs --seeds")
        chunks = random_chunks(python, arguments)
    else:
        chunks = [("compare", [python, "compare.py"])]

    results = os.path.join(root, RESULTS)
    if arguments.fresh:
        shutil.rmtree(results, ignore_errors=True)
    os.makedirs(results, exist_ok=True)

    lock_path = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(),
                             "ramen-run_chunked.lock")
    lock = open(lock_path, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another run_chunked.py is running; chunks are never run in parallel")
        return 2

    use_systemd = systemd_works(arguments.memory)
    if not use_systemd:
        print("systemd-run does not work here: falling back to `ulimit -v` for each process")
    state = code_state(root)
    done, skipped_before = [], 0
    for number, (name, command) in enumerate(chunks, 1):
        saved = os.path.join(results, name + ".json")
        if os.path.exists(saved):
            with open(saved, encoding="utf-8") as file:
                old = json.load(file)
            if old["state"] == state and old["limit"] == arguments.memory:
                done.append(old)
                skipped_before += 1
                continue
        log, report = os.path.join(results, name + ".log"), os.path.join(results, name + ".report")
        os.environ["CHUNK_REPORT"] = report
        began = time.time()
        code, peak, oom, timed_out = run_limited(command, root, log, arguments.memory,
                                                 use_systemd, arguments.timeout, number)
        record = read_counts(name, log, report, code)
        if oom or timed_out:
            why = OUT_OF_MEMORY.format(limit=arguments.memory) if oom else (
                f"TIMED OUT after {arguments.timeout} s")
            record["failed"] = max(1, record["failed"])
            record["failure"] = why + "\n" + tail(log)
        record.update(chunk=name, state=state, limit=arguments.memory, peak=peak // 1024 ** 2,
                      seconds=round(time.time() - began, 1))
        with open(saved, "w", encoding="utf-8") as file:
            json.dump(record, file, indent=1)
        done.append(record)
        print(f"[{number}/{len(chunks)}] {name}: {'FAIL' if record['failed'] else 'ok'}, "
              f"{record['passed']} passed, {record['failed']} failed, {record['skipped']} "
              f"skipped, {record['peak']} MB, {record['seconds']:.0f} s", flush=True)

    if not done:
        print("no chunks matched")
        return 2
    total = {key: sum(r[key] for r in done) for key in ("passed", "failed", "skipped", "seconds")}
    print(f"\nTOTAL: {len(done)} chunks ({skipped_before} already done), {total['passed']} passed, "
          f"{total['failed']} failed, {total['skipped']} skipped, {total['seconds']:.0f} s")
    slowest = sorted(done, key=lambda r: -r["seconds"])[:3]
    print("slowest: " + ", ".join(f"{r['chunk']} {r['seconds']:.0f} s" for r in slowest))
    heaviest = max(done, key=lambda r: r["peak"])
    print(f"highest peak memory: {heaviest['peak']} MB ({heaviest['chunk']})")
    failures = [r for r in done if r["failed"]]
    for record in failures[:5]:
        print(f"\nFAILED {record['chunk']} (full output: {RESULTS}/{record['chunk']}.log)")
        print(record["failure"][-1500:])
    if len(failures) > 5:
        print(f"\n... and {len(failures) - 5} more failed chunks in {RESULTS}/")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

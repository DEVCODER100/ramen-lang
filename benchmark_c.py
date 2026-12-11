"""Speed of the C backend against the three Python engines (STEP4A_REPORT.md, speed table).

    python benchmark_c.py          (needs zig; on Windows also WSL with python3)

Three programs: fib(30), a 10-million-round while loop, and counting the primes below 200,000.
The tree walker, the VM and the IR interpreter run on this system (`python ramen.py run ...`,
one run each: they are slow). The compiled program is the Linux build (`ramen build --target
linux`), best of 20: directly on Linux, and on Windows timed INSIDE WSL, because starting wsl.exe
alone costs about 0.1 s, more than the programs themselves. Also: the benchmark-only builds (--bench-no-overflow,
--bench-no-positions) and how long `ramen build` takes. Every engine must print the same.
"""

import os
import subprocess
import sys
import tempfile
import time

import ctools

PROGRAMS = {
    "fib30": """fn fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

fn main() -> None:
    print(fib(30))

main()
""",
    "loop10m": """fn main() -> None:
    let mut total = 0
    let mut i = 0
    while i < 10000000:
        total = total + i % 7
        i = i + 1
    print(total)

main()
""",
    "primes": """fn is_prime(n: int) -> bool:
    if n < 2:
        return False
    let mut d = 2
    while d * d <= n:
        if n % d == 0:
            return False
        d = d + 1
    return True

fn main() -> None:
    let mut count = 0
    for n in range(200000):
        if is_prime(n):
            count = count + 1
    print(count)

main()
""",
}

BUILDS = {"checked": [], "no overflow checks": ["--bench-no-overflow"],
          "no positions": ["--bench-no-positions"]}

# runs where the Linux programs run: best of 20 for each compiled program, and an empty program for comparison
INNER = """import subprocess, sys, time
def best(command):
    times = []
    for _ in range(20):
        start = time.perf_counter()
        subprocess.run(command, stdout=subprocess.DEVNULL)
        times.append(time.perf_counter() - start)
    return min(times)
print("start", best(["/bin/true"]))
for name in sys.argv[1:]:
    print(name, best(["./" + name]))
"""


def timed(command, cwd=None):
    start = time.perf_counter()
    done = subprocess.run(command, capture_output=True, cwd=cwd)
    return time.perf_counter() - start, done.stdout.decode().strip()


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ramen = [sys.executable, os.path.join(here, "ramen.py")]
    # WSL can keep the folder open for a moment after the last run: do not fail on clean-up
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        rows, builds, outputs = {}, {}, {}
        for name, source in PROGRAMS.items():
            path = os.path.join(folder, name + ".rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write(source)
            for engine, flag in (("tree walker", "--tree"), ("VM", "--vm"),
                                 ("IR interpreter", "--ir")):
                seconds, out = timed(ramen + ["run", flag, path])
                rows[name, engine] = seconds
                outputs.setdefault(name, set()).add(out)
                print(f"{name:8} {engine:15} {seconds:7.2f} s   {out}", flush=True)
            for label, flags in BUILDS.items():
                exe = f"{name}_{label.replace(' ', '_')}"
                seconds, _ = timed(ramen + ["build", path, "--target", "linux", "-o",
                                            os.path.join(folder, exe), *flags])
                builds[name, label] = seconds
                outputs[name].add(ctools.run_in_wsl(["./" + exe], folder)[0].decode().strip())
            seconds, _ = timed(ramen + ["build", path, "--target", "windows", "-o",
                                        os.path.join(folder, name + ".exe")])
            builds[name, "windows"] = seconds
        with open(os.path.join(folder, "inner.py"), "w", encoding="utf-8") as file:
            file.write(INNER)
        exes = [f"{n}_{label.replace(' ', '_')}" for n in PROGRAMS for label in BUILDS]
        out, err, _ = ctools.run_in_wsl(["python3", "inner.py", *exes], folder)
        compiled = dict(line.split() for line in out.decode().split("\n") if line.strip())

    where = " in WSL" if ctools.ON_WINDOWS else ""
    print(f"\nStarting an empty Linux program (/bin/true){where}: "
          f"{float(compiled['start']) * 1000:.2f} ms\n")
    print("| Program | Tree walker | VM | IR interpreter | Compiled | IR / compiled | "
          "Compiled, no overflow checks | Compiled, no positions |")
    print("|---|---|---|---|---|---|---|---|")
    for name in PROGRAMS:
        c = {label: float(compiled[f"{name}_{label.replace(' ', '_')}"]) for label in BUILDS}
        print(f"| {name} | {rows[name, 'tree walker']:.2f} s | {rows[name, 'VM']:.2f} s | "
              f"{rows[name, 'IR interpreter']:.2f} s | {c['checked'] * 1000:.1f} ms | "
              f"{rows[name, 'IR interpreter'] / c['checked']:.0f}x | "
              f"{c['no overflow checks'] * 1000:.1f} ms | {c['no positions'] * 1000:.1f} ms |")
    print("\n| Program | ramen build --target linux | ramen build --target windows |")
    print("|---|---|---|")
    for name in PROGRAMS:
        print(f"| {name} | {builds[name, 'checked']:.2f} s | {builds[name, 'windows']:.2f} s |")
    for name, seen in outputs.items():
        print(f"{name}: every engine printed {'the same' if len(seen) == 1 else seen}")


if __name__ == "__main__":
    main()

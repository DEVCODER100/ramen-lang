"""Speed of the C backend against the three Python engines (STEP4A_REPORT.md, speed table).

    python benchmark_c.py          (needs zig; on Windows also WSL with python3)
    python benchmark_c.py --against ../ramen-0.7.0      (Linux only; STAGE6_REPORT.md)

With --against, only compiled programs: this checkout against another one (an older version),
the best of 30 runs each, turn about, with the most memory each process used.

Numbers: fib(30), a 10-million-round while loop, and counting the primes below 200,000.
Lists and strings (STAGE5_REPORT.md): a sieve over a list of a million bools, an insertion sort of
2,000 ints, reading a string with accented letters one character at a time, and 20,000 `+=` on
one string.
The tree walker, the VM and the IR interpreter run on this system (`python ramen.py run ...`,
one run each: they are slow). The compiled program is the Linux build (`ramen build --target
linux`), best of 20: directly on Linux, and on Windows timed INSIDE WSL, because starting wsl.exe
alone costs about 0.1 s, more than the programs themselves. Also: the benchmark-only builds (--bench-no-overflow,
--bench-no-positions, --bench-no-frozen), how long `ramen build` takes, and how much memory the
compiled program took. Every engine must print the same.

Three more programs are about memory (Stage 6): reading a list of lists (`grid`), sorting a
list of strings (`words`), and making a million short-lived lists (`churn`). Three more are about
Option and Result (Stage 7): `options`, `option_str` and `results`.
"""

import os
import subprocess
import sys
import tempfile
import time

from boxobox import ctools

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
    "sieve": """fn main() -> None:
    let mut prime: list[bool] = []
    for i in range(1000000):
        prime.append(i >= 2)
    let mut i = 2
    let mut j = 0
    while i * i < 1000000:
        if prime[i]:
            j = i * i
            while j < 1000000:
                prime[j] = False
                j += i
        i += 1
    let mut count = 0
    for p in prime:
        if p:
            count += 1
    print(count)

main()
""",
    "sort": """fn main() -> None:
    let mut xs: list[int] = []
    let mut seed = 1
    for i in range(2000):
        seed = (seed * 1103515245 + 12345) % 2147483648
        xs.append(seed % 10000)
    let mut j = 0
    let mut value = 0
    for i in range(1, len(xs)):
        value = xs[i]
        j = i - 1
        while j >= 0 and xs[j] > value:
            xs[j + 1] = xs[j]
            j -= 1
        xs[j + 1] = value
    print(xs[0], xs[1000], xs[-1])

main()
""",
    "letters": """fn main() -> None:
    let mut text = ""
    for i in range(200):
        text += "héllo wörld, "
    let mut count = 0
    for turn in range(200):
        for i in range(len(text)):
            if text[i] == "l" or text[i] == "ö":
                count += 1
    print(len(text), count)

main()
""",
    "concat": """fn main() -> None:
    let mut s = ""
    for i in range(20000):
        s += "a"
    print(len(s))

main()
""",
    "grid": """fn main() -> None:
    let mut grid: list[list[int]] = []
    for i in range(300):
        let mut row: list[int] = []
        for j in range(300):
            row.append(i + j)
        grid.append(row)
    let mut total = 0
    for turn in range(100):
        for i in range(300):
            for j in range(300):
                total = (total + grid[i][j]) % 1000003
    print(total)

main()
""",
    "words": """fn main() -> None:
    let mut words: list[str] = []
    let mut seed = 1
    for i in range(3000):
        seed = (seed * 1103515245 + 12345) % 2147483648
        words.append("w" + str(seed % 10000))
    let mut j = 0
    let mut value = ""
    for i in range(1, len(words)):
        value = words[i]
        j = i - 1
        while j >= 0 and words[j] > value:
            words[j + 1] = words[j]
            j -= 1
        words[j + 1] = value
    print(words[0], words[1500], words[-1])

main()
""",
    "options": """fn half(n: int) -> Option[int]:
    if n % 2 == 0:
        return Some(n // 2)
    return None

fn main() -> None:
    let mut total = 0
    for turn in range(3):
        for i in range(1000000):
            match half(i):
                case Some(v):
                    total += v % 7
                case None:
                    total += 1
    print(total)

main()
""",
    "option_str": """fn pick(words: list[str], i: int) -> Option[str]:
    if i % 3 == 0:
        return None
    return Some(words[i % len(words)])

fn main() -> None:
    let words = ["ramen", "udon", "soba", "pho"]
    let mut total = 0
    for i in range(1000000):
        match pick(words, i):
            case Some(w):
                total += len(w)
            case None:
                total += 1
    print(total)

main()
""",
    "results": """fn safe_div(a: int, b: int) -> Result[int, str]:
    if b == 0:
        return Err("zero")
    return Ok(a // b)

fn main() -> None:
    let mut total = 0
    for turn in range(2):
        for i in range(1000000):
            match safe_div(i, i % 5):
                case Ok(v):
                    total += v % 11
                case Err(e):
                    total += len(e)
    print(total)

main()
""",
    "churn": """fn main() -> None:
    let mut total = 0
    for i in range(1000000):
        let row = [i, i + 1, i + 2]
        total += row[1] % 7
    print(total)

main()
""",
}

BUILDS = {"checked": [], "no overflow checks": ["--bench-no-overflow"],
          "no positions": ["--bench-no-positions"], "no frozen checks": ["--bench-no-frozen"]}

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


def most_memory(program):
    """Run a program; the most memory its process had at one time, in MB (Linux)."""
    child = os.fork()
    if child == 0:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        os.execv(program, [program])
    _, _, usage = os.wait4(child, 0)
    return usage.ru_maxrss / 1024


def against(other):
    """The compiled programs of the checkout in `other` against those of this one."""
    here = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as folder:
        print("| Program | Before | Now | Time | Memory before | Memory now |")
        print("|---|---|---|---|---|---|")
        for name, source in PROGRAMS.items():
            path = os.path.join(folder, name + ".rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write(source)
            programs = []
            for number, root in enumerate((os.path.abspath(other), here)):
                programs.append(os.path.join(folder, f"{name}_{number}"))
                built = subprocess.run([sys.executable, os.path.join(root, "ramen.py"), "build",
                                        path, "--target", "linux", "-o", programs[-1]],
                                       capture_output=True)
                if built.returncode != 0 and number == 0:  # the older version cannot build it
                    programs[-1] = None
                else:
                    built.check_returncode()
            best, outputs = [float("inf")] * 2, set()
            for _ in range(30):
                for number, program in enumerate(programs):
                    if program:
                        seconds, out = timed([program])
                        best[number] = min(best[number], seconds)
                        outputs.add(out)
            if programs[0] is None:
                print(f"| {name} | cannot build | {best[1] * 1000:.1f} ms | | | "
                      f"{most_memory(programs[1]):.0f} MB |", flush=True)
                continue
            before, now = (most_memory(program) for program in programs)
            same = "" if len(outputs) == 1 else f" DIFFERENT OUTPUT {outputs}"
            print(f"| {name} | {best[0] * 1000:.1f} ms | {best[1] * 1000:.1f} ms | "
                  f"{(best[1] / best[0] - 1) * 100:+.0f}% | {before:.0f} MB | {now:.0f} MB |{same}",
                  flush=True)


def main():
    if sys.argv[1:2] == ["--against"]:
        against(sys.argv[2])
        return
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
        memory = {}
        for name in PROGRAMS:
            _, report, _ = ctools.run_in_wsl(["env", "RAMEN_MEMORY_REPORT=1", f"./{name}_checked"],
                                             folder)
            memory[name] = report.decode().strip().replace("ramen memory: ", "")

    where = " in WSL" if ctools.ON_WINDOWS else ""
    print(f"\nStarting an empty Linux program (/bin/true){where}: "
          f"{float(compiled['start']) * 1000:.2f} ms\n")
    print("| Program | Tree walker | VM | IR interpreter | Compiled | IR / compiled | "
          "Compiled, no overflow checks | Compiled, no positions | Compiled, no frozen checks |")
    print("|---|---|---|---|---|---|---|---|---|")
    for name in PROGRAMS:
        c = {label: float(compiled[f"{name}_{label.replace(' ', '_')}"]) for label in BUILDS}
        print(f"| {name} | {rows[name, 'tree walker']:.2f} s | {rows[name, 'VM']:.2f} s | "
              f"{rows[name, 'IR interpreter']:.2f} s | {c['checked'] * 1000:.1f} ms | "
              f"{rows[name, 'IR interpreter'] / c['checked']:.0f}x | "
              f"{c['no overflow checks'] * 1000:.1f} ms | {c['no positions'] * 1000:.1f} ms | "
              f"{c['no frozen checks'] * 1000:.1f} ms |")
    print("\n| Program | Memory the compiled program took |")
    print("|---|---|")
    for name in PROGRAMS:
        print(f"| {name} | {memory[name]} |")
    print("\n| Program | ramen build --target linux | ramen build --target windows |")
    print("|---|---|---|")
    for name in PROGRAMS:
        print(f"| {name} | {builds[name, 'checked']:.2f} s | {builds[name, 'windows']:.2f} s |")
    for name, seen in outputs.items():
        print(f"{name}: every engine printed {'the same' if len(seen) == 1 else seen}")


if __name__ == "__main__":
    main()

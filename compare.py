"""Check that the interpreter and the VM give the same output, then time them."""

import contextlib
import glob
import io
import sys
import time

import vm
from checker import check
from interpreter import run
from lexer import lex
from parser import parse
from ramen import run_file

# Programs that do a lot of work, for timing
BENCHMARKS = {
    "loop": """let mut total = 0
for i in range(200000):
    if i > 10:
        total = total + i * 2
print(total)
""",
    "calls": """fn count(n: int, stop: int) -> int:
    if n >= stop:
        return 0
    return n + count(n + 1, stop)

let mut result = 0
for i in range(2000):
    result = count(0, 50)
print(result)
""",
}


def output_of(path, mode):
    """Everything one run prints, plus the error if there was one."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        problem = run_file(path, "run", mode)
    return out.getvalue(), problem


def best_time(runner, tree, repeats=5):
    """The fastest of a few runs: the least disturbed by other programs."""
    times = []
    for _ in range(repeats):
        with contextlib.redirect_stdout(io.StringIO()):
            start = time.perf_counter()
            runner(tree, "bench.rmn")
            times.append(time.perf_counter() - start)
    return min(times)


def native_times():
    """Native time INCLUDES compiling, which the other two numbers don't need."""
    try:
        import native
    except ImportError:
        return print("(llvmlite not installed: native mode not timed)")
    for name, source in BENCHMARKS.items():
        tree = parse(lex(source))
        seconds = best_time(lambda t, path: native.run(t, source), tree)
        print(f"{name:6} native, including compiling {seconds:.3f}")


def main():
    sys.setrecursionlimit(10000)
    different = 0
    for path in sorted(glob.glob("*.rmn") + glob.glob("examples/*.rmn")):
        same = output_of(path, "interpreter") == output_of(path, "vm")
        different += not same
        print("same     " if same else "DIFFERENT", path)

    print("\nSeconds (lower is faster):")
    for name, source in BENCHMARKS.items():
        tree = parse(lex(source))
        check(tree)
        old, new = best_time(run, tree), best_time(vm.run, tree)
        print(f"{name:6} interpreter {old:.3f}   vm {new:.3f}   "
              f"interpreter/vm = {old / new:.2f}")

    native_times()

    if different:
        sys.exit(f"{different} file(s) behaved differently")


if __name__ == "__main__":
    main()

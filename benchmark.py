"""Time the tree-walking interpreter against the bytecode VM.

    python benchmark.py            the real thing (fib(30) takes a minute or two)
    python benchmark.py --quick    small sizes, a few seconds

It prints a table. Both engines must print the same answer, or it stops.
"""

import contextlib
import io
import sys
import time

import vm
from checker import check
from interpreter import run
from lexer import lex
from parser import parse

PROGRAMS = {
    "fib({n})": ("""fn fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

print(fib({n}))
""", 30, 18),
    "loop of {n} additions": ("""let mut total = 0
for i in range({n}):
    total = total + i * 2
print(total)
""", 1_000_000, 50_000),
    "while loop, {n} rounds": ("""let mut i = 0
let mut total = 0
while i < {n}:
    if i % 3 == 0:
        total += i
    i += 1
print(total)
""", 300_000, 30_000),
    "build a list of {n}": ("""let mut items = []
for i in range({n}):
    items.append(i * i)
print(len(items), items[-1])
""", 200_000, 20_000),
}


def timed(runner, tree):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        start = time.perf_counter()
        runner(tree, "bench.rmn")
        seconds = time.perf_counter() - start
    return seconds, out.getvalue().strip()


def main():
    sys.setrecursionlimit(10000)
    quick = "--quick" in sys.argv
    rows = []
    for title, (template, big, small) in PROGRAMS.items():
        n = small if quick else big
        tree = parse(lex(template.replace("{n}", str(n))))
        check(tree)
        slow, answer_tree = timed(run, tree)
        fast, answer_vm = timed(vm.run, tree)
        if answer_tree != answer_vm:
            sys.exit(f"{title}: the engines disagree: {answer_tree!r} vs {answer_vm!r}")
        rows.append((title.replace("{n}", f"{n:,}"), slow, fast))

    width = max(len(row[0]) for row in rows)
    print(f"{'program':{width}} | tree walker | bytecode VM | speedup")
    print(f"{'-' * width}-|-------------|-------------|--------")
    for title, slow, fast in rows:
        print(f"{title:{width}} | {slow:9.2f} s | {fast:9.2f} s | {slow / fast:5.2f}x")


if __name__ == "__main__":
    main()

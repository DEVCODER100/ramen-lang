"""Time the type checker (not the run). Standalone; later parts compare against it.

    python benchmark_checker.py            the checker alone
    python benchmark_checker.py --record   the checker also filling in a typed tree

It parses every .rmn file in examples/ and programs/ once, then times check() on all of
them, plus one big generated annotated program. It prints the best of 5 rounds, in seconds.
"""

import glob
import os
import sys
import time

sys.setrecursionlimit(10000)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from checker import RamenTypeError, check  # noqa: E402
from lexer import lex  # noqa: E402
from parser import parse  # noqa: E402
from typedtree import TypedTree  # noqa: E402

ROUNDS = 5
REPEAT = 20  # check each program this many times per round


def generated(count):
    """One annotated function repeated `count` times, so strict code is checked a lot."""
    body = """fn f{n}(xs: list[int], k: int) -> int:
    let mut total: int = 0
    for x in xs:
        if x > k and x % 2 == 0:
            total = total + x * 2 - 1
        else:
            total += len(xs) + k
    let ys: list[int] = [x + 1 for x in xs]
    ys.append(total)
    return total + ys[0]
"""
    return "".join(body.format(n=n) for n in range(count))


def load():
    trees = {}
    files = sorted(glob.glob(os.path.join(HERE, "examples", "**", "*.rmn"), recursive=True)
                   + glob.glob(os.path.join(HERE, "programs", "**", "*.rmn"), recursive=True))
    for path in files:
        with open(path, encoding="utf-8-sig") as file:
            code = file.read()
        try:
            trees[os.path.relpath(path, HERE)] = parse(lex(code))
        except SyntaxError:
            pass  # examples/broken
    trees["<generated: 300 annotated functions>"] = parse(lex(generated(300)))
    return trees


def check_everything(trees, record):
    for tree in trees.values():
        for _ in range(REPEAT):
            try:
                check(tree, typed=TypedTree() if record else None)
            except RamenTypeError:
                pass  # some examples are made to fail; the work done is still the work


def main():
    record = "--record" in sys.argv
    trees = load()
    best = None
    for _ in range(ROUNDS):
        start = time.perf_counter()
        check_everything(trees, record)
        took = time.perf_counter() - start
        best = took if best is None else min(best, took)
    print(f"checked {len(trees)} programs x {REPEAT}, best of {ROUNDS} rounds")
    print("recording types: " + ("yes" if record else "no"))
    print(f"checker time: {best:.3f} seconds")


if __name__ == "__main__":
    main()

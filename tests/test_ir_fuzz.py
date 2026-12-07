"""Random expressions on the tree walker, the VM and the IR interpreter: a fixed seed, so the
same programs every time. Any difference in output or error is a bug in one of the engines."""

import random
import unittest

from tests import fuzzgen
from tests.engines import run_all
from tests.helpers import ProgramHelpers

BIG = [0, 1, 2, 3, 7, -1, -2, -3, 100, 4611686018427387904, 9223372036854775807,
       -9223372036854775807, 3037000499]
SMALL_FLOATS = ["0.0", "-0.0", "1.0", "2.5", "-0.5", "3.0", "1000000000000.0", "0.1"]


def int_expr(rng, depth, names):
    if depth == 0 or rng.random() < 0.25:
        return rng.choice(names) if rng.random() < 0.5 else str(rng.choice(BIG))
    kind = rng.random()
    a, b = int_expr(rng, depth - 1, names), int_expr(rng, depth - 1, names)
    if kind < 0.6:
        return f"({a} {rng.choice(['+', '-', '*', '//', '%'])} {b})"
    if kind < 0.7:
        return f"(-{a})"
    if kind < 0.8:
        return f"abs({a})"
    if kind < 0.9:
        return f"{rng.choice(['min', 'max'])}({a}, {b})"
    return f"int(float({a}) / 7.0)"


def float_expr(rng, depth, names, mixed=True):
    if depth == 0 or rng.random() < 0.3:
        if mixed and rng.random() < 0.2:  # an int in a float expression: it is turned into a float first
            return rng.choice(["a", "b", "3", "-7"])
        return rng.choice(names) if rng.random() < 0.4 else rng.choice(SMALL_FLOATS)
    kind = rng.random()
    a = float_expr(rng, depth - 1, names, mixed)
    b = float_expr(rng, depth - 1, names, mixed)
    if kind < 0.6:
        return f"({a} {rng.choice(['+', '-', '*', '/', '//', '%'])} {b})"
    if kind < 0.7:
        return f"(-{a})"
    if kind < 0.8:
        return f"abs({a})"
    if kind < 0.9:
        return f"{rng.choice(['min', 'max'])}({a}, {b})"
    return f"float(round({a}))"


def bool_expr(rng, names, floats):
    a, b = int_expr(rng, 2, names), int_expr(rng, 2, names)
    # (an int and a float are not compared: that is not lowered, see lower.comparison)
    c, d = float_expr(rng, 2, floats, False), float_expr(rng, 2, floats, False)
    parts = [f"{a} {rng.choice(['<', '<=', '>', '>=', '==', '!='])} {b}",
             f"{c} {rng.choice(['<', '<=', '>', '>=', '==', '!='])} {d}"]
    return f"({parts[0]} {rng.choice(['and', 'or'])} not ({parts[1]}))"


def loop_lines(rng, depth, indent):
    """A `for` over range(a, b, s) with random small numbers, break and continue, maybe nested."""
    pad = "    " * indent
    a, b, s = rng.randint(-6, 6), rng.randint(-6, 6), rng.choice([1, 1, 2, 3, -1, -2, -3, 0])
    names = [f"lo{indent}", f"hi{indent}", f"st{indent}"]
    lines = [f"{pad}let {names[0]} = {a}", f"{pad}let {names[1]} = {b}",
             f"{pad}let {names[2]} = {s}",
             f"{pad}for i{indent} in range({', '.join(names)}):"]
    inner = pad + "    "
    if rng.random() < 0.5:
        lines += [f"{inner}if i{indent} == {rng.randint(-4, 4)}:",
                  f"{inner}    {rng.choice(['break', 'continue'])}"]
    lines.append(f"{inner}print(i{indent})")
    if depth > 0:
        lines += loop_lines(rng, depth - 1, indent + 1)
    return lines


class Fuzz(ProgramHelpers):
    def test_random_loops_agree(self):
        rng = random.Random(77)
        stopped = 0
        for number in range(120):
            lines = loop_lines(rng, rng.randint(0, 1), 1)
            source = ("fn main() -> None:" + chr(10) + chr(10).join(lines) + chr(10) + chr(10)
                      + "main()" + chr(10))
            path = self.write(f"loop{number}.rmn", source)
            results = run_all(path)
            with self.subTest(number=number):
                self.assertEqual(results["vm"], results["tree"], source)
                self.assertEqual(results["ir"], results["tree"], source)
            stopped += results["tree"][1] is not None
        self.assertTrue(0 < stopped < 60, stopped)  # step 0 stops some, most run

    def test_random_programs_agree(self):
        rng = random.Random(2024)
        kinds = {}
        for number in range(450):
            ints, floats = ["a", "b"], ["x", "y"]
            lines = [f"    let a = {rng.choice(BIG)}", f"    let b = {rng.choice(BIG)}",
                     f"    let x = {rng.choice(SMALL_FLOATS)}",
                     f"    let y = {rng.choice(SMALL_FLOATS)}"]
            which = number % 3
            make = (int_expr, float_expr)[which % 2] if which < 2 else None
            if which == 2:
                lines.append(f"    print({bool_expr(rng, ints, floats)})")
            else:
                lines.append(f"    print({make(rng, 3, (ints, floats)[which])})")
            source = "fn main() -> None:" + chr(10) + chr(10).join(lines) + chr(10) + chr(10) + "main()" + chr(10)
            path = self.write(f"fuzz{number}.rmn", source)
            results = run_all(path)
            with self.subTest(number=number):
                self.assertEqual(results["vm"], results["tree"], source)
                self.assertEqual(results["ir"], results["tree"], source)
            problem = results["tree"][1]
            label = problem["type"] + ": " + problem["message"][:20] if problem else "ok"
            kinds[label] = kinds.get(label, 0) + 1
        # a real mix of programs that run and programs that stop with each kind of error
        self.assertGreater(kinds.get("ok", 0), 150, kinds)
        self.assertGreaterEqual(len(kinds), 3, kinds)
        # min(int, float) has no known type, so the checker refuses a few programs: not a test
        self.assertLess(sum(n for k, n in kinds.items() if k.startswith("TypeError")), 30, kinds)

    # ----- part 3c: strings, lists, Option, Result and match (programs from tests/fuzzgen.py) --

    def run_generated(self, make, seed, count, prefix):
        """Make `count` programs with a fixed seed; the three engines must agree on each. Returns
        how many ended each way ("ok" or the start of the runtime error)."""
        rng = random.Random(seed)
        kinds = {}
        for number in range(count):
            source = make(rng)
            path = self.write(f"{prefix}{number}.rmn", source)
            results = run_all(path)
            with self.subTest(prefix=prefix, number=number):
                self.assertEqual(results["vm"], results["tree"], source)
                self.assertEqual(results["ir"], results["tree"], source)
            problem = results["tree"][1]
            label = problem["type"] + ": " + problem["message"][:24] if problem else "ok"
            kinds[label] = kinds.get(label, 0) + 1
        # every program is well typed: no TypeError or checker error, only runtime errors
        self.assertEqual([k for k in kinds if k != "ok" and not k.startswith("RuntimeError")],
                         [], kinds)
        return kinds

    def test_random_string_programs_agree(self):
        kinds = self.run_generated(fuzzgen.string_program, 3001, 400, "str")
        self.assertGreater(kinds.get("ok", 0), 150, kinds)
        self.assertGreaterEqual(len(kinds), 2, kinds)

    def test_random_list_programs_agree(self):
        kinds = self.run_generated(fuzzgen.list_program, 3002, 400, "list")
        self.assertGreater(kinds.get("ok", 0), 120, kinds)
        self.assertGreaterEqual(len(kinds), 5, kinds)  # index, pop, frozen, empty, range...

    def test_random_option_programs_agree(self):
        kinds = self.run_generated(fuzzgen.option_program, 3003, 300, "opt")
        self.assertGreater(kinds.get("ok", 0), 120, kinds)


if __name__ == "__main__":
    unittest.main()

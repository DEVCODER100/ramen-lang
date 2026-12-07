"""Random expressions on the tree walker, the VM and the IR interpreter: a fixed seed, so the
same programs every time. Any difference in output or error is a bug in one of the engines."""

import random
import unittest

from tests.engines import run_all
from tests.helpers import ProgramHelpers

BIG = [0, 1, 2, 3, 7, -1, -2, -3, 100, 4611686018427387904, 9223372036854775807,
       -9223372036854775807, 3037000499]
SMALL_FLOATS = ["0.0", "1.0", "2.5", "-0.5", "3.0", "1000000000000.0", "0.1"]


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


def float_expr(rng, depth, names):
    if depth == 0 or rng.random() < 0.3:
        return rng.choice(names) if rng.random() < 0.4 else rng.choice(SMALL_FLOATS)
    kind = rng.random()
    a, b = float_expr(rng, depth - 1, names), float_expr(rng, depth - 1, names)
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
    c, d = float_expr(rng, 2, floats), float_expr(rng, 2, floats)
    parts = [f"{a} {rng.choice(['<', '<=', '>', '>=', '==', '!='])} {b}",
             f"{c} {rng.choice(['<', '<=', '>', '>=', '==', '!='])} {d}"]
    return f"({parts[0]} {rng.choice(['and', 'or'])} not ({parts[1]}))"


class Fuzz(ProgramHelpers):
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
        self.assertFalse([k for k in kinds if k.startswith("TypeError")], kinds)


if __name__ == "__main__":
    unittest.main()

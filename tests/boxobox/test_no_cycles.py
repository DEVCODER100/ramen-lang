"""Can a compiled RAMEN program make a list that contains itself? No (STAGE6_DESIGN.md section 3).

Reference counting depends on it: such a cycle would never reach a count of 0, so it would never
be freed. The reason it cannot happen is the types: what a list holds always has a smaller type
than the list itself. These tests check that from two sides: programs that try are refused, and
the IR verifier (which every program passes before the C backend sees it) accepts no instruction
that would put a value into a list of the same size of type or smaller.

If classes or dicts ever enter the native subset, a cycle becomes possible and this must be
thought about again.
"""

import itertools
import os
import tempfile
import unittest

from boxobox import cbackend
from ir import I64, STR, Block, Function, Instr, Program, Ret, UNIT, list_of, option_of, result_of
from irverify import verify
from tests.ir_samples import C, L


def program(body, helpers=""):
    lines = "".join(f"    {line}\n" for line in body.strip("\n").split("\n"))
    return f"{helpers}fn main() -> None:\n{lines}\nmain()\n"


# every way I could think of to tie a list into a knot
ATTEMPTS = {
    "append itself": program("let mut a: list[list[int]] = []\na.append(a)"),
    "set an item to itself": program("let mut g: list[list[int]] = [[1]]\ng[0] = g"),
    "through a second name": program("let mut a: list[list[int]] = []\nlet mut b = a\n"
                                     "a.append(b)"),
    "through parameters": program("let mut a: list[list[int]] = []\ntie(a, a)",
                                  "fn tie(x: list[list[int]], y: list[list[int]]) -> None:\n"
                                  "    x.append(y)\n\n"),
    "two lists, each in the other": program("let mut a: list[list[list[int]]] = []\n"
                                            "let mut b: list[list[int]] = []\n"
                                            "a.append(b)\nb.append(a)"),
    "a literal around itself": program("let mut a: list[list[int]] = []\na = [a]"),
    "joined to a list of itself": program("let mut a: list[list[int]] = []\na += [a]"),
    "an untyped empty list": program("let mut a = []\na.append(a)"),
    "a parameter that does not say what is inside": program(
        "let mut a: list[list[int]] = []\ntie(a)",
        "fn tie(x: list[list]) -> None:\n    x.append(x)\n\n"),
    "a list of anything": program("let mut a: list[any] = []\na.append(a)"),
    "a function without types": program("let mut a: list[list[int]] = []\ntie(a, a)",
                                        "fn tie(x, y):\n    x.append(y)\n\n"),
    "through Some": program("let mut a: list[Option[list[int]]] = []\na.append(Some(a))"),
}


def size(kind):
    """How many type words are in a type: list<list<i64>> is 3."""
    return 1 + sum(size(part) for part in kind.args)


def types_up_to(depth):
    """int, str, and everything list, Option and Result make of them, `depth` times."""
    found = [I64, STR]
    for _ in range(depth):
        more = [make(kind) for kind in found for make in (list_of, option_of)]
        more += [result_of(kind, STR) for kind in found]
        found = list(dict.fromkeys(found + more))
    return found


def stores(op, into, value):
    """A function with one instruction that puts a value of type `value` into a list of type
    `into`."""
    args = (L("xs"), L("v")) if op == "list.push" else (L("xs"), C(0), L("v"))
    return Program([Function("f", [("xs", into), ("v", value)], UNIT, [], [
        Block("entry", [Instr(op, None, args, name="xs", line=1)], Ret(None))])])


class NoCycles(unittest.TestCase):
    def test_programs_that_try_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            for number, (name, source) in enumerate(ATTEMPTS.items()):
                with self.subTest(name):
                    path = os.path.join(folder, f"knot{number}.rmn")
                    with open(path, "w", encoding="utf-8", newline="\n") as file:
                        file.write(source)
                    with self.assertRaises(cbackend.NotBuildable):
                        cbackend.c_from_file(path, "linux")

    def test_the_verifier_lets_a_list_hold_only_smaller_types(self):
        """Every pair of types: whenever the verifier accepts "put V into L", V is smaller
        than L. So following the items of a list always reaches smaller and smaller types, and
        can never come back."""
        every = types_up_to(2)
        lists = [kind for kind in types_up_to(3) if kind.name == "list"]
        accepted = 0
        for into, value in itertools.product(lists, every + lists):
            for op in ("list.push", "list.set"):
                if not verify(stores(op, into, value)):
                    accepted += 1
                    self.assertLess(size(value), size(into), f"{op} puts {value} into {into}")
        self.assertGreater(accepted, 20)  # the check did see real stores

    def test_a_list_cannot_be_put_into_itself(self):
        for kind in types_up_to(3):
            if kind.name != "list":
                continue
            for value in (kind, list_of(kind), option_of(kind)):  # itself, or something around it
                for op in ("list.push", "list.set"):
                    with self.subTest(op=op, into=str(kind), value=str(value)):
                        self.assertTrue(verify(stores(op, kind, value)))


if __name__ == "__main__":
    unittest.main()

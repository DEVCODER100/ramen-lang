"""`-> None`: the explicit 'returns nothing' type, and what "annotated" means (Part 2d, prep B)."""

import importlib.util
import unittest

from checker import check, check_all
from ramen import run_file
from lexer import lex
from parser import parse
from tests.helpers import ProgramHelpers
from typedtree import TypedTree


def annotated_names(source):
    typed = TypedTree()
    check(parse(lex(source)), typed=typed)
    return [function.name for function in typed.functions]


class NoneReturnTests(ProgramHelpers):
    def test_a_function_that_returns_nothing(self):
        self.prints('fn hello(name: str) -> None:\n    print("hi " + name)\n'
                    'fn main() -> None:\n    hello("a")\n    return\nmain()', "hi a")

    def test_methods_can_return_none_too(self):
        self.prints("class A:\n    let n: int = 3\n    fn show(self) -> None:\n"
                    "        print(self.n)\nA().show()", "3")

    def test_return_none_value_is_an_error(self):
        self.fails("fn f() -> None:\n    return None\nf()", "TypeError", 2,
                   "cannot return a value")

    def test_return_a_value_is_an_error(self):
        self.fails("fn f() -> None:\n    return 5\nf()", "TypeError", 2,
                   "cannot return a value")

    def test_the_call_cannot_be_used_as_a_value(self):
        base = "fn f() -> None:\n    print(1)\n"
        self.fails(base + "let x = f()", "TypeError", 3, "returns nothing")
        self.fails(base + "print(f())", "TypeError", 3, "returns nothing")
        self.fails(base + "fn g() -> None:\n    return f()\ng()", "TypeError", 4,
                   "returns nothing")
        self.fails(base + "fn h(x: int) -> int:\n    return x\nh(f())", "TypeError", 5,
                   "returns nothing")
        self.fails("class A:\n    fn m(self) -> None:\n        print(1)\n"
                   "let y = A().m()", "TypeError", 4, "returns nothing")

    def test_the_call_on_its_own_line_is_fine(self):
        self.prints("fn f() -> None:\n    print(1)\nf()\nf()", "1", "1")

    def test_a_missing_return_is_not_an_error_for_none(self):
        self.assertEqual(check_all(parse(lex("fn f() -> None:\n    print(1)\n"))), [])

    def test_it_cannot_be_used_as_a_variable_type(self):
        self.fails("let x: None = 1", "SyntaxError", 1, "expected a type")
        self.fails("fn f(x: None) -> int:\n    return 1", "SyntaxError", 1, "expected a type")

    def test_loose_functions_behave_as_before(self):
        self.prints("fn f():\n    print(1)\nf()", "1")
        self.fails("fn f():\n    print(1)\nlet x = f()", "RuntimeError", 3,
                   "did not return a value")

    def test_only_a_full_signature_is_annotated(self):
        source = ("fn a(x: int) -> None:\n    return\n"
                  "fn b(x: int):\n    return\n"
                  "fn c(x) -> None:\n    return\n"
                  "fn d() -> None:\n    return\n"
                  "fn e():\n    return\n"
                  "fn f(x: int) -> int:\n    return x\n")
        self.assertEqual(annotated_names(source), ["a", "d", "f"])

    def test_native_mode_refuses_it_clearly(self):
        if importlib.util.find_spec("llvmlite") is None:
            self.skipTest("llvmlite is not installed")
        path = self.write("main.rmn", "fn f(n: int) -> None:\n    print(n)\nf(1)")
        problem = run_file(path, "run", mode="native")
        self.assertEqual(problem["type"], "NativeError")
        self.assertIn("does not support", problem["message"])


if __name__ == "__main__":
    unittest.main()

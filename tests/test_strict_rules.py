"""Part 2d, rule 1: no unknown types inside annotated functions. Loose code stays loose.
Every program runs on both engines (they must agree)."""

import json
import os
import subprocess
import sys

from checker import check_all
from lexer import lex
from parser import parse
from tests.helpers import ROOT, ProgramHelpers

UNTYPED = "fn untyped():\n    return 1\n"


class StrictHelpers(ProgramHelpers):
    def strict_error(self, source, words, line=None):
        _, problem = self.run_both(self.write("main.rmn", source))
        self.assertIsNotNone(problem, "expected a type error")
        self.assertEqual(problem["type"], "TypeError")
        self.assertIn(words, problem["message"])
        if line is not None:
            self.assertEqual(problem["line"], line)
        self.assertTrue(problem["column"], "a strict error must have a column")
        return problem


class UnknownTypeTests(StrictHelpers):
    def test_an_error_without_a_line_does_not_say_line_none(self):
        """RESEARCH_LOG H16: a `print` of literals has no line in the tree."""
        path = self.write("main.rmn", "fn main() -> None:\n    print([[], [1]])\n\nmain()\n")
        _, problem = self.run_both(path)
        self.assertEqual((problem["type"], problem["line"]), ("TypeError", None))
        self.assertTrue(problem["message"].startswith("its type is unknown: "), problem)
        self.assertNotIn("None:", problem["message"])

    def test_a_written_type_vouches_for_an_empty_list_deep_inside(self):
        """RESEARCH_LOG D64: `[[1], []]` one level down cannot say what it holds by itself."""
        self.prints("fn f() -> None:\n    let g: list[list[list[int]]] = [[[1], []], [[2, 3]]]\n"
                    "    print(g)\nf()", "[[[1], []], [[2, 3]]]")
        self.prints("fn f() -> None:\n    let mut g: list[list[list[int]]] = [[[], [1]], [[]]]\n"
                    "    g[1][0].append(2)\n    print(g)\nf()", "[[[], [1]], [[2]]]")

    def test_the_items_deep_inside_are_still_checked(self):
        self.strict_error("fn f() -> None:\n    let g: list[list[list[int]]] = "
                          "[[[1], []], [[\"a\"]]]\nf()", "item 1 is str", 2)
        self.strict_error("fn f() -> None:\n    let g: list[list[int]] = [[1, [2]]]\nf()",
                          "item 2 is list[int]", 2)

    def test_without_a_written_type_it_is_still_unknown(self):
        self.strict_error("fn f() -> None:\n    let g = [[[1], []], [[2, 3]]]\nf()",
                          "its type is unknown", 2)

    def test_an_untyped_function_result_is_unknown(self):
        problem = self.strict_error(UNTYPED + "fn f() -> int:\n    let n = untyped()\n"
                                    "    return 1\nf()", "its type is unknown", 5 - 1)
        self.assertIn("typed let", problem["message"])

    def test_a_typed_let_vouches_and_checks_at_run_time(self):
        self.prints(UNTYPED + "fn f() -> None:\n    let n: int = untyped()\n    print(n)\nf()",
                    "1")
        self.fails("fn bad():\n    return \"x\"\nfn f() -> None:\n    let n: int = bad()\n"
                   "    print(n)\nf()", "RuntimeError", 4, "must be int")

    def test_an_untyped_call_on_its_own_line_is_fine(self):
        self.prints("fn log(x):\n    print(x)\nfn f() -> None:\n    log(5)\nf()", "5")

    def test_an_untyped_value_cannot_be_returned_or_used(self):
        self.strict_error(UNTYPED + "fn f() -> int:\n    return untyped()\nf()",
                          "its type is unknown", 4)
        self.strict_error(UNTYPED + "fn f() -> int:\n    return untyped() + 1\nf()",
                          "its type is unknown", 4)

    def test_only_the_first_unknown_is_reported_for_a_statement(self):
        errors = check_all(parse(lex(UNTYPED + "fn f() -> int:\n    let a = untyped()\n"
                                     "    let b = a + a * a\n    return b\n")))
        # `let a = untyped()`, the use of `a`, the use of `b`: one error for each statement
        self.assertEqual([int(e.args[0].split()[1].rstrip(",:")) for e in errors], [4, 5, 6])

    def test_plain_containers_are_not_enough(self):
        self.strict_error("fn f(xs: list) -> int:\n    return 1", "which does not say what is inside", 1)
        self.strict_error("fn f() -> dict:\n    return {}", "dict[str, int]", 1)
        self.strict_error("fn f() -> Option:\n    return None", "Option[int]", 1)
        self.strict_error("fn f() -> Result:\n    return Ok(1)", "Result[int, str]", 1)
        self.strict_error("fn f() -> None:\n    let xs: list = [1]", "list[int]", 2)

    def test_any_is_unknown(self):
        self.strict_error("fn f(x: any) -> int:\n    return 1", "does not say what is inside", 1)

    def test_loose_code_is_untouched(self):
        self.prints("fn f(xs: list):\n    return len(xs)\nfn g(x):\n    return x + 1\n"
                    "fn h(x) -> list:\n    return [1, \"a\"]\nprint(f([1]), g(2), h(0))",
                    "1 3 [1, 'a']")

    def test_a_function_without_a_return_type_is_loose(self):
        self.prints(UNTYPED + "fn f(n: int):\n    let m = untyped()\n    print(n + m)\nf(1)", "2")

    def test_none_empty_containers_and_constructors_are_fine(self):
        self.prints("fn f(flag: bool) -> Option[int]:\n    if flag:\n        return Some(1)\n"
                    "    return None\nfn g() -> list[int]:\n    return []\n"
                    "fn h() -> dict[str, int]:\n    return {}\n"
                    "fn r(ok: bool) -> Result[int, str]:\n    if ok:\n        return Ok(1)\n"
                    "    return Err(\"no\")\nprint(f(True), f(False), g(), h(), r(True), r(False))",
                    "Some(1) None [] {} Ok(1) Err('no')")

    def test_let_mut_keeps_its_full_type_in_annotated_code(self):
        self.prints("fn f() -> int:\n    let mut xs = [1, 2]\n    xs.append(3)\n"
                    "    return xs[2]\nprint(f())", "3")
        self.strict_error("fn f() -> None:\n    let mut xs = [1, 2]\n    xs.append(\"a\")", "list", 3)
        self.strict_error("fn f() -> None:\n    let mut n = 1\n    n = \"a\"", "'n' is int", 3)

    def test_let_mut_stays_loose_in_loose_code(self):
        self.prints("fn f():\n    let mut xs = [1, 2]\n    xs.append(\"a\")\n    return xs\n"
                    "print(f())", "[1, 2, 'a']")

    def test_loop_idioms_are_typed(self):
        self.prints("fn f(d: dict[str, int], xs: list[str]) -> int:\n    let mut total = 0\n"
                    "    for k, v in d.items():\n        total += v + len(k)\n"
                    "    for i, x in enumerate(xs):\n        total += i + len(x)\n"
                    "    return total\nprint(f({\"ab\": 1}, [\"x\", \"yz\"]))", "7")

    def test_fields_without_a_written_type_are_inferred_from_init(self):
        self.prints("class P:\n    fn init(self, name: str):\n        self.name = name\n"
                    "fn f(p: P) -> int:\n    return len(p.name)\nprint(f(P(\"abc\")))", "3")
        self.strict_error("class P:\n    fn init(self, name):\n        self.name = name\n"
                          "fn f(p: P) -> int:\n    return len(p.name)", "field", 4 + 1)

    def test_a_file_level_value_of_unknown_type_needs_a_typed_let(self):
        self.strict_error("let FILE = untyped_global()\nfn untyped_global():\n    return 1\n"
                          "fn f() -> int:\n    return FILE", "add a type to `let FILE`")
        self.prints("fn g():\n    return \"x\"\nlet FILE: str = g()\n"
                    "fn f() -> str:\n    return FILE\nprint(f())", "x")

    def test_check_json_reports_it_with_line_and_column(self):
        path = self.write("s.rmn", UNTYPED + "fn f() -> int:\n    return untyped()\n")
        result = subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), "check",
                                 path, "--json"], capture_output=True, text=True)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        error = report["errors"][0]
        self.assertEqual((error["type"], error["line"]), ("TypeError", 4))
        self.assertTrue(error["column"])
        self.assertNotIn("Read the message and check", error["fix"])


class BoolRuleTests(StrictHelpers):
    """Rule 2: conditions and and/or/not take a bool in annotated code only."""

    def test_if_while_and_elif_conditions(self):
        self.strict_error("fn f(n: int) -> None:\n    if n:\n        print(1)",
                          "the condition of 'if' must be a bool, not int", 2)
        self.strict_error("fn f(n: int) -> None:\n    if n > 1:\n        print(1)\n"
                          "    elif n:\n        print(2)", "condition of 'if'", 4)
        self.strict_error("fn f(s: str) -> None:\n    while s:\n        print(1)",
                          "the condition of 'while'", 2)

    def test_and_or_not_operands(self):
        self.strict_error("fn f(a: int, b: bool) -> bool:\n    return a and b",
                          "left side of 'and'", 2)
        self.strict_error("fn f(a: bool, b: str) -> bool:\n    return a or b",
                          "right side of 'or'", 2)
        self.strict_error("fn f(xs: list[int]) -> bool:\n    return not xs",
                          "operand of 'not'", 2)

    def test_bool_conditions_are_fine(self):
        self.prints("fn f(n: int, xs: list[int]) -> bool:\n"
                    "    if n > 0 and not (len(xs) == 0):\n        return True\n"
                    "    return n < 0 or n == 0\nprint(f(1, [1]), f(0, []))", "True True")

    def test_loose_code_keeps_truthiness(self):
        self.prints("fn f(n, xs):\n    if n and xs:\n        return 1\n    return 0\n"
                    "print(f(1, [1]), f(0, []))\nlet mut k = 3\nwhile k:\n    k = k - 1\n"
                    "print(k)", "1 0", "0")

    def test_the_message_has_a_fix(self):
        problem = self.strict_error("fn f(n: int) -> None:\n    if n:\n        print(1)",
                                    "must be a bool", 2)
        self.assertIn("comparison", problem["fix"])


class DictGetTests(StrictHelpers):
    """Rule 3: d.get(k) is an Option in annotated code, the value or None in loose code."""

    PRELUDE = "let ages = {\"ann\": 30}\n"

    def test_get_gives_an_option_in_annotated_code(self):
        self.prints("fn f(d: dict[str, int], k: str) -> Option[int]:\n    return d.get(k)\n"
                    "print(f({\"a\": 1}, \"a\"), f({\"a\": 1}, \"b\"))", "Some(1) None")

    def test_match_works_on_it(self):
        self.prints("fn f(d: dict[str, int], k: str) -> int:\n    match d.get(k):\n"
                    "        case Some(n):\n            return n\n        case None:\n"
                    "            return -1\nprint(f({\"a\": 7}, \"a\"), f({\"a\": 7}, \"z\"))",
                    "7 -1")

    def test_unwrap_or_on_it(self):
        self.prints("fn f(d: dict[str, int]) -> int:\n    return d.get(\"a\").unwrap_or(0)\n"
                    "print(f({\"a\": 4}), f({}))", "4 0")

    def test_a_default_still_gives_the_value_type(self):
        self.prints("fn f(d: dict[str, int]) -> int:\n    let n: int = d.get(\"a\", 0)\n"
                    "    return n + 1\nprint(f({}), f({\"a\": 4}))", "1 5")

    def test_using_it_as_the_value_is_a_type_error(self):
        self.strict_error("fn f(d: dict[str, int]) -> int:\n    return d.get(\"a\") + 1",
                          "cannot use '+'", 2)

    def test_loose_code_still_gets_the_value_or_none(self):
        self.prints(self.PRELUDE + "print(ages.get(\"ann\"), ages.get(\"bob\"), "
                    "ages.get(\"bob\", 5))\nfn g(d):\n    return d.get(\"x\")\nprint(g({\"x\": 2}))",
                    "30 None 5", "2")

    def test_the_type_is_option_of_the_value_type(self):
        from tests.test_typed_tree import found, record
        seen = found(record("fn f(d: dict[str, list[int]]) -> None:\n    let m = d.get(\"a\")\n"
                            "    match m:\n        case Some(xs):\n            print(len(xs))\n"
                            "        case None:\n            print(0)\n"), "f")
        self.assertEqual(seen["d.get(\"a\")"], "Option[list[int]]")


class PyimportTests(StrictHelpers):
    """Rule 4: Python values cannot be used in annotated code."""

    def test_pyimport_value_in_annotated_code(self):
        problem = self.strict_error("pyimport statistics as st\nfn f() -> float:\n"
                                    "    return st.mean([1, 2])", "comes from pyimport", 3)
        self.assertIn("without a '->'", problem["fix"] + problem["message"])

    def test_import_py_value_in_annotated_code(self):
        self.strict_error("import py math\nfn f(n: int) -> int:\n    return math.factorial(n)",
                          "`math` comes from pyimport", 3)

    def test_inside_a_method(self):
        self.strict_error("pyimport statistics as st\nclass A:\n    fn m(self) -> float:\n"
                          "        return st.mean([1])", "comes from pyimport", 4)

    def test_loose_code_can_use_python(self):
        self.prints("import py math\npyimport statistics as st\nfn f(n):\n"
                    "    return math.factorial(n)\nfn g():\n    return st.mean([1, 3])\n"
                    "print(f(4), g())", "24 2")

    def test_rmn_math_module_is_not_python(self):
        self.prints("import math\nfn f(x: float) -> float:\n    return math.sqrt(x)\n"
                    "print(f(9.0))", "3.0")


class BoundaryTests(StrictHelpers):
    """Rule 5: loose code calling an annotated function has its arguments looked at inside."""

    SUM = "fn total(xs: list[int]) -> int:\n    let mut t = 0\n    for x in xs:\n        t += x\n    return t\n"

    def test_a_right_value_passes(self):
        self.prints(self.SUM + "print(total([1, 2, 3]))", "6")

    def test_a_wrong_item_is_caught_at_the_call(self):
        self.fails(self.SUM + 'let mixed = [1, "a"]\nprint(total(mixed))', "RuntimeError", 7,
                   "'xs' must be list[int], but item 1 is str")

    def test_from_a_loose_function(self):
        self.fails(self.SUM + "fn caller(x):\n    return total(x)\nprint(caller([1, \"b\"]))",
                   "RuntimeError", 7, "item 1 is str")

    def test_dicts_and_nested_containers(self):
        self.fails("fn f(d: dict[str, list[int]]) -> int:\n    return len(d)\n"
                   "let d = {\"a\": [1], \"b\": [\"x\"]}\nprint(f(d))", "RuntimeError", 4,
                   "the value of 'b': item 0 is str")

    def test_methods_and_constructors(self):
        self.fails("class A:\n    fn init(self, xs: list[int]) -> None:\n        self.n = len(xs)\n"
                   "fn mk(v):\n    return v\nlet a = A(mk([\"q\"]))", "RuntimeError", 6,
                   "item 0 is str")
        self.fails("class A:\n    fn m(self, xs: list[int]) -> int:\n        return len(xs)\n"
                   "fn mk(v):\n    return v\nlet a = A()\nprint(a.m(mk([1.5])))",
                   "RuntimeError", 7, "item 0 is float")

    def test_annotated_code_calling_annotated_code_is_not_rechecked(self):
        self.prints(self.SUM + "fn twice(xs: list[int]) -> int:\n    return total(xs) * 2\n"
                    "print(twice([1, 2]))", "6")

    def test_a_loose_function_with_typed_parameters_keeps_the_shallow_check(self):
        self.prints("fn f(xs: list[int]):\n    return len(xs)\nlet m = [1, \"a\"]\nprint(f(m))",
                    "2")

    def test_the_first_word_is_still_checked(self):
        self.fails(self.SUM + "fn mk(v):\n    return v\nprint(total(mk(5)))", "RuntimeError", 8,
                   "must be list")

    def test_a_failure_inside_annotated_code_does_not_confuse_later_calls(self):
        self.prints("fn boom(xs: list[int]) -> int:\n    return xs[10]\ntry:\n    boom([1])\n"
                    "except e:\n    print(\"caught\")\n" + self.SUM.replace("fn total", "fn total2")
                    + "print(total2([4]))", "caught", "4")
        # after the error the loose caller is loose again: this must still be checked
        self.fails("fn boom(xs: list[int]) -> int:\n    return xs[10]\ntry:\n    boom([1])\n"
                   "except e:\n    pass\nfn mk(v):\n    return v\nprint(boom(mk([\"x\"])))",
                   "RuntimeError", 9, "item 0 is str")


class ErrorShapeTests(StrictHelpers):
    """Rule 6: every strict error has a line, a column, a clear message and its own fix."""

    CASES = {
        "unknown": UNTYPED + "fn f() -> int:\n    return untyped()\n",
        "plain list": "fn f(xs: list) -> int:\n    return 1\n",
        "any": "fn f(x: any) -> int:\n    return 1\n",
        "condition": "fn f(n: int) -> None:\n    if n:\n        print(1)\n",
        "and": "fn f(n: int, b: bool) -> bool:\n    return n and b\n",
        "pyimport": "pyimport statistics as st\nfn f() -> float:\n    return st.mean([1])\n",
        "return None": "fn f() -> None:\n    return None\n",
        "value of nothing": "fn f() -> None:\n    print(1)\nlet x = f()\n",
        "field": "class P:\n    fn init(self, a):\n        self.a = a\n"
                 "fn f(p: P) -> int:\n    return p.a\n",
    }

    def test_each_one_through_check_and_check_json(self):
        from ramen import check_file
        for name, source in self.CASES.items():
            with self.subTest(name):
                path = self.write("shape.rmn", source)
                problems = check_file(path)
                self.assertTrue(problems, "expected an error")
                problem = problems[0]
                self.assertEqual(problem["type"], "TypeError")
                self.assertTrue(problem["line"] and problem["column"], problem)
                self.assertNotIn("Read the message and check", problem["fix"])
                self.assertNotIn("Change the value, or change the written type", problem["fix"])
                result = subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"),
                                         "check", path, "--json"], capture_output=True,
                                        text=True)
                report = json.loads(result.stdout)
                self.assertFalse(report["ok"])
                self.assertEqual(report["errors"][0]["line"], problem["line"])


class LooseStaysLooseTests(StrictHelpers):
    """Loose code must behave exactly as before Part 2d."""

    def test_builtin_and_library_types_are_not_used_in_loose_code(self):
        self.prints("let mut x = max(1, 2)\nx = \"s\"\nprint(x)", "s")
        self.prints("import math\nlet mut y = math.pi\ny = \"s\"\nprint(y)", "s")
        self.prints("import math\nfn f():\n    let mut z = math.sqrt(4.0)\n    z = \"s\"\n"
                    "    return z\nprint(f())", "s")

    def test_a_typed_container_let_inside_a_loose_init_keeps_the_shallow_check(self):
        self.prints("fn mixed():\n    return [1, \"a\"]\nclass A:\n    fn init(self, k):\n"
                    "        let xs: list[int] = mixed()\n        print(xs)\nA(1)", "[1, 'a']")

    def test_a_typed_let_does_not_hide_a_call_that_returns_nothing(self):
        base = "fn f() -> None:\n    print(1)\n"
        self.strict_error(base + "let x: int = f()", "returns nothing", 3)
        self.strict_error(base + "let o: Option[int] = f()", "returns nothing", 3)
        self.strict_error(base + "fn g() -> None:\n    let x: int = f()", "returns nothing", 4)

    def test_a_failed_typed_let_does_not_cause_a_second_error(self):
        errors = check_all(parse(lex("fn f() -> None:\n    print(1)\nfn g() -> int:\n"
                                     "    let x: int = f()\n    return x\n")))
        self.assertEqual(len(errors), 1)

    def test_a_user_function_named_like_a_constructor_is_not_exempt(self):
        self.strict_error("fn Okay():\n    return 1\nfn f() -> int:\n    return Okay()",
                          "its type is unknown", 4)


if __name__ == "__main__":
    import unittest
    unittest.main()

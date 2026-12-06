"""Tests for the typed tree (Part 2c): shared nodes, recorded types, `ramen types`."""

import glob
import os
import unittest

from lexer import lex
from parser import parse
from tests.helpers import ROOT


def shared_nodes(tree):
    """Every tuple object that appears more than once in the tree."""
    seen, shared = set(), []

    def walk(node):
        if isinstance(node, (tuple, list)):
            if isinstance(node, tuple) and node:
                if id(node) in seen:
                    shared.append(node)
                    return
                seen.add(id(node))
            for child in node:
                walk(child)

    walk(tree)
    return shared


TRICKY = """\
let mut x = 1
x += 1
let mut xs = [1]
xs[0] += 2
let e = []
class C:
    let n = 0
    fn bump(self):
        self.n += 1
        return
fn f():
    return
match x:
    case 1:
        pass
    case _:
        pass
"""


class SharedNodes(unittest.TestCase):
    """The side table is keyed by id(node), so no tuple may be used in two places."""

    def test_no_tuple_appears_twice_in_any_program(self):
        patterns = ["examples/**/*.rmn", "programs/**/*.rmn", "lessons/**/*.rmn",
                    "tests/rmn/**/*.rmn"]
        files = sorted(f for pattern in patterns
                       for f in glob.glob(os.path.join(ROOT, pattern), recursive=True))
        self.assertTrue(files)
        for path in files:
            with open(path, encoding="utf-8-sig") as file:
                code = file.read()
            try:
                tree = parse(lex(code))
            except SyntaxError:
                continue  # examples/broken is made to fail
            with self.subTest(path=path):
                self.assertEqual(shared_nodes(tree), [])

    def test_tricky_syntax_is_not_shared(self):
        self.assertEqual(shared_nodes(parse(lex(TRICKY))), [])


# ----- the types that are recorded -----

from checker import RamenTypeError, check, check_all  # noqa: E402
from typedtree import InternalTypeError, TypedTree, show_expression  # noqa: E402


def record(source):
    tree = parse(lex(source))
    typed = TypedTree()
    check(tree, typed=typed)
    return typed


def found(typed, name):
    """{text: type} for one function (every use of the same text must agree)."""
    function = next(f for f in typed.functions if f.name == name)
    result = {}
    for _, text, kind, _ in typed.entries(function):
        if text in result:
            assert result[text] == kind, (text, result[text], kind)
        result[text] = kind
    return result


def variables(typed, name):
    function = next(f for f in typed.functions if f.name == name)
    return {variable: kind for variable, _, kind, _ in function.variables}


class RecordedTypes(unittest.TestCase):
    def test_arithmetic_and_comparison(self):
        typed = record("fn f(x: int, y: float) -> float:\n"
                       "    let big = x + 1 > 3\n"
                       "    return y * 2.5\n")
        self.assertEqual(found(typed, "f"), {
            "x + 1 > 3": "bool", "x + 1": "int", "x": "int", "1": "int", "3": "int",
            "y * 2.5": "float", "y": "float", "2.5": "float"})
        self.assertEqual(variables(typed, "f"),
                         {"x": "int", "y": "float", "big": "bool"})

    def test_strings_and_fstrings(self):
        typed = record('fn f(name: str) -> str:\n    return f"hi {name}" + "!"\n')
        self.assertEqual(found(typed, "f")["""f"hi {name}" + "!\""""], "str")
        self.assertEqual(found(typed, "f")["name"], "str")

    def test_lists_and_indexing(self):
        typed = record("fn f(xs: list[int]) -> int:\n"
                       "    let first = xs[0]\n"
                       "    let rest = xs[1:]\n"
                       "    let n = len(xs)\n"
                       "    return first + n\n")
        seen = found(typed, "f")
        self.assertEqual(seen["xs[0]"], "int")
        self.assertEqual(seen["xs[1:]"], "list[int]")
        self.assertEqual(seen["len(xs)"], "int")

    def test_nested_container_types(self):
        typed = record("fn f(g: list[list[int]], d: dict[str, list[int]]) -> int:\n"
                       "    let row = g[0]\n"
                       "    let cell = g[0][1]\n"
                       "    let ys = d[\"a\"]\n"
                       "    return cell + row[0] + ys[0]\n")
        seen = found(typed, "f")
        self.assertEqual(seen["g[0]"], "list[int]")
        self.assertEqual(seen["g[0][1]"], "int")
        self.assertEqual(seen['d["a"]'], "list[int]")

    def test_for_loops_and_range(self):
        typed = record("fn f(xs: list[str]) -> int:\n"
                       "    let mut n = 0\n"
                       "    for s in xs:\n"
                       "        n += len(s)\n"
                       "    for i in range(3):\n"
                       "        n += i\n"
                       "    return n\n")
        self.assertEqual(variables(typed, "f")["s"], "str")
        self.assertEqual(variables(typed, "f")["i"], "int")
        self.assertEqual(found(typed, "f")["range(3)"], "list[int]")

    def test_empty_list_takes_its_type_from_the_declaration(self):
        typed = record("fn f() -> int:\n"
                       "    let a: list[int] = []\n"
                       "    return len(a)\n")
        self.assertEqual(found(typed, "f")["[]"], "list[int]")
        self.assertEqual(variables(typed, "f")["a"], "list[int]")
        typed = record("fn f() -> int:\n"
                       "    let b: list[list[str]] = [[], [\"x\"]]\n"
                       "    let c: dict[str, int] = {}\n"
                       "    return 1\n")
        seen = found(typed, "f")
        self.assertEqual(seen['[[], ["x"]]'], "list[list[str]]")
        self.assertEqual(seen["[]"], "list[str]")
        self.assertEqual(seen['["x"]'], "list[str]")
        self.assertEqual(seen["{}"], "dict[str, int]")

    def test_empty_list_without_a_declaration_is_unknown(self):
        # [] itself is allowed (its type comes from where it stands), but a variable that
        # holds it has unknown contents, and annotated code may not use that
        with self.assertRaises(RamenTypeError) as caught:
            record("fn f() -> int:\n    let a = []\n    return len(a)\n")
        self.assertIn("add a type to `let a`", str(caught.exception))

    def test_option_and_match(self):
        typed = record("fn f(o: Option[int]) -> int:\n"
                       "    match o:\n"
                       "        case Some(v):\n"
                       "            return v + 1\n"
                       "        case None:\n"
                       "            return 0\n")
        self.assertEqual(variables(typed, "f")["v"], "int")
        self.assertEqual(found(typed, "f")["v + 1"], "int")

    def test_result_and_constructors(self):
        typed = record("fn f(n: int) -> Result[int, str]:\n"
                       "    if n > 0:\n"
                       "        return Ok(n)\n"
                       "    return Err(\"no\")\n")
        seen = found(typed, "f")
        self.assertEqual(seen["Ok(n)"], "Result[int, any]")
        self.assertEqual(seen['Err("no")'], "Result[any, str]")

    def test_methods_and_comprehensions(self):
        typed = record("fn f(xs: list[int]) -> list[int]:\n"
                       "    xs.append(3)\n"
                       "    let top = xs.pop()\n"
                       "    return [x + top for x in xs if x > 0]\n")
        seen = found(typed, "f")
        self.assertEqual(seen["xs.pop()"], "int")
        self.assertEqual(seen["[x + top for x in xs if x > 0]"], "list[int]")
        self.assertEqual(variables(typed, "f")["x"], "int")

    def test_classes_and_methods(self):
        typed = record("class P:\n"
                       "    let x: int = 1\n"
                       "    fn get(self, k: int) -> int:\n"
                       "        return self.x + k\n"
                       "fn f(p: P) -> int:\n"
                       "    return p.get(2)\n")
        self.assertEqual(found(typed, "P.get")["self.x"], "int")
        self.assertEqual(found(typed, "P.get")["self"], "P")
        self.assertEqual(found(typed, "f")["p.get(2)"], "int")
        self.assertEqual(found(typed, "f")["p"], "P")

    def test_unknown_is_an_error_except_where_the_context_decides(self):
        with self.assertRaises(RamenTypeError):
            record("fn g():\n    return 1\nfn f() -> int:\n    let m = g()\n    return 1\n")
        # a bare return is unknown on its own and allowed
        typed = record("fn f(x: int) -> None:\n    return\n")
        self.assertEqual(found(typed, "f"), {"": None})


class WhichFunctionsAreRecorded(unittest.TestCase):
    def test_only_annotated_functions(self):
        typed = record("fn a(x: int) -> int:\n    return x\n"
                       "fn b(x) -> int:\n    return 1\n"
                       "fn c(x: int):\n    return x\n"
                       "fn d(x):\n    return x\n"
                       "fn e() -> int:\n    return 1\n")
        self.assertEqual([f.name for f in typed.functions], ["a", "e"])

    def test_loose_code_is_not_recorded(self):
        typed = record("let x = 1 + 2\nfn g(a):\n    return a + 1\nprint(x)\n")
        self.assertEqual(typed.types, {})

    def test_loose_function_inside_nothing_leaks(self):
        typed = record("fn a(x: int) -> int:\n    return x\nfn g(a):\n    return a + 1\n")
        recorded = {text for _, text, _, _ in typed.entries(typed.functions[0])}
        self.assertEqual(recorded, {"x"})
        self.assertEqual(len(typed.types), 1)


class RecordingChangesNothing(unittest.TestCase):
    def test_same_errors_with_and_without_recording(self):
        sources = ["fn f(x: int) -> int:\n    return \"a\"\n",
                   "fn f(xs: list[int]) -> int:\n    xs.append(\"a\")\n    return 1\n",
                   "let x: int = \"a\"\n"]
        for source in sources:
            tree = parse(lex(source))
            plain = [str(e) for e in check_all(tree)]
            with_types = [str(e) for e in check_all(parse(lex(source)), typed=TypedTree())]
            self.assertTrue(plain)
            self.assertEqual(plain, with_types)

    def test_same_result_over_all_examples(self):
        files = sorted(f for pattern in ("examples/**/*.rmn", "programs/**/*.rmn")
                       for f in glob.glob(os.path.join(ROOT, pattern), recursive=True))
        for path in files:
            with open(path, encoding="utf-8-sig") as file:
                code = file.read()
            try:
                tree = parse(lex(code))
            except SyntaxError:
                continue
            with self.subTest(path=path):
                plain = [str(e) for e in check_all(tree)]
                recorded = [str(e) for e in check_all(parse(lex(code)), typed=TypedTree())]
                self.assertEqual(plain, recorded)


class Safeguard(unittest.TestCase):
    def test_a_different_type_for_the_same_node_is_an_internal_error(self):
        typed = TypedTree()
        typed.begin_function("f", 1, [], "int", ("body",))
        node = ("name x", 1)
        typed.record(node, "int")
        typed.record(node, "int")  # the same type again is fine
        with self.assertRaises(InternalTypeError):
            typed.record(node, "str")

    def test_show_expression(self):
        tree = parse(lex("let r = (1 + 2) * 3 - -4\nlet s = not (a and b) or c\n"))
        shown = [show_expression(statement[1]) for statement in tree[1:]]
        self.assertEqual(shown, ["(1 + 2) * 3 - -4", "not (a and b) or c"])


# ----- the command: ramen types -----

import json  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

from tests.helpers import ProgramHelpers  # noqa: E402

SAMPLE = """\
fn add(x: int, xs: list[int]) -> int:
    let y = x + xs[0]
    return y * 2

fn loose(a):
    return a
"""


def cli(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), *args],
                          cwd=ROOT, capture_output=True, text=True)


class TypesCommand(ProgramHelpers):
    def test_text_output(self):
        result = cli("types", self.write("t.rmn", SAMPLE))
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("fn add(x: int, xs: list[int]) -> int   (line 1)", out)
        self.assertIn("    y : int   (let, line 2)", out)
        self.assertIn("  line 2:  let y = x + xs[0]", out)
        self.assertIn("    x + xs[0] : int", out)
        self.assertIn("    xs[0] : int", out)
        self.assertIn("    y * 2 : int", out)
        self.assertNotIn("loose", out)  # a loose function is not listed

    def test_json_output(self):
        result = cli("types", self.write("t.rmn", SAMPLE), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        (function,) = report["functions"]
        self.assertEqual(function["function"], "add")
        self.assertEqual(function["return_type"], "int")
        self.assertEqual(function["parameters"],
                         [{"name": "x", "type": "int"}, {"name": "xs", "type": "list[int]"}])
        self.assertIn({"line": 2, "text": "x + xs[0]", "type": "int"},
                      function["expressions"])

    def test_unknown_is_a_question_mark_in_text_and_null_in_json(self):
        path = self.write("u.rmn", "fn f(x: int) -> None:\n    return\n")
        self.assertIn(" : ?", cli("types", path).stdout)
        report = json.loads(cli("types", path, "--json").stdout)
        self.assertIn({"line": 2, "text": "", "type": None},
                      report["functions"][0]["expressions"])

    def test_no_annotated_functions(self):
        result = cli("types", self.write("l.rmn", "print(1)\n"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("no annotated functions", result.stdout)

    def test_a_program_with_errors_reports_them_like_check(self):
        path = self.write("e.rmn", "let x: int = \"a\"\n")
        result = cli("types", path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("TypeError", result.stderr)
        report = json.loads(cli("types", path, "--json").stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["errors"][0]["type"], "TypeError")

    def test_types_does_not_run_the_program(self):
        result = cli("types", self.write("p.rmn", "print(\"hello\")\n"))
        self.assertNotIn("hello", result.stdout.replace("no annotated", ""))

    def test_programs_print_the_same_with_annotated_functions(self):
        # recording never changes what a program prints
        self.prints("fn double(x: int) -> int:\n    return x * 2\nprint(double(4))", "8")

"""Automated tests.  Run them with:  python -m unittest"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

from ramen import run_file
from repl import Session, needs_more

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(10000)


class ProgramTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def write(self, name, source):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as file:
            file.write(source)
        return path

    def run_both(self, path):
        """Run with the interpreter and the VM; they must agree."""
        results = []
        for mode in ("interpreter", "vm"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                problem = run_file(path, "run", mode)
            results.append((out.getvalue().split("\n")[:-1], problem))
        self.assertEqual(results[0], results[1])
        return results[0]

    def prints(self, source, *expected):
        output, problem = self.run_both(self.write("main.rmn", source))
        self.assertIsNone(problem)
        self.assertEqual(output, list(expected))

    def fails(self, source, kind, line, words):
        _, problem = self.run_both(self.write("main.rmn", source))
        self.assertIsNotNone(problem, "expected an error")
        self.assertEqual((problem["type"], problem["line"]), (kind, line))
        self.assertIn(words, problem["message"])

    # ----- things that work -----

    def test_arithmetic_order(self):
        self.prints("print(2 + 3 * 4)\nprint((2 + 3) * 4)", "14", "20")

    def test_if_and_comparisons(self):
        self.prints("if 1 >= 2:\n    print(1)\nelse:\n    print(2)", "2")

    def test_while_with_mut(self):
        self.prints("let mut i = 0\nwhile i < 3:\n    i = i + 1\nprint(i)", "3")

    def test_functions_keep_locals_private(self):
        self.prints("fn f(a: int) -> int:\n    let x = a * 2\n    return x\n"
                    "let x = 100\nprint(f(4))\nprint(x)", "8", "100")

    def test_recursion(self):
        self.prints("fn up(i, n):\n    if i > n:\n        return 0\n"
                    "    return i + up(i + 1, n)\nprint(up(1, 5))", "15")

    def test_strings_lists_and_for(self):
        self.prints('let mut s = ""\nfor w in ["a", "b"]:\n    s = s + w\n'
                    "print(s)\nprint(len(range(4)))\nprint([5, 6][1])",
                    "ab", "4", "6")

    def test_imports(self):
        self.write("helper.rmn", "fn double(n):\n    return n * 2\n")
        self.prints("import helper\nimport py math\n"
                    "print(helper.double(math.gcd(12, 18)))", "12")

    # ----- things that must be refused -----

    def test_syntax_error(self):
        self.fails("print(1", "SyntaxError", 1, "expected ')'")

    def test_type_error_before_running(self):
        source = 'print("no")\nlet x: int = "a"'
        self.fails(source, "TypeError", 2, "declared int")
        output, _ = self.run_both(self.write("main.rmn", source))
        self.assertEqual(output, [])

    def test_let_cannot_change(self):
        self.fails("let x = 1\nx = 2", "RuntimeError", 2, "cannot change")

    def test_missing_variable(self):
        self.fails("print(y)", "RuntimeError", 1, "does not exist")

    def test_endless_recursion(self):
        self.fails("fn f():\n    return f()\nf()", "RuntimeError", 2, "too many")

    def test_python_is_limited(self):
        self.fails("import py os", "RuntimeError", 1, "allowed list")

    def test_equality_checks_types_inside_lists(self):
        self.prints("""print([1] == [1 == 1])
print([[2]] == [[2]])""", "False", "True")

    def test_huge_string_is_refused(self):
        self.fails("""let mut s = "a"
for i in range(60):
    s = s + s""", "RuntimeError", 3, "too big")

    def test_misplaced_else(self):
        self.fails("""if 1:
    print(1)
    else:
        print(2)""", "SyntaxError", 3, "no matching 'if'")

    def column_of(self, source):
        _, problem = self.run_both(self.write("main.rmn", source))
        return problem["line"], problem["column"]

    def test_columns(self):
        for source, where in [
            ("let x = 2 $ 3", (1, 11)),  # the unknown character
            ('print(1 + "a")', (1, 9)),  # the operator
            ("print(10 + nope)", (1, 12)),  # the missing name
            ("print(1", (1, 8)),  # just after the last thing
            ("if 1 == 1\n    print(1)", (1, 10)),  # where ':' belongs
            ("if 1:\n    let y = [1][9]", (2, 16)),  # inside a block
        ]:
            with self.subTest(source):
                self.assertEqual(self.column_of(source), where)

    # ----- the example files -----

    def test_examples(self):
        examples = os.path.join(ROOT, "examples")
        for name in sorted(os.listdir(examples)):
            with self.subTest(name):
                _, problem = self.run_both(os.path.join(examples, name))
                if name == "error_demo.rmn":  # this one fails on purpose
                    self.assertEqual(problem["line"], 3)
                else:
                    self.assertIsNone(problem)


class ReplTests(unittest.TestCase):
    def typed(self, session, source):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            session.run(source)
        return out.getvalue()

    def test_remembers_and_shows_values(self):
        session = Session()
        self.assertEqual(self.typed(session, "let x = 4"), "")
        self.assertEqual(self.typed(session, "x * 2"), "8\n")
        self.typed(session, "fn hi(n: str):\n    print(n)\n")
        self.assertEqual(self.typed(session, 'hi("yo")'), "yo\n")
        with self.assertRaisesRegex(Exception, "str"):
            session.run("hi(1)")

    def test_unfinished_input(self):
        self.assertTrue(needs_more(["if 1:"]))
        self.assertTrue(needs_more(["print(["]))
        self.assertFalse(needs_more(['print("(")']))
        self.assertFalse(needs_more(["if 1:", "    print(1)", ""]))


class CommandTests(unittest.TestCase):
    def check_json(self, path):
        result = subprocess.run(
            [sys.executable, "ramen.py", "check", path, "--json"],
            cwd=ROOT, capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)

    def test_prints_any_language_when_piped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "u.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write('print("café 日")')
            result = subprocess.run([sys.executable, "ramen.py", "run", path],
                                    cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode("utf-8").strip(), "café 日")

    def test_version_matches_package(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as file:
            package = file.read()
        result = subprocess.run([sys.executable, "ramen.py", "--version"],
                                cwd=ROOT, capture_output=True, text=True)
        version = result.stdout.split()[1]
        self.assertIn(f'version = "{version}"', package)

    def test_check_json_ok(self):
        self.assertEqual(self.check_json("hello.rmn"),
                         (0, {"ok": True, "file": "hello.rmn", "errors": []}))

    def test_check_json_problem(self):
        code, report = self.check_json("no_such_file.rmn")
        self.assertEqual((code, report["ok"]), (1, False))
        self.assertEqual(report["errors"][0]["type"], "FileError")

    def test_json_error(self):
        result = subprocess.run(
            [sys.executable, "ramen.py", "run", "examples/error_demo.rmn", "--json"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stderr)["type"], "RuntimeError")


if __name__ == "__main__":
    unittest.main()

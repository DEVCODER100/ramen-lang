"""Tests for native compilation. Skipped if llvmlite is not installed."""

import contextlib
import importlib.util
import io
import os
import tempfile
import unittest

from ramen import run_file

HAS_LLVM = importlib.util.find_spec("llvmlite") is not None


@unittest.skipUnless(HAS_LLVM, "llvmlite is not installed")
class NativeTests(unittest.TestCase):
    def run_source(self, source, mode):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "main.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write(source)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                problem = run_file(path, "run", mode=mode)
        return out.getvalue().split(), problem

    def same(self, source, *expected):
        """Native code must print what the interpreter prints."""
        self.assertEqual(self.run_source(source, "interpreter"),
                         (list(expected), None))
        self.assertEqual(self.run_source(source, "native"),
                         (list(expected), None))

    def refused(self, source, line, words, kind="NativeError"):
        output, problem = self.run_source(source, "native")
        self.assertIsNotNone(problem, "expected an error")
        self.assertEqual((problem["type"], problem["line"]), (kind, line))
        self.assertIn(words, problem["message"])

    def test_loops_and_if(self):
        self.same("""let mut t = 0
for i in range(2, 6):
    if i != 3:
        t = t + i * 2
let mut k = 0
while k < 3:
    k = k + 1
print(t)
print(k)""", "22", "3")

    def test_functions_and_recursion(self):
        self.same("""fn total(i, n):
    if i > n:
        return 0
    else:
        return i + total(i + 1, n)

fn show(v):
    print(v)

show(total(1, 50))""", "1275")

    def test_nested_loops_and_early_return(self):
        self.same("""fn find(n):
    for i in range(n):
        for j in range(n):
            if i * j == 6:
                return i * 10 + j
    return 0
print(find(5))""", "23")

    def test_unsupported_features(self):
        self.refused('print("a")', 1, "strings")
        self.refused("let a = 1\nprint([a])", 2, "lists")
        self.refused("import py math", 1, "imports")
        self.refused("print(1 == 1)", 1, "true/false")

    def test_errors_found_before_running(self):
        self.refused("let x = 1\nx = 2", 2, "cannot change")
        self.refused("if 0:\n    let y = 1\nprint(y)", 3, "does not exist")
        self.refused("f()\nfn f():\n    print(1)", 1, "does not exist yet")

    def test_overflow_is_reported(self):
        self.refused("""let mut x = 10
for i in range(10):
    x = x * x""", 3, "too big", kind="RuntimeError")

    def test_fix_suggestion_for_overflow(self):
        _, problem = self.run_source("""let mut x = 10
for i in range(10):
    x = x * x""", "native")
        self.assertIn("smaller numbers", problem["fix"])

    def test_endless_recursion(self):
        self.refused("fn f():\n    return f()\nf()", 2, "too many",
                     kind="RuntimeError")


if __name__ == "__main__":
    unittest.main()

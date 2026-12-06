"""Tests for the core language features, one section per feature.
Every program runs on the tree walker AND the VM (they must agree)."""

import contextlib
import importlib.util
import io
import os
import unittest

from ramen import run_file
from tests.helpers import ROOT, ProgramHelpers

HAS_LLVM = importlib.util.find_spec("llvmlite") is not None


class FeatureTests(ProgramHelpers):
    def fails_at(self, source, kind, line, column, words):
        """Like fails(), but the column must match too."""
        self.fails(source, kind, line, words)
        _, problem = self.run_both(self.write("main.rmn", source))
        self.assertEqual(problem["column"], column)

    def native(self, source):
        """Run with --native. Return (printed words, problem)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            problem = run_file(self.write("main.rmn", source), "run", mode="native")
        return out.getvalue().split(), problem

    def native_refuses(self, source, line, words):
        if not HAS_LLVM:
            self.skipTest("llvmlite is not installed")
        _, problem = self.native(source)
        self.assertIsNotNone(problem, "expected an error")
        self.assertEqual((problem["type"], problem["line"]), ("NativeError", line))
        self.assertIn(words, problem["message"])

    # ----- 1. comments -----

    def test_comment_on_its_own_line_and_after_code(self):
        self.prints("# a note\nprint(1) # another note\n# last", "1")

    def test_hash_inside_a_string_is_not_a_comment(self):
        self.prints('print("a # b")\nprint(\'#\')', "a # b", "#")

    def test_comments_inside_blocks_do_not_change_them(self):
        self.prints("if 1 < 2:\n# odd indent\n    print(1)\n        # deeper\n"
                    "    print(2)\n# back\nprint(3)", "1", "2", "3")

    def test_comment_at_end_of_file_without_newline(self):
        self.prints("print(1)\n# the end", "1")

    def test_line_numbers_count_comment_lines(self):
        self.fails_at("# one\n# two\nprint(1 + \"a\")", "TypeError", 3, 9, "cannot")

    def test_comment_native(self):
        if not HAS_LLVM:
            self.skipTest("llvmlite is not installed")
        self.assertEqual(self.native("# hi\nprint(1) # there"), (["1"], None))

    # ----- 2. subtraction and negative numbers -----

    def test_subtraction_and_negatives(self):
        self.prints("print(5 - 3)\nprint(-2)\nprint(3 - -2)\nprint(2 - 3)\nprint(-(1 + 2))",
                    "2", "-2", "5", "-1", "-3")

    def test_subtraction_order(self):
        self.prints("print(10 - 3 - 2)\nprint(2 - 3 * 4)\nprint(-2 * 3)", "5", "-10", "-6")

    def test_negative_variables_and_minus_assign(self):
        self.prints("let x = 4\nlet mut y = -x\ny -= 1\nprint(y)\nprint(-y)", "-5", "5")

    def test_subtracting_text_is_an_error(self):
        self.fails_at('print(5 - "a")', "TypeError", 1, 9, "cannot")

    def test_negating_text_is_an_error(self):
        self.fails_at('let s = "a"\nprint(-s)', "TypeError", 2, 7, "")

    def test_minus_needs_a_value(self):
        self.fails_at("print(5 -)", "SyntaxError", 1, 10, "expected a value")

    def test_minus_native_refused(self):
        self.native_refuses("print(5 - 3)", 1, "subtraction")

    # ----- 3. division and remainder -----
    # RAMEN keeps Python's rules: `//` and `%` round DOWN (-7 // 2 is -4),
    # and `/` always gives a decimal number (7 / 2 is 3.5).

    def test_whole_division_and_remainder(self):
        self.prints("print(7 // 2)\nprint(7 % 3)\nprint(6 // 3)\nprint(0 % 5)\n"
                    "print(2 + 7 % 4 * 2)", "3", "1", "2", "0", "8")

    def test_negative_division_rounds_down(self):
        self.prints("print(-7 // 2)\nprint(7 // -2)\nprint(-7 % 3)\nprint(7 % -3)",
                    "-4", "-4", "2", "-2")

    def test_slash_gives_a_decimal(self):
        self.prints("print(7 / 2)\nprint(6 / 2)", "3.5", "3.0")

    def test_division_by_zero(self):
        for operator in ("/", "//", "%"):
            with self.subTest(operator):
                self.fails_at(f"let x = 0\nprint(5 {operator} x)", "RuntimeError", 2,
                              9, "division by zero")

    def test_division_by_zero_inside_a_function(self):
        self.fails_at("fn half(n, d):\n    return n // d\nprint(half(4, 0))",
                      "RuntimeError", 2, 14, "division by zero")

    def test_division_needs_numbers(self):
        self.fails_at('print("a" // 2)', "TypeError", 1, 11, "cannot use '//'")
        self.fails_at('print(5 % "a")', "TypeError", 1, 9, "cannot use '%'")

    def test_division_needs_a_value(self):
        self.fails_at("print(5 //)", "SyntaxError", 1, 11, "expected a value")

    def test_division_native_refused(self):
        for operator, words in (("/", "division"), ("//", "division"),
                                ("%", "the % operator")):
            with self.subTest(operator):
                self.native_refuses(f"print(7 {operator} 2)", 1, words)


if __name__ == "__main__":
    unittest.main()

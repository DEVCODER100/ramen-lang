"""Tests for the core language features, one section per feature.
Every program runs on the tree walker AND the VM (they must agree)."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest

from ramen import check_file, run_file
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

    # ----- 4. True and False -----

    def test_true_and_false_are_values(self):
        self.prints('print(True)\nprint(False)\nprint(str(True) + "!")\n'
                    "print(True == (1 < 2))\nprint([True, False])",
                    "True", "False", "True!", "True", "[True, False]")

    def test_bool_is_not_an_int(self):
        self.prints("print(True == 1)\nprint(False == 0)", "False", "False")

    def test_bool_variables_and_types(self):
        self.prints("let a: bool = True\nlet mut b = False\nb = a\nprint(b)", "True")

    def test_bool_functions(self):
        self.prints("fn big(n: int) -> bool:\n    return n > 1\nprint(big(2))\nprint(big(0))\n"
                    "fn show(flag: bool):\n    if flag:\n        print(\"on\")\n"
                    "    else:\n        print(\"off\")\nshow(True)\nshow(False)",
                    "True", "False", "on", "off")

    def test_loop_on_a_bool(self):
        self.prints("let mut go = True\nwhile go:\n    print(1)\n    go = False", "1")

    def test_bool_in_int_places_is_a_type_error(self):
        self.fails_at("let c: int = True", "TypeError", 1, 1, "declared int")
        self.fails_at("let mut b = True\nb = 1", "TypeError", 2, 1, "cannot be given int")
        self.fails_at("fn f() -> int:\n    return True\nprint(f())", "TypeError", 2, 5,
                      "must return int, not bool")
        self.fails_at("fn f(flag: bool):\n    print(flag)\nf(1)", "TypeError", 3, 1,
                      "to be bool")

    def test_bool_cannot_do_arithmetic_or_ordering(self):
        self.fails_at("print(True + 1)", "TypeError", 1, 12, "between bool and int")
        self.fails_at("print(True < False)", "TypeError", 1, 12, "between bool and bool")

    def test_wrong_spelling_is_just_a_missing_variable(self):
        self.fails_at("print(true)", "RuntimeError", 1, 7, "does not exist")

    def test_bool_native_refused(self):
        self.native_refuses("let a = True\nprint(a)", 1, "True and False")

    # ----- 5. and, or, not -----

    def test_and_or_not(self):
        self.prints("print(True and False)\nprint(True or False)\nprint(not True)\n"
                    "print(1 < 2 and 2 < 3)\nprint(not 1 > 2)",
                    "False", "True", "False", "True", "True")

    def test_precedence_not_then_and_then_or(self):
        self.prints("print(True or False and False)\nprint((True or False) and False)\n"
                    "print(not False and False)", "True", "False", "False")

    def test_and_or_stop_early(self):
        self.prints('fn noisy(x: bool) -> bool:\n    print("called")\n    return x\n'
                    "print(False and noisy(True))\nprint(True or noisy(True))\n"
                    "print(True and noisy(False))\nprint(False or noisy(True))",
                    "False", "True", "called", "False", "called", "True")

    def test_short_circuit_avoids_a_crash(self):
        self.prints("let n = 0\nprint(n != 0 and 10 // n > 1)\n"
                    "print(n == 0 or 10 // n > 1)", "False", "True")

    def test_the_other_side_still_runs_when_needed(self):
        self.fails_at("let n = 0\nprint(n == 0 and 10 // n > 1)", "RuntimeError", 2, 21,
                      "division by zero")

    def test_logic_result_is_a_bool_for_the_checker(self):
        self.prints("let x: bool = 1 < 2 and 3 > 2\nprint(x)", "True")
        self.fails_at("let y: int = 1 < 2 and 3 > 2", "TypeError", 1, 1, "declared int")

    def test_logic_operators_need_operands(self):
        self.fails_at("print(True and)", "SyntaxError", 1, 15, "expected a value")
        self.fails_at("print(not)", "SyntaxError", 1, 10, "expected a value")

    def test_logic_native_refused(self):
        self.native_refuses("if 1 < 2 and 2 < 3:\n    print(1)", 1, "'and'")
        self.native_refuses("if not 1 < 2:\n    print(1)", 1, "'not'")

    # ----- 6. elif -----

    def test_elif_picks_the_first_true_branch(self):
        self.prints('fn grade(n: int) -> str:\n    if n >= 90:\n        return "A"\n'
                    '    elif n >= 80:\n        return "B"\n    elif n >= 70:\n'
                    '        return "C"\n    else:\n        return "F"\n'
                    "print(grade(95))\nprint(grade(85))\nprint(grade(75))\nprint(grade(1))",
                    "A", "B", "C", "F")

    def test_elif_without_else_may_run_nothing(self):
        self.prints("let x = 5\nif x > 9:\n    print(1)\nelif x > 7:\n    print(2)\n"
                    "print(3)", "3")

    def test_only_one_branch_runs(self):
        self.prints("if 1 < 2:\n    print(1)\nelif 2 < 3:\n    print(2)\nelse:\n    print(3)",
                    "1")

    def test_elif_condition_is_not_evaluated_early(self):
        self.prints("let n = 0\nif n == 0:\n    print(1)\nelif 10 // n > 1:\n    print(2)",
                    "1")

    def test_elif_without_if_is_an_error(self):
        self.fails_at("elif True:\n    print(1)", "SyntaxError", 1, 1, "no matching 'if'")

    def test_elif_after_else_is_an_error(self):
        self.fails_at("if True:\n    print(1)\nelse:\n    print(2)\nelif True:\n    print(3)",
                      "SyntaxError", 5, 1, "no matching 'if'")

    def test_elif_needs_a_condition(self):
        self.fails_at("if True:\n    print(1)\nelif:\n    print(2)", "SyntaxError", 3, 5,
                      "expected a value")

    def test_elif_function_must_return_on_every_path(self):
        self.fails_at("fn f(n) -> int:\n    if n > 1:\n        return 1\n"
                      "    elif n > 0:\n        return 2\nprint(f(1))",
                      "TypeError", 1, 1, "can end without 'return'")

    def test_elif_native_works(self):
        if not HAS_LLVM:
            self.skipTest("llvmlite is not installed")
        source = "let x = 5\nif x < 3:\n    print(1)\nelif x < 9:\n    print(2)\nelse:\n    print(3)"
        self.assertEqual(self.native(source), (["2"], None))

    # ----- 7. break and continue -----

    def test_break_and_continue_in_while(self):
        self.prints("let mut i = 0\nwhile i < 10:\n    i += 1\n    if i % 2 == 0:\n"
                    "        continue\n    if i > 7:\n        break\n    print(i)",
                    "1", "3", "5", "7")

    def test_break_and_continue_in_for(self):
        self.prints("for n in [1, 2, 3, 4]:\n    if n == 3:\n        break\n    print(n)\n"
                    "for n in range(5):\n    if n % 2 == 1:\n        continue\n    print(n)",
                    "1", "2", "0", "2", "4")

    def test_break_only_leaves_the_inner_loop(self):
        self.prints("for a in [1, 2]:\n    for b in [1, 2, 3]:\n        if b == 2:\n"
                    "            break\n        print(a * 10 + b)", "11", "21")

    def test_while_true_with_break(self):
        self.prints("let mut i = 0\nwhile True:\n    i += 1\n    if i == 3:\n"
                    "        break\nprint(i)", "3")

    def test_break_outside_a_loop_is_an_error(self):
        self.fails_at("break", "SyntaxError", 1, 1, "only works inside a loop")
        self.fails_at("continue", "SyntaxError", 1, 1, "only works inside a loop")
        self.fails_at("if True:\n    break", "SyntaxError", 2, 5, "'break' only works")

    def test_break_in_a_function_inside_no_loop_is_an_error(self):
        self.fails_at("fn f():\n    break", "SyntaxError", 2, 5, "only works inside a loop")

    def test_function_defined_beside_a_loop_cannot_use_its_break(self):
        self.fails_at("while True:\n    break\nfn f():\n    continue", "SyntaxError", 4, 5,
                      "'continue' only works")

    def test_break_must_end_the_line(self):
        self.fails_at("while True:\n    break now", "SyntaxError", 2, 11, "a new line")

    def test_break_native_refused(self):
        self.native_refuses("let mut i = 0\nwhile i < 5:\n    i = i + 1\n    break", 4, "break")
        self.native_refuses("let mut i = 0\nwhile i < 5:\n    continue", 3, "continue")

    # ----- B1. changing one list item: items[0] = 5 -----

    def test_change_one_item(self):
        self.prints("let mut a = [1, 2, 3]\na[0] = 5\na[-1] = 9\nprint(a)\n"
                    "a[1] = a[0] + a[2]\nprint(a)", "[5, 2, 9]", "[5, 14, 9]")

    def test_change_item_in_a_loop_and_in_a_function(self):
        self.prints("fn double_all(items: list):\n    for i in range(len(items)):\n"
                    "        items[i] = items[i] * 2\n"
                    "let mut a = [1, 2, 3]\ndouble_all(a)\nprint(a)", "[2, 4, 6]")

    def test_item_can_change_to_another_type(self):
        self.prints('let mut a = [1, 2]\na[0] = "x"\nprint(a)', "['x', 2]")

    def test_change_item_of_a_nested_list(self):
        self.prints("let mut grid = [[1, 2], [3, 4]]\ngrid[1][0] = 9\nprint(grid)",
                    "[[1, 2], [9, 4]]")

    def test_change_item_needs_let_mut(self):
        self.fails_at("let a = [1, 2]\na[0] = 5", "RuntimeError", 2, 2, "cannot change 'a'")

    def test_change_item_out_of_range(self):
        self.fails_at("let mut a = [1, 2]\na[2] = 5", "RuntimeError", 2, 2,
                      "index 2 is out of range (length is 2)")
        self.fails_at("let mut a = [1, 2]\na[-3] = 5", "RuntimeError", 2, 2, "out of range")
        self.fails_at("let mut a = []\na[0] = 1", "RuntimeError", 2, 2, "out of range")

    def test_change_item_type_errors_are_found_before_running(self):
        self.fails_at('let mut a = [1]\nprint(7)\na["x"] = 5', "TypeError", 3, 2,
                      "index must be an int, not str")
        self.fails_at('let mut s = "abc"\ns[0] = "x"', "TypeError", 2, 2,
                      "cannot change an item of type str")
        self.fails_at("let mut n = 5\nn[0] = 1", "TypeError", 2, 2, "type int")
        _, problem = self.run_both(self.write("main.rmn", 'let mut a = [1]\nprint(7)\na["x"] = 5'))
        self.assertEqual(problem["type"], "TypeError")  # nothing was printed first

    def test_change_item_native_refused(self):
        self.native_refuses("let mut a = [1]\na[0] = 2", 1, "lists")

    # ----- B2. .append(x) -----

    def test_append(self):
        self.prints("let mut a = [1]\na.append(2)\na.append(3)\nprint(a)\n"
                    "let mut e = []\ne.append(\"x\")\nprint(e)", "[1, 2, 3]", "['x']")

    def test_append_in_a_loop(self):
        self.prints("let mut a = []\nfor i in range(4):\n    a.append(i * i)\nprint(a)",
                    "[0, 1, 4, 9]")

    def test_append_to_a_nested_list_and_to_the_same_list_twice(self):
        self.prints("let mut a = [[1]]\na[0].append(2)\nlet mut b = []\nb.append(b)\n"
                    "print(a)", "[[1, 2]]")

    def test_append_needs_let_mut(self):
        self.fails_at("let a = [1]\na.append(2)", "RuntimeError", 2, 2, "cannot change 'a'")

    def test_append_needs_exactly_one_argument(self):
        self.fails_at("let mut a = [1]\na.append()", "TypeError", 2, 2, "needs 1 argument")
        self.fails_at("let mut a = [1]\na.append(1, 2)", "TypeError", 2, 2, "needs 1 argument")

    def test_append_is_not_a_value(self):
        self.fails_at("let mut a = [1]\nlet b = a.append(2)", "TypeError", 2, 10,
                      "'append' is a statement")
        self.fails_at("let mut a = [1]\nprint(a.append(2))", "TypeError", 2, 8,
                      "gives no value")

    def test_a_class_may_have_its_own_append(self):
        self.prints("class Bag:\n    fn append(self, x):\n        return x\n"
                    "let b = Bag()\nprint(b.append(5))", "5")

    def test_append_on_text_is_an_error(self):
        self.fails_at('let mut s = "ab"\ns.append("c")', "TypeError", 2, 2,
                      "no method 'append'")

    def test_append_native_refused(self):
        self.native_refuses("let mut a = [1]\na.append(2)", 1, "lists")

    # ----- B3. 64-bit integers -----

    BIG = "9223372036854775807"  # the largest int
    SMALL = "-9223372036854775807 - 1"  # the smallest int (-9223372036854775808)

    def test_the_edges_of_64_bits_work(self):
        self.prints(f"print({self.BIG})\nprint(-9223372036854775808)\nprint({self.SMALL})\n"
                    f"print({self.BIG} + 0)\nprint({self.BIG} - {self.BIG})\n"
                    "print(4611686018427387903 * 2)\nprint(- -5)\n"
                    "print(- -9223372036854775807)",
                    "9223372036854775807", "-9223372036854775808", "-9223372036854775808",
                    "9223372036854775807", "0", "9223372036854775806", "5",
                    "9223372036854775807")

    def test_overflow_in_each_operator(self):
        cases = [(f"{self.BIG} + 1", 27), (f"-{self.BIG} - 2", 28),
                 ("4611686018427387904 * 2", 27)]
        for source, column in cases:
            with self.subTest(source):
                self.fails_at(f"print({source})", "RuntimeError", 1, column,
                              "integer overflow")

    def test_overflow_of_negating_and_dividing_the_smallest_int(self):
        self.fails_at(f"let m = {self.SMALL}\nprint(-m)", "RuntimeError", 2, 7,
                      "integer overflow")
        self.fails_at(f"let m = {self.SMALL}\nprint(m // -1)", "RuntimeError", 2, 9,
                      "integer overflow")
        self.prints(f"let m = {self.SMALL}\nprint(m % -1)\nprint(m + 1)", "0",
                    "-9223372036854775807")

    def test_overflow_in_a_loop_stops_the_program(self):
        self.fails_at("let mut x = 1\nfor i in range(70):\n    x *= 2\nprint(x)",
                      "RuntimeError", 3, 7, "integer overflow")
        self.fails_at(f"let mut x = {self.BIG}\nx += 1", "RuntimeError", 2, 3,
                      "integer overflow")

    def test_overflow_inside_a_function_and_an_fstring(self):
        self.fails_at("fn f(n: int) -> int:\n    return n * 4611686018427387904\n"
                      "print(f(1))\nprint(f(2))", "RuntimeError", 2, 14, "integer overflow")
        self.fails_at(f'print(f"{{{self.BIG} + 1}}")', "RuntimeError", 1, 30,
                      "integer overflow")

    def test_a_number_in_the_source_that_is_too_big(self):
        # a RuntimeError when its line runs: the lines before it still print
        self.fails_at("print(1)\nprint(9223372036854775808)", "RuntimeError", 2, 7,
                      "integer overflow")
        self.fails_at("print(-9223372036854775809)", "RuntimeError", 1, 7, "integer overflow")
        self.fails_at("print(- -9223372036854775808)", "RuntimeError", 1, 7,
                      "integer overflow")
        self.fails_at("print(" + "9" * 5000 + ")", "RuntimeError", 1, 7, "integer overflow")
        output, _ = self.run_both(self.write("main.rmn", "print(1)\nprint(9223372036854775808)"))
        self.assertEqual(output, ["1"])

    def test_the_message_names_the_limits(self):
        _, problem = self.run_both(self.write("main.rmn", f"print({self.BIG} + 1)"))
        self.assertIn("64-bit", problem["message"])
        self.assertIn("-9223372036854775808", problem["message"])
        self.assertIn("smaller numbers", problem["fix"])

    def test_int_function_and_parse_int(self):
        self.prints('print(int("9223372036854775807"))\nprint(parse_int("99999999999999999999"))'
                    '\nprint(parse_int("5"))',
                    "9223372036854775807",
                    'Err("\'99999999999999999999\' does not fit in 64 bits")',
                    "Ok(5)")
        self.fails_at('print(int("9223372036854775808"))', "RuntimeError", 1, 7,
                      "integer overflow")
        self.fails_at('print(int("1" + "0" * 5000))', "RuntimeError", 1, 7, "integer overflow")
        self.fails_at('print(int("abc"))', "RuntimeError", 1, 7, "cannot turn")
        self.fails_at("let big = 1000000.0 * 1000000.0 * 1000000.0 * 1000.0\nprint(int(big))",
                      "RuntimeError", 2, 7, "integer overflow")

    def test_decimals_are_not_limited(self):
        self.prints(f"print({self.BIG} + 1.5)\nprint(2 * 0.5)", "9.223372036854776e+18", "1.0")

    def test_library_functions_obey_the_rule(self):
        self.prints("import py math\nprint(math.factorial(20))", "2432902008176640000")
        self.fails_at("import py math\nprint(math.factorial(21))", "RuntimeError", 2, 7,
                      "integer overflow")
        self.fails_at("import py math\nprint(math.lcm(4611686018427387904, 3))",
                      "RuntimeError", 2, 7, "integer overflow")
        self.fails_at("import math\nlet big = 1000000.0 * 1000000.0 * 1000000.0 * 1000.0\n"
                      "print(math.floor(big))", "RuntimeError", 3, 7, "integer overflow")
        self.fails_at('import json\nprint(json.parse("99999999999999999999"))',
                      "RuntimeError", 2, 7, "integer overflow")

    def test_overflow_is_a_run_error_not_a_check_error(self):
        # `check` does not run the program, so it cannot see an overflow
        output, problem = self.run_both(self.write("main.rmn", f"print({self.BIG} + 1)"))
        self.assertEqual((output, problem["type"]), ([], "RuntimeError"))

    # ----- B4. `check` reports ALL errors -----

    def check_all(self, source):
        """The list of problems that `ramen check` finds in this source."""
        return check_file(self.write("main.rmn", source))

    def places(self, source):
        return [(p["type"], p["line"], p["column"]) for p in self.check_all(source)]

    def test_all_syntax_errors_are_listed(self):
        self.assertEqual(self.places("let a = 1 +\nprint(a)\nif a ==:\n    print(1)\n"
                                     "print(5 5)\nprint(2)"),
                         [("SyntaxError", 1, 12), ("SyntaxError", 3, 8),
                          ("SyntaxError", 5, 9)])

    def test_each_problem_has_a_message_and_a_fix(self):
        for problem in self.check_all("let a = 1 +\nprint(5 5)"):
            self.assertTrue(problem["message"])
            self.assertTrue(problem["fix"])
        self.assertIn("expected a value", self.check_all("let a = 1 +\nprint(5 5)")[0]["message"])

    def test_the_block_under_a_broken_line_is_skipped(self):
        # only the 'if' line is wrong: its body must not cause more errors
        self.assertEqual(self.places("if 1 ==:\n    print(1)\n    print(2)\nprint(3)"),
                         [("SyntaxError", 1, 8)])

    def test_errors_inside_blocks_and_after_them(self):
        source = ("fn f(n: int) -> int:\n    let x = 1 +\n    return x\n"
                  "while True:\n    print(5 5)\n    break\nprint(1 +)")
        self.assertEqual(self.places(source),
                         [("SyntaxError", 2, 16), ("SyntaxError", 5, 13),
                          ("SyntaxError", 7, 10)])

    def test_every_bad_character_is_listed(self):
        self.assertEqual(self.places("let a = $\nprint(1)\nlet b = ?\nprint(\"open)"),
                         [("SyntaxError", 1, 9), ("SyntaxError", 3, 9), ("SyntaxError", 4, 7)])

    def test_all_type_errors_are_listed(self):
        source = ('let a: int = "x"\nlet b = 1\nb = "s"\nfn f(n: int) -> int:\n'
                  '    return "no"\nprint(1 + "a")\nprint(f("z"))\nlet ok = 5')
        self.assertEqual(self.places(source),
                         [("TypeError", 1, 1), ("TypeError", 3, 1), ("TypeError", 5, 5),
                          ("TypeError", 6, 9), ("TypeError", 7, 7)])

    def test_syntax_errors_come_before_type_errors(self):
        # type errors only show up once the syntax is right
        found = self.places('let a: int = "x"\nprint(1 +)')
        self.assertEqual(found, [("SyntaxError", 2, 10)])
        self.assertEqual(self.places('let a: int = "x"\nprint(1)'), [("TypeError", 1, 1)])

    def test_a_good_file_has_no_problems(self):
        self.assertEqual(self.check_all("let a = 1\nprint(a)"), [])

    def test_one_error_still_gives_one_problem(self):
        self.assertEqual(self.places("print(1 +)"), [("SyntaxError", 1, 10)])

    def test_the_list_stops_at_twenty(self):
        self.assertEqual(len(self.check_all("print(1 +)\n" * 50)), 20)
        self.assertEqual(len(self.check_all("let a: int = 'x'\n" * 50)), 20)

    def test_missing_file_is_one_file_error(self):
        problems = check_file(os.path.join(self.folder, "nothing.rmn"))
        self.assertEqual([p["type"] for p in problems], ["FileError"])

    def test_run_still_stops_at_the_first_error(self):
        _, problem = self.run_both(self.write("main.rmn", "print(1 +)\nprint(5 5)"))
        self.assertEqual((problem["type"], problem["line"]), ("SyntaxError", 1))

    def command(self, source, *flags):
        path = self.write("main.rmn", source)
        return subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), "check",
                               path, *flags], capture_output=True, text=True,
                              encoding="utf-8")

    def test_json_report_lists_every_error(self):
        result = self.command("let a = 1 +\nprint(5 5)", "--json")
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(report["ok"])
        self.assertEqual([(e["line"], e["column"]) for e in report["errors"]],
                         [(1, 12), (2, 9)])
        self.assertTrue(all(e["fix"] and e["message"] and e["type"] for e in report["errors"]))

    def test_json_report_when_all_is_fine(self):
        result = self.command("print(1)", "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["errors"], [])
        self.assertTrue(json.loads(result.stdout)["ok"])

    def test_text_report_shows_every_error_and_a_count(self):
        result = self.command("let a = 1 +\nprint(5 5)")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("SyntaxError:"), 2)
        self.assertIn("2 problems found", result.stderr)
        self.assertNotIn("problems found", self.command("print(1 +)").stderr)
        self.assertEqual(self.command("print(1)").stdout.strip(), "OK")

    def test_division_native_refused(self):
        for operator, words in (("/", "division"), ("//", "division"),
                                ("%", "the % operator")):
            with self.subTest(operator):
                self.native_refuses(f"print(7 {operator} 2)", 1, words)


class PrintOrder(ProgramHelpers):
    def test_print_arguments_are_evaluated_before_any_is_shown(self):
        # the list is the same object, not a snapshot, so the first argument shows the popped list
        self.prints("let mut xs = [1, 2, 3]\nprint(xs, xs.pop())", "[1, 2] 3")
        self.prints("let mut xs = [1]\nprint(xs.pop(), xs)", "1 []")


class BuiltinErrors(ProgramHelpers):
    """The built-ins give exact errors; no Python exception is turned into a guess."""

    def messages(self, code):
        output, problem = self.run_both(self.write("b.rmn", code))
        self.assertIsNone(problem)
        return output

    def test_overflow_and_nan_in_builtins(self):
        calls = ("sum([9223372036854775807, 1])", "abs(-9223372036854775807 - 1)",
                 'round(float("inf"))', 'round(float("nan"))')
        template = "try:\n    print({})\nexcept e:\n    print(e.message[:16])"
        code = "\n".join(template.format(call) for call in calls)
        self.assertEqual(self.messages(code), ["integer overflow", "integer overflow",
                                               "cannot round inf", "cannot round nan"])


    def test_method_arguments_have_exact_errors(self):
        cases = (('"a".find(1)', "find failed: the argument must be a str"),
                 ('"a".startswith(1)', "startswith failed: the argument must be a str"),
                 ('"a".endswith([1])', "endswith failed: the argument must be a str"),
                 ('"a".count(2)', "count failed: the argument must be a str"),
                 ('"a".split(1)', "split failed: the separator must be a str"),
                 ('"a".replace(1, "b")', "replace failed: the old text must be a str"),
                 ('"a".replace("a", 2)', "replace failed: the new text must be a str"),
                 ('{"a": 1}.pop([1])',
                  "pop failed: the key must be a number, string or bool"))
        template = "try:\n    print({})\nexcept e:\n    print(e.message)"
        code = "\n".join(template.format(call) for call, _ in cases)
        self.assertEqual(self.messages(code), [message for _, message in cases])

    def test_method_call_has_no_catch_all(self):
        with open(os.path.join(ROOT, "interpreter.py"), encoding="utf-8") as file:
            source = file.read()
        self.assertNotIn("got the wrong type of value", source.split("def call_method")[1]
                         .split("# ----- types -----")[0])


if __name__ == "__main__":
    unittest.main()

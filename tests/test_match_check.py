"""Step 3c (the author's decision): in an ANNOTATED function a `match` must handle every value,
like Rust. On an Option or a Result that was already the rule; now a match on an int, a str or
a float needs a catch-all (`case _:` or a name), and a match on a bool needs True and False (or
a catch-all). Loose code is unchanged: there a match with no matching case still stops at run
time. Every program runs on both engines (they must agree)."""

import json
import subprocess
import sys

from tests.helpers import ROOT
from tests.test_strict_rules import StrictHelpers

EVERY = "must handle every value: end it with 'case _:' (or a name)"


class MatchCheck(StrictHelpers):
    def test_an_int_match_needs_a_catch_all(self):
        problem = self.strict_error('fn f(n: int) -> str:\n    match n:\n        case 1:\n'
                                    '            return "one"\n    return "?"\nprint(f(1))',
                                    "this match on an int " + EVERY, 2)
        self.assertEqual(problem["column"], 5)
        self.assertIn("case _:", problem["fix"])

    def test_str_and_float_too(self):
        self.strict_error('fn f(s: str) -> None:\n    match s:\n        case "a":\n'
                          '            print(1)\nf("a")', "this match on a str " + EVERY, 2)
        self.strict_error('fn f(x: float) -> None:\n    match x:\n        case 1.5:\n'
                          '            print(1)\nf(1.5)', "this match on a float " + EVERY, 2)

    def test_a_guarded_catch_all_is_not_enough(self):
        self.strict_error('fn f(n: int) -> None:\n    match n:\n        case 1:\n'
                          '            print(1)\n        case _ if n > 3:\n            print(2)\n'
                          'f(1)', EVERY, 2)

    def test_a_bool_needs_true_and_false(self):
        self.strict_error("fn f(b: bool) -> int:\n    match b:\n        case True:\n"
                          "            return 1\n    return 0\nprint(f(True))",
                          "this match on a bool must handle True and False", 2)

    def test_complete_matches_are_fine(self):
        self.prints("fn f(b: bool) -> int:\n    match b:\n        case True:\n            return 1\n"
                    "        case False:\n            return 0\n"
                    "fn g(n: int) -> str:\n    match n:\n        case 1:\n            return \"one\"\n"
                    "        case _:\n            return \"many\"\n"
                    "fn h(s: str) -> str:\n    match s:\n        case \"a\":\n            return s\n"
                    "        case other:\n            return other + \"!\"\n"
                    "print(f(False), g(1), g(5), h(\"a\"), h(\"b\"))", "0 one many a b!")

    def test_loose_code_is_unchanged(self):
        self.fails("fn f(n):\n    match n:\n        case 1:\n            return 1\n    return 0\n"
                   "print(f(1))\nprint(f(2))\n", "RuntimeError", 2, "no case matches the value 2")
        self.fails('match "x":\n    case "y":\n        print(1)\n', "RuntimeError", 1,
                   "no case matches the value 'x'")

    def test_check_json_lists_it(self):
        path = self.write("main.rmn", "fn f(n: int) -> None:\n    match n:\n        case 1:\n"
                                      "            print(1)\n")
        done = subprocess.run([sys.executable, "ramen.py", "check", "--json", path],
                              capture_output=True, text=True, cwd=ROOT, encoding="utf-8")
        self.assertEqual(done.returncode, 1)
        error = json.loads(done.stdout)["errors"][0]
        self.assertEqual((error["line"], error["column"]), (2, 5))
        self.assertIn(EVERY, error["message"])
        self.assertIn("case _:", error["fix"])


if __name__ == "__main__":
    import unittest
    unittest.main()

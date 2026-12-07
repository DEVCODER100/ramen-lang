"""Step 3c, decision 2: inside an ANNOTATED function, giving a new value to a name that is not
`let mut` (a parameter, a loop variable, a case name, a plain `let`) is a check-time error with a
line, a column, a message and a fix. Loose code behaves exactly as before: a runtime error.
Every program runs on both engines (they must agree)."""

import json
import os
import subprocess
import sys

from tests.helpers import ROOT
from tests.test_strict_rules import StrictHelpers

WORDS = "only a 'let mut' variable can be given a new value"


class LetMutCheck(StrictHelpers):
    def test_a_plain_let(self):
        problem = self.strict_error("fn f() -> int:\n    let x = 1\n    x = 2\n    return x\n"
                                    "print(f())", WORDS, 3)
        self.assertEqual(problem["column"], 5)
        self.assertIn("cannot change 'x'", problem["message"])
        self.assertIn("Write `let mut`", problem["fix"])

    def test_a_parameter_and_compound_assignment(self):
        self.strict_error("fn f(n: int) -> int:\n    n += 1\n    return n\nprint(f(1))", WORDS, 2)

    def test_a_loop_variable(self):
        self.strict_error("fn f() -> None:\n    for i in range(3):\n        i = 5\nf()", WORDS, 3)

    def test_a_case_name(self):
        self.strict_error("fn f(o: Option[int]) -> int:\n    match o:\n        case Some(n):\n"
                          "            n = 2\n            return n\n        case None:\n"
                          "            return 0\nprint(f(None))", WORDS, 4)

    def test_let_mut_is_fine(self):
        self.prints("fn f(start: int) -> int:\n    let mut n = start\n    n += 1\n"
                    "    for i in range(2):\n        n = n * 2\n    return n\nprint(f(1))", "8")

    def test_loose_code_is_unchanged(self):
        """Not annotated: still the runtime error, on both engines."""
        self.fails("fn f(n):\n    let x = 1\n    x = 2\n    return x\nprint(f(1))",
                   "RuntimeError", 3, "cannot change 'x'")
        self.fails("let y = 1\ny = 2\n", "RuntimeError", 2, "cannot change 'y'")

    def test_check_json_lists_it(self):
        path = self.write("main.rmn", "fn f() -> int:\n    let x = 1\n    x = 2\n    return x\n")
        done = subprocess.run([sys.executable, "ramen.py", "check", "--json", path],
                              capture_output=True, text=True, cwd=ROOT, encoding="utf-8")
        self.assertEqual(done.returncode, 1)
        data = json.loads(done.stdout)
        self.assertFalse(data["ok"])
        error = data["errors"][0]
        self.assertEqual((error["type"], error["line"], error["column"]), ("TypeError", 3, 5))
        self.assertIn(WORDS, error["message"])
        self.assertIn("let mut", error["fix"])


if __name__ == "__main__":
    import unittest
    unittest.main()

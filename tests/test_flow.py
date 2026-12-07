"""Flow analysis: which code can run, and does a function return on every REACHABLE path?
(Step 3a, prep commit 2.)"""

import unittest

from checker import RamenTypeError, check
from lexer import lex
from parser import parse
from tests.helpers import ProgramHelpers


def accepted(source):
    try:
        check(parse(lex(source)))
    except RamenTypeError as error:
        return str(error)
    return None


class FlowTests(ProgramHelpers):
    def ok(self, source):
        self.assertIsNone(accepted(source))

    def bad(self, source):
        message = accepted(source)
        self.assertIsNotNone(message, "expected 'can end without return'")
        self.assertIn("can end without 'return'", message)

    # ----- while true -----

    def test_while_true_with_a_return_never_ends(self):
        self.ok("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        if n > 3:\n"
                "            return n\n        n += 1\n")

    def test_while_true_without_return_or_break_never_ends(self):
        self.ok("fn f() -> int:\n    while True:\n        pass\n")

    def test_while_true_with_a_break_can_end(self):
        self.bad("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        if n > 3:\n"
                 "            break\n        n += 1\n")

    def test_break_deep_inside_ifs_still_counts(self):
        self.bad("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        if n > 3:\n"
                 "            if n > 5:\n                break\n            n += 2\n"
                 "        n += 1\n")

    def test_a_break_after_a_return_is_unreachable(self):
        self.ok("fn f() -> int:\n    while True:\n        return 1\n        break\n")

    def test_a_break_in_an_inner_loop_does_not_end_the_outer(self):
        self.ok("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        for i in range(3):\n"
                "            if i == n:\n                break\n        n += 1\n")

    def test_a_break_in_an_inner_while_true_does_not_end_the_outer(self):
        self.ok("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        while True:\n"
                "            break\n        n += 1\n")

    def test_the_inner_loop_ends_but_then_the_outer_breaks(self):
        self.bad("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        while True:\n"
                 "            break\n        break\n")

    def test_a_loop_with_a_condition_can_always_end(self):
        self.bad("fn f(start: int) -> int:\n    let mut n = start\n    while n > 0:\n        return 1\n")

    def test_while_true_then_nothing_after_it_is_needed(self):
        self.ok("fn f() -> int:\n    while True:\n        pass\n    print(1)\n")

    def test_a_for_loop_can_always_end(self):
        self.bad("fn f() -> int:\n    for i in range(3):\n        return i\n")

    # ----- continue and unreachable code -----

    def test_continue_does_not_end_the_loop(self):
        self.ok("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        n += 1\n"
                "        if n < 3:\n            continue\n        return n\n")

    def test_code_after_return_is_unreachable(self):
        self.ok("fn f() -> int:\n    return 1\n    print(2)\n")

    def test_code_after_an_if_that_always_returns_is_unreachable(self):
        self.ok("fn f(a: bool) -> int:\n    if a:\n        return 1\n    else:\n"
                "        return 2\n    print(3)\n")

    def test_a_return_inside_a_break_loop_does_not_count(self):
        # the loop can leave by 'break', and then the function ends without a return
        self.bad("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        if n > 2:\n"
                 "            return n\n        else:\n            break\n")

    def test_all_branches_return_after_a_loop(self):
        self.ok("fn f(start: int) -> int:\n    let mut n = start\n    while True:\n        if n > 3:\n"
                "            break\n        n += 1\n    return n\n")

    def test_if_without_else_can_end(self):
        self.bad("fn f(a: bool) -> int:\n    if a:\n        return 1\n")

    def test_elif_chain_needs_an_else(self):
        self.bad("fn f(a: int) -> int:\n    if a > 1:\n        return 1\n"
                 "    elif a > 0:\n        return 2\n")
        self.ok("fn f(a: int) -> int:\n    if a > 1:\n        return 1\n"
                "    elif a > 0:\n        return 2\n    else:\n        return 3\n")

    def test_match_that_covers_everything(self):
        self.ok("fn f(o: Option[int]) -> int:\n    match o:\n        case Some(x):\n"
                "            return x\n        case None:\n            return 0\n")

    def test_methods_follow_the_same_rule(self):
        self.ok("class A:\n    fn m(self, start: int) -> int:\n        let mut n = start\n        while True:\n"
                "            if n > 2:\n                return n\n            n += 1\n")


if __name__ == "__main__":
    unittest.main()

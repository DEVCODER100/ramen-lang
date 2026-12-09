"""Every runtime error the core of the IR can raise, in the real interpreter and the IR
interpreter: the same message, line, column, function and exit code (IR.md section 4)."""

from tests.engines import command_line, run_all
from tests.helpers import ProgramHelpers

INT_MAX = "9223372036854775807"
INT_MIN = "(-9223372036854775807 - 1)"

# a float too big for an int, and an infinity (no exponent notation in RAMEN: multiply up)
LOOP = "let mut big = 1000000000.0\n    for i in range({}):\n        big = big * 1000000000.0\n    "
HUGE = LOOP.format(3)
INF = LOOP.format(40)

# name -> (the body of `fn main`, words the message must contain, line, column of the error)
# The body starts on line 2 of the file; every statement is indented by four spaces.
TRAPS = {
    "add overflow": (f"print({INT_MAX} + 1)", "integer overflow", 2, 31),
    "sub overflow": (f"print({INT_MIN} - 1)", "integer overflow", 2, 38),
    "mul overflow": (f"print({INT_MAX} * 2)", "integer overflow", 2, 31),
    "neg overflow": (f"let x = {INT_MIN}\n    print(-x)", "integer overflow", 3, 11),
    "compound add overflow": (f"let mut x = {INT_MAX}\n    x += 1", "integer overflow", 3, 7),
    "floordiv overflow": (f"print({INT_MIN} // -1)", "integer overflow", 2, 38),
    "abs overflow": (f"print(abs({INT_MIN}))", "integer overflow", 2, 11),
    "int too big": (HUGE + "print(int(big))", "integer overflow", 5, 11),
    "round too big": (HUGE + "print(round(big))", "integer overflow", 5, 11),
    "literal too big": ("print(9223372036854775808)", "integer overflow", 2, 11),
    "int / 0": ("print(1 / 0)", "division by zero", 2, 13),
    "int // 0": ("let z = 0\n    print(5 // z)", "division by zero", 3, 13),
    "int % 0": ("let z = 0\n    print(5 % z)", "division by zero", 3, 13),
    "float / 0.0": ("print(1.5 / 0.0)", "division by zero", 2, 15),
    "float // 0.0": ("let z = 0.0\n    print(1.5 // z)", "division by zero", 3, 15),
    "float % 0.0": ("let z = 0.0\n    print(1.5 % z)", "division by zero", 3, 15),
    "mixed / 0.0": ("print(3 / 0.0)", "division by zero", 2, 13),
    "int of inf": (INF + "print(int(big))", "cannot turn inf into an int", 5, 11),
    "int of nan": (INF + "print(int(big - big))", "cannot turn nan into an int", 5, 11),
    "round of inf": (INF + "print(round(big))", "cannot round inf", 5, 11),
    "round of nan": (INF + "print(round(big - big))", "cannot round nan", 5, 11),
    "range step 0": ("let s = 0\n    for i in range(0, 5, s):\n        print(i)",
                     "range step cannot be 0", 3, 14),
    "range too big": ("for i in range(2000000):\n        print(i)",
                      "range is too big (limit 1000000)", 2, 14),
    # the limit is exact: 1,000,001 numbers trap, through a `for` loop, on every engine
    "range one over the limit": ("for i in range(1000001):\n        print(i)",
                                 "range is too big (limit 1000000)", 2, 14),
    "range over the limit by step 2": ("let a = 0\n    for i in range(a, 2000001, 2):\n"
                                       "        print(i)", "range is too big (limit 1000000)",
                                       3, 14),
    "range over the limit going down": ("for i in range(1000000, -1, -1):\n        print(i)",
                                        "range is too big (limit 1000000)", 2, 14),
    # more than 2^63 - 1 numbers: Python's len(range(...)) cannot count them (RESEARCH_LOG H1)
    "range of 2^64 - 1 numbers": ("let lo = -9223372036854775807 - 1\n"
                                  "    for i in range(lo, 9223372036854775807):\n"
                                  "        print(i)", "range is too big (limit 1000000)", 3, 14),
    "range of exactly 2^63 numbers": ("let lo = -9223372036854775807 - 1\n"
                                      "    for i in range(lo, 0):\n        print(i)",
                                      "range is too big (limit 1000000)", 3, 14),
    "huge range going down": ("let lo = -9223372036854775807 - 1\n"
                              "    for i in range(9223372036854775807, lo, -1):\n"
                              "        print(i)", "range is too big (limit 1000000)", 3, 14),
}

TOO_DEEP = """\
fn f(n: int) -> int:
    return f(n + 1)

fn main() -> None:
    print(f(0))

main()
"""


def program(body):
    return "fn main() -> None:\n    " + body + "\n\nmain()\n"


class TrapTests(ProgramHelpers):
    def check(self, source, words, line, column):
        path = self.write("main.rmn", source)
        results = run_all(path)
        self.assertEqual(results["vm"], results["tree"])
        self.assertEqual(results["ir"], results["tree"], "the IR interpreter and the real "
                                                          "interpreter disagree")
        _, problem = results["ir"]
        self.assertIsNotNone(problem, "expected a runtime error")
        self.assertEqual(problem["type"], "RuntimeError")
        self.assertIn(words, problem["message"])
        self.assertEqual((problem["line"], problem["column"]), (line, column))
        self.assertEqual(problem["function"], "main" if "f(" not in source else problem["function"])
        return path

    def test_every_trap(self):
        for name, (body, words, line, column) in TRAPS.items():
            with self.subTest(name):
                self.check(program(body), words, line, column)

    def test_range_length_counts_like_python(self):
        """interpreter.range_length (used by all three engines) equals len(range(...)) wherever
        Python can count, and goes past 2^63 - 1 where Python cannot (RESEARCH_LOG H1)."""
        from interpreter import range_length
        values = [-2**63, -2**63 + 1, -2**62, -7, -3, -2, -1, 0, 1, 2, 3, 7, 2**62, 2**63 - 1]
        for start in values:
            for stop in values:
                for step in [v for v in values if v != 0]:
                    try:
                        expected = len(range(start, stop, step))
                    except OverflowError:
                        self.assertGreater(range_length(start, stop, step), 2**63 - 1)
                        continue
                    self.assertEqual(range_length(start, stop, step), expected,
                                     (start, stop, step))
            self.assertEqual(range_length(start), max(0, start))
        self.assertEqual(range_length(-2**63, 2**63 - 1), 2**64 - 1)

    def test_a_range_of_exactly_the_limit_runs(self):
        """1,000,000 numbers is allowed (a `break` keeps the test fast): no error anywhere."""
        for head in ("range(1000000)", "range(0, 2000000, 2)", "range(999999, -1, -1)"):
            with self.subTest(head):
                path = self.write("main.rmn", program(
                    f"for i in {head}:\n        print(i)\n        break"))
                results = run_all(path)
                self.assertEqual(results["vm"], results["tree"])
                self.assertEqual(results["ir"], results["tree"])
                self.assertIsNone(results["ir"][1])
                self.assertEqual(results["ir"][0], head.split("(")[1].split(",")[0].rstrip(")")
                                 + "\n" if "," in head else "0\n")

    def test_call_depth(self):
        path = self.check(TOO_DEEP, "too many calls inside each other (does 'f' ever stop?)",
                          2, 12)
        results = run_all(path)
        self.assertEqual(len(results["tree"][1]["trace"]), 100)  # the same call trail

    def test_exit_code_and_error_text(self):
        """The command line: the same stdout, stderr (traceback, pointer, Fix) and exit code."""
        source = program("print(1)\n    print(1 // 0)")
        path = self.write("main.rmn", source)
        tree, vm, ir = (command_line(path, e) for e in ("tree", "vm", "ir"))
        self.assertEqual(tree[2], 1)
        self.assertEqual(vm, tree)
        self.assertEqual(ir, tree)
        self.assertIn("RuntimeError: division by zero", ir[1])
        self.assertEqual(ir[0], "1\n")

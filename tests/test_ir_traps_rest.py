"""Part 3c: every runtime error the rest of Native subset v1 can raise (strings, lists, Option,
Result, match), in the tree walker, the VM and the IR interpreter: the same message, line,
column, function and call trail. Some also run the real command line (stderr, exit code)."""

from tests.engines import command_line, run_all
from tests.helpers import ProgramHelpers
from tests.test_ir_traps import program

# name -> (the body of `fn main`, words the message must contain, line, column of the error)
TRAPS = {
    "str index too big": ('let s = "abc"\n    print(s[3])',
                          "index 3 is out of range (length is 3)", 3, 12),
    "str index too small": ('let s = "abc"\n    let i = -4\n    print(s[i])',
                            "index -4 is out of range (length is 3)", 4, 12),
    "str index of empty": ('print(""[0])', "index 0 is out of range (length is 0)", 2, 13),
    "str too big": ('let mut s = "abcdefghij"\n    for i in range(30):\n        s = s + s',
                    "the result is too big (limit 10000000 items)", 4, 15),
    "str += too big": ('let mut s = "abcdefghij"\n    for i in range(30):\n        s += s',
                       "the result is too big (limit 10000000 items)", 4, 11),
    # lists: bounds, pop, and the frozen flag (SPEC.md section 6, IR.md section 5)
    "list get too big": ("let xs = [1, 2]\n    print(xs[2])",
                         "index 2 is out of range (length is 2)", 3, 13),
    "list get negative": ("let xs = [1, 2]\n    let i = -3\n    print(xs[i])",
                          "index -3 is out of range (length is 2)", 4, 13),
    "list set too big": ("let mut xs = [1, 2]\n    xs[5] = 1",
                         "index 5 is out of range (length is 2)", 3, 7),
    "list set frozen": ("let xs = [1, 2]\n    xs[0] = 9",
                        "cannot change 'xs': the value is frozen", 3, 7),
    "frozen is found before the index": ("let xs = [1, 2]\n    xs[9] = 9",
                                         "cannot change 'xs': the value is frozen", 3, 7),
    "nested set frozen": ("let g = [[1], [2]]\n    g[1][0] = 5",
                          "cannot change 'g': the value is frozen", 3, 9),
    "append frozen": ("let xs = [1]\n    xs.append(2)",
                      "cannot change 'xs': the value is frozen", 3, 7),
    "pop frozen": ("let xs = [1]\n    print(xs.pop())",
                   "cannot change 'xs': the value is frozen", 3, 13),
    "pop empty": ("let mut xs: list[int] = []\n    print(xs.pop())",
                  "pop failed: cannot pop from an empty list", 3, 13),
    "pop index": ("let mut xs = [1, 2]\n    print(xs.pop(2))",
                  "pop failed: pop index 2 is out of range (length is 2)", 3, 13),
    "pop index negative": ("let mut xs = [1, 2]\n    print(xs.pop(-3))",
                           "pop failed: pop index -3 is out of range (length is 2)", 3, 13),
    "let mut of a frozen list": ("let xs = [1]\n    let mut ys = xs",
                                 "cannot make 'ys' with 'let mut': the value is frozen", 3, 5),
    "let mut of a frozen inner list": ("let g = [[1]]\n    let mut row = g[0]",
                                       "cannot make 'row' with 'let mut': the value is frozen",
                                       3, 5),
    "give a frozen list": ("let xs = [1]\n    let mut ys = [2]\n    ys = xs",
                           "cannot give 'ys' a frozen value: it must stay changeable", 4, 5),
    "frozen inside a changeable list": ("let a = [1]\n    let mut g = [a]\n    g[0].append(2)",
                                        "cannot change 'g': the value is frozen", 4, 9),
    # Option and Result: `let` freezes the list inside them too (IR `freeze`, any type)
    "frozen inside an Option": ("let mut m = [1]\n    let o = Some(m)\n    m.append(2)\n"
                                "    print(o, m)\n    match o:\n        case Some(xs):\n"
                                "            xs.append(3)\n        case None:\n"
                                "            print(0)", "cannot change 'xs': the value is frozen",
                                8, 15),
    "frozen inside a Result": ("let r: Result[list[int], str] = Ok([1])\n    match r:\n"
                               "        case Ok(xs):\n            xs[0] = 5\n"
                               "        case Err(e):\n            print(e)",
                               "cannot change 'xs': the value is frozen", 5, 15),
    # min / max of an empty list (the trap kind `empty`, added in 3c)
    "min of an empty list": ("let mut e: list[int] = []\n    print(min(e))",
                             "min needs at least one value", 3, 11),
    "max of an empty list": ('let mut e: list[str] = []\n    print("x", max(e))',
                             "max needs at least one value", 3, 16),
}

NO_NAME = """\
fn make() -> list[int]:
    let xs = [1, 2]
    return xs

fn main() -> None:
    make().append(3)

main()
"""

FROZEN_PARAMETER = """\
fn grow(xs: list[int]) -> None:
    xs.append(1)

fn copy_of(xs: list[int]) -> list[int]:
    let mut ys = xs
    return ys

fn main() -> None:
    let mut a = [0]
    grow(a)
    print(copy_of(a))
    let b = a
    print(b)
    grow(b)

main()
"""


class RestTrapTests(ProgramHelpers):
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
        return path

    def test_every_trap(self):
        for name, (body, words, line, column) in TRAPS.items():
            with self.subTest(name):
                self.check(program(body), words, line, column)

    def test_a_change_with_no_name_says_a_value(self):
        self.check(NO_NAME, "cannot change a value: the value is frozen", 6, 11)

    def test_a_frozen_list_passed_to_a_function(self):
        """Strict types do not say whether a list is frozen: the flag travels with the value."""
        path = self.check(FROZEN_PARAMETER, "cannot change 'xs': the value is frozen", 2, 7)
        self.assertEqual(run_all(path)["ir"][0], "[0, 1]\n[0, 1]\n")

    def test_command_line(self):
        """stdout, stderr (traceback, pointer, Fix) and the exit code are the same."""
        for name in ("str index too big", "pop empty", "list set frozen",
                     "let mut of a frozen list"):
            with self.subTest(name):
                path = self.write("main.rmn", program(TRAPS[name][0]))
                tree, vm, ir = (command_line(path, e) for e in ("tree", "vm", "ir"))
                self.assertEqual(tree[2], 1)
                self.assertEqual(vm, tree)
                self.assertEqual(ir, tree)


if __name__ == "__main__":
    import unittest
    unittest.main()

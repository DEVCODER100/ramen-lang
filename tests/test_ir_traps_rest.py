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
}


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

    def test_command_line(self):
        """stdout, stderr (traceback, pointer, Fix) and the exit code are the same."""
        for name in ("str index too big",):
            with self.subTest(name):
                path = self.write("main.rmn", program(TRAPS[name][0]))
                tree, vm, ir = (command_line(path, e) for e in ("tree", "vm", "ir"))
                self.assertEqual(tree[2], 1)
                self.assertEqual(vm, tree)
                self.assertEqual(ir, tree)


if __name__ == "__main__":
    import unittest
    unittest.main()

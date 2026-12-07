"""The differential tests: every program in tests/native/ runs on the tree walker, the VM and the
IR interpreter, and all three must agree on stdout and on the whole error (message, line,
column, function, call trail). Each NAME.rmn has NAME.out (what it must print) and, if it must
stop with a runtime error, NAME.err: the start of the message, then `line L column C in F`.
"""

import glob
import os
import unittest

import ramen
from tests.engines import command_line, run_all
from tests.helpers import ROOT

FOLDER = os.path.join(ROOT, "tests", "native")
PROGRAMS = sorted(glob.glob(os.path.join(FOLDER, "*.rmn")))


def read(path):
    with open(path, encoding="utf-8", newline="") as file:
        return file.read().replace("\r\n", "\n")


class NativePrograms(unittest.TestCase):
    def test_there_are_enough_programs(self):
        self.assertGreaterEqual(len(PROGRAMS), 30)
        for path in PROGRAMS:
            self.assertTrue(os.path.exists(path[:-4] + ".out"), path)

    def test_every_trap_kind_has_a_program(self):
        """Each kind of runtime error the IR can raise is the expected error of at least one
        program here (the trap tests check them one by one too). `internal` is a compiler bug,
        never a program's error."""
        from ir import TRAP_KINDS
        starts = {"overflow": "integer overflow", "div_zero": "division by zero",
                  "index": "index ", "pop_empty": "pop failed: cannot pop",
                  "pop_index": "pop failed: pop index", "frozen": "cannot change",
                  "let_mut_frozen": "cannot make", "give_frozen": "cannot give",
                  "empty": "min needs at least one value", "range_step": "range step",
                  "range_big": "range is too big", "too_big": "the result is too big",
                  "convert": "cannot turn", "too_deep": "too many calls"}
        self.assertEqual(set(starts) | {"internal"}, set(TRAP_KINDS))
        messages = [read(path[:-4] + ".err").split("\n")[0] for path in PROGRAMS
                    if os.path.exists(path[:-4] + ".err")]
        for kind, start in starts.items():
            with self.subTest(kind):
                self.assertTrue(any(m.startswith(start) for m in messages), kind)

    def test_the_three_engines_agree_with_the_expected_output(self):
        for path in PROGRAMS:
            name = os.path.basename(path)
            with self.subTest(name):
                results = run_all(path)
                expected_out = read(path[:-4] + ".out")
                for engine, (out, problem) in results.items():
                    self.assertEqual(out, expected_out, f"{name} on {engine}")
                self.assertEqual(results["vm"], results["tree"])
                self.assertEqual(results["ir"], results["tree"], f"{name}: IR vs tree walker")
                problem = results["ir"][1]
                expected_error = path[:-4] + ".err"
                if os.path.exists(expected_error):
                    message, where = read(expected_error).strip().split("\n")
                    self.assertIsNotNone(problem, f"{name} must stop with an error")
                    self.assertEqual(problem["type"], "RuntimeError")
                    self.assertTrue(problem["message"].startswith(message), problem["message"])
                    self.assertEqual(f"line {problem['line']} column {problem['column']} "
                                     f"in {problem['function']}", where)
                else:
                    self.assertIsNone(problem, f"{name} must not fail")

    def test_every_program_is_fully_lowered(self):
        """The IR interpreter runs these, so every function must lower (and verify)."""
        import lower
        for path in PROGRAMS:
            with self.subTest(os.path.basename(path)):
                result = lower.lower_source(read(path), verify=True)
                self.assertEqual(result.skipped, {})
                import irprint
                self.assertEqual(irprint.parse(irprint.show(result.program)), result.program)

    def test_stdout_stderr_and_exit_code_of_the_command_line(self):
        for name in ("fib", "factorial", "deep_recursion", "strings", "frozen_trap",
                     "stack_underflow", "result_parser"):
            with self.subTest(name):
                path = os.path.join(FOLDER, name + ".rmn")
                tree = command_line(path, "tree")
                for engine in ("vm", "ir"):
                    self.assertEqual(command_line(path, engine), tree, engine)

    def test_ir_run_needs_a_compilable_main(self):
        path = os.path.join(FOLDER, "fib.rmn")
        self.assertIsNone(ramen.run_file(path, "check"))
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            other = os.path.join(folder, "no_main.rmn")
            with open(other, "w", encoding="utf-8") as file:
                file.write("fn f() -> None:\n    print(1)\n\nf()\n")
            problem = ramen.run_file(other, "run", "ir")
            self.assertEqual(problem["type"], "IRError")
            self.assertIn("there is no `fn main() -> None:`", problem["message"])
            other = os.path.join(folder, "bad_main.rmn")
            with open(other, "w", encoding="utf-8") as file:
                file.write('fn main() -> None:\n    let d: dict[str, int] = {}\n    print(d)\n'
                           '\nmain()\n')
            problem = ramen.run_file(other, "run", "ir")
            self.assertEqual(problem["type"], "IRError")
            self.assertIn("main", problem["message"])


if __name__ == "__main__":
    unittest.main()

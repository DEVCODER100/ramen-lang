"""The C backend (cbackend.py): IR -> C (CBACKEND.md, STAGE5_DESIGN.md).

Here: every program of tests/native is either translated to C that zig compiles with no
warnings (for Windows and for Linux), or refused with a clear "does not support ... yet"
message. The differential tests (same output as `ramen run --ir`) are further below.
"""

import glob
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import cbackend
import ctools
from tests.helpers import ROOT

NATIVE = sorted(glob.glob(os.path.join(ROOT, "tests", "native", "*.rmn")))
# the programs that use Option or Result, which native code does not have yet (Stage 7)
NOT_YET = {"brackets", "option_find", "result_parser", "to_text"}


def translate(path, target="linux"):
    """(C text, None) or (None, the Unsupported message)."""
    try:
        return cbackend.c_from_file(path, target), None
    except cbackend.Unsupported as refusal:
        return None, str(refusal)


def core_programs():
    return [path for path in NATIVE if translate(path)[0] is not None]


class TranslationTests(unittest.TestCase):
    def test_every_native_program_is_translated_or_refused(self):
        refused = set()
        for path in NATIVE:
            name = os.path.basename(path)[:-4]
            with self.subTest(program=name):
                text, refusal = translate(path)
                if text is None:
                    refused.add(name)
                    self.assertRegex(refusal, r"^the C backend does not support (Option|Result) "
                                              r"yet \(in \w+, line \d+\)$")
                else:
                    self.assertIn("int main(void)", text)
        self.assertEqual(refused, NOT_YET)  # since Stage 5 strings and lists are translated

    def test_refusal_lines_are_exact(self):
        """Part 4b item 2: every instruction has a line, so the line is the real one. Checked
        against the source text itself."""
        for name in sorted(NOT_YET):
            path = os.path.join(ROOT, "tests", "native", name + ".rmn")
            with self.subTest(name):
                refusal = translate(path)[1]
                line = int(re.search(r"line (\d+)", refusal).group(1))
                with open(path, encoding="utf-8") as file:
                    text = file.read().splitlines()[line - 1]
                self.assertRegex(text, r"Option|Result|Some|None|Ok|Err|\w\(")

    def test_refusal_names_the_type_and_the_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "greet.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write('fn shout(n: int) -> int:\n    return n * 2\n\n'
                           'fn greet(n: int) -> None:\n    let x = shout(n)\n'
                           '    print("hello", Some(x))\n\n'
                           'fn main() -> None:\n    greet(3)\n\nmain()\n')
            text, refusal = translate(path)
        self.assertIsNone(text)
        self.assertEqual(refusal, "the C backend does not support Option yet "
                                  "(in greet, line 6)")  # the print line

    def test_a_list_of_options_is_refused_by_the_name_of_what_is_inside(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "inside.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write('fn main() -> None:\n    let xs: list[list[Option[int]]] = []\n'
                           '    print(len(xs))\n\nmain()\n')
            text, refusal = translate(path)
        self.assertIsNone(text)
        self.assertEqual(refusal, "the C backend does not support Option yet (in main, line 2)")

    def test_functions_main_does_not_call_are_left_out(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "extra.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write('fn unused(s: str) -> str:\n    return s + "!"\n\n'
                           'fn main() -> None:\n    print(1)\n\nmain()\n')
            text, refusal = translate(path)
        self.assertIsNone(refusal)
        self.assertNotIn("unused", text)

    def test_c_names_cannot_clash_with_c(self):
        self.assertEqual(cbackend.c_name("r_", "main"), "r_main")
        self.assertEqual(cbackend.c_name("v_", "int"), "v_int")
        self.assertEqual(cbackend.c_name("v_", "é"), "v__xe9")

    def test_constants(self):
        from ir import Const
        self.assertEqual(cbackend.c_const(Const(-2**63)), "INT64_MIN")
        self.assertEqual(cbackend.c_const(Const(5)), "INT64_C(5)")
        self.assertEqual(cbackend.c_const(Const(float("nan"))), "NAN")
        self.assertEqual(cbackend.c_const(Const(float("-inf"))), "(-INFINITY)")
        self.assertEqual(cbackend.c_const(Const(-0.0)), "-0x0.0p+0 /* -0.0 */")
        self.assertEqual(cbackend.c_const(Const(0.1)), "0x1.999999999999ap-4 /* 0.1 */")
        self.assertEqual(cbackend.c_string('a"\\?\n'), '"a\\"\\\\\\077\\n"')


class CompileTests(unittest.TestCase):
    """The C of every translated program compiles with zig, with no warnings, for both
    targets."""

    def test_core_programs_compile_without_warnings(self):
        if ctools.find_zig() is None:
            self.skipTest("zig is not installed (winget install -e --id zig.zig)")
        with tempfile.TemporaryDirectory() as folder:
            ctools.copy_runtime(folder)
            for path in core_programs():
                name = os.path.splitext(os.path.basename(path))[0]
                for target in ("linux", "windows"):
                    with self.subTest(program=name, target=target):
                        c_path = os.path.join(folder, f"{name}_{target}.c")
                        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                            file.write(cbackend.c_from_file(path, target))
                        ok, messages = ctools.compile_c(c_path, c_path[:-2] + ".out",
                                                        target=target)
                        self.assertTrue(ok, messages)
                        self.assertEqual(messages, "")


def ramen(arguments, cwd=ROOT, env=None):
    """The real command line: (stdout, stderr, exit code)."""
    import subprocess
    import sys
    done = subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), *arguments],
                          capture_output=True, text=True, encoding="utf-8", cwd=cwd, env=env)
    return done.stdout, done.stderr, done.returncode


OVERFLOW = "fn main() -> None:\n    let mut x = 9223372036854775807\n    x += 1\n    print(x)\n\nmain()\n"


class ZigRetryTests(unittest.TestCase):
    """RESEARCH_LOG H12: zig's passing "cannot open my own file" error is tried again."""

    PASSING = ("error: sub-compilation of libzigc failed\n"
               "    note: checking cache failed: file_open Unexpected C:\\zig\\lib\\isinf.zig\n")

    def compile_with(self, *results):
        """compile_c while zig answers with `results` (exit code, messages), one per run."""
        runs = [subprocess.CompletedProcess([], code, "", messages) for code, messages in results]
        with mock.patch.object(ctools, "find_zig", return_value="zig"), \
                mock.patch.object(ctools.subprocess, "run", side_effect=runs) as run:
            ok, messages = ctools.compile_c("x.c", "x.exe")
        return ok, messages, run.call_count

    def test_the_passing_error_is_tried_again(self):
        self.assertEqual(self.compile_with((1, self.PASSING), (0, "")), (True, "", 2))

    def test_it_gives_up_after_three_runs(self):
        ok, messages, runs = self.compile_with(*[(1, self.PASSING)] * 3)
        self.assertEqual((ok, runs), (False, 3))
        self.assertIn("file_open Unexpected", messages)

    def test_a_real_compile_error_is_not_tried_again(self):
        self.assertEqual(self.compile_with((1, "x.c:1:1: error: expected ';'")),
                         (False, "x.c:1:1: error: expected ';'", 1))


class BuildCommandTests(unittest.TestCase):
    """`ramen build` (CBACKEND.md section 5)."""

    def setUp(self):
        if ctools.find_zig() is None:
            self.skipTest("zig is not installed (winget install -e --id zig.zig)")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
        return path

    def need_wsl(self):
        problem = ctools.wsl_problem()
        if problem:
            self.skipTest(problem)

    def test_default_name_and_emit_c(self):
        fib = os.path.join(ROOT, "tests", "native", "fib.rmn")
        name = "fib.exe" if os.name == "nt" else "fib"  # without --target: this system
        out, err, code = ramen(["build", fib, "--emit-c"], cwd=self.folder)
        self.assertEqual((out, err, code), (f"built {name}\n", "", 0))
        self.assertTrue(os.path.isfile(os.path.join(self.folder, name)))
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "fib.c")))

    def test_each_target_makes_its_own_kind_of_program(self):
        fib = os.path.join(ROOT, "tests", "native", "fib.rmn")
        for target, name, magic in (("linux", "fib", b"\x7fELF"), ("windows", "fib.exe", b"MZ")):
            with self.subTest(target):
                out, err, code = ramen(["build", fib, "--target", target], cwd=self.folder)
                self.assertEqual((out, err, code), (f"built {name}\n", "", 0))
                with open(os.path.join(self.folder, name), "rb") as file:
                    self.assertEqual(file.read(len(magic)), magic)

    def test_run_without_a_target(self):
        fib = os.path.join(ROOT, "tests", "native", "fib.rmn")
        out, err, code = ramen(["build", fib, "--run"], cwd=self.folder)
        if "Windows refused to start the program" in err:
            self.skipTest("Windows blocked this .exe (Smart App Control)")
        self.assertEqual((err, code), ("", 0))
        self.assertIn("2880067194370816120\n", out)

    def test_run_a_linux_build(self):
        self.need_wsl()
        out, err, code = ramen(["build", os.path.join("tests", "native", "div_zero.rmn"),
                                "--target", "linux", "-o", os.path.join(self.folder, "dz"),
                                "--run"])
        self.assertEqual(out, "3\n-4\n")
        self.assertIn("RuntimeError: division by zero\n", err)
        self.assertEqual(code, 1)

    def test_not_in_the_core(self):
        out, err, code = ramen(["build", os.path.join("tests", "native", "option_find.rmn"),
                                "-o", os.path.join(self.folder, "s.exe")])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("BuildError: the C backend does not support Option yet"
                                       " (in "), err)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "s.exe")))

    def test_check_errors_and_usage(self):
        bad = self.write("bad.rmn", "fn main() -> None:\n    print(1 + True)\n\nmain()\n")
        out, err, code = ramen(["build", bad])
        self.assertEqual(code, 1)
        self.assertIn("TypeError", err)
        out, err, code = ramen(["build", bad, "--target", "mac"])
        self.assertEqual((code, err.split("\n")[0]), (1, "UsageError: unknown target 'mac'"))

    def test_zig_missing(self):
        env = dict(os.environ, RAMEN_ZIG=os.path.join(self.folder, "no_zig.exe"))
        out, err, code = ramen(["build", os.path.join("tests", "native", "fib.rmn"),
                                "-o", os.path.join(self.folder, "f.exe")], env=env)
        self.assertEqual(code, 1)
        self.assertIn("BuildError: zig is not installed", err)
        # the way to install it is the one for this system
        if os.name == "nt":
            self.assertIn("winget install -e --id zig.zig", err)
        else:
            self.assertIn("ziglang.org/download", err)
            self.assertNotIn("winget", err)

    def test_c_compiler_failure_keeps_the_c_file(self):
        from unittest import mock

        import ramen as command
        output = os.path.join(self.folder, "broken.exe")
        with mock.patch.object(cbackend, "c_from_file", return_value="this is not C\n"):
            problem = command.build_file(os.path.join(ROOT, "tests", "native", "fib.rmn"),
                                         output, "windows", set())
        self.assertEqual(problem["type"], "InternalError")
        self.assertIn("bug in the C backend, not in your program", problem["message"])
        self.assertIn("error:", problem["message"])  # the C compiler's own words
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "broken.c")))
        self.assertFalse(os.path.exists(output))

    def test_benchmark_flags(self):
        self.need_wsl()
        path = self.write("over.rmn", OVERFLOW)
        exe = os.path.join(self.folder, "over")
        out, err, code = ramen(["build", path, "--target", "linux", "-o", exe, "--run"])
        self.assertIn("RuntimeError: integer overflow", err)
        self.assertEqual(code, 1)
        out, err, code = ramen(["build", path, "--target", "linux", "-o", exe, "--run",
                                "--bench-no-overflow"])
        self.assertEqual((out, code), ("-9223372036854775808\n", 0))  # wrapped around
        self.assertIn("benchmark build: overflow checks are off", err)
        out, err, code = ramen(["build", path, "--target", "linux", "-o", exe, "--run",
                                "--bench-no-positions"])
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: integer overflow", err)
        self.assertIn("  --> line 3, column 7\n", err)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("Fix:", err)


if __name__ == "__main__":
    unittest.main()

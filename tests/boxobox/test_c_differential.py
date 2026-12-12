"""The differential tests of the C backend (CBACKEND.md sections 5h and 6).

Every program of tests/native that the C backend translates is built by zig and run, and it must
print exactly what `ramen run --ir` prints: the same bytes on stdout, the same bytes on stderr
(the whole error: call trail, message, `-->` line, the source line with `^`, `Fix:`) and the
same exit code. The programs are built to check their own memory (ctools.CHECK_MEMORY): one
that ends while it still holds some exits with code 70.

Windows Smart App Control blocks our .exe files on the author's PC, so both sides run inside
WSL: the Linux build, and `python3 ramen.py run --ir`, from the same folder. Where Windows does
let our .exe files run, the Windows builds are compared with `ramen run --ir` on Windows too.
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest

from boxobox import cbackend
from boxobox import ctools
from tests.helpers import ROOT
from tests.boxobox.test_c_backend import core_programs


def relative(path):
    return os.path.relpath(path, ROOT).replace("\\", "/")


class CDifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ctools.find_zig() is None:
            raise unittest.SkipTest("zig is not installed (winget install -e --id zig.zig)")
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder.name
        ctools.copy_runtime(cls.folder)
        cls.programs = core_programs()
        cls.built = {}  # (path, target) -> program file
        for path in cls.programs:
            name = os.path.splitext(os.path.basename(path))[0]
            for target in ("linux", "windows"):
                c_path = os.path.join(cls.folder, f"{name}_{target}.c")
                with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                    file.write(cbackend.c_from_file(path, target))
                exe = c_path[:-2] + (".exe" if target == "windows" else "")
                ok, messages = ctools.compile_c(c_path, exe, ctools.CHECK_MEMORY, target)
                if not ok:
                    raise AssertionError(f"{name} ({target}) did not compile:\n{messages}")
                cls.built[path, target] = exe

    def need_wsl(self):
        problem = ctools.wsl_problem()
        if problem:
            self.skipTest(problem)

    def test_enough_programs(self):
        names = {os.path.basename(p) for p in self.programs}
        for wanted in ("fib.rmn", "deep_recursion.rmn", "int_min.rmn", "float_specials.rmn",
                       "compare_ops.rmn", "call_site_first.rmn", "call_site_second.rmn",
                       "strings.rmn", "lists.rmn", "matrix.rmn", "frozen_trap.rmn",
                       "too_big_trap.rmn", "string_index_trap.rmn", "min_max.rmn"):
            self.assertIn(wanted, names)
        self.assertGreaterEqual(len(names), 46)

    def test_every_program_frees_everything(self):
        """The report the runtime writes with RAMEN_MEMORY_REPORT: a program that reaches its
        end has freed every block it made. One that stops with a runtime error frees nothing
        more (the system takes its memory back), so for it only the size is checked."""
        self.need_wsl()
        ended_well = 0
        for path in self.programs:
            with self.subTest(os.path.basename(path)):
                _, err, code = ctools.run_in_wsl(
                    ["env", "RAMEN_MEMORY_REPORT=1", ctools.wsl_path(self.built[path, "linux"])],
                    ROOT)
                report = re.search(rb"ramen memory: (\d+) blocks made, (\d+) freed, "
                                   rb"(\d+) bytes in use, (\d+) at most\n\Z", err)
                self.assertIsNotNone(report, err[-300:])
                made, freed, used, most = map(int, report.groups())
                self.assertIn(code, (0, 1), err[-300:])  # 70: a leak, or a use after free
                if code == 0:
                    ended_well += 1
                    self.assertEqual((made - freed, used), (0, 0))
                self.assertLess(most, 100 * 1024 * 1024)
        self.assertGreaterEqual(ended_well, 30)  # the rest test a runtime error

    def test_same_bytes_as_the_ir_interpreter_in_wsl(self):
        self.need_wsl()
        for path in self.programs:
            with self.subTest(os.path.basename(path)):
                ir = ctools.run_in_wsl(["python3", "ramen.py", "run", "--ir", relative(path)],
                                       ROOT)
                built = ctools.run_in_wsl([ctools.wsl_path(self.built[path, "linux"])], ROOT)
                self.assertEqual(built, ir)

    def test_output_comes_before_the_error(self):
        """stdout and stderr into ONE pipe (inside Linux): the program's lines come first."""
        self.need_wsl()
        merge = ["sh", "-c", 'exec "$@" 2>&1', "merge"]
        for name in ("div_zero.rmn", "call_site_second.rmn", "int_min.rmn"):
            path = os.path.join(ROOT, "tests", "native", name)
            with self.subTest(name):
                ir = ctools.run_in_wsl(merge + ["python3", "ramen.py", "run", "--ir",
                                                relative(path)], ROOT)
                built = ctools.run_in_wsl(merge + [ctools.wsl_path(self.built[path, "linux"])],
                                          ROOT)
                self.assertEqual(built, ir)
                self.assertIn(b"\nTraceback", built[0])

    def test_file_names_from_another_folder(self):
        """Run from another folder: the error shows the full path, like ramen.py does."""
        self.need_wsl()
        path = os.path.join(ROOT, "tests", "native", "div_zero.rmn")
        ir = ctools.run_in_wsl(["python3", ctools.wsl_path(os.path.join(ROOT, "ramen.py")),
                                "run", "--ir", ctools.wsl_path(path)], self.folder)
        built = ctools.run_in_wsl([ctools.wsl_path(self.built[path, "linux"])], self.folder)
        self.assertEqual(built, ir)
        self.assertIn(ctools.wsl_path(path).encode(), built[1])

    def test_windows_builds_where_windows_lets_them_run(self):
        first = self.built[self.programs[0], "windows"]
        if not ctools.windows_can_run(first):
            self.skipTest("this PC cannot run our .exe files (Smart App Control blocks them, or it is "
                          "not Windows); the Windows builds were compiled with no warnings "
                          "but not run")
        for path in self.programs:
            with self.subTest(os.path.basename(path)):
                ir = subprocess.run([sys.executable, "ramen.py", "run", "--ir",
                                     os.path.relpath(path, ROOT)], capture_output=True, cwd=ROOT)
                try:
                    built = subprocess.run([self.built[path, "windows"]], capture_output=True,
                                           cwd=ROOT)
                except OSError as error:
                    # Smart App Control decides file by file: it can let the first program run
                    # and block a later one (RESEARCH_LOG H14).
                    if getattr(error, "winerror", None) != 4551:
                        raise
                    self.skipTest("Windows blocked this .exe (Smart App Control)")
                self.assertEqual((built.stdout, built.stderr, built.returncode),
                                 (ir.stdout, ir.stderr, ir.returncode))


if __name__ == "__main__":
    unittest.main()

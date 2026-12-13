"""The entry point rule (SPEC.md, "Native subset v1"): a compiled program starts at
`fn main() -> None:` and `ramen check --native` says whether the file has a compilable one."""

import glob
import json
import os
import subprocess
import sys

from ramen import native_file
from tests.helpers import ROOT, ProgramHelpers


class EntryPointTests(ProgramHelpers):
    def entry(self, source):
        reports, problems = native_file(self.write("main.rmn", source))
        self.assertEqual(problems, [])
        return reports.entry

    def test_a_compilable_main(self):
        self.assertEqual(self.entry('fn main() -> None:\n    print(1)\n'), (True, ""))

    def test_no_main(self):
        ok, why = self.entry('fn f() -> None:\n    print(1)\n')
        self.assertFalse(ok)
        self.assertIn("no `fn main()", why)

    def test_main_with_parameters(self):
        ok, why = self.entry('fn main(n: int) -> None:\n    print(n)\n')
        self.assertFalse(ok)
        self.assertIn("no parameters", why)

    def test_main_must_return_none(self):
        ok, why = self.entry('fn main() -> int:\n    return 1\n')
        self.assertFalse(ok)
        self.assertIn("-> None", why)

    def test_main_without_a_return_type(self):
        ok, why = self.entry('fn main():\n    print(1)\n')
        self.assertFalse(ok)
        self.assertIn("-> None", why)

    def test_main_that_is_not_compilable_says_why(self):
        ok, why = self.entry('fn main() -> None:\n    let d = {"a": 1}\n    print(d)\n')
        self.assertFalse(ok)
        self.assertIn("`main` is not compilable", why)
        self.assertIn("line 2", why)

    def test_main_that_calls_a_bad_function(self):
        ok, why = self.entry('fn g() -> None:\n    let d = {"a": 1}\n    print(d)\n'
                             'fn main() -> None:\n    g()\n')
        self.assertFalse(ok)
        self.assertIn("calls `g`", why)

    def test_a_method_called_main_is_not_the_entry_point(self):
        ok, _ = self.entry('class A:\n    fn main(self) -> None:\n        pass\n')
        self.assertFalse(ok)

    def test_text_output_has_the_entry_line(self):
        path = self.write("main.rmn", 'fn main() -> None:\n    print(1)\n')
        out = subprocess.run([sys.executable, "ramen.py", "check", path, "--native"],
                             capture_output=True, text=True, cwd=ROOT, encoding="utf-8").stdout
        self.assertTrue(out.rstrip().endswith("entry point: main ✓"), out)
        path = self.write("other.rmn", 'fn f() -> None:\n    print(1)\n')
        out = subprocess.run([sys.executable, "ramen.py", "check", path, "--native"],
                             capture_output=True, text=True, cwd=ROOT, encoding="utf-8").stdout
        self.assertIn("entry point: ✗ there is no `fn main()", out)

    def test_the_build_examples_have_a_compilable_main(self):
        """examples/build_*.rmn are the examples a user can compile."""
        names = sorted(glob.glob(os.path.join(ROOT, "examples", "build_*.rmn")))
        self.assertGreaterEqual(len(names), 2)
        for name in names:
            with self.subTest(os.path.basename(name)):
                reports, problems = native_file(name)
                self.assertEqual(problems, [])
                self.assertEqual(reports.entry, (True, ""))

    def test_json_shape_is_unchanged(self):
        path = self.write("main.rmn", 'fn main() -> None:\n    print(1)\n')
        out = subprocess.run([sys.executable, "ramen.py", "check", path, "--native", "--json"],
                             capture_output=True, text=True, cwd=ROOT, encoding="utf-8").stdout
        self.assertIsInstance(json.loads(out), list)

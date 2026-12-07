"""`ramen ir file.rmn`: print the IR of the functions that can be lowered."""

import json
import subprocess
import sys

from tests.helpers import ROOT, ProgramHelpers

MAIN = "fn main() -> None:\n    print(1 + 2)\n"


class IrCommandTests(ProgramHelpers):
    def run_ir(self, source, *flags):
        path = self.write("main.rmn", source)
        return subprocess.run([sys.executable, "ramen.py", "ir", path, *flags],
                              capture_output=True, text=True, cwd=ROOT, encoding="utf-8")

    def test_ramen_ir_prints_the_ir(self):
        result = self.run_ir(MAIN, "--verify")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fn main() -> unit", result.stdout)
        self.assertIn("add.i 1, 2", result.stdout)

    def test_ramen_ir_json(self):
        result = self.run_ir(MAIN, "--json")
        self.assertEqual(json.loads(result.stdout)["functions"][0]["name"], "main")

    def test_functions_not_lowered_are_listed_with_a_reason(self):
        result = self.run_ir("fn f(d: dict[str, int]) -> int:\n    return 1\n\n"
                             "fn main() -> None:\n    print(1)\n")
        self.assertIn("# not lowered: f:", result.stdout)
        self.assertIn("fn main()", result.stdout)

    def test_the_output_reads_back(self):
        import irprint
        result = self.run_ir("fn f(d: dict[str, int]) -> int:\n    return 1\n\n" + MAIN)
        program = irprint.parse(result.stdout)
        self.assertEqual([f.name for f in program.functions], ["main"])

    def test_a_program_with_a_mistake_gives_the_check_error(self):
        result = self.run_ir('fn main() -> None:\n    print(1 + "a")\n')
        self.assertEqual(result.returncode, 1)
        self.assertIn("TypeError", result.stderr)

"""Coverage of lowering (part 3c): every function in examples/, programs/, tests/rmn/ and
tests/native/ that `check --native` calls compilable must also lower to IR that verifies.
"Compilable but not lowered" must be 0. Run this file directly to print the numbers:

    python -m tests.test_lowering_coverage
"""

import glob
import os
import unittest

import lower
from tests.helpers import ROOT

FOLDERS = ("examples", "programs", os.path.join("tests", "rmn"), os.path.join("tests", "native"))


def count():
    """folder -> {"functions", "compilable", "lowered", "gaps": [(file, name, why)]}."""
    table = {}
    for folder in FOLDERS:
        row = {"functions": 0, "compilable": 0, "lowered": 0, "gaps": []}
        for path in sorted(glob.glob(os.path.join(ROOT, folder, "*.rmn"))):
            with open(path, encoding="utf-8") as file:
                result = lower.lower_source(file.read(), verify=True)
            lowered = len(result.program.functions)
            gaps = [(os.path.basename(path), name, why) for name, why in result.skipped.items()
                    if why.startswith("not lowered yet")]
            row["functions"] += lowered + len(result.skipped)
            row["compilable"] += lowered + len(gaps)
            row["lowered"] += lowered
            row["gaps"] += gaps
        table[folder] = row
    return table


class LoweringCoverage(unittest.TestCase):
    def test_every_instruction_has_a_source_line(self):
        """Part 4b item 2: an instruction without a position of its own gets the line of its
        statement, so a refusal or an error can always name the line. The text form, the JSON
        form and the parser still round trip with line-only positions."""
        import json
        import irprint
        for folder in FOLDERS:
            for path in sorted(glob.glob(os.path.join(ROOT, folder, "*.rmn"))):
                with open(path, encoding="utf-8") as file:
                    program = lower.lower_source(file.read(), verify=True).program
                with self.subTest(os.path.basename(path)):
                    for function in program.functions:
                        for block in function.blocks:
                            for instr in block.instrs:
                                self.assertIsNotNone(instr.line, (function.name, instr))
                    self.assertEqual(irprint.parse(irprint.show(program)), program)
                    json.loads(irprint.as_json(program))

    def test_every_compilable_function_is_lowered(self):
        table = count()
        for folder, row in table.items():
            with self.subTest(folder):
                self.assertEqual(row["gaps"], [])
                self.assertEqual(row["compilable"], row["lowered"])
        self.assertGreater(sum(row["lowered"] for row in table.values()), 100)


if __name__ == "__main__":
    for folder, row in count().items():
        print(f"{folder:14} functions {row['functions']:4}  compilable {row['compilable']:4}  "
              f"lowered {row['lowered']:4}  compilable but not lowered {len(row['gaps'])}")

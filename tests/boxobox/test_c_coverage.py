"""Coverage of the C backend (Stage 7): every function in examples/, programs/, tests/rmn/ and
tests/native/ that `ramen check --native` calls compilable (and that lowers, see
test_lowering_coverage.py) must also be translated to C and that C must compile with no
warning. "Compilable but not buildable" must be 0.

The functions of all those files are translated together (`everything=True`: also those `main`
does not call, and files without a `main`), each file with its own prefix, into one C file that
zig compiles once. Run this file directly to print the numbers:

    python -m tests.test_c_coverage
"""

import glob
import os
import tempfile
import unittest

from boxobox import cbackend
from boxobox import ctools
import lower
from tests.helpers import ROOT
from tests.boxobox.test_c_fuzz import batch_source
from tests.test_lowering_coverage import FOLDERS


def translate_everything():
    """({folder: {"compilable": n, "built": n, "gaps": [(file, why)]}}, [(k, C text)])."""
    table, parts, k = {}, [], 0
    for folder in FOLDERS:
        row = {"compilable": 0, "built": 0, "gaps": []}
        for path in sorted(glob.glob(os.path.join(ROOT, folder, "*.rmn"))):
            with open(path, encoding="utf-8") as file:
                source = file.read()
            result = lower.lower_source(source, verify=True)
            functions = len(result.program.functions)
            row["compilable"] += functions
            if not functions:
                continue
            name = os.path.basename(path)
            try:
                text = cbackend.generate(result.program, name, source, prefix=f"p{k}_",
                                         everything=True)
            except cbackend.Unsupported as refusal:
                row["gaps"].append((name, str(refusal)))
                continue
            parts.append((k, text))
            row["built"] += functions
            k += 1
        table[folder] = row
    return table, parts


class BackendCoverage(unittest.TestCase):
    def test_every_compilable_function_is_translated(self):
        table, _ = translate_everything()
        for folder, row in table.items():
            with self.subTest(folder):
                self.assertEqual(row["gaps"], [])
                self.assertEqual(row["built"], row["compilable"])

    def test_and_the_c_compiles_without_a_warning(self):
        if ctools.find_zig() is None:
            self.skipTest("zig is not installed (winget install -e --id zig.zig)")
        _, parts = translate_everything()
        self.assertGreaterEqual(len(parts), 50)  # the files that have a compilable function
        with tempfile.TemporaryDirectory() as folder:
            ctools.copy_runtime(folder)
            c_path = os.path.join(folder, "everything.c")
            with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                file.write(batch_source(parts))
            ok, messages = ctools.compile_c(c_path, c_path[:-2], ctools.CHECK_MEMORY, "linux")
        self.assertEqual((ok, messages), (True, ""))


if __name__ == "__main__":
    table, parts = translate_everything()
    for folder, row in table.items():
        print(f"{folder:16} compilable {row['compilable']:4}  built {row['built']:4}  "
              f"not built {len(row['gaps'])}")

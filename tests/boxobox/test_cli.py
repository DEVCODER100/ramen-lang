"""The `boxobox` command, and the link between `ramen build` and BOXoBOX."""

import os
import subprocess
import sys
import tempfile
import unittest

import ramen
from boxobox import build, ctools
from tests.helpers import ROOT

FIB = os.path.join(ROOT, "tests", "native", "fib.rmn")


class Command(unittest.TestCase):
    def test_the_flags_ramen_knows_are_the_ones_boxobox_has(self):
        self.assertEqual(set(ramen.BUILD_FLAGS), {"--emit-c", "--run", *build.BENCH})

    def test_version(self):
        done = subprocess.run([sys.executable, "-m", "boxobox", "--version"], cwd=ROOT,
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.startswith("BOXoBOX")), (0, True))

    def test_usage_without_build(self):
        done = subprocess.run([sys.executable, "-m", "boxobox"], cwd=ROOT,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("boxobox build file.rmn", done.stderr)

    @unittest.skipIf(ctools.find_zig() is None, "zig is not installed")
    def test_boxobox_build_equals_ramen_build(self):
        with tempfile.TemporaryDirectory() as folder:
            outputs = []
            for name, command in (("a", [sys.executable, "-m", "boxobox", "build"]),
                                  ("b", [sys.executable, os.path.join(ROOT, "ramen.py"), "build"])):
                exe = os.path.join(folder, name)
                done = subprocess.run([*command, FIB, "-o", exe, "--target", ctools.HOST_TARGET,
                                       "--emit-c"], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout, f"built {exe}\n")
                with open(exe + ".c", encoding="utf-8") as file:
                    outputs.append(file.read())
            self.assertEqual(outputs[0], outputs[1])

    def test_a_bad_flag_value_is_the_same_message(self):
        texts = []
        for command in ([sys.executable, "-m", "boxobox", "build"],
                        [sys.executable, os.path.join(ROOT, "ramen.py"), "build"]):
            done = subprocess.run([*command, FIB, "--memory-limit", "0"], cwd=ROOT,
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 1)
            texts.append(done.stderr)
        self.assertEqual(texts[0], texts[1])


if __name__ == "__main__":
    unittest.main()

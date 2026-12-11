"""`ramen build` calls BOXoBOX if it is installed and says so clearly if it is not. The language
itself (everything but `build`) must not need BOXoBOX at all."""

import os
import subprocess
import sys
import unittest

from tests.helpers import ROOT


class WithoutBoxobox(unittest.TestCase):
    def run_ramen(self, *arguments):
        # a sitecustomize-free way to hide the package: a finder that refuses the name
        hide = ("import sys\n"
                "class Hide:\n"
                "    def find_spec(self, name, path=None, target=None):\n"
                "        if name == 'boxobox' or name.startswith('boxobox.'):\n"
                "            raise ModuleNotFoundError(name, name=name)\n"
                "sys.meta_path.insert(0, Hide())\n"
                "import ramen\n"
                "ramen.main()\n")
        return subprocess.run([sys.executable, "-c", hide, *arguments], cwd=ROOT,
                              capture_output=True, text=True)

    def test_build_says_how_to_get_it(self):
        done = self.run_ramen("build", "tests/native/fib.rmn")
        self.assertEqual(done.returncode, 1)
        self.assertIn("Install BOXoBOX to build native programs", done.stderr)

    def test_everything_else_runs(self):
        done = self.run_ramen("run", "tests/native/fib.rmn")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_language_modules_do_not_import_boxobox(self):
        modules = [f for f in os.listdir(ROOT) if f.endswith(".py")]
        for name in modules:
            with open(os.path.join(ROOT, name), encoding="utf-8") as file:
                text = file.read()
            for line in text.splitlines():
                if "boxobox" in line and ("import" in line):
                    # ramen.py may look for the package (find_spec) and import `build` inside
                    # the one function that runs `ramen build`
                    self.assertIn(name, ("ramen.py", "fuzz_long.py", "benchmark_c.py"), line)


if __name__ == "__main__":
    unittest.main()

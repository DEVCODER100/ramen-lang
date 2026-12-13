"""`ramen build` calls BOXoBOX if it is installed and says so clearly if it is not. The language
itself (everything but `build`) must not need BOXoBOX at all."""

import os
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT, without_boxobox_program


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
        with tempfile.TemporaryDirectory() as empty:  # no `boxobox` program either
            return subprocess.run([sys.executable, "-c", hide, *arguments], cwd=ROOT,
                                  env=without_boxobox_program(empty),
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
                    # only ramen.py, and only inside the one function that runs `ramen build`
                    self.assertEqual(name, "ramen.py", line)


class WithSomethingCalledBoxobox(unittest.TestCase):
    """A `boxobox` made in a temporary folder stands in for the installed one."""

    def build(self, files):
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "boxobox"))
            for name, text in files.items():
                with open(os.path.join(folder, "boxobox", name), "w", encoding="utf-8") as file:
                    file.write(text)
            code = ("import sys\n"
                    f"sys.path.insert(0, {folder!r})\n"
                    "import ramen\n"
                    "ramen.main()\n")
            return subprocess.run([sys.executable, "-c", code, "build", "x.rmn", "--run"],
                                  cwd=ROOT, capture_output=True, text=True)

    def test_build_is_handed_to_the_installed_boxobox(self):
        done = self.build({"__init__.py": "", "build.py":
                           "def command(arguments, flags):\n"
                           "    print(arguments, sorted(flags))\n"
                           "    return 7\n"})
        self.assertEqual((done.returncode, done.stdout), (7, "['x.rmn'] ['--run']\n"),
                         done.stderr)

    def test_a_leftover_empty_folder_is_not_boxobox(self):
        # e.g. a `boxobox/` with only __pycache__ left in an old checkout. -S: without the
        # installed packages, so that no real BOXoBOX is behind the empty folder
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "boxobox"))
            code = (f"import sys\nsys.path.insert(0, {folder!r})\nimport ramen\nramen.main()\n")
            done = subprocess.run([sys.executable, "-S", "-c", code, "build", "x.rmn"],
                                  cwd=ROOT, env=without_boxobox_program(folder),
                                  capture_output=True, text=True)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("Install BOXoBOX to build native programs", done.stderr)


if __name__ == "__main__":
    unittest.main()

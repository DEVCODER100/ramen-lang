"""Part 4b item 3: an INSTALLED `ramen` can run and check, and its `build` asks for BOXoBOX.

The test copies the project files into a temporary folder, builds a wheel from there, installs it
into a temporary virtual environment (no network: the package has no dependencies), and from
another folder runs `ramen check`, `ramen run` (all three engines) and `ramen build`, which
must say to install BOXoBOX (the environment has none),
with that environment's Python. It also checks that the imports really come from the installed
copy (not from the project folder), and that every module the project imports is in
pyproject.toml. Skipped when setuptools or wheel is not installed (the wheel is built without
network access: `pip install setuptools wheel`).
"""

import ast
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import tomllib
except ImportError:  # before Python 3.11: the same library, from `pip install tomli`
    import tomli as tomllib

from tests.helpers import ROOT, without_boxobox_program

PROGRAM = "fn main() -> None:\n    let mut total = 0\n    for i in range(5):\n        total = total + i\n    print(total)\n\nmain()\n"


def top_level_modules():
    return sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(ROOT, "*.py")))


def imported_names(path):
    """Every module name a file imports, at any depth (imports inside functions count)."""
    with open(path, encoding="utf-8") as file:
        tree = ast.parse(file.read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


class PackagingTests(unittest.TestCase):
    def test_pyproject_lists_every_module_ramen_needs(self):
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as file:
            config = tomllib.load(file)
        listed = set(config["tool"]["setuptools"]["py-modules"])
        local = set(top_level_modules())
        needed, todo = set(), ["ramen"]
        while todo:  # everything `ramen` imports, directly or not
            name = todo.pop()
            if name in needed:
                continue
            needed.add(name)
            todo.extend(imported_names(os.path.join(ROOT, name + ".py")) & local)
        self.assertEqual(needed - listed, set(), "modules ramen needs but pyproject.toml lacks")

    def test_installed_ramen_checks_and_runs(self):
        try:
            import setuptools  # noqa: F401
            import wheel  # noqa: F401
        except ImportError:
            self.skipTest("setuptools and wheel are needed to build the wheel offline")
        with tempfile.TemporaryDirectory() as work:
            source = os.path.join(work, "src")
            os.mkdir(source)
            for name in glob.glob(os.path.join(ROOT, "*.py")) + [
                    os.path.join(ROOT, "pyproject.toml"), os.path.join(ROOT, "README.md")]:
                shutil.copy(name, source)
            wheels = os.path.join(work, "wheels")
            self.run_ok([sys.executable, "-m", "pip", "wheel", source, "--no-deps",
                         "--no-build-isolation", "-q", "-w", wheels], work)
            wheel_file = glob.glob(os.path.join(wheels, "*.whl"))[0]
            env = os.path.join(work, "venv")
            self.run_ok([sys.executable, "-m", "venv", env], work)
            python = os.path.join(env, "Scripts" if os.name == "nt" else "bin",
                                  "python.exe" if os.name == "nt" else "python")
            self.run_ok([python, "-m", "pip", "install", "-q", "--no-index", "--no-deps",
                         wheel_file], work)

            elsewhere = os.path.join(work, "elsewhere")  # not the project folder
            os.mkdir(elsewhere)
            with open(os.path.join(elsewhere, "p.rmn"), "w", encoding="utf-8") as file:
                file.write(PROGRAM)

            def ramen(*args):
                return self.run_ok([python, "-c", "import ramen; ramen.main()", *args], elsewhere)

            where = self.run_ok([python, "-c", "import ramen; print(ramen.__file__)"], elsewhere)
            self.assertIn("site-packages", where)
            self.assertNotIn(os.path.realpath(ROOT).lower(), os.path.realpath(where).lower())
            ramen("check", "p.rmn")
            for flag in ("--tree", "--vm", "--ir"):
                self.assertEqual(ramen("run", flag, "p.rmn").strip(), "10", flag)
            done = subprocess.run([python, "-c", "import ramen; ramen.main()", "build", "p.rmn"],
                                  cwd=elsewhere, capture_output=True, text=True, encoding="utf-8",
                                  env=without_boxobox_program(work))
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn("Install BOXoBOX to build native programs", done.stderr)

    def run_ok(self, command, cwd):
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, f"{command}\n{done.stdout}\n{done.stderr}")
        return done.stdout


if __name__ == "__main__":
    unittest.main()

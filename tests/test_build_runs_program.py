"""Without the package `boxobox`, `ramen build` runs the program `boxobox build`: from the PATH,
then ~/.local/bin, with the same words and the same exit code. A made-up `boxobox` program
stands in for the real one."""

import os
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT, without_boxobox_program

# prints who it is and what it got, then ends with 7
SHOWS = "import sys\nprint({who!r}, sys.argv[1:])\nsys.exit(7)\n"

# a `boxobox` that comes back to `ramen build`
CALLS_RAMEN = ("import subprocess, sys\n"
               "sys.exit(subprocess.run([sys.executable, '-c', {code!r}, *sys.argv[1:]]).returncode)\n")

HIDE = ("import sys\n"
        "class Hide:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'boxobox' or name.startswith('boxobox.'):\n"
        "            raise ModuleNotFoundError(name, name=name)\n"
        "sys.meta_path.insert(0, Hide())\n")


def ramen_code(before):
    return f"{before}sys.path.insert(0, {ROOT!r})\nimport ramen\nramen.main()\n"


def make_program(folder, script):
    """A program called `boxobox` in `folder` that runs the Python text `script`."""
    os.makedirs(folder, exist_ok=True)
    source = os.path.join(folder, "boxobox_stand_in.py")
    with open(source, "w", encoding="utf-8") as file:
        file.write(script)
    if os.name == "nt":
        with open(os.path.join(folder, "boxobox.cmd"), "w", encoding="utf-8") as file:
            file.write(f'@"{sys.executable}" "{source}" %*\n')
    else:
        program = os.path.join(folder, "boxobox")
        with open(program, "w", encoding="utf-8") as file:
            file.write(f'#!/bin/sh\nexec "{sys.executable}" "{source}" "$@"\n')
        os.chmod(program, 0o755)


class RunsTheProgram(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        self.on_path = os.path.join(self.home, "on path")  # a space, on purpose
        self.local_bin = os.path.join(self.home, ".local", "bin")
        os.makedirs(self.on_path)

    def ramen(self, *words, hide=HIDE, path=()):
        return subprocess.run([sys.executable, "-c", ramen_code("import sys\n" + hide), *words],
                              cwd=self.home, capture_output=True, text=True,
                              env=without_boxobox_program(self.home, self.on_path, *path))

    def assert_ran(self, done, who, words):
        self.assertEqual((done.returncode, done.stdout), (7, f"{who} {words}\n"), done.stderr)

    def test_the_same_words_and_exit_code(self):
        make_program(self.on_path, SHOWS.format(who="path"))
        done = self.ramen("build", "my file.rmn", "-o", "out", "--run", "--target", "linux",
                          "--memory-limit", "64")
        self.assert_ran(done, "path", ["build", "my file.rmn", "-o", "out", "--run",
                                       "--target", "linux", "--memory-limit", "64"])

    def test_words_before_build_and_after_two_dashes(self):
        make_program(self.on_path, SHOWS.format(who="path"))
        done = self.ramen("--run", "build", "build", "--", "--emit-c")
        self.assert_ran(done, "path", ["build", "--run", "build", "--", "--emit-c"])

    def test_then_the_local_bin_folder(self):
        make_program(self.local_bin, SHOWS.format(who="local"))
        self.assert_ran(self.ramen("build", "x.rmn"), "local", ["build", "x.rmn"])

    def test_the_path_comes_first(self):
        make_program(self.on_path, SHOWS.format(who="path"))
        make_program(self.local_bin, SHOWS.format(who="local"))
        self.assert_ran(self.ramen("build", "x.rmn"), "path", ["build", "x.rmn"])

    def test_a_program_in_the_folder_you_build_in_is_not_run(self):
        make_program(self.home, SHOWS.format(who="here"))  # self.home is the current folder
        done = self.ramen("build", "x.rmn", path=(".", ""))
        self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
        self.assertIn("Install BOXoBOX to build native programs", done.stderr)

    def test_the_package_comes_before_the_program(self):
        make_program(self.on_path, SHOWS.format(who="program"))
        package = os.path.join(self.home, "packages", "boxobox")
        os.makedirs(package)
        with open(os.path.join(package, "__init__.py"), "w", encoding="utf-8") as file:
            file.write("")
        with open(os.path.join(package, "build.py"), "w", encoding="utf-8") as file:
            file.write("def command(arguments, flags):\n    print('package')\n    return 3\n")
        done = self.ramen("build", "x.rmn",
                          hide=f"sys.path.insert(0, {os.path.dirname(package)!r})\n")
        self.assertEqual((done.returncode, done.stdout), (3, "package\n"), done.stderr)

    def test_a_program_that_comes_back_stops(self):
        make_program(self.on_path, CALLS_RAMEN.format(code=ramen_code(HIDE)))
        done = self.ramen("build", "x.rmn")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stderr.count("Install BOXoBOX"), 1, done.stderr)

    @unittest.skipIf(os.name == "nt", "a file without a first line: Linux only")
    def test_a_broken_program_is_a_message(self):
        program = os.path.join(self.on_path, "boxobox")
        with open(program, "w", encoding="utf-8") as file:
            file.write("not a program\n")
        os.chmod(program, 0o755)
        done = self.ramen("build", "x.rmn")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("cannot start", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()

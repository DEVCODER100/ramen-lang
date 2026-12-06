"""Tests for lesson 24 (VM, flags) and lesson 25 (REPL, fmt, test, install)."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import formatter
import packages
import ramen
import runner
from repl import Session, needs_more
from tests.helpers import ROOT, ProgramHelpers


def cli(*args, cwd=ROOT, stdin=None):
    return subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), *args],
                          cwd=cwd, capture_output=True, text=True, input=stdin)


class VmTests(ProgramHelpers):
    def test_vm_is_the_default_and_tree_is_a_flag(self):
        path = self.write("main.rmn", "print(1)")
        with mock.patch("ramen.vm.run") as vm_run, mock.patch("ramen.run") as tree_run:
            ramen.run_file(path, "run")
            self.assertTrue(vm_run.called and not tree_run.called)
            vm_run.reset_mock()
            ramen.run_file(path, "run", "tree")
            self.assertTrue(tree_run.called and not vm_run.called)

    def test_cli_flags(self):
        path = self.write("main.rmn", "fn f(a):\n    return a * 2\nprint(f(4))")
        for flags in ([], ["--tree"], ["--vm"]):
            result = cli("run", path, *flags)
            self.assertEqual((result.returncode, result.stdout.strip()), (0, "8"))

    def test_dump_bytecode(self):
        path = self.write("main.rmn", "fn f(a):\n    return a * 2\nprint(f(4))")
        for args in (["run", path, "--dump-bytecode"], ["bytecode", path]):
            result = cli(*args)
            self.assertIn("MAKE_FUNCTION", result.stdout)
            self.assertIn("--- fn f ---", result.stdout)
            self.assertNotIn("8", result.stdout.split("--- fn f")[0].replace("CALL", ""))

    def test_both_engines_agree_on_every_example(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "examples"))):
            if name.endswith(".rmn") and name != "error_demo.rmn":
                with self.subTest(name):
                    self.run_both(os.path.join(ROOT, "examples", name))

    def test_benchmark_quick(self):
        result = subprocess.run([sys.executable, "benchmark.py", "--quick"], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fib(18)", result.stdout)

    def test_program_arguments(self):
        path = self.write("main.rmn", "import os\nprint(os.args())")
        self.assertEqual(cli("run", path, "x", "y").stdout.strip(), "['x', 'y']")
        self.assertEqual(cli(path, "z").stdout.strip(), "['z']")  # 'ramen file.rmn'


class ReplTests(unittest.TestCase):
    def test_multiline_and_values(self):
        self.assertTrue(needs_more(["let d = {"]))
        self.assertTrue(needs_more(["class A:", "    fn f(self):"]))
        out = io.StringIO()
        session = Session()
        with contextlib.redirect_stdout(out):
            session.run('let d = {"a": [1, 2]}')
            session.run("d")
            session.run("class P:\n    fn init(self, x):\n        self.x = x\n")
            session.run("P(3)")
        self.assertEqual(out.getvalue(), "{'a': [1, 2]}\nP(x=3)\n")

    def test_no_arguments_opens_the_repl(self):
        result = cli(stdin="1 + 1\nexit\n")
        self.assertIn("2", result.stdout)
        self.assertIn("REPL", result.stdout)

    def test_history_command(self):
        result = cli(stdin="let a = 1\nhistory\nexit\n")
        self.assertIn("1  let a = 1", result.stdout)


MESSY = '''let   x=1+2 *3   # comment
fn add( a:int,b : int )->int :
        return a+b
if x>2 and not x==5:
  print( add(1,2),x[ 1:2 ] , [1,2,3][-1] )
  let d={"a":1,"b":[1,2]}
  # inner comment
  let neg = -x + (-1) - 2
let items = [
    1,
        2,
]
print(f"{x:.2f} and {d['a']}")



print(-1,  add(-x, 1))
'''


class FormatterTests(unittest.TestCase):
    def test_formats_and_is_stable(self):
        once = formatter.format_source(MESSY)
        self.assertIn("fn add(a: int, b: int) -> int:\n    return a + b", once)
        self.assertIn("let x = 1 + 2 * 3  # comment", once)
        self.assertIn("    # inner comment", once)
        self.assertIn('let d = {"a": 1, "b": [1, 2]}', once)
        self.assertIn("x[1:2]", once)
        self.assertNotIn("\n\n\n\n", once)
        self.assertEqual(formatter.format_source(once), once)  # run twice: no change
        self.assertTrue(formatter.same_meaning(MESSY, once))

    def test_every_example_keeps_its_meaning(self):
        folder = os.path.join(ROOT, "examples")
        for name in os.listdir(folder):
            if name.endswith(".rmn"):
                with self.subTest(name):
                    with open(os.path.join(folder, name), encoding="utf-8") as file:
                        old = file.read()
                    new = formatter.format_source(old)
                    self.assertTrue(formatter.same_meaning(old, new))
                    self.assertEqual(formatter.format_source(new), new)

    def test_command_rewrites_the_file_and_check_mode(self):
        with self.subTest("fmt"):
            import tempfile
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "a.rmn")
                with open(path, "w", encoding="utf-8") as file:
                    file.write(MESSY)
                self.assertEqual(cli("fmt", "--check", path).returncode, 1)
                self.assertEqual(cli("fmt", path).returncode, 0)
                self.assertEqual(cli("fmt", "--check", path).returncode, 0)

    def test_bad_file_is_left_alone(self):
        self.assertRaises(SyntaxError, formatter.format_source, 'let x = "open')


class RunnerTests(ProgramHelpers):
    def test_finds_only_test_files_and_reports(self):
        self.write("test_good.rmn", "assert 1 + 1 == 2")
        self.write("test_bad.rmn", 'print("hello")\nassert 1 == 2, "nope"')
        self.write("helper.rmn", "assert 1 == 2")
        found = runner.find_files([self.folder], ".rmn", prefix="test_")
        self.assertEqual(sorted(os.path.basename(f) for f in found),
                         ["test_bad.rmn", "test_good.rmn"])
        result = cli("test", self.folder)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PASS", result.stdout)
        self.assertIn("FAIL", result.stdout)
        self.assertIn("assertion failed: nope", result.stdout)
        self.assertIn("1 passed, 1 failed", result.stdout)

    def test_the_projects_own_rmn_tests_pass(self):
        result = cli("test", "tests")
        self.assertEqual(result.returncode, 0, result.stdout)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class InstallTests(ProgramHelpers):
    def make_repo(self):
        repo = os.path.join(self.folder, "origin", "cool-pkg")
        os.makedirs(repo)
        with open(os.path.join(repo, "cool.rmn"), "w", encoding="utf-8") as file:
            file.write('fn hi(name):\n    return f"hi {name}"\n')
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "x"]):
            subprocess.run(["git", *command], cwd=repo, env=env, check=True,
                           capture_output=True)
        return repo

    def test_install_then_import(self):
        repo = self.make_repo()
        project = os.path.join(self.folder, "project")
        os.makedirs(project)
        target = packages.install(repo, project)
        self.assertTrue(os.path.isfile(os.path.join(target, "cool.rmn")))
        path = os.path.join(project, "main.rmn")
        with open(path, "w", encoding="utf-8") as file:
            file.write("import cool\nprint(cool.hi('ramen'))")
        self.assertEqual(self.run_both(path), (["hi ramen"], None))
        with self.assertRaises(packages.InstallError):  # already there
            packages.install(repo, project)

    def test_bad_addresses(self):
        for bad in ("", "--upload-pack=x", "not a url at all"):
            with self.subTest(bad):
                with self.assertRaises(packages.InstallError):
                    packages.parse_source(bad)
        self.assertEqual(packages.parse_source("https://github.com/a/b.git")[1:], ("a/b", "b"))
        self.assertEqual(packages.parse_source("a/b")[1:], ("a/b", "b"))


if __name__ == "__main__":
    unittest.main()

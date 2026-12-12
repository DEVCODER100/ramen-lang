"""Strings and lists in compiled programs (STAGE5_DESIGN.md): the corners.

`tests/native/` has the ordinary programs. Here: each way a string or list operation can stop a
program (the compiled program must print exactly what `ramen run --ir` prints), the optional
memory limit of compiled programs, the memory report, and the build options that go with them.
The programs that end well must also free everything (ctools.CHECK_MEMORY).
"""

import os
import tempfile
import unittest

from boxobox import cbackend
from boxobox import ctools
from tests.helpers import ROOT
from tests.boxobox.test_c_backend import ramen

RAMEN = os.path.join(ROOT, "ramen.py")


def program(body, helpers=""):
    """A whole program: `helpers` (functions), then main with these lines."""
    lines = "".join(f"    {line}\n" for line in body.strip("\n").split("\n"))
    return f"{helpers}fn main() -> None:\n{lines}\nmain()\n"


GROW = "fn grow(items: list[int]) -> None:\n    items.append(9)\n\n"
POKE = "fn poke(grid: list[list[int]]) -> None:\n    grid[0][0] = 5\n\n"
FIXED = "fn fixed() -> list[int]:\n    let a = [1]\n    return a\n\n"
EMPTIED = "fn emptied(xs: list[int]) -> None:\n    print(xs.pop())\n\n"

# name -> (source, words that must be in the error)
TRAPS = {
    "list_index": (program("let xs = [1, 2]\nprint(xs[1], xs[-2])\nprint(xs[-3])"),
                   "index -3 is out of range (length is 2)"),
    "list_index_high": (program("let xs = [1, 2]\nprint(xs[2])"), "index 2 is out of range"),
    "string_index": (program('let s = "né"\nprint(s[1], s[-2])\nprint(s[2])'),
                     "index 2 is out of range (length is 2)"),
    "huge_negative_index": (program('let s = "ab"\nprint(s[-9223372036854775807 - 1])'),
                            "index -9223372036854775808 is out of range"),
    "set_index": (program("let mut xs = [1]\nxs[0] = 2\nprint(xs)\nxs[5] = 0"),
                  "index 5 is out of range (length is 1)"),
    "pop_empty": (program("let mut xs: list[int] = []\nprint(xs)\nprint(xs.pop())"),
                  "cannot pop from an empty list"),
    "pop_index": (program("let mut xs = [1]\nprint(xs.pop(-2))"), "pop index -2 is out of range"),
    "frozen_push": (program("let a = [1]\ngrow(a)", GROW), "cannot change 'items'"),
    "frozen_inside": (program("let g = [[1]]\npoke(g)", POKE), "cannot change 'grid'"),
    "frozen_no_name": (program("fixed().append(2)", FIXED), "cannot change a value"),
    "frozen_before_index": (program("let a = [1]\nlet b = a\nprint(a == b)\npoke([b])", POKE),
                            "cannot change 'grid'"),
    "frozen_before_empty": (program("let a: list[int] = []\nemptied(a)", EMPTIED),
                            "cannot change 'xs'"),
    "let_mut_frozen": (program("let a = [1]\nlet mut b = a"), "cannot make 'b' with 'let mut'"),
    "give_frozen": (program("let a = [1]\nlet mut b = [2]\nprint(b)\nb = a"),
                    "cannot give 'b' a frozen value"),
    "empty_min": (program("let xs: list[str] = []\nprint(min(xs))"), "min needs at least one"),
    "long_line_trap": (program('let mut s = ""\ns += "' + "é" * 3000 + '"\nprint(s[3000])'),
                       "index 3000 is out of range"),
    "empty_max": (program("let xs: list[float] = []\nprint(max(xs))"), "max needs at least one"),
    "too_big": (program('let mut s = "é"\nfor i in range(30):\n    s += s\n    print(len(s))'),
                "the result is too big (limit 10000000 items)"),
    "range_value_too_big": (program("let xs = range(2000000)\nprint(len(xs))"),
                            "range is too big"),
    "range_value_step": (program("let xs = range(1, 2, 0)\nprint(len(xs))"),
                         "range step cannot be 0"),
}

# a literal too long for one C "..." string, with characters of every UTF-8 width
LONG = "abcé日🍜" * 900
FINE = {
    "long_literal": program(f'let s = "{LONG}"\nprint(len(s), s[0], s[3], s[4], s[5], s[-1], '
                            f's[5000], s[-5000])\nprint(s == s + "", [s[63], s[64], s[65]])\n'
                            "print(s)"),
    # a source line too long for one C "..." is part of the error text of its sites
    "long_line": program('let mut s = ""\ns += "' + "x" * 6000 + '"\nprint(len(s), s[5999])'),
    "empty_things": program('let s = ""\nlet xs: list[str] = []\nprint(len(s), s, [s], xs, str(xs))\n'
                            "print(s + s == s, xs == xs)\nfor x in xs:\n    print(x)"),
}

# a program that holds a copy of the list at every level of a recursion
DEEPER = """fn deeper(xs: list[int], n: int) -> None:
    for x in xs:
        if n > 0:
            deeper(xs, n - 1)
        break

"""

# each of these holds more than 1 MB at one time, in its own way
HUNGRY = {
    "strings": program('let mut s = ""\nlet mut kept: list[str] = []\nfor i in range(100000):\n'
                       '    if i % 500 == 0:\n        print(i)\n    s += "a"\n'
                       '    kept.append(s)\nprint("not reached")'),
    "list": program("print(0)\nlet mut xs: list[int] = []\nfor i in range(1000000):\n"
                    "    xs.append(i)\nprint(len(xs))"),
    "copies": program("print(0)\nlet xs = range(20000)\ndeeper(xs, 10)\nprint(1)", DEEPER),
    "str_of_a_list": program("print(0)\nlet xs = range(90000)\nprint(len(str(xs)))"),
    "printing_a_list": program("print(0)\nlet xs = range(90000)\nprint(xs)"),
}


class Built(unittest.TestCase):
    """Builds .rmn sources into a temporary folder and runs them there."""

    @classmethod
    def setUpClass(cls):
        if ctools.find_zig() is None:
            raise unittest.SkipTest("zig is not installed (winget install -e --id zig.zig)")
        problem = ctools.wsl_problem()
        if problem:
            raise unittest.SkipTest(problem)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder.name
        ctools.copy_runtime(cls.folder)

    def write(self, name, source):
        path = os.path.join(self.folder, name + ".rmn")
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(source)
        return path

    def build(self, name, source, extra=()):
        self.write(name, source)
        c_path = os.path.join(self.folder, name + ".c")
        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(cbackend.c_from_file(c_path[:-2] + ".rmn", "linux"))
        flags = [*ctools.SANITIZE, *ctools.CHECK_MEMORY, *extra]
        ok, messages = ctools.compile_c(c_path, c_path[:-2], flags, "linux")
        self.assertTrue(ok, messages)
        self.assertEqual(messages, "")

    def run_built(self, name, env=()):
        return ctools.run_in_wsl(["env", *env, f"./{name}"], self.folder)

    def run_ir(self, name):
        return ctools.run_in_wsl(["python3", ctools.wsl_path(RAMEN), "run", "--ir", name + ".rmn"],
                                 self.folder)


class SameAsTheInterpreter(Built):
    def test_every_way_to_stop(self):
        for name, (source, words) in TRAPS.items():
            with self.subTest(name):
                self.build(name, source)
                wanted = self.run_ir(name)
                self.assertEqual(wanted[2], 1, wanted)
                self.assertIn(words.encode(), wanted[1])  # the program tests what it says
                self.assertEqual(self.run_built(name), wanted)

    def test_programs_that_end_well(self):
        for name, source in FINE.items():
            with self.subTest(name):
                self.build(name, source)
                wanted = self.run_ir(name)
                self.assertEqual((wanted[1], wanted[2]), (b"", 0), wanted)
                self.assertEqual(self.run_built(name), wanted)


class MemoryLimit(Built):
    """A compiled program stops with a clean runtime error when it holds more than its limit at
    one time: 1024 MB, or what `ramen build --memory-limit MB` says."""

    def test_there_is_a_limit_without_asking_for_one(self):
        """About 1.1 GB of strings: too much by default, fine with a higher limit."""
        source = program('let mut piece = "x"\nfor i in range(23):\n    piece = piece + piece\n'
                         'let mut kept = [""]\nfor i in range(140):\n    kept.append(piece + "y")\n'
                         "    if i % 50 == 0:\n        print(i)\nprint(len(kept))")
        self.build("big", source)
        out, err, code = self.run_built("big")
        self.assertEqual((out, code), (b"0\n50\n100\n", 1), err)
        self.assertIn(b"RuntimeError: out of memory: this compiled program reached its limit of "
                      b"1024 MB\n", err)
        self.assertIn(b"--memory-limit 2048\n", err)
        self.build("raised", source, ["-DRAMEN_MEMORY_LIMIT_MB=2048"])
        self.assertEqual(self.run_built("raised"), (b"0\n50\n100\n141\n", b"", 0))

    def test_reaching_the_limit_is_a_clean_runtime_error(self):
        self.build("hungry", HUNGRY["strings"], ["-DRAMEN_MEMORY_LIMIT_MB=1"])
        out, err, code = self.run_built("hungry")
        self.assertEqual((out, code), (b"0\n500\n1000\n", 1))
        self.assertEqual(err.decode(), (
            "Traceback (most recent call last):\n"
            '  File "hungry.rmn", line 11, in <program>\n'
            "    main()\n"
            "RuntimeError: out of memory: this compiled program reached its limit of 1 MB\n"
            "  --> hungry.rmn, line 7, column 11 (in main)\n"
            '            s += "a"\n'
            "              ^\n"
            "Fix: Build it with a higher limit: ramen build hungry.rmn --memory-limit 2\n"))

    def test_the_output_comes_before_the_error(self):
        self.build("merged", HUNGRY["strings"], ["-DRAMEN_MEMORY_LIMIT_MB=1"])
        out, _, _ = ctools.run_in_wsl(["sh", "-c", "./merged 2>&1"], self.folder)
        self.assertTrue(out.startswith(b"0\n500\n1000\nTraceback"), out[:80])

    def test_every_way_of_taking_memory_has_the_limit(self):
        for name, source in HUNGRY.items():
            with self.subTest(name):
                self.build("m_" + name, source, ["-DRAMEN_MEMORY_LIMIT_MB=1"])
                out, err, code = self.run_built("m_" + name)
                self.assertEqual(code, 1, err)
                self.assertTrue(out.startswith(b"0\n"), out[:80])
                self.assertIn(b"out of memory: this compiled program reached its limit of 1 MB",
                              err)
                self.assertIn(b"--> m_" + name.encode() + b".rmn, line ", err)

    def test_the_interpreter_has_no_limit(self):
        """The one place where a compiled program stops and `ramen run --ir` goes on."""
        self.write("free", HUNGRY["list"])
        self.assertEqual(self.run_ir("free"), (b"0\n1000000\n", b"", 0))

    def test_the_same_program_runs_with_the_default_limit(self):
        self.build("enough", HUNGRY["list"])
        self.assertEqual(self.run_built("enough"), (b"0\n1000000\n", b"", 0))

    def test_what_is_thrown_away_does_not_count(self):
        """These two stopped at 1 MB in Stage 5. Now each old value is freed."""
        for name, source, printed in (
                ("one_string", program('let mut s = ""\nfor i in range(100000):\n    s += "a"\n'
                                       "print(len(s))"), b"100000\n"),
                ("one_copy", program("let xs = range(20000)\nlet mut n = 0\n"
                                     "for i in range(100):\n    for x in xs:\n        n += 1\n"
                                     "        break\nprint(n)"), b"100\n"),
        ):
            with self.subTest(name):
                self.build(name, source, ["-DRAMEN_MEMORY_LIMIT_MB=1"])
                self.assertEqual(self.run_built(name), (printed, b"", 0))

    def test_ramen_build_takes_the_limit(self):
        path = self.write("raise_it", HUNGRY["list"])
        exe = os.path.join(self.folder, "raise_it_exe")
        base = ["build", path, "--target", "linux", "-o", exe, "--run"]
        out, err, code = ramen([*base, "--memory-limit", "1"])
        self.assertEqual((out, code), ("0\n", 1))
        self.assertIn("reached its limit of 1 MB", err)
        self.assertIn("--memory-limit 2\n", err)
        self.assertEqual(ramen([*base, "--memory-limit", "64"]), ("0\n1000000\n", "", 0))

    def test_a_bad_limit_is_a_usage_error(self):
        for words in (["--memory-limit"], ["--memory-limit", "0"], ["--memory-limit", "lots"],
                      ["--memory-limit", "-5"], ["--memory-limit", "1.5"]):
            with self.subTest(words):
                out, err, code = ramen(["build", "x.rmn", *words])
                self.assertEqual((out, code), ("", 1))
                self.assertTrue(err.startswith("UsageError: "), err)

    def test_the_memory_report(self):
        """Every block is counted, and all of them are freed."""
        self.build("counted", program('let mut xs: list[str] = []\nxs.append("a" + "b")\n'
                                      "print(xs)"))
        out, err, code = self.run_built("counted", ["RAMEN_MEMORY_REPORT=1"])
        self.assertEqual((out, code), (b"['ab']\n", 0))
        # three blocks: the list, its items, the joined string. A literal takes none.
        self.assertRegex(err, rb"^ramen memory: 3 blocks made, 3 freed, 0 bytes in use, "
                              rb"\d+ at most\n$")

    def test_ascii_indexing_takes_no_memory(self):
        self.build("ascii", program('let s = "abcdefgh"\nlet mut n = 0\nfor i in range(1000):\n'
                                    '    if s[i % 8] == "c":\n        n += 1\nprint(n)'))
        out, err, _ = self.run_built("ascii", ["RAMEN_MEMORY_REPORT=1"])
        self.assertEqual(out, b"125\n")
        self.assertIn(b"ramen memory: 0 blocks made", err)

    def test_the_position_table_is_made_only_when_needed(self):
        """Dev's condition 3: only when a non-ASCII string is first indexed (far enough in
        that counting from the start would be slow), and then once."""
        text = "é" * 200
        for name, lines, blocks in (
                ("never_indexed", f'let s = "{text}"\nprint(len(s), s == s)', 0),
                ("indexed_near_the_start", f'let s = "{text}"\nprint(s[3])', 1),
                ("indexed_far_in", f'let s = "{text}"\nprint(s[150])', 2),
                ("indexed_twice", f'let s = "{text}"\nprint(s[150], s[199])', 3),
        ):
            with self.subTest(name):
                self.build(name, program(lines))
                _, err, code = self.run_built(name, ["RAMEN_MEMORY_REPORT=1"])
                self.assertEqual(code, 0, err)
                # each é that s[i] gives back is one new string; the table is one more block
                self.assertIn(f"ramen memory: {blocks} blocks made, {blocks} freed, "
                              "0 bytes in use".encode(), err)


class FrozenFlag(Built):
    def test_bench_no_frozen_removes_the_check(self):
        source = program("let a = [1]\ngrow(a)\nprint(a)", GROW)
        self.build("checked", source)
        self.assertEqual(self.run_built("checked")[2], 1)
        self.build("unchecked", source, ["-DRAMEN_NO_FROZEN_CHECKS"])
        self.assertEqual(self.run_built("unchecked"), (b"[1, 9]\n", b"", 0))


if __name__ == "__main__":
    unittest.main()

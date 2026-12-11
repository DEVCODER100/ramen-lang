"""Memory in compiled programs (STAGE6_DESIGN.md): the places where counting is easy to get
wrong. Each program must print what `ramen run --ir` prints, and end having freed every block it
made. They are built with ctools.CHECK_MEMORY, which also overwrites freed memory; the same
programs run under AddressSanitizer in test_c_asan.py.
"""

import re
import unittest

from boxobox import cbackend
from boxobox import ctools
from tests.boxobox.test_c_strings_lists import Built, program

SHOUT = """fn shout(s: str) -> str:
    if len(s) > 0:
        let s = s + "!"
        print(s)
    return s

"""
KEEPS = """fn keeps(items: list[int]) -> list[int]:
    if len(items) > 0:
        let items = items
        print(items)
    return items

"""
LAST = """fn last(a: str, words: list[str]) -> str:
    for a in words:
        print(a)
    return a

"""
SAME = """fn same(xs: list[str]) -> list[str]:
    return xs

fn fixed() -> str:
    return "fixed"

fn made(n: int) -> list[str]:
    return [str(n), str(n + 1)]

"""
FIND = """fn find(grid: list[list[str]], wanted: str) -> str:
    let mut seen = ""
    for row in grid:
        for word in row:
            seen += word
            if word == wanted:
                return seen + "?"
            if len(seen) > 20:
                break
    return seen

"""
TREE = """fn tree(depth: int) -> list[list[str]]:
    if depth == 0:
        return [["leaf" + str(depth)]]
    let mut left = tree(depth - 1)
    let right = tree(depth - 1)
    for row in right:
        left.append(row)
    return left

"""

PARSE = """fn parse(s: str) -> Result[str, str]:
    if len(s) > 2:
        return Ok(s + "!")
    return Err("short " + s)

"""
BAD = """fn bad(n: int) -> Result[int, list[str]]:
    if n < 0:
        return Err(["bad" + str(n), "x"])
    return Ok(n)

"""
PICK = """fn pick(o: Option[str]) -> str:
    match o:
        case Some(s):
            let s = s + "!"
            return s
        case None:
            return "none"

fn again(o: Option[str]) -> Option[str]:
    let o = o
    return o

"""
CHAIN = """fn chain(n: int) -> Option[list[str]]:
    if n == 0:
        return None
    match chain(n - 1):
        case Some(xs):
            let mut ys: list[str] = []
            for x in xs:
                ys.append(x)
            ys.append(str(n) + "z")
            return Some(ys)
        case None:
            return Some([str(n)])

"""
FIRST = """fn first_long(words: list[str], size: int) -> Option[str]:
    for w in words:
        if len(w) >= size:
            return Some(w)
    return None

"""

PROGRAMS = {
    # the same value on both sides
    "assign_back": program('let mut a = ["x" + "y"]\nlet mut b = a\na = b\nb = a\nprint(a, b)'),
    "set_item_to_itself": program('let mut words = ["a" + "b", "c" + "d"]\n'
                                  "words[0] = words[0]\nwords[-1] = words[1]\nprint(words)\n"
                                  "let mut g = [[1, 2]]\ng[0] = g[0]\nprint(g)"),
    "append_a_string_to_itself": program('let mut s = "é" + "a"\nfor i in range(8):\n'
                                         "    s += s\nprint(len(s), s[300], s[-1])"),
    # `+=` must not change what a second holder sees
    "two_names_one_string": program('let mut s = "ab" + "c"\nlet mut t = s\nlet u = s\n'
                                    's += "!"\nt += "?"\nprint(s, t, u)'),
    "a_string_in_a_list": program('let mut s = "ab" + "c"\nlet mut kept: list[str] = []\n'
                                  "for i in range(5):\n    kept.append(s)\n    s += str(i)\n"
                                  "print(s, kept)"),
    "append_to_a_literal": program('let mut n = 0\nfor i in range(5):\n    let mut s = "é"\n'
                                   '    s += "x"\n    n += len(s)\nprint(n, "é")'),
    "append_and_index": program('let mut s = ""\nfor i in range(300):\n    s += "é日a"\n'
                                "    if i % 50 == 0:\n        print(s[len(s) - 2], s[i])\n"
                                "print(len(s))"),
    # parameters that the function writes to (so it must count them itself)
    "a_parameter_made_again": program('let a = "hi" + ""\nprint(shout(a), a, shout("lit"))',
                                      SHOUT),
    "a_list_parameter_made_again": program("let mut a = [1]\nlet b = keeps(a)\na.append(2)\n"
                                           "print(a, b)", KEEPS),
    "a_parameter_as_loop_variable": program('let words = ["u" + "v", "w" + "x"]\n'
                                            'print(last("p" + "q", words), words)', LAST),
    # what a function gives back
    "return_a_parameter_a_literal_a_temporary": program(
        'let mut a = ["z" + "z"]\nlet mut b = same(a)\nb.append(fixed())\nsame(a)\n'
        "fixed()\nmade(7)\nprint(a, b, made(1), same(made(3)))", SAME),
    "return_from_inside_loops": program(
        'let grid = [["aa" + "", "bb"], ["cc", "dd" + ""]]\n'
        'print(find(grid, "cc"), find(grid, "zz"))', FIND),
    "recursion_that_builds_lists": program("let t = tree(6)\nprint(len(t), t[0], t[-1])", TREE),
    # lists inside lists, shared and not
    "one_row_twice": program("let mut row = [1]\nlet mut g = [row, row]\ng.pop()\n"
                             "g[0].append(2)\nprint(row, g)\ng = [[3]]\nrow.append(4)\n"
                             "print(row, g)"),
    "pop_and_throw_away": program('let mut ws = ["a" + "1", "b" + "2", "c" + "3"]\n'
                                  "ws.pop()\nlet mut first = ws.pop(0)\nfirst += \"!\"\n"
                                  "print(ws, first)\nlet mut g = [[ws]]\ng.pop()\nprint(g, ws)"),
    "change_a_list_while_looping_over_it": program(
        'let mut ws = ["a" + "", "b" + "", "c" + ""]\nfor w in ws:\n    ws.pop()\n'
        "    ws.append(w + w)\n    print(w, ws)"),
    "freeze_and_share": program('let mut g = [["a" + "b"], ["c"]]\nlet f = g\nlet h = f\n'
                                'g[0].append("d")\nprint(g, f, h, f == h, g == f)'),
    "many_rounds": program('let mut keep: list[list[str]] = []\nfor i in range(2000):\n'
                           '    let row = [str(i), "x" + str(i * 2)]\n    keep.append(row)\n'
                           "    if len(keep) > 3:\n        keep.pop(0)\nprint(keep)"),
    # text that takes memory of its own
    "tables_of_literals": program(
        f'let s = "{"é" * 200}"\nlet t = "{"日" * 200}"\nfor i in range(3):\n'
        "    print(s[150], s[199], t[100], t[-1])"),
    "new_characters": program('let s = "né日🍜"\nlet mut out: list[str] = []\n'
                              "for i in range(len(s)):\n    out.append(s[i])\n"
                              "    out.append(s[-1 - i])\nprint(out, max(out), min(out))"),
    "text_of_values": program('let mut all = ""\nfor i in range(50):\n'
                              "    all += str([i, i + 1]) + str(i) + str(i == 3) + str(0.5)\n"
                              '    all = all + str("s" + "t")\n    if len(all) > 200:\n'
                              '        all = ""\nprint(all)'),
    # Option and Result (Stage 7): a struct that owns a count on what is inside it
    "option_of_a_string": program('let a: Option[str] = Some("x" + "y")\nlet mut b = a\n'
                                  'b = Some("z" + "w")\nprint(a, b, a == b)\nb = a\nprint(b == a)'),
    "option_of_a_list_is_frozen": program(
        "let mut xs = [1, 2]\nlet o = Some(xs)\nxs.append(3)\nprint(o, xs)\n"
        "let mut m: Option[list[int]] = Some([5])\nm = Some(xs)\nprint(m)"),
    "a_list_of_options": program(
        'let mut os: list[Option[str]] = []\nfor i in range(6):\n    if i % 2 == 0:\n'
        '        os.append(Some(str(i) + "x"))\n    else:\n        os.append(None)\n'
        'os[1] = Some("q" + "r")\nos[0] = os[0]\nprint(os, len(os))\nlet p = os.pop()\n'
        "print(p, os)"),
    "a_result_through_a_function": program(
        'for w in ["a", "abc", "abcd"]:\n    match parse(w):\n        case Ok(v):\n'
        "            print(v)\n        case Err(e):\n            print(e)\n"
        'print(parse("zzz"), parse("z"))', PARSE),
    "an_option_in_an_option": program(
        'let o: Option[Option[str]] = Some(Some("a" + "b"))\n'
        "let n: Option[Option[str]] = Some(None)\nprint(o, n, o == n)\n"
        "match o:\n    case Some(inner):\n        print(inner)\n    case None:\n"
        "        print(0)"),
    "a_case_name_made_again": program('print(pick(Some("a" + "b")), pick(None))\n'
                                      'print(again(Some("c" + "d")), again(None))', PICK),
    "err_of_a_list_in_a_list_of_results": program(
        "let mut rs: list[Result[int, list[str]]] = []\nfor i in range(-2, 3):\n"
        "    rs.append(bad(i))\nprint(rs)\nlet last = rs.pop()\nprint(last, len(rs))", BAD),
    "a_list_of_results_set_and_popped": program(
        'let mut rs: list[Result[str, str]] = [Ok("a" + "b"), Err("c" + "d")]\n'
        'rs[0] = rs[1]\nrs.append(Ok("e" + "f"))\nlet last = rs.pop()\nprint(rs, last)'),
    "freezing_through_ok": program(
        'let mut m = [["a" + "b"], ["c"]]\nlet r: Result[list[list[str]], str] = Ok(m)\n'
        'm[0].append("d")\nm[1] = ["e" + "f"]\nprint(r, m)\n'
        'let s: Result[list[list[str]], str] = Err("no" + "pe")\nprint(s)'),
    "an_option_built_by_recursion": program(
        "let c = chain(6)\nprint(c)\nmatch c:\n    case Some(xs):\n        print(len(xs), xs[-1])\n"
        "    case None:\n        print(0)", CHAIN),
    "an_option_returned_from_inside_a_loop": program(
        'print(first_long(["a", "bcd", "efgh"], 3), first_long(["a"], 2))\n'
        'let found = first_long(["ramen", "it" + "s"], 4)\nprint(found == Some("ramen"), found == None)',
        FIRST),
    "options_in_a_loop_do_not_pile_up": program(
        "let mut total = 0\nfor i in range(3000):\n    let o = Some([str(i), \"x\" + str(i)])\n"
        "    match o:\n        case Some(xs):\n            total += len(xs[0]) + len(xs[1])\n"
        "        case None:\n            total = -1\nprint(total)"),
    "text_of_options_and_results": program(
        'let a: Option[str] = Some("it" + "\'s")\nlet b: Result[list[str], str] = Ok(["x" + "y"])\n'
        'let c: Result[int, Option[str]] = Err(Some("z"))\n'
        "print(str(a) + str(b) + str(c), a, b, c)"),
    "a_match_on_literals_of_an_option": program(
        'let words: list[Option[str]] = [Some("a" + "b"), Some("z"), None]\nfor o in words:\n'
        '    match o:\n        case Some("ab"):\n            print("ab!")\n'
        "        case Some(other):\n            print(other)\n        case None:\n"
        '            print("nothing")'),
    "match_on_a_string": program('let words = ["a" + "", "b" + "c", "zz"]\nfor w in words:\n'
                                 '    match w:\n        case "a":\n            print(1)\n'
                                 "        case other:\n            print(other + w)"),
}

REPORT = rb"ramen memory: (\d+) blocks made, (\d+) freed, (\d+) bytes in use, (\d+) at most\n\Z"


class Corners(Built):
    def report(self, name):
        """Run a built program: (stdout, blocks made, freed, bytes at the end, most bytes)."""
        out, err, code = self.run_built(name, ["RAMEN_MEMORY_REPORT=1"])
        found = re.match(REPORT, err)
        self.assertTrue(found, err[-400:])
        self.assertEqual(code, 0, err)
        return (out, *map(int, found.groups()))

    def test_every_program_frees_everything_and_prints_the_same(self):
        for name, source in PROGRAMS.items():
            with self.subTest(name):
                self.build(name, source)
                wanted = self.run_ir(name)
                self.assertEqual((wanted[1], wanted[2]), (b"", 0), wanted)
                self.assertEqual(self.run_built(name), wanted)
                _, made, freed, used, _ = self.report(name)
                self.assertGreater(made, 0)
                self.assertEqual((made - freed, used), (0, 0))

    def test_memory_does_not_pile_up(self):
        """100 times as many rounds, hardly more memory at the busiest moment."""
        most = []
        for rounds in (200, 20000):
            self.build(f"rounds{rounds}", program(
                f"let mut total = 0\nfor i in range({rounds}):\n"
                '    let row = [str(i), "x" + str(i)]\n    let mut s = row[0] + row[1]\n'
                "    total += len(s)\nprint(total > 0)"))
            most.append(self.report(f"rounds{rounds}")[4])
        self.assertLess(most[1], most[0] + 100)

    def test_adding_to_a_string_in_a_loop_is_cheap(self):
        """20,000 times `s += "a"` made 20,000 strings in Stage 5 (200 MB). Now the string is
        made longer in place, with spare room that doubles."""
        self.build("grow", program('let mut s = ""\nfor i in range(20000):\n    s += "a"\n'
                                   "print(len(s))"))
        out, made, freed, used, most = self.report("grow")
        self.assertEqual((out, used), (b"20000\n", 0))
        self.assertLess(made, 3)  # the first string, then only its block grows
        self.assertLess(most, 100_000)


class TheCheckWorks(Built):
    """A check that cannot fail proves nothing: with the releases taken out of the C, the
    program must notice that it still holds memory."""

    def test_a_leak_is_noticed(self):
        path = self.write("leaky", program('let s = "a" + "b"\nprint(s)'))
        text = cbackend.c_from_file(path, "linux")
        broken = re.sub(r"(?m)^    rt_str_release\(v_\w+\);\n", "", text)
        self.assertNotEqual(broken, text)
        c_path = path[:-4] + ".c"
        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(broken)
        ok, messages = ctools.compile_c(c_path, c_path[:-2], ctools.CHECK_MEMORY, "linux")
        self.assertTrue(ok, messages)
        out, err, code = self.run_built("leaky")
        self.assertEqual((out, code), (b"ab\n", 70))
        self.assertIn(b"InternalError: memory leak: 1 blocks made, 0 freed", err)


if __name__ == "__main__":
    unittest.main()

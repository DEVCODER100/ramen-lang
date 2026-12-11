"""Lowering the core of Native subset v1 to IR (lower.py)."""

import glob
import os
import unittest

import irprint
import lower
from irverify import verify
from tests.helpers import ROOT

FIB = """\
fn fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

fn main() -> None:
    print(fib(10))
"""


def lowered(source):
    result = lower.lower_source(source, verify=True)
    return result


class LowerTests(unittest.TestCase):
    def skipped(self, source, name, words):
        result = lowered(source)
        self.assertIn(name, result.skipped)
        self.assertIn(words, result.skipped[name])
        self.assertIsNone(result.program.function(name))

    def text(self, source, name):
        function = lowered(source).program.function(name)
        self.assertIsNotNone(function)
        return irprint.show_function(function)

    # ----- what is lowered -----

    def test_fib_shape(self):
        result = lowered(FIB)
        self.assertEqual(result.skipped, {})
        text = irprint.show(result.program)
        self.assertIn("t0 = lt.i n, 2", text)
        self.assertIn("call fib(", text)
        self.assertIn("@ line 4 col", text)  # a trapping instruction carries line and column
        self.assertEqual(verify(result.program), [])

    def test_text_round_trip(self):
        program = lowered(FIB).program
        self.assertEqual(irprint.parse(irprint.show(program)), program)

    def test_positions_are_plain_ints(self):
        """A Position is an int that also knows a column; the IR must hold plain numbers."""
        program = lowered(FIB).program
        for function in program.functions:
            for block in function.blocks:
                for instr in block.instrs:
                    self.assertIn(type(instr.line), (int, type(None)))
                    self.assertIn(type(instr.column), (int, type(None)))

    def test_while_with_break(self):
        text = self.text("""\
fn f(n: int) -> int:
    let mut i = 0
    while True:
        if i >= n:
            break
        i += 1
    return i
""", "f")
        self.assertIn("jump while1_body", text)  # `while True` needs no test
        self.assertIn("jump while1_end", text)  # break

    def test_for_range_forms(self):
        for header in ("range(5)", "range(1, 5)", "range(10, 0, -2)"):
            text = self.text(f"""\
fn f() -> int:
    let mut s = 0
    for i in {header}:
        s += i
    return s
""", "f")
            self.assertIn("range.len", text)

    def test_unreachable_code_is_dropped(self):
        text = self.text("""\
fn f() -> int:
    return 1
    print(2)
""", "f")
        self.assertNotIn("print", text)

    def test_variable_called_like_a_temporary(self):
        program = lowered("""\
fn f(t0: int) -> int:
    let t1 = t0 + 1
    let t2 = t1 * 2 + t0
    return t2
""").program
        self.assertEqual(verify(program), [])

    def test_same_name_with_two_types(self):
        program = lowered("""\
fn f(a: int) -> int:
    if a > 0:
        let x = 1
        return x
    else:
        let x = 2.5
        return int(x)
""").program
        self.assertEqual(verify(program), [])
        function = program.function("f")
        self.assertEqual(sorted(name for name, _ in function.locals if name.startswith("x")),
                         ["x", "x_2"])

    def test_let_shadowing_a_parameter(self):
        program = lowered("""\
fn f(n: int) -> int:
    let n = n + 1
    return n
""").program
        self.assertEqual(verify(program), [])

    def test_builtins_lower(self):
        program = lowered("""\
fn f(a: int, b: float, c: bool) -> None:
    print(abs(a), abs(b), min(a, 3, 5), max(b, 1.5), round(b), round(a))
    print(int(b), int(c), float(a), float(c), int(a), float(b))
""").program
        self.assertEqual(verify(program), [])

    def test_names_that_are_words_of_the_ir_text(self):
        """`ret`, `jump`, `true`, `unit`, `copy` ... are legal RAMEN names; the IR text must still
        read back, so they get another slot name."""
        program = lowered("""fn f(ret: int) -> int:
    let jump = ret + 1
    let true = jump * 2
    let unit = true + 1
    let copy = unit
    let entry = copy + 1
    return entry
""").program
        self.assertEqual(irprint.parse(irprint.show(program)), program)
        names = [name for name, _ in program.function("f").params + program.function("f").locals]
        self.assertNotIn("ret", names)
        self.assertNotIn("true", names)

    def test_mutual_recursion(self):
        result = lowered("""\
fn even(n: int) -> bool:
    if n == 0:
        return True
    return odd(n - 1)

fn odd(n: int) -> bool:
    if n == 0:
        return False
    return even(n - 1)
""")
        self.assertEqual(result.skipped, {})
        self.assertEqual(len(result.program.functions), 2)

    def test_one_scope_per_function(self):
        """SPEC.md section 4: a second `let x` replaces the first, also inside a block."""
        function = lowered("""fn f() -> int:
    let x = 1
    for i in range(2):
        let x = i * 100
    return x
""").program.function("f")
        self.assertEqual([name for name, _ in function.locals if name.startswith("x")], ["x"])

    # ----- what is not lowered yet, with a reason -----

    def test_reading_a_name_after_its_block_not_lowered(self):
        self.skipped("""fn f() -> int:
    for i in range(2):
        let y = i
    return y
""", "f", "after the block that made it")

    def test_remaking_a_name_with_a_different_let_mut_not_lowered(self):
        self.skipped("""fn f() -> int:
    let mut x = 1
    if True:
        let x = 2
    x = 5
    return x
""", "f", "made again with another type or with a different `let mut`")

    def test_strings(self):
        """Part 3c step 1: literals, +, len, indexing, str(x), comparisons, print."""
        text = self.text("""\
fn f(s: str, n: int) -> str:
    let t = s + "!"
    if t < "b" and len(t) > 1:
        print(t, t[-1])
    return str(n) + t[0]
""", "f")
        self.assertIn('t = str.concat s, "!" @ line 2 col 15', text)
        self.assertIn("lt.s t, \"b\"", text)
        self.assertIn("str.len t", text)
        self.assertIn("str.get t, -1 @ line 4", text)
        self.assertIn("tostr n", text)

    def test_lists(self):
        """Part 3c step 2: let freezes, let mut checks the frozen flag, changes carry the name."""
        text = self.text("""\
fn f(xs: list[int]) -> int:
    let a = [1, 2]
    let mut b = xs
    b.append(a[0])
    b[0] = b.pop()
    return len(b)
""", "f")
        self.assertIn("list.new", text)
        self.assertIn('list.push t0, 1 name=""', text)
        self.assertIn("a = freeze t0", text)
        self.assertIn("list.is_frozen xs", text)
        self.assertIn('trap let_mut_frozen "b" @ line 3 col 5', text)
        self.assertIn('list.push b, t', text)
        self.assertIn('name="b"', text)
        self.assertIn("list.pop b name=\"b\" @ line 5", text)
        self.assertIn("list.len b", text)

    def test_option_result_and_match(self):
        """Part 3c step 3: constructors, and match as tests and branches."""
        text = self.text("""\
fn f(o: Option[int], r: Result[int, str]) -> int:
    match r:
        case Err(e):
            print(e)
        case Ok(_):
            pass
    match o:
        case Some(3):
            return 3
        case Some(x):
            return x
        case None:
            return 0
""", "f")
        for words in ("is_ok t0", "branch t1, match1_test2, unwrap1", "e = copy t2",
                      "t2 = unwrap_err t0", "is_some", "unwrap t", "eq t", ", 3",
                      "trap internal"):
            self.assertIn(words, text)
        text = self.text("fn g() -> Result[int, str]:\n    let x: Option[int] = None\n"
                         "    print(x)\n    return Ok(1)\n", "g")
        self.assertIn("x = none", text)
        self.assertIn("ok 1", text)

    def test_a_case_name_read_after_the_match_is_not_lowered(self):
        self.skipped("fn f(o: Option[int]) -> int:\n    match o:\n        case Some(n):\n"
                     "            print(n)\n        case None:\n            print(0)\n"
                     "    return n\n", "f", "read after the block")

    def test_for_over_a_list_copies_it_first(self):
        text = self.text("fn f(xs: list[str]) -> None:\n    for x in xs:\n        print(x)\n", "f")
        self.assertIn("t0 = list.copy xs @ line 2", text)
        self.assertIn("x = list.get t0, t2 @ line 2", text)
        self.assertNotIn("list.push", text)  # the copy is one instruction, not a loop

    def test_mixed_comparison_not_lowered(self):
        self.skipped("""\
fn f(a: int, b: float) -> bool:
    return a < b
""", "f", "mixed int/float comparison")

    def test_round_with_digits_not_lowered(self):
        self.skipped("""\
fn f(b: float) -> float:
    return round(b, 2)
""", "f", "round with digits is not supported yet")

    def test_assigning_to_a_plain_let_is_a_check_error(self):
        """Step 3c, decision 2: the checker refuses it, so there is nothing to lower."""
        import checker
        with self.assertRaises(checker.RamenTypeError):
            lowered("fn f() -> int:\n    let x = 1\n    x = 2\n    return x\n")

    def test_caller_of_a_skipped_function_is_skipped(self):
        result = lowered("""\
fn g(b: bool) -> int:
    if b:
        let x = 1
    return x

fn f() -> int:
    return g(True)
""")
        self.assertEqual(set(result.skipped), {"f", "g"})
        self.assertEqual(result.program.functions, [])

    def test_not_compilable_function_says_why(self):
        result = lowered("""\
fn f(d: dict[str, int]) -> int:
    return 1
""")
        self.assertIn("not compilable", result.skipped["f"])

    # ----- every function of every example -----

    def test_every_compilable_function_lowers_or_says_why(self):
        """Never a crash, and whatever is lowered passes the verifier."""
        from ramen import check_file
        files = []
        for folder in ("examples", "programs", os.path.join("tests", "rmn"),
                       os.path.join("tests", "native")):
            files += glob.glob(os.path.join(ROOT, folder, "**", "*.rmn"), recursive=True)
        self.assertTrue(files)
        done = 0
        for path in files:
            if check_file(path):  # a program with a mistake in it (examples/broken)
                continue
            with open(path, encoding="utf-8-sig") as file:
                code = file.read()
            with self.subTest(path=os.path.relpath(path, ROOT)):
                try:
                    result = lowered(code)
                except ImportError:
                    continue
                done += 1
                self.assertEqual(verify(result.program), [])
                self.assertEqual(irprint.parse(irprint.show(result.program)), result.program)
                for reason in result.skipped.values():
                    self.assertTrue(reason)
        self.assertGreater(done, 10)


if __name__ == "__main__":
    unittest.main()

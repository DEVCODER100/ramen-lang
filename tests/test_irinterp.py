"""The IR interpreter (irinterp.py) on hand-written IR: each instruction's rule from IR.md."""

import contextlib
import io
import unittest

import irinterp
import irprint
from interpreter import RamenError
from irverify import verify


def run(text):
    """Run `main` of IR text. Return (what it printed, the RamenError or None)."""
    program = irprint.parse(text)
    assert verify(program) == [], verify(program)
    out = io.StringIO()
    error = None
    with contextlib.redirect_stdout(out):
        try:
            irinterp.run_program(program, "t.rmn", 1, 1)
        except RamenError as caught:
            error = caught
    return out.getvalue(), error


def body(*lines, locals_=()):
    """The IR text of `fn main() -> unit` with the given instruction lines."""
    declared = "".join(f"  local {name}: {kind}\n" for name, kind in locals_)
    return ("fn main() -> unit\n" + declared + "entry:\n"
            + "".join(f"  {line}\n" for line in lines) + "  ret\n")


class CoreInstructions(unittest.TestCase):
    def prints(self, *lines, locals_=()):
        out, error = run(body(*lines, locals_=locals_))
        self.assertIsNone(error)
        return out

    def test_floor_division_and_remainder(self):
        """-7 // 2 = -4, -7 % 3 = 2, 7 // -2 = -4, 7 % -3 = -2 (floor, like Python)."""
        out = self.prints("a = floordiv.i -7, 2 @ line 1", "b = mod.i -7, 3 @ line 1",
                          "c = floordiv.i 7, -2 @ line 1", "d = mod.i 7, -3 @ line 1",
                          "print a, b, c, d", locals_=[(n, "i64") for n in "abcd"])
        self.assertEqual(out, "-4 2 -4 -2\n")

    def test_division_gives_a_float(self):
        out = self.prints("a = truediv.i 1, 3 @ line 1", "b = div.f 1.0, 4.0 @ line 1",
                          "print a, b", locals_=[("a", "f64"), ("b", "f64")])
        self.assertEqual(out, "0.3333333333333333 0.25\n")

    def test_exact_int_division_above_2_to_53(self):
        out = self.prints("a = truediv.i 9007199254740993, 1 @ line 1", "print a",
                          locals_=[("a", "f64")])
        self.assertEqual(out, "9007199254740992.0\n")  # the nearest double, as Python does

    def test_round_halves_to_even_and_int_cuts_toward_zero(self):
        out = self.prints("a = round 2.5 @ line 1", "b = round 3.5 @ line 1",
                          "c = f2i -2.7 @ line 1", "print a, b, c",
                          locals_=[(n, "i64") for n in "abc"])
        self.assertEqual(out, "2 4 -2\n")

    def test_print_formats(self):
        out = self.prints("print 1, 2.0, true, false", "print", "print 1e16, +inf, -inf, +nan")
        self.assertEqual(out, "1 2.0 True False\n\n1e+16 inf -inf nan\n")

    def test_nan_is_not_equal_to_itself(self):
        out = self.prints("a = eq +nan, +nan", "b = ne +nan, +nan", "print a, b",
                          locals_=[("a", "bool"), ("b", "bool")])
        self.assertEqual(out, "False True\n")

    def test_checked_arithmetic_traps(self):
        for op, a, b in (("add.i", 9223372036854775807, 1), ("sub.i", -9223372036854775808, 1),
                         ("mul.i", 4611686018427387904, 2)):
            with self.subTest(op=op):
                _, error = run(body(f"a = {op} {a}, {b} @ line 3 col 5", locals_=[("a", "i64")]))
                self.assertIn("integer overflow", str(error))
                self.assertTrue(str(error).startswith("Line 3, column 5: "))

    def test_min_div_minus_one_overflows(self):
        _, error = run(body("a = floordiv.i -9223372036854775808, -1 @ line 1",
                            locals_=[("a", "i64")]))
        self.assertIn("integer overflow", str(error))

    def test_branch_and_loop(self):
        text = """\
fn main() -> unit
  local i: i64
  local c: bool
entry:
  i = copy 0
  jump head
head:
  c = lt.i i, 3
  branch c, body, done
body:
  print i
  i = add.i i, 1 @ line 1
  jump head
done:
  ret
"""
        out, error = run(text)
        self.assertEqual((out, error), ("0\n1\n2\n", None))

    def test_the_trail_of_an_error(self):
        text = """\
fn g() -> unit
  local a: f64
entry:
  a = div.f 1.0, 0.0 @ line 3 col 9
  ret

fn main() -> unit
entry:
  call g() @ line 7 col 5
  ret
"""
        out, error = run(text)
        self.assertEqual(error.innermost, "g")
        self.assertEqual(error.frames, [("t.rmn", 7, "main"), ("t.rmn", 1, "<program>")])

    def test_depth_limit(self):
        text = """\
fn f() -> unit
entry:
  call f() @ line 2 col 3
  ret

fn main() -> unit
entry:
  call f() @ line 6 col 3
  ret
"""
        _, error = run(text)
        self.assertIn("too many calls inside each other (does 'f' ever stop?)", str(error))
        self.assertEqual(len(error.frames), 100)  # main and 99 calls of f are active

    def test_range_len(self):
        out = self.prints("a = range.len 0, 10, 3 @ line 1", "b = range.len 5, 0, 1 @ line 1",
                          "c = range.len 5, 0, -2 @ line 1", "print a, b, c",
                          locals_=[(n, "i64") for n in "abc"])
        self.assertEqual(out, "4 0 3\n")

    def test_range_traps(self):
        _, error = run(body("a = range.len 0, 5, 0 @ line 2 col 1", locals_=[("a", "i64")]))
        self.assertIn("range step cannot be 0", str(error))
        _, error = run(body("a = range.len 0, 2000000, 1 @ line 2 col 1",
                            locals_=[("a", "i64")]))
        self.assertIn("range is too big (limit 1000000)", str(error))


class OtherInstructions(unittest.TestCase):
    """Strings, lists, Option, Result: written from IR.md, lowered in part 3c."""

    def prints(self, *lines, locals_=()):
        out, error = run(body(*lines, locals_=locals_))
        self.assertIsNone(error)
        return out

    def test_strings(self):
        out = self.prints('a = str.concat "ab", "cd" @ line 1', "b = str.len a",
                          "c = str.get a, -1 @ line 1", "print a, b, c",
                          locals_=[("a", "str"), ("b", "i64"), ("c", "str")])
        self.assertEqual(out, "abcd 4 d\n")

    def test_list_operations_and_show(self):
        out = self.prints("xs = list.new", 'list.push xs, 1 name="xs" @ line 1',
                          'list.push xs, 2 name="xs" @ line 1',
                          'list.set xs, -1, 5 name="xs" @ line 1',
                          'p = list.pop xs name="xs" @ line 1', "n = list.len xs",
                          "print xs, p, n", locals_=[("xs", "list<i64>"), ("p", "i64"),
                                                      ("n", "i64")])
        self.assertEqual(out, "[1] 5 1\n")

    def test_list_copy_is_shallow_and_changeable(self):
        """The copy has its own items list (a push does not show), shares the inner lists, and
        is changeable even when the original is frozen."""
        out = self.prints("inner = list.new", "xs = list.new",
                          'list.push xs, inner name="" @ line 1',
                          "ys = list.copy xs @ line 1",
                          'list.push ys, inner name="ys" @ line 1',
                          'list.push inner, 7 name="inner" @ line 1',
                          "print xs, ys", "frozen = freeze xs", "zs = list.copy frozen @ line 1",
                          "a = list.is_frozen zs", 'list.push zs, inner name="zs" @ line 1',
                          "z = list.get zs, 0 @ line 1", "b = list.is_frozen z",
                          "print a, b",
                          locals_=[("inner", "list<i64>"), ("xs", "list<list<i64>>"),
                                   ("ys", "list<list<i64>>"), ("frozen", "list<list<i64>>"),
                                   ("zs", "list<list<i64>>"), ("z", "list<i64>"),
                                   ("a", "bool"), ("b", "bool")])
        self.assertEqual(out, "[[7]] [[7], [7]]\nFalse True\n")

    def test_index_trap(self):
        _, error = run(body("xs = list.new", "x = list.get xs, 0 @ line 4 col 9",
                            locals_=[("xs", "list<i64>"), ("x", "i64")]))
        self.assertTrue(str(error).startswith("Line 4, column 9: index 0 is out of range "
                                              "(length is 0)"))

    def test_frozen_list(self):
        _, error = run(body("xs = list.new", "ys = freeze xs",
                            'list.push ys, 1 name="ys" @ line 5',
                            locals_=[("xs", "list<i64>"), ("ys", "list<i64>")]))
        self.assertIn("cannot change 'ys': the value is frozen", str(error))

    def test_option_and_result(self):
        out = self.prints("a = some 1", "b = none", "c = ok 2", "d = err 3", "x = is_some a",
                          "y = unwrap a", "print a, b, c, d, x, y",
                          locals_=[("a", "option<i64>"), ("b", "option<i64>"),
                                   ("c", "result<i64, i64>"), ("d", "result<i64, i64>"),
                                   ("x", "bool"), ("y", "i64")])
        self.assertEqual(out, "Some(1) None Ok(2) Err(3) True 1\n")


if __name__ == "__main__":
    unittest.main()

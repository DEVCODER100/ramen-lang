"""The IR text form, JSON form and parser (irprint.py)."""

import json
import unittest

from ir import (BOOL, F64, I64, STR, UNIT, UNIT_VALUE, Block, Const, Function, Instr, Jump,
                Local, Program, Ret, Trap, list_of, option_of, result_of)
from irprint import ParseError, as_data, as_json, parse, parse_type, show
from irverify import verify
from tests.ir_samples import C, L, all_three, fib, sign, total

FIB_TEXT = """\
fn fib(n: i64) -> i64
  local t0: bool
  local t1: i64
  local t2: i64
  local t3: i64
  local t4: i64
  local t5: i64
entry:
  t0 = lt.i n, 2
  branch t0, base, rec
base:
  ret n
rec:
  t1 = sub.i n, 1 @ line 4
  t2 = call fib(t1) @ line 4
  t3 = sub.i n, 2 @ line 4
  t4 = call fib(t3) @ line 4
  t5 = add.i t2, t4 @ line 4
  ret t5
"""


class PrintAndParse(unittest.TestCase):
    def test_fib_prints_as_written(self):
        self.assertEqual(show(Program([fib()])), FIB_TEXT)

    def test_hand_written_text_parses_to_the_same_program(self):
        self.assertEqual(parse(FIB_TEXT), Program([fib()]))

    def test_round_trip_of_every_sample(self):
        for program in (Program([fib()]), Program([total()]), Program([sign()]), all_three()):
            self.assertEqual(parse(show(program)), program)

    def test_list_copy_round_trips_through_text_and_json(self):
        xs = list_of(list_of(STR))
        program = Program([Function("f", [("a", xs)], UNIT, [("b", xs)], [
            Block("entry", [Instr("list.copy", "b", (L("a"),), line=3, column=5)], Ret(None))])])
        self.assertIn("  b = list.copy a @ line 3 col 5\n", show(program))
        self.assertEqual(parse(show(program)), program)
        instr = json.loads(as_json(program))["functions"][0]["blocks"][0]["instrs"][0]
        self.assertEqual(instr["op"], "list.copy")

    def test_round_trip_text_to_text(self):
        program = all_three()
        text = show(program)
        self.assertEqual(show(parse(text)), text)

    def test_parsed_programs_verify(self):
        self.assertEqual(verify(parse(show(all_three()))), [])

    def test_every_kind_of_constant_round_trips(self):
        f = Function("f", [("xs", list_of(STR))], UNIT, [("a", STR), ("b", F64)], [
            Block("entry", [
                Instr("copy", "a", (C('quote " comma , at @ line 3 \\ é'),)),
                Instr("copy", "b", (C(-1.5e20),)),
                Instr("copy", "b", (C(float("inf")),)),
                Instr("copy", "b", (C(float("-inf")),)),
                Instr("print", None, (C(True), C(False), C(-7), C(0.1), C("x")),
                      line=2, column=5),
                Instr("print", None, ()),
                Instr("list.push", None, (L("xs"), L("a")), name="x s", line=7),
            ], Ret())])
        program = Program([f])
        self.assertEqual(parse(show(program)), program)

    def test_nan_prints_and_parses(self):
        f = Function("f", [], F64, [("b", F64)], [
            Block("entry", [Instr("copy", "b", (C(float("nan")),))], Ret(L("b")))])
        text = show(Program([f]))
        self.assertIn("copy +nan", text)
        value = parse(text).functions[0].blocks[0].instrs[0].args[0].value
        self.assertTrue(value != value)

    def test_a_slot_named_like_a_float_word_is_a_slot(self):
        f = Function("f", [("inf", I64), ("name", I64)], I64, [], [
            Block("entry", [], Ret(L("inf")))])
        program = Program([f])
        self.assertEqual(parse(show(program)), program)

    def test_traps_and_all_terminators(self):
        f = Function("f", [("c", BOOL), ("i", I64)], UNIT, [], [
            Block("entry", [], Jump("b")),
            Block("b", [], __import__("ir").Branch(L("c"), "t", "r")),
            Block("t", [], Trap("index", (L("i"), C(3)), 9, 4)),
            Block("r", [], Ret())])
        self.assertIn("trap index i, 3 @ line 9 col 4", show(Program([f])))
        self.assertEqual(parse(show(Program([f]))), Program([f]))

    def test_nested_types(self):
        f = Function("f", [("x", result_of(list_of(I64), option_of(STR)))], UNIT, [],
                     [Block("entry", [], Ret())])
        text = show(Program([f]))
        self.assertIn("x: result<list<i64>, option<str>>", text)
        self.assertEqual(parse(text), Program([f]))
        self.assertEqual(parse_type("list<list<f64>>"), list_of(list_of(F64)))

    def test_comments_and_blank_lines_are_ignored(self):
        text = "# a comment\n\nfn f() -> unit\n\n# more\nentry:\n  ret\n"
        self.assertEqual(parse(text), Program([Function("f", [], UNIT, [], [
            Block("entry", [], Ret())])]))

    def test_a_block_without_a_terminator_parses_and_the_verifier_complains(self):
        program = parse("fn f() -> unit\nentry:\n  print 1\n")
        self.assertIsNone(program.functions[0].blocks[0].terminator)
        self.assertIn("no terminator", str(verify(program)[0]))
        self.assertEqual(parse(show(program)), program)


class ParseErrors(unittest.TestCase):
    def fails(self, text, words, line=None):
        with self.assertRaises(ParseError) as caught:
            parse(text)
        self.assertIn(words, str(caught.exception))
        if line:
            self.assertEqual(caught.exception.line, line)

    def test_errors_have_line_numbers(self):
        self.fails("fn f() -> unit\nentry:\n  x = add.i 1,\n", "ends too early", 3)

    def test_a_trailing_comma_in_a_call(self):
        self.fails("fn f() -> unit\nentry:\n  call f(1,)\n  ret\n", "must follow", 3)

    def test_instruction_outside_a_block(self):
        self.fails("fn f() -> unit\n  ret\n", "inside a block", 2)

    def test_text_before_any_function(self):
        self.fails("entry:\n", "expected `fn name", 1)

    def test_after_the_terminator(self):
        self.fails("fn f() -> unit\nentry:\n  ret\n  ret\n", "nothing may follow", 4)

    def test_unknown_type(self):
        self.fails("fn f(x: int) -> unit\nentry:\n  ret\n", "unknown type 'int'", 1)

    def test_a_generic_type_without_arguments(self):
        self.fails("fn f(x: list) -> unit\nentry:\n  ret\n", "needs type arguments", 1)

    def test_a_bad_character(self):
        self.fails("fn f() -> unit\nentry:\n  x = add.i 1 $ 2\n", "unexpected text", 3)

    def test_a_local_after_a_block(self):
        self.fails("fn f() -> unit\nentry:\n  local x: i64\n  ret\n", "before the first block")

    def test_a_terminator_with_a_result(self):
        self.fails("fn f() -> unit\nentry:\n  x = ret\n", "gives no result")


class JsonForm(unittest.TestCase):
    def test_json_shape(self):
        data = json.loads(as_json(Program([fib()])))
        function = data["functions"][0]
        self.assertEqual(function["name"], "fib")
        self.assertEqual(function["params"], [{"name": "n", "type": "i64"}])
        self.assertEqual(function["returns"], "i64")
        entry = function["blocks"][0]
        self.assertEqual(entry["label"], "entry")
        self.assertEqual(entry["instrs"][0], {"op": "lt.i", "dst": "t0", "args": [
            {"local": "n"}, {"const": 2, "type": "i64"}]})
        self.assertEqual(entry["terminator"], {"op": "branch", "cond": {"local": "t0"},
                                               "then": "base", "else": "rec"})
        call = function["blocks"][2]["instrs"][1]
        self.assertEqual((call["callee"], call["line"]), ("fib", 4))
        self.assertEqual(function["blocks"][1]["terminator"], {"op": "ret", "value": {"local": "n"}})

    def test_json_handles_special_floats(self):
        f = Function("f", [], F64, [("b", F64)], [
            Block("entry", [Instr("copy", "b", (C(float("inf")),))], Ret(L("b")))])
        text = as_json(Program([f]))
        self.assertEqual(json.loads(text)["functions"][0]["blocks"][0]["instrs"][0]["args"][0],
                         {"const": "+inf", "type": "f64"})

    def test_json_of_all_samples_is_plain_json(self):
        json.loads(as_json(all_three()))
        self.assertEqual(as_data(Program([]))["functions"], [])


if __name__ == "__main__":
    unittest.main()

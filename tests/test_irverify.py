"""The IR verifier (irverify.py): good programs pass, and each rule has a bad program."""

import copy
import unittest

from ir import (BOOL, F64, I64, STR, UNIT, Block, Branch, Function, Instr, Jump, Program, Ret,
                Trap, list_of, option_of, result_of)
from irverify import check, verify
from tests.ir_samples import C, L, all_three, fib, sign, total


def one(function, *others):
    return Program([function, *others])


def errors_of(program):
    return [str(e) for e in verify(program)]


class GoodPrograms(unittest.TestCase):
    def test_the_samples_verify(self):
        for function in (fib(), total(), sign()):
            self.assertEqual(errors_of(one(function)), [], function.name)
        self.assertEqual(errors_of(all_three()), [])
        check(all_three())  # does not raise

    def test_a_loop_that_defines_in_both_branches_is_fine(self):
        f = Function("f", [("c", BOOL)], I64, [("r", I64)], [
            Block("entry", [], Branch(L("c"), "a", "b")),
            Block("a", [Instr("copy", "r", (C(1),))], Jump("end")),
            Block("b", [Instr("copy", "r", (C(2),))], Jump("end")),
            Block("end", [], Ret(L("r")))])
        self.assertEqual(errors_of(one(f)), [])


class Rules(unittest.TestCase):
    def bad(self, program, words):
        found = errors_of(program)
        self.assertTrue(found, "expected a verifier error")
        self.assertTrue(any(words in message for message in found), found)
        return found

    def test_list_copy(self):
        ints, strs = list_of(I64), list_of(STR)

        def copy_to(source, target):
            return one(Function("f", [("a", source)], UNIT, [("b", target)], [
                Block("entry", [Instr("list.copy", "b", (L("a"),), line=1)], Ret(None))]))

        self.assertEqual(errors_of(copy_to(ints, ints)), [])
        self.bad(copy_to(ints, strs), "list<str>")
        self.bad(copy_to(I64, I64), "list.copy takes a list")

    # rule 1: terminators and labels
    def test_a_block_without_a_terminator(self):
        f = fib()
        f.blocks[1].terminator = None
        found = self.bad(one(f), "has no terminator")
        self.assertIn("fn fib, block base", found[0])

    def test_a_terminator_in_the_middle(self):
        f = fib()
        f.blocks[1].instrs.append(Ret(L("n")))
        self.bad(one(f), "only the last item")

    def test_duplicate_labels(self):
        f = fib()
        f.blocks[2].label = "base"
        self.bad(one(f), "two blocks have this label")

    def test_a_function_without_blocks(self):
        self.bad(one(Function("f", [], UNIT)), "no blocks")

    # rule 2: targets
    def test_a_jump_to_a_missing_block(self):
        f = total()
        f.blocks[0].terminator = Jump("nowhere")
        self.bad(one(f), "'nowhere', which does not exist")

    def test_a_branch_to_a_missing_block(self):
        f = fib()
        f.blocks[0].terminator = Branch(L("t0"), "base", "gone")
        self.bad(one(f), "'gone'")

    # rule 3: slots
    def test_an_undeclared_slot(self):
        f = fib()
        f.blocks[2].instrs[0] = Instr("sub.i", "t1", (L("zzz"), C(1)), line=4)
        self.bad(one(f), "'zzz' is not declared")

    def test_an_undeclared_result_slot(self):
        f = fib()
        f.locals.remove(("t1", I64))
        self.bad(one(f), "result slot 't1' is not declared")

    def test_a_slot_declared_twice(self):
        f = fib()
        f.locals.append(("n", I64))
        self.bad(one(f), "'n' is declared twice")

    def test_a_bad_slot_type(self):
        f = fib()
        f.locals.append(("bad", list_of(UNIT)))
        self.bad(one(f), "cannot hold unit")

    # rule 4: defined before use on every path
    def test_used_before_defined_in_a_straight_line(self):
        f = Function("f", [], I64, [("a", I64), ("b", I64)], [
            Block("entry", [Instr("copy", "b", (L("a"),))], Ret(L("b")))])
        self.bad(one(f), "'a' may be used before it is defined")

    def test_defined_on_only_one_path(self):
        f = Function("f", [("c", BOOL)], I64, [("r", I64)], [
            Block("entry", [], Branch(L("c"), "a", "end")),
            Block("a", [Instr("copy", "r", (C(1),))], Jump("end")),
            Block("end", [], Ret(L("r")))])
        self.bad(one(f), "may be used before it is defined")

    def test_defined_only_in_a_loop_body(self):
        f = Function("f", [("c", BOOL)], I64, [("r", I64)], [
            Block("entry", [], Jump("head")),
            Block("head", [], Branch(L("c"), "body", "end")),
            Block("body", [Instr("copy", "r", (C(1),))], Jump("head")),
            Block("end", [], Ret(L("r")))])
        self.bad(one(f), "may be used before it is defined")

    def test_a_parameter_is_defined_at_the_start(self):
        f = Function("f", [("x", I64)], I64, [], [Block("entry", [], Ret(L("x")))])
        self.assertEqual(errors_of(one(f)), [])

    def test_a_branch_condition_is_checked_for_definition(self):
        f = Function("f", [], UNIT, [("c", BOOL)], [
            Block("entry", [], Branch(L("c"), "a", "a")), Block("a", [], Ret())])
        self.bad(one(f), "'c' may be used")

    # rule 5: operand and result types
    def test_wrong_operand_type(self):
        f = fib()
        f.blocks[2].instrs[0] = Instr("sub.i", "t1", (L("n"), C(1.5)), line=4)
        self.bad(one(f), "operand 2 is f64, but i64 is needed")

    def test_wrong_operand_count(self):
        f = fib()
        f.blocks[2].instrs[0] = Instr("sub.i", "t1", (L("n"),), line=4)
        self.bad(one(f), "takes 2 operand(s), not 1")

    def test_wrong_result_type(self):
        f = fib()
        f.blocks[0].instrs[0] = Instr("lt.i", "t1", (L("n"), C(2)))
        self.bad(one(f), "the result is bool, but the slot 't1' is i64")

    def test_a_bool_is_not_an_int(self):
        f = fib()
        f.blocks[2].instrs[0] = Instr("sub.i", "t1", (C(True), C(1)), line=4)
        self.bad(one(f), "operand 1 is bool, but i64 is needed")

    def test_unknown_instruction(self):
        f = fib()
        f.blocks[1].instrs.append(Instr("frobnicate"))
        self.bad(one(f), "unknown instruction 'frobnicate'")

    def test_an_instruction_that_gives_no_result_with_a_slot(self):
        f = Function("f", [("xs", list_of(I64))], UNIT, [("r", I64)], [
            Block("entry", [Instr("list.push", "r", (L("xs"), C(1)), name="xs", line=1)], Ret())])
        self.bad(one(f), "gives no result, but has a result slot")

    def test_eq_needs_equal_types(self):
        f = Function("f", [("a", I64), ("b", F64)], BOOL, [("r", BOOL)], [
            Block("entry", [Instr("eq", "r", (L("a"), L("b")))], Ret(L("r")))])
        self.bad(one(f), "the types must be equal")

    def test_list_instructions_check_the_element_type(self):
        f = Function("f", [("xs", list_of(I64))], UNIT, [], [
            Block("entry", [Instr("list.push", None, (L("xs"), C("s")), name="xs", line=1)],
                  Ret())])
        self.bad(one(f), "holds i64, but str is pushed")

    def test_list_instructions_need_a_name(self):
        f = Function("f", [("xs", list_of(I64))], UNIT, [], [
            Block("entry", [Instr("list.push", None, (L("xs"), C(1)), line=1)], Ret())])
        self.bad(one(f), "name of the variable")

    def test_option_and_result_types(self):
        f = Function("f", [("x", I64)], UNIT, [("o", option_of(STR)), ("r", result_of(I64, STR))], [
            Block("entry", [Instr("some", "o", (L("x"),)),
                            Instr("err", "r", (L("x"),))], Ret())])
        found = self.bad(one(f), "the result is option<i64>, but the slot 'o' is option<str>")
        self.assertTrue(any("err holds i64, but the result slot wants str" in e for e in found))

    def test_unwrap_gives_the_inner_type(self):
        f = Function("f", [("o", option_of(I64))], STR, [("r", STR)], [
            Block("entry", [Instr("unwrap", "r", (L("o"),))], Ret(L("r")))])
        self.bad(one(f), "the result is i64, but the slot 'r' is str")

    # rule 6: calls and returns
    def test_a_call_with_the_wrong_argument_type(self):
        f = fib()
        f.blocks[2].instrs[1] = Instr("call", "t2", (C(1.5),), callee="fib", line=4)
        self.bad(one(f), "operand 1 is f64, but i64 is needed")

    def test_a_call_with_the_wrong_argument_count(self):
        f = fib()
        f.blocks[2].instrs[1] = Instr("call", "t2", (L("t1"), C(1)), callee="fib", line=4)
        self.bad(one(f), "takes 1 operand(s), not 2")

    def test_a_call_to_a_missing_function(self):
        f = fib()
        f.blocks[2].instrs[1] = Instr("call", "t2", (L("t1"),), callee="nope", line=4)
        self.bad(one(f), "the function 'nope' does not exist")

    def test_a_call_result_of_the_wrong_type(self):
        f = fib()
        f.locals[2] = ("t2", F64)
        self.bad(one(f), "the result is i64, but the slot 't2' is f64")

    def test_a_call_to_a_unit_function_has_no_result(self):
        g = Function("g", [], UNIT, [("r", I64)], [
            Block("entry", [Instr("call", "r", (), callee="h", line=1)], Ret())])
        h = Function("h", [], UNIT, [], [Block("entry", [], Ret())])
        self.bad(Program([g, h]), "gives no result, but has a result slot")

    def test_ret_with_the_wrong_type(self):
        f = fib()
        f.blocks[1].terminator = Ret(C(1.5))
        self.bad(one(f), "returns i64, but ret gives f64")

    def test_ret_without_a_value(self):
        f = fib()
        f.blocks[1].terminator = Ret()
        self.bad(one(f), "ret needs a value")

    def test_ret_with_a_value_in_a_unit_function(self):
        f = Function("f", [], UNIT, [], [Block("entry", [], Ret(C(1)))])
        self.bad(one(f), "ret takes no value")

    def test_a_branch_on_a_non_bool(self):
        f = fib()
        f.blocks[0].terminator = Branch(L("n"), "base", "rec")
        self.bad(one(f), "the condition is i64, but bool is needed")

    def test_two_functions_with_one_name(self):
        self.bad(Program([fib(), fib()]), "two functions have this name")

    # rule 7: positions
    def test_a_trapping_instruction_needs_a_line(self):
        f = fib()
        f.blocks[2].instrs[0] = Instr("sub.i", "t1", (L("n"), C(1)))
        self.bad(one(f), "must say its source line")

    def test_a_trap_terminator(self):
        f = Function("f", [], UNIT, [], [Block("entry", [], Trap("overflow", (), 3))])
        self.assertEqual(errors_of(one(f)), [])
        f.blocks[0].terminator = Trap("overflow")
        self.bad(one(f), "a trap must say its source line")
        f.blocks[0].terminator = Trap("boom", (), 3)
        self.bad(one(f), "unknown trap kind 'boom'")

    # error messages say where
    def test_errors_name_function_block_and_instruction(self):
        f = fib()
        f.blocks[2].instrs[2] = Instr("sub.i", "t3", (L("n"), C(2.5)), line=4)
        text = errors_of(one(f))[0]
        self.assertTrue(text.startswith("fn fib, block rec, instruction 2 (sub.i): "), text)

    def test_errors_in_a_terminator_say_so(self):
        f = fib()
        f.blocks[1].terminator = Ret()
        self.assertIn("block base, terminator (ret)", errors_of(one(f))[0])

    def test_check_raises_the_first_error(self):
        f = fib()
        f.blocks[1].terminator = None
        with self.assertRaises(Exception) as caught:
            check(one(f))
        self.assertIn("has no terminator", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

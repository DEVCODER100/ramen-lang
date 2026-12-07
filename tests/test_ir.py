"""IR data structures (ir.py): equality, constant types, type rules."""

import unittest

from ir import (BOOL, F64, I64, STR, UNIT, UNIT_VALUE, Const, Instr, Local, Type, list_of,
                option_of, result_of, type_problem)
from tests.ir_samples import all_three, fib


class IRDataTests(unittest.TestCase):
    def test_types_compare_and_print(self):
        self.assertEqual(list_of(I64), Type("list", (I64,)))
        self.assertNotEqual(list_of(I64), list_of(F64))
        self.assertEqual(str(result_of(I64, STR)), "result<i64, str>")
        self.assertEqual(str(list_of(option_of(BOOL))), "list<option<bool>>")

    def test_constants_know_their_type(self):
        self.assertEqual(Const(1).type, I64)
        self.assertEqual(Const(1.0).type, F64)
        self.assertEqual(Const(True).type, BOOL)  # not i64
        self.assertEqual(Const("x").type, STR)
        self.assertEqual(Const(UNIT_VALUE).type, UNIT)

    def test_equal_programs_are_equal_and_different_ones_are_not(self):
        self.assertEqual(fib(), fib())
        self.assertEqual(all_three(), all_three())
        changed = fib()
        changed.blocks[2].instrs[0] = Instr("sub.i", "t1", (Local("n"), Const(2)), line=4)
        self.assertNotEqual(fib(), changed)

    def test_program_finds_functions(self):
        program = all_three()
        self.assertEqual(program.function("total").name, "total")
        self.assertIsNone(program.function("nope"))

    def test_slots_lists_parameters_then_locals(self):
        self.assertEqual(list(fib().slots())[:3], ["n", "t0", "t1"])

    def test_type_problems(self):
        self.assertIsNone(type_problem(result_of(I64, list_of(STR))))
        self.assertIn("unknown type", type_problem(Type("int")))
        self.assertIn("takes 1", type_problem(Type("list")))
        self.assertIn("takes no arguments", type_problem(Type("i64", (I64,))))
        self.assertIn("cannot hold unit", type_problem(option_of(UNIT)))


if __name__ == "__main__":
    unittest.main()

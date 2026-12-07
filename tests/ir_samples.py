"""Hand-written IR programs used by the IR tests (fib, a loop, a branch). Built from the
data structures so they do not depend on the printer or the parser."""

from ir import (BOOL, F64, I64, STR, Block, Branch, Const, Function, Instr, Jump, Local,
                Program, Ret, Trap)


def L(name):
    return Local(name)


def C(value):
    return Const(value)


def fib():
    """fn fib(n: int) -> int: if n < 2: return n; return fib(n - 1) + fib(n - 2)"""
    return Function("fib", [("n", I64)], I64,
                    [("t0", BOOL), ("t1", I64), ("t2", I64), ("t3", I64), ("t4", I64),
                     ("t5", I64)],
                    [Block("entry", [Instr("lt.i", "t0", (L("n"), C(2)))],
                           Branch(L("t0"), "base", "rec")),
                     Block("base", [], Ret(L("n"))),
                     Block("rec", [
                         Instr("sub.i", "t1", (L("n"), C(1)), line=4),
                         Instr("call", "t2", (L("t1"),), callee="fib", line=4),
                         Instr("sub.i", "t3", (L("n"), C(2)), line=4),
                         Instr("call", "t4", (L("t3"),), callee="fib", line=4),
                         Instr("add.i", "t5", (L("t2"), L("t4")), line=4)], Ret(L("t5")))])


def total():
    """fn total(n: int) -> int: let mut s = 0; let mut i = 0; while i < n: s += i; i += 1; return s"""
    return Function("total", [("n", I64)], I64,
                    [("s", I64), ("i", I64), ("c", BOOL)],
                    [Block("entry", [Instr("copy", "s", (C(0),)), Instr("copy", "i", (C(0),))],
                           Jump("head")),
                     Block("head", [Instr("lt.i", "c", (L("i"), L("n")))],
                           Branch(L("c"), "body", "done")),
                     Block("body", [Instr("add.i", "s", (L("s"), L("i")), line=5),
                                    Instr("add.i", "i", (L("i"), C(1)), line=6)], Jump("head")),
                     Block("done", [], Ret(L("s")))])


def sign():
    """fn sign(x: int) -> str: a branch with a join, and a string result"""
    return Function("sign", [("x", I64)], STR, [("r", STR), ("c", BOOL)],
                    [Block("entry", [Instr("lt.i", "c", (L("x"), C(0)))],
                           Branch(L("c"), "neg", "pos")),
                     Block("neg", [Instr("copy", "r", (C("negative"),))], Jump("join")),
                     Block("pos", [Instr("copy", "r", (C("not negative"),))], Jump("join")),
                     Block("join", [], Ret(L("r")))])


def main_printing():
    """fn main() -> None: print(fib(10), 1.5, true)"""
    return Function("main", [], __import__("ir").UNIT, [("r", I64)],
                    [Block("entry", [Instr("call", "r", (C(10),), callee="fib", line=9),
                                     Instr("print", None, (L("r"), C(1.5), C(True)), line=9)],
                           Ret())])


def all_three():
    return Program([fib(), total(), sign(), main_printing()])

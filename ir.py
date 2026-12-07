"""The RAMEN IR: data structures (IR.md). Plain, comparable values; no behaviour.

A Program has Functions; a Function has typed slots (parameters, locals) and Blocks; a Block
is a list of Instructions that ends in exactly one terminator (Jump, Branch, Ret or Trap).
Everything here compares with `==`, so a test can build IR by hand and compare it with what
a lowering or a parser made. irverify.py checks the rules; irprint.py shows and reads the text.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# ----- types -----

@dataclass(frozen=True)
class Type:
    """`i64 f64 bool str unit`, or `list option result` with their type arguments."""
    name: str
    args: Tuple["Type", ...] = ()

    def __str__(self):
        if not self.args:
            return self.name
        return f"{self.name}<{', '.join(str(a) for a in self.args)}>"


I64, F64, BOOL, STR, UNIT = (Type(n) for n in ("i64", "f64", "bool", "str", "unit"))
SIMPLE_TYPES = {"i64": I64, "f64": F64, "bool": BOOL, "str": STR, "unit": UNIT}
TYPE_ARITY = {"list": 1, "option": 1, "result": 2}


def list_of(item):
    return Type("list", (item,))


def option_of(item):
    return Type("option", (item,))


def result_of(good, bad):
    return Type("result", (good, bad))


def type_problem(kind):
    """None if `kind` is a well-formed IR type, else a sentence saying what is wrong."""
    if not isinstance(kind, Type):
        return f"{kind!r} is not a Type"
    if kind.name in SIMPLE_TYPES:
        return None if not kind.args else f"type {kind.name} takes no arguments"
    if kind.name in TYPE_ARITY:
        if len(kind.args) != TYPE_ARITY[kind.name]:
            return f"type {kind.name} takes {TYPE_ARITY[kind.name]} argument(s)"
        for part in kind.args:
            problem = type_problem(part)
            if problem:
                return problem
            if part == UNIT:
                return f"{kind.name} cannot hold unit"
        return None
    return f"unknown type {kind.name!r}"


# ----- operands -----

@dataclass(frozen=True)
class Local:
    """A slot of the function (a parameter, a source variable or a temporary)."""
    name: str


class _Unit:
    def __repr__(self):
        return "UNIT"


UNIT_VALUE = _Unit()


@dataclass(frozen=True)
class Const:
    """A constant operand: an int, a float, a bool, a str, or UNIT_VALUE. Its type is its
    Python type (so `Const(1)` is i64 and `Const(1.0)` is f64); the verifier checks it fits."""
    value: object

    @property
    def type(self):
        value = self.value
        if value is UNIT_VALUE:
            return UNIT
        if isinstance(value, bool):  # before int: True is an int in Python
            return BOOL
        if isinstance(value, int):
            return I64
        if isinstance(value, float):
            return F64
        if isinstance(value, str):
            return STR
        return None


# ----- instructions -----

TRAP_KINDS = ("overflow", "div_zero", "index", "pop_empty", "pop_index", "frozen",
              "let_mut_frozen", "give_frozen", "empty", "range_step", "range_big", "too_big", "convert",
              "too_deep", "internal")


@dataclass(frozen=True)
class Instr:
    """`dst = op args`. `dst` is a slot name or None. `callee` only for `call`. `name` only
    for list.push / list.set / list.pop: the variable a change went through (the `frozen`
    error message names it). `line` and `column` say where in the source it came from."""
    op: str
    dst: Optional[str] = None
    args: Tuple[object, ...] = ()
    callee: Optional[str] = None
    name: Optional[str] = None
    line: Optional[int] = None
    column: Optional[int] = None


@dataclass(frozen=True)
class Jump:
    target: str


@dataclass(frozen=True)
class Branch:
    cond: object
    then: str
    otherwise: str


@dataclass(frozen=True)
class Ret:
    value: Optional[object] = None


@dataclass(frozen=True)
class Trap:
    kind: str
    args: Tuple[object, ...] = ()
    line: Optional[int] = None
    column: Optional[int] = None


TERMINATORS = (Jump, Branch, Ret, Trap)


# ----- blocks, functions, programs -----

@dataclass
class Block:
    label: str
    instrs: List[Instr] = field(default_factory=list)
    terminator: Optional[object] = None  # must be set before the verifier accepts it


@dataclass
class Function:
    name: str
    params: List[Tuple[str, Type]]
    returns: Type
    locals: List[Tuple[str, Type]] = field(default_factory=list)  # everything but parameters
    blocks: List[Block] = field(default_factory=list)  # blocks[0] is the entry

    def slots(self):
        """Every slot name and its type: parameters first, then the locals."""
        return dict(self.params + self.locals)


@dataclass
class Program:
    functions: List[Function] = field(default_factory=list)

    def function(self, name):
        return next((f for f in self.functions if f.name == name), None)

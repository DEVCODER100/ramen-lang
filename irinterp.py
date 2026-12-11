"""The IR interpreter: the "reference executor" for the IR (IR.md).

It runs an `ir.Program` instruction by instruction. It is built to be obviously correct, not
fast: values are plain Python values, and every rule of IR.md is written out where the
instruction is done. A later backend (C) is checked by comparing it with this.

  * ints are Python ints, but every checked instruction raises `overflow` outside 64 bits
  * a trap raises `interpreter.RamenError` with the SAME text the real interpreter makes
    ("Line 4, column 13: division by zero"), and notes the call frames the same way, so
    `ramen.run_file` -> `describe` -> `print_problem` print an identical error
  * `call` counts the depth and traps `too_deep` at MAX_DEPTH (100), like the interpreter
  * `print` uses the interpreter's `show` rules

The core instructions (numbers, bools, control flow, calls, print) are checked against the
real interpreter by the tests of part 3b. The string, list, Option and Result instructions are
written from IR.md and get their tests, and their lowering, in part 3c.
"""

import sys

from interpreter import MAX_DEPTH, MAX_LENGTH, MAX_RANGE, RamenError, range_length
from ir import UNIT_VALUE, Branch, Const, Jump, Local, Ret, Trap
from values import INT_MAX, INT_MIN


class InternalError(Exception):
    """The IR is wrong in a way the verifier cannot see (a bug in lowering, not in the program)."""


# ----- values -----

class IRList:
    """A list value: the items, and the `frozen` flag of IR.md section 5."""

    def __init__(self, items=None, frozen=False):
        self.items = items if items is not None else []
        self.frozen = frozen

    def __eq__(self, other):
        return isinstance(other, IRList) and self.items == other.items


class Variant:
    """Some(v), None, Ok(v) or Err(e)."""

    def __init__(self, tag, value=None):
        self.tag, self.value = tag, value

    def __eq__(self, other):
        return isinstance(other, Variant) and (self.tag, self.value) == (other.tag, other.value)


def show(value, quote=False):
    """The text `print` shows (values.show): strings inside lists get quotes."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, str):
        return repr(value) if quote else value
    if isinstance(value, IRList):
        return "[" + ", ".join(show(item, True) for item in value.items) + "]"
    if isinstance(value, Variant):
        if value.tag == "none":
            return "None"
        return f"{value.tag.capitalize()}({show(value.value, True)})"
    return str(value)


def equal(left, right):
    """`eq`: deep and structural, like values.equal. No shortcut for the same object, so a
    list that holds a nan is not equal to itself (Python's own list == would say it is)."""
    if isinstance(left, IRList):
        return (isinstance(right, IRList) and len(left.items) == len(right.items)
                and all(equal(a, b) for a, b in zip(left.items, right.items)))
    if isinstance(left, Variant):
        return (isinstance(right, Variant) and left.tag == right.tag
                and (left.tag == "none" or equal(left.value, right.value)))
    return left == right


def deep_copy(value, frozen):
    if isinstance(value, IRList):
        return IRList([deep_copy(item, frozen) for item in value.items], frozen)
    if isinstance(value, Variant) and value.tag != "none":
        return Variant(value.tag, deep_copy(value.value, frozen))
    return value


# ----- the messages of the traps (the interpreter's words) -----

MESSAGES = {
    "overflow": lambda: f"integer overflow (ints are 64-bit: {INT_MIN} to {INT_MAX})",
    "div_zero": lambda: "division by zero",
    "index": lambda i, n: f"index {i} is out of range (length is {n})",
    "pop_empty": lambda: "pop failed: cannot pop from an empty list",
    "pop_index": lambda i, n: f"pop failed: pop index {i} is out of range (length is {n})",
    "frozen": lambda name: (f"cannot change {repr(name) if name else 'a value'}: the value is "
                            "frozen (it was made with 'let'; change a .copy() or use 'let mut')"),
    "let_mut_frozen": lambda name: (f"cannot make {name!r} with 'let mut': the value is frozen "
                                    "(use .copy() to get a changeable copy)"),
    "give_frozen": lambda name: (f"cannot give {name!r} a frozen value: it must stay changeable "
                                 "(use .copy() to get a changeable copy)"),
    "empty": lambda name: f"{name} needs at least one value",
    "range_step": lambda: "range step cannot be 0",
    "range_big": lambda: f"range is too big (limit {MAX_RANGE})",
    "too_big": lambda: f"the result is too big (limit {MAX_LENGTH} items)",
    "convert": lambda x: f"cannot turn {x!r} into an int",
    "too_deep": lambda name: f"too many calls inside each other (does {name!r} ever stop?)",
}


def position_text(line, column):
    """`3, column 7` (what str(Position) says in the interpreter), or `3`."""
    return f"{line}, column {column}" if column else f"{line}"


def failure(message, line, column):
    return RamenError(f"Line {position_text(line, column)}: {message}")


# ----- the machine -----

def fit(value, line, column):
    if not INT_MIN <= value <= INT_MAX:
        raise failure(MESSAGES["overflow"](), line, column)
    return value


class Machine:
    def __init__(self, program, path=None):
        self.program = program
        self.path = path  # the file, for the call trail of an error (an absolute path)
        self.depth = 0
        self.stack = []  # names of the functions being run, for the call trail
        self.blocks = {}  # function name -> {label: Block}

    def block_table(self, function):
        if function.name not in self.blocks:
            self.blocks[function.name] = {block.label: block for block in function.blocks}
        return self.blocks[function.name]

    # ----- calls -----

    def run_main(self, line=None, column=None):
        """Start the program: call `main` from "the program" (the top level), like `main()`."""
        function = self.program.function("main")
        if function is None:
            raise InternalError("there is no `main` function")
        return self.call(function, [], line, column)

    def call(self, function, args, line, column):
        if self.depth >= MAX_DEPTH:
            raise failure(MESSAGES["too_deep"](function.name), line, column)
        caller = self.stack[-1] if self.stack else "<program>"
        self.depth += 1
        self.stack.append(function.name)
        try:
            return self.run(function, args)
        except RamenError as error:
            if error.innermost is None:  # note the call, like interpreter.note_frame
                error.innermost = function.name
            if error.path is None:
                error.path = self.path
            if line is not None:
                error.frames.append((self.path, int(line), caller))
            raise
        finally:
            self.depth -= 1
            self.stack.pop()

    def run(self, function, args):
        env = {name: value for (name, _), value in zip(function.params, args)}
        blocks = self.block_table(function)
        block = function.blocks[0]
        while True:
            for instr in block.instrs:
                self.step(env, instr)
            term = block.terminator
            if isinstance(term, Jump):
                block = blocks[term.target]
            elif isinstance(term, Branch):
                block = blocks[term.then if self.operand(env, term.cond) else term.otherwise]
            elif isinstance(term, Ret):
                return None if term.value is None else self.operand(env, term.value)
            elif isinstance(term, Trap):
                self.trap(env, term)
            else:
                raise InternalError(f"block {block.label} has no terminator")

    # ----- one instruction -----

    @staticmethod
    def operand(env, operand):
        if isinstance(operand, Local):
            return env[operand.name]
        return operand.value

    def trap(self, env, term):
        values = [self.operand(env, a) for a in term.args]
        if term.kind == "internal":
            raise InternalError("an unreachable trap was reached")
        raise failure(MESSAGES[term.kind](*values), term.line, term.column)

    def step(self, env, instr):
        op, line, column = instr.op, instr.line, instr.column
        a = [self.operand(env, x) for x in instr.args]
        result = self.compute(op, a, instr, line, column)
        if instr.dst is not None:
            env[instr.dst] = result

    def trapped(self, kind, instr, *values):
        return failure(MESSAGES[kind](*values), instr.line, instr.column)

    def compute(self, op, a, instr, line, column):
        # ----- data -----
        if op == "copy":
            return a[0]
        if op == "i2f":
            return float(a[0])
        if op == "f2i":
            try:
                return fit(int(a[0]), line, column)  # int() cuts toward zero
            except (ValueError, OverflowError):  # nan or infinity
                raise self.trapped("convert", instr, a[0]) from None
        if op == "round":
            try:
                return fit(round(a[0]), line, column)  # halves go to the even number
            except (ValueError, OverflowError):
                raise failure(f"cannot round {show(a[0])}", line, column) from None
        # ----- checked integers -----
        if op in ("add.i", "sub.i", "mul.i"):
            x, y = a
            return fit(x + y if op == "add.i" else x - y if op == "sub.i" else x * y,
                       line, column)
        if op == "neg.i":
            return fit(-a[0], line, column)
        if op in ("floordiv.i", "mod.i", "truediv.i", "div.f", "floordiv.f", "mod.f"):
            x, y = a
            if y == 0:
                raise self.trapped("div_zero", instr)
            if op == "floordiv.i":
                return fit(x // y, line, column)  # rounds down; MIN // -1 overflows
            if op == "mod.i":
                return x % y  # the sign follows the divisor, like Python
            if op in ("truediv.i", "div.f"):
                return x / y  # int / int is the exact quotient, correctly rounded
            return x // y if op == "floordiv.f" else x % y
        # ----- floats -----
        if op == "add.f":
            return a[0] + a[1]
        if op == "sub.f":
            return a[0] - a[1]
        if op == "mul.f":
            return a[0] * a[1]
        if op == "neg.f":
            return -a[0]
        # ----- comparison and logic -----
        if op in ("lt.i", "lt.f", "lt.s"):
            return a[0] < a[1]
        if op in ("le.i", "le.f", "le.s"):
            return a[0] <= a[1]
        if op in ("gt.i", "gt.f", "gt.s"):
            return a[0] > a[1]
        if op in ("ge.i", "ge.f", "ge.s"):
            return a[0] >= a[1]
        if op == "eq":
            return equal(a[0], a[1])
        if op == "ne":
            return not equal(a[0], a[1])
        if op == "not":
            return not a[0]
        # ----- calls and output -----
        if op == "call":
            function = self.program.function(instr.callee)
            return self.call(function, a, line, column)
        if op == "print":
            print(" ".join(show(value) for value in a))
            return None
        if op == "range.len":
            return self.range_length(a, instr)
        return self.rest(op, a, instr)

    def range_length(self, a, instr):
        start, stop, step = a
        if step == 0:
            raise self.trapped("range_step", instr)
        length = range_length(start, stop, step)
        if length > MAX_RANGE:
            raise self.trapped("range_big", instr)
        return length

    # ----- strings, lists, Option, Result (tested with their lowering, in part 3c) -----

    def rest(self, op, a, instr):
        line, column = instr.line, instr.column
        if op == "str.concat":
            if len(a[0]) + len(a[1]) > MAX_LENGTH:
                raise self.trapped("too_big", instr)
            return a[0] + a[1]
        if op == "str.len":
            return len(a[0])
        if op == "str.get":
            return a[0][self.checked_index(a[0], a[1], instr)]
        if op == "tostr":
            return show(a[0])
        if op == "list.new":
            return IRList()
        if op == "list.len":
            return len(a[0].items)
        if op == "list.get":
            return a[0].items[self.checked_index(a[0].items, a[1], instr)]
        if op == "freeze":
            return deep_copy(a[0], True)
        if op == "list.is_frozen":
            return a[0].frozen
        if op == "list.copy":  # shallow: the items are shared; the new list is changeable
            return IRList(list(a[0].items))
        if op in ("list.push", "list.set", "list.pop"):
            if a[0].frozen:
                raise self.trapped("frozen", instr, instr.name)
            items = a[0].items
            if op == "list.push":
                items.append(a[1])
                return None
            if op == "list.set":
                items[self.checked_index(items, a[1], instr)] = a[2]
                return None
            if not items:
                raise self.trapped("pop_empty", instr)
            index = a[1] if len(a) > 1 else -1
            if not -len(items) <= index < len(items):
                raise self.trapped("pop_index", instr, index, len(items))
            return items.pop(index)
        if op == "some":
            return Variant("some", a[0])
        if op == "none":
            return Variant("none")
        if op == "ok":
            return Variant("ok", a[0])
        if op == "err":
            return Variant("err", a[0])
        if op in ("is_some", "is_ok"):
            return a[0].tag == op[3:]
        if op in ("unwrap", "unwrap_err"):
            wanted = ("some", "ok") if op == "unwrap" else ("err",)
            if a[0].tag not in wanted:
                raise InternalError(f"{op} of a {a[0].tag}: the test before it was missing")
            return a[0].value
        raise InternalError(f"the instruction {op!r} is not known to the IR interpreter")

    def checked_index(self, items, index, instr):
        if not -len(items) <= index < len(items):
            raise self.trapped("index", instr, index, len(items))
        return index


def run_program(program, path=None, line=None, column=None):
    """Run `main` of a program. `line` and `column` say where the top-level `main()` call is,
    for the call trail of an error. Output goes to sys.stdout."""
    Machine(program, path).run_main(line, column)

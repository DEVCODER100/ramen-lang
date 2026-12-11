"""Lowering: the typed tree -> the IR (IR.md, part 3b: the CORE of Native subset v1).

The core is: int, float, bool and unit; let, let mut, assignment; checked arithmetic;
comparisons; and / or / not; if / elif / else; while; for over range(...); break and continue;
calls (recursion too); return; print of numbers and bools; int() float() abs() min() max()
round(). Part 3c adds str (literals, +, len, indexing, str(x), comparisons, print), then
lists, Option, Result and match. Anything else is reported as "not lowered yet" with a reason. That is a `NotLowered` exception inside the walk, caught for each function:
lowering never crashes on a program that `ramen check --native` accepts.

How a function is lowered:
  * one IR slot for each parameter, each `let` and each loop variable, plus temporaries (t0, t1...)
  * an expression gives back an operand (a slot or a constant), emitting instructions as needed
  * a statement that branches (if, while, for, and / or) starts new basic blocks
  * code after a `return`, `break` or `continue` is dropped; blocks nothing can reach are pruned
"""

import checker
import irprint
import irverify
import nativecheck
from ir import (BOOL, F64, I64, SIMPLE_TYPES, STR, TYPE_ARITY, UNIT, UNIT_VALUE, Block, Branch,
                Const, Function, Instr, Jump, Local, Program, Ret, Trap, list_of, option_of,
                result_of)

CORE_TYPES = {"int": I64, "float": F64, "bool": BOOL, "None": UNIT, "str": STR}
COMPARE = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
INT_OPS = {"+": "add.i", "-": "sub.i", "*": "mul.i", "//": "floordiv.i", "%": "mod.i",
           "/": "truediv.i"}
FLOAT_OPS = {"+": "add.f", "-": "sub.f", "*": "mul.f", "/": "div.f", "//": "floordiv.f",
             "%": "mod.f"}


NAMES = {I64: "int", F64: "float", BOOL: "bool", UNIT: "None", STR: "str"}  # IR -> source


# Words the IR text form uses itself. A source variable called `ret` or `true` must not become a
# slot with that name, or the text of the IR would not read back (`irprint.parse`).
RESERVED = (set(irverify.KNOWN) | set(irprint.TERMINATOR_WORDS) | set(SIMPLE_TYPES)
            | set(TYPE_ARITY) | {"true", "false", "unit", "fn", "local", "line", "col", "name",
                                 "entry"})


class NotLowered(Exception):
    """This function uses something that is not lowered yet (or not in the core)."""

    def __init__(self, reason, line=None):
        super().__init__(reason)
        self.reason = reason
        self.line = int(line) if line else None


class LoweringBug(Exception):
    """The IR made by lowering did not pass the verifier: a bug in lower.py."""


def where(position):
    """(line, column) of a position the parser made. A Position is an int that also knows its
    column. Never put a Position itself in the IR: str() of one says "3, column 7"."""
    if position is None:
        return None, None
    return int(position), getattr(position, "column", None)


CONTAINERS = {"list": (1, list_of), "Option": (1, option_of), "Result": (2, result_of)}


def core_type(kind, what):
    """The IR type of a source type such as "int" or "list[list[str]]"."""
    if kind in CORE_TYPES:
        return CORE_TYPES[kind]
    name, inside = checker.split_type(kind) if kind else (None, ())
    if name in CONTAINERS and len(inside) == CONTAINERS[name][0]:
        parts = []
        for part in inside:
            if part in ("None", "any") or part is None:
                break
            parts.append(core_type(part, what))
        else:
            return CONTAINERS[name][1](*parts)
    shown = "an unknown type" if kind is None else f"the type {kind}"
    raise NotLowered(f"{what} has {shown}, which is not lowered yet")


def printable(kind):
    """The IR type of a value that is only printed: unknown parts (`[]`, `None`, the other side
    of `Ok(1)`) do not change what print shows, so they become i64. None if not possible."""
    if kind in (None, "any", "list", "Option", "Result"):
        return {"list": list_of(I64), "Option": option_of(I64),
                "Result": result_of(I64, I64)}.get(kind, I64 if kind == "any" else None)
    name, inside = checker.split_type(kind)
    if kind in CORE_TYPES:
        return CORE_TYPES[kind]
    if name in CONTAINERS and len(inside) == CONTAINERS[name][0]:
        parts = [printable(part) for part in inside]
        return None if None in parts else CONTAINERS[name][1](*parts)
    return None


def merged(first, second):
    """The one source type that two untyped values can both have, or None. `Err(5)` is
    `Result[any, int]` and `Ok("a")` is `Result[str, any]`: both are `Result[str, int]`. A bare
    `Option` (from `None`) takes whatever the other side knows."""
    if first in (None, "any"):
        return second
    if second in (None, "any") or first == second:
        return first
    (name, inside), (other, others) = checker.split_type(first), checker.split_type(second)
    if name != other:
        return None
    if not inside or not others:
        return first if inside else second
    if len(inside) != len(others):
        return None
    parts = [merged(a, b) for a, b in zip(inside, others)]
    return None if None in parts else f"{name}[{', '.join(parts)}]"


def holds_list(kind):
    """Does a value of this IR type have a list in it (so `let` must freeze it)?"""
    return kind.name == "list" or any(holds_list(part) for part in kind.args)


def root_name(node):
    """The variable a change goes through, like interpreter.root_name: `xs` for `xs[0][1]`,
    "" when there is none (`make().append(1)`: the error then says "a value")."""
    label = node[0]
    if label.startswith("name ") and "." not in label:
        return label.split()[1]
    if label in ("attr", "index", "slice"):
        return root_name(node[1])
    return ""


def signature(node):
    """(([(name, IR type)], return type), None) for a function node, or (None, the reason)
    when a type is not in the core."""
    try:
        params = [(name, core_type(kind, f"parameter `{name}`")) for name, kind in node[1][1:]]
        return (params, core_type(node[4], "the return type")), None
    except NotLowered as problem:
        return None, problem.reason


class FunctionLowerer:
    def __init__(self, node, typed, signatures, functions):
        self.node = node
        self.functions = functions  # every function name of the file
        self.typed = typed
        self.signatures = signatures
        self.name = node[0].split()[1]
        params, self.returns = signatures[self.name]
        self.slots = {}  # every slot name -> type
        self.locals = []  # [(name, type)], in the order made
        self.reserved = set(nativecheck.local_names(node))  # names a temporary must avoid
        self.params = []  # [(slot name, type)]: a parameter may need another name than its own
        self.scopes = [{}]
        for name, kind in params:
            slot = self.slot_name(name)
            self.slots[slot] = kind
            self.params.append((slot, kind))
            self.scopes[0][name] = (slot, kind, False)
        self.temps = 0
        self.counters = {}
        self.declared = {name for name, _ in params}  # every source name made so far
        self.blocks = []
        self.cur = None
        self.loops = []  # [(continue label, break label)]
        self.here = node[3]  # the position of the statement being lowered

    # ----- slots and blocks -----

    def slot_name(self, base):
        """`base`, or `base_2`... when that is taken or is a word of the IR text form."""
        name, number = base, 1
        while name in self.slots or name in RESERVED:
            number += 1
            name = f"{base}_{number}"
        return name

    def fresh(self, base, kind):
        """A new slot called `base` (or `base_2`...), not yet visible by its source name."""
        name = self.slot_name(base)
        self.slots[name] = kind
        self.locals.append((name, kind))
        return name

    def temp(self, kind):
        while True:
            name = f"t{self.temps}"
            self.temps += 1
            if name not in self.slots and name not in self.reserved:
                break
        self.slots[name] = kind
        self.locals.append((name, kind))
        return name

    def declare(self, name, slot, kind, mutable):
        self.scopes[-1][name] = (slot, kind, mutable)
        self.declared.add(name)

    def find(self, name):
        """The slot a name means here: (slot, type, mutable), or None."""
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def lookup(self, name, node):
        found = self.find(name)
        if found:
            return found
        if name in self.declared:
            raise NotLowered(f"`{name}` is read after the block that made it: RAMEN has no "
                             "block scope, so it exists only if that block ran (not lowered)",
                             checker.position(node))
        raise NotLowered(f"`{name}` is not a local variable (file-level variables and "
                         "functions as values are not lowered)", checker.position(node))

    def variable_slot(self, name, kind, mutable, line):
        """The slot for `let name` / `for name`: (slot, is new). RAMEN has ONE scope for a whole
        function (SPEC.md section 4): a second `let x` replaces the first, even inside an `if`
        or a loop, and the change is still there after it. So when `x` is already visible, the
        same slot is used (and the type and `let mut` must agree: otherwise what `x` is after
        the block depends on the path taken, which is not lowered)."""
        found = self.find(name)
        if found is None:
            return self.fresh(name, kind), True
        slot, old_kind, old_mutable = found
        if old_kind != kind or old_mutable != mutable:
            raise NotLowered(f"`{name}` is made again with another type or with a different "
                             "`let mut` (RAMEN has one scope per function, so this changes "
                             "the variable for the rest of the function): not lowered", line)
        return slot, False

    def label(self, base):
        """The labels of one structure share a number: if1_then, if1_else, if1_end."""
        self.counters[base] = self.counters.get(base, 0) + 1
        return base, self.counters[base]

    def start(self, label):
        self.cur = Block(label)
        self.blocks.append(self.cur)

    @property
    def terminated(self):
        return self.cur.terminator is not None

    def terminate(self, terminator):
        if not self.terminated:
            self.cur.terminator = terminator

    def emit(self, op, dst=None, args=(), position=None, callee=None, name=None):
        if self.terminated:  # an expression went on after a trap: its code is never reached
            self.start(f"dead{len(self.blocks)}")
        line, column = where(position)
        if line is None:  # no position of its own: the line of the statement being lowered
            line = int(self.here) if self.here else None
        self.cur.instrs.append(Instr(op, dst, tuple(args), callee=callee, name=name, line=line,
                                     column=column))

    def value(self, op, args, kind, into=None, position=None):
        """Emit `dst = op args` and give back the operand `dst` (a temporary unless `into`)."""
        dst = into if into is not None and self.slots[into] == kind else self.temp(kind)
        self.emit(op, dst, args, position)
        return Local(dst)

    def store(self, slot, operand):
        if operand != Local(slot):
            self.emit("copy", slot, (operand,))

    # ----- types and expressions -----

    def kind(self, node):
        return core_type(self.typed.type_of(node), f"`{self.show(node)}`")

    def show(self, node):
        from typedtree import show_expression
        return show_expression(node)

    def expr(self, node, into=None, expect=None):
        """Lower an expression; give back an operand. With `into` (a slot name) a single
        instruction may write straight into that slot, so a caller must still `store` after.
        `expect` is the IR type the place wants: it gives `[]` (and None, Some, Ok, Err) a type
        when the typed tree only knows "list" (in `xs == []`, `xs.append([])`, `ys = []`)."""
        label, *children = node
        if label.startswith("number "):
            return Const(int(label.split()[1]))
        if label.startswith("float "):
            return Const(float(label.split()[1]))
        if label.startswith("string "):
            return Const(children[0])
        if label.startswith("bignum"):  # does not fit in 64 bits: the interpreter raises overflow
            self.terminate(Trap("overflow", (), *where(children[0])))
            return Const(0)
        if label == "const":
            if isinstance(children[0], bool):
                return Const(children[0])
            kind = self.kind_or(node, expect)  # None: an empty Option
            if kind.name != "option":
                raise NotLowered("the value None is only lowered as an Option",
                                 checker.position(node))
            return self.value("none", (), kind, into)
        if label.startswith("name "):
            return Local(self.lookup(label.split()[1], node)[0])
        if label in INT_OPS:
            return self.arithmetic(label, node, children, into)
        if label in COMPARE or label in ("==", "!="):
            return self.comparison(label, node, children, into)
        if label in ("and", "or"):
            return self.logic(label, children)
        if label == "not":
            return self.value("not", (self.expr(children[0]),), BOOL, into)
        if label == "neg":
            kind = self.kind(children[0])
            if kind not in (I64, F64):
                raise NotLowered(f"`-` on {kind} is not lowered", children[1])
            return self.value("neg.i" if kind == I64 else "neg.f", (self.expr(children[0]),),
                              kind, into, children[1])
        if label.startswith("call "):
            return self.call(node, label.split()[1], children, into, expect=expect)
        if label == "index":
            return self.index(node, children, into)
        if label == "list":
            return self.list_literal(node, children, into, expect)
        if label == "mcall":
            return self.method(node, children, into)
        raise NotLowered(f"{self.describe(label)} is not lowered yet", checker.position(node))

    def describe(self, label):
        words = {"string": "strings", "list": "lists", "index": "indexing", "mcall": "methods",
                 "slice": "slices", "attr": "fields", "fstr": "f-strings"}
        head = label.split()[0]
        return words.get(head, f"`{head}`")

    def number(self, node, into_float):
        """The operand of `node`, as a float when `into_float` and it is an int (i2f)."""
        operand = self.expr(node)
        if into_float and self.kind(node) == I64:
            if isinstance(operand, Const):
                return Const(float(operand.value))
            return self.value("i2f", (operand,), F64)
        return operand

    def arithmetic(self, label, node, children, into):
        left, right, position = children
        kinds = (self.kind(left), self.kind(right))
        if kinds == (STR, STR) and label == "+":
            first, second = self.expr(left), self.expr(right)
            return self.value("str.concat", (first, second), STR, into, position)
        if not all(kind in (I64, F64) for kind in kinds):
            raise NotLowered(f"`{label}` between {kinds[0]} and {kinds[1]} is not lowered yet",
                             position)
        if kinds == (I64, I64):
            first, second = self.expr(left), self.expr(right)
            return self.value(INT_OPS[label], (first, second), F64 if label == "/" else I64,
                              into, position)
        # one side is a float: the int side becomes a float first (like Python does)
        first = self.number(left, True)
        second = self.number(right, True)
        return self.value(FLOAT_OPS[label], (first, second), F64, into, position)

    def comparison(self, label, node, children, into):
        left, right, position = children
        kinds = self.pair_kinds(left, right)
        if kinds[0] != kinds[1]:
            # Python compares an int and a float exactly; i2f first would be wrong above 2**53
            raise NotLowered("mixed int/float comparison; convert with float(...) first "
                             "(check --native refuses it too)", position)
        if label not in ("==", "!=") and kinds[0] not in (I64, F64, STR):
            raise NotLowered(f"ordering {kinds[0]} values is not lowered", position)
        first, second = self.expr(left, expect=kinds[0]), self.expr(right, expect=kinds[1])
        if label in ("==", "!="):  # deep and structural for lists, Option and Result
            return self.value("eq" if label == "==" else "ne", (first, second), BOOL, into)
        suffix = {I64: "i", F64: "f", STR: "s"}[kinds[0]]
        return self.value(f"{COMPARE[label]}.{suffix}", (first, second), BOOL, into)

    def pair_kinds(self, left, right):
        """The types of the two sides of `==`: an untyped `[]` (or None) takes the other's."""
        try:
            first = self.kind(left)
        except NotLowered:
            try:
                second = self.kind(right)
            except NotLowered:  # `Err("a") == Err("a")`: the unknown side never holds a value
                both = merged(self.typed.type_of(left), self.typed.type_of(right))
                second = printable(both) if both else None
                if second is None:
                    raise
            return self.kind_or(left, second), second
        return first, self.kind_or(right, first)

    def logic(self, label, children):
        """`a and b`: r = a; if r: r = b.   `a or b`: r = a; if not r: r = b."""
        name, number = self.label(label)
        result = self.temp(BOOL)
        rhs, end = f"{name}{number}_rhs", f"{name}{number}_end"
        self.store(result, self.expr(children[0], result))
        self.terminate(Branch(Local(result), *( (rhs, end) if label == "and" else (end, rhs))))
        self.start(rhs)
        self.store(result, self.expr(children[1], result))
        self.terminate(Jump(end))
        self.start(end)
        return Local(result)

    def condition(self, node, yes, no):
        """Branch to `yes` or `no` on a bool expression (and / or / not do not need a slot)."""
        label, *children = node
        if label in ("and", "or"):
            name, number = self.label(label)
            middle = f"{name}{number}_rhs"
            if label == "and":
                self.condition(children[0], middle, no)
            else:
                self.condition(children[0], yes, middle)
            self.start(middle)
            self.condition(children[1], yes, no)
        elif label == "not":
            self.condition(children[0], no, yes)
        elif label == "const" and isinstance(children[0], bool):
            self.terminate(Jump(yes if children[0] else no))
        else:
            self.terminate(Branch(self.expr(node), yes, no))

    # ----- calls and built-in functions -----

    def call(self, node, name, children, into, statement=False, expect=None):
        position, arguments = children[0], children[1:]
        if name in self.signatures:
            params, returns = self.signatures[name]
            if len(arguments) != len(params):
                raise NotLowered(f"`{name}` is called with the wrong number of arguments",
                                 position)
            operands = tuple(self.expr(argument, expect=kind)
                             for argument, (_, kind) in zip(arguments, params))
            if returns == UNIT:
                if not statement:
                    raise NotLowered(f"the value of `{name}(...)` (a function returning "
                                     "None) is used", position)
                self.emit("call", None, operands, position, callee=name)
                return Const(UNIT_VALUE)
            dst = into if into is not None and self.slots[into] == returns \
                else self.temp(returns)
            self.emit("call", dst, operands, position, callee=name)
            return Local(dst)
        if name in self.functions:
            raise NotLowered(f"calls `{name}`, which is not lowered yet", position)
        if name in ("Some", "Ok", "Err") and len(arguments) == 1:
            return self.constructor(node, name, arguments[0], into, expect)
        return self.builtin(node, name, arguments, position, into)

    def constructor(self, node, name, argument, into, expect):
        """Some(x), Ok(x), Err(e). The typed tree may know only one side (`Ok(1)` is
        Result[int, any]); then the place it stands in (`expect`) gives the full type."""
        kind = self.kind_or(node, expect)
        wanted = "option" if name == "Some" else "result"
        if kind.name != wanted:
            raise NotLowered(f"{name}(...) is not lowered here", checker.position(node))
        inside = kind.args[1] if name == "Err" else kind.args[0]
        value = self.expr(argument, expect=inside)
        return self.value(name.lower(), (value,), kind, into)

    def builtin(self, node, name, arguments, position, into):
        if name == "len" and len(arguments) == 1:
            kind = self.kind(arguments[0])
            if kind == STR:
                return self.value("str.len", (self.expr(arguments[0]),), I64, into)
            if kind.name == "list":
                return self.value("list.len", (self.expr(arguments[0]),), I64, into)
            raise NotLowered(f"len() of {kind} is not lowered yet", position)
        if name == "str" and len(arguments) == 1:
            # like print: an unknown part (str([]), str(None)) does not change the text
            kind = self.kind_or(arguments[0], printable(self.typed.type_of(arguments[0])))
            if kind == STR:
                return self.expr(arguments[0])
            # str(x) is the text print shows (strings quoted inside lists, Some, Ok, Err)
            return self.value("tostr", (self.expr(arguments[0], expect=kind),), STR, into)
        if name == "int" and len(arguments) == 1:
            return self.to_int(arguments[0], into, position)
        if name == "float" and len(arguments) == 1:
            kind = self.kind(arguments[0])
            if kind == F64:
                return self.expr(arguments[0])
            if kind not in (I64, BOOL):
                raise NotLowered(f"float() of {kind} is not lowered yet", position)
            return self.number_from(arguments[0], kind, into)
        if name == "abs" and len(arguments) == 1:
            return self.absolute(arguments[0], position)
        if name in ("min", "max") and len(arguments) >= 2:
            return self.extreme(name, arguments, position)
        if name in ("min", "max") and len(arguments) == 1:
            return self.extreme_of_list(name, arguments[0], position)
        if name == "range" and 1 <= len(arguments) <= 3:
            return self.range_list(arguments, position, into)
        if name == "round" and len(arguments) == 1:
            kind = self.kind(arguments[0])
            if kind == I64:
                return self.expr(arguments[0])
            if kind == F64:
                return self.value("round", (self.expr(arguments[0]),), I64, into, position)
        if name == "round":
            raise NotLowered("round(x, digits) is not lowered yet (it gives a float, and the "
                             "IR has no instruction for it)", position)
        raise NotLowered(f"the built-in `{name}` is not lowered yet", position)

    def index(self, node, children, into):
        """`s[i]`: bounds-checked, a negative index counts from the end (str.get / list.get)."""
        target, position = children[0], children[2]
        kind = self.kind(target)
        items, number = self.expr(target), self.expr(children[1])
        if kind == STR:
            return self.value("str.get", (items, number), STR, into, position)
        if kind.name == "list":
            return self.value("list.get", (items, number), kind.args[0], into, position)
        raise NotLowered(f"indexing {kind} is not lowered yet", position)

    def kind_or(self, node, expect):
        """The IR type of `node`, or `expect` when the typed tree does not know it fully."""
        try:
            return self.kind(node)
        except NotLowered:
            if expect is None:
                raise
            return expect

    def list_literal(self, node, items, into, expect=None):
        """`[a, b]`: list.new, then one list.push for each item (a new list is never frozen,
        so the push cannot trap; it still carries the statement's position, as the verifier
        wants for every push)."""
        kind = self.kind_or(node, expect)
        operands = [self.expr(item, expect=kind.args[0]) for item in items]
        result = self.value("list.new", (), kind, into)
        for operand in operands:
            self.emit("list.push", None, (result, operand), self.here, name="")
        return result

    def method(self, node, children, into, statement=False):
        """xs.append(v), xs.pop(), xs.pop(i), xs.len() on a list."""
        target, name, position, *arguments = children
        kind = self.kind(target)
        if kind.name != "list":
            raise NotLowered(f"the method `{name}` of {kind} is not lowered", position)
        items = self.expr(target)
        item = kind.args[0]
        operands = [self.expr(argument, expect=item if name == "append" else I64)
                    for argument in arguments]
        who = root_name(target)
        if name == "append" and len(operands) == 1:
            if not statement:
                raise NotLowered("the value of append(...) is used", position)
            self.emit("list.push", None, (items, operands[0]), position, name=who)
            return Const(UNIT_VALUE)
        if name == "pop" and len(operands) <= 1:
            return self.value_named("list.pop", (items, *operands), kind.args[0], into,
                                    position, who)
        if name == "len" and not operands:
            return self.value("list.len", (items,), I64, into)
        raise NotLowered(f"the list method `{name}` with {len(operands)} argument(s) is not "
                         "lowered", position)

    def value_named(self, op, args, kind, into, position, name):
        """Like `value`, for list.pop (which also says the name the change went through)."""
        dst = into if into is not None and self.slots[into] == kind else self.temp(kind)
        self.emit(op, dst, args, position, name=name)
        return Local(dst)

    def bool_to_int(self, operand):
        """True -> 1, False -> 0, with a branch (the IR has no bool-to-int instruction)."""
        if isinstance(operand, Const):
            return Const(1 if operand.value else 0)
        name, number = self.label("b2i")
        result = self.temp(I64)
        yes, end = f"{name}{number}_true", f"{name}{number}_end"
        self.emit("copy", result, (Const(0),))
        self.terminate(Branch(operand, yes, end))
        self.start(yes)
        self.emit("copy", result, (Const(1),))
        self.terminate(Jump(end))
        self.start(end)
        return Local(result)

    def number_from(self, argument, kind, into):
        operand = self.expr(argument)
        if kind == BOOL:
            operand = self.bool_to_int(operand)
        if isinstance(operand, Const):
            return Const(float(operand.value))
        return self.value("i2f", (operand,), F64, into)

    def to_int(self, argument, into, position):
        kind = self.kind(argument)
        if kind == I64:
            return self.expr(argument)
        if kind == F64:
            return self.value("f2i", (self.expr(argument),), I64, into, position)
        if kind == BOOL:
            return self.bool_to_int(self.expr(argument))
        raise NotLowered(f"int() of {kind} is not lowered yet", position)

    def absolute(self, argument, position):
        kind = self.kind(argument)
        if kind not in (I64, F64):
            raise NotLowered(f"abs() of {kind} is not lowered yet", position)
        number = self.expr(argument)
        name, number_ = self.label("abs")
        result = self.temp(kind)
        negative, keep, end = (f"{name}{number_}_{part}" for part in ("neg", "keep", "end"))
        zero = Const(0 if kind == I64 else 0.0)
        suffix = "i" if kind == I64 else "f"
        self.emit("copy", result, (number,))
        less = self.value(f"lt.{suffix}", (number, zero), BOOL)
        self.terminate(Branch(less, negative, keep if kind == F64 else end))
        self.start(negative)
        self.emit(f"neg.{suffix}", result, (number,), position)
        self.terminate(Jump(end))
        if kind == F64:
            # abs(0.0) and abs(-0.0) are both 0.0 (Python), but neg.f of 0.0 is -0.0, and a
            # plain copy of -0.0 stays -0.0: so a zero is replaced by the constant 0.0
            self.start(keep)
            is_zero = self.value("eq", (number, zero), BOOL)
            fix = f"{name}{number_}_zero"
            self.terminate(Branch(is_zero, fix, end))
            self.start(fix)
            self.emit("copy", result, (zero,))
            self.terminate(Jump(end))
        self.start(end)
        return Local(result)

    def range_operands(self, arguments):
        """(start, stop, step) of range(b), range(a, b) or range(a, b, step)."""
        operands = [self.expr(argument) for argument in arguments]
        if len(operands) == 1:
            return Const(0), operands[0], Const(1)
        if len(operands) == 2:
            return operands[0], operands[1], Const(1)
        return tuple(operands)

    def range_list(self, arguments, position, into):
        """range(...) used as a value (not in a `for`): the list of its numbers. range.len
        traps first (step 0, more than 1,000,000 numbers), at the call, like the interpreter;
        the step is added only when another number follows (as in for_statement)."""
        start, stop, step = self.range_operands(arguments)
        count = self.value("range.len", (start, stop, step), I64, None, position)
        result = self.value("list.new", (), list_of(I64), into)
        current, index = self.temp(I64), self.temp(I64)
        name, number = self.label("range")
        head, body, step_block, end = (f"{name}{number}_{part}"
                                       for part in ("head", "push", "step", "end"))
        self.emit("copy", current, (start,))
        self.emit("copy", index, (Const(0),))
        self.terminate(Jump(head))
        self.start(head)
        more = self.value("lt.i", (Local(index), count), BOOL)
        self.terminate(Branch(more, body, end))
        self.start(body)
        self.emit("list.push", None, (result, Local(current)), position, name="")
        self.emit("add.i", index, (Local(index), Const(1)), position)
        again = self.value("lt.i", (Local(index), count), BOOL)
        self.terminate(Branch(again, step_block, end))
        self.start(step_block)
        self.emit("add.i", current, (Local(current), step), position)
        self.terminate(Jump(head))
        self.start(end)
        return result

    def extreme_of_list(self, name, argument, position):
        """min(xs) / max(xs): an empty list traps `empty` ("min needs at least one value", at
        the call), then the same rule as `extreme`: start with the first item and take a later
        one only when it is strictly smaller (larger)."""
        kind = self.kind(argument)
        if kind.name != "list" or kind.args[0] not in (I64, F64, STR):
            raise NotLowered(f"{name}() of {kind} is not lowered", position)
        item = kind.args[0]
        items = self.expr(argument)
        base, number = self.label(name)
        empty, start, head, body, take, nxt, end = (
            f"{base}{number}_{part}" for part in ("empty", "start", "head", "body", "take",
                                                  "next", "end"))
        count = self.value("list.len", (items,), I64)
        none = self.value("eq", (count, Const(0)), BOOL)
        self.terminate(Branch(none, empty, start))
        self.start(empty)
        self.terminate(Trap("empty", (Const(name),), *where(position)))
        self.start(start)
        result, index = self.temp(item), self.temp(I64)
        self.emit("list.get", result, (items, Const(0)), position)
        self.emit("copy", index, (Const(1),))
        self.terminate(Jump(head))
        self.start(head)
        more = self.value("lt.i", (Local(index), count), BOOL)
        self.terminate(Branch(more, body, end))
        self.start(body)
        suffix = {I64: "i", F64: "f", STR: "s"}[item]
        value = self.value("list.get", (items, Local(index)), item, None, position)
        better = self.value(f"{'lt' if name == 'min' else 'gt'}.{suffix}", (value, Local(result)),
                            BOOL)
        self.terminate(Branch(better, take, nxt))
        self.start(take)
        self.emit("copy", result, (value,))
        self.terminate(Jump(nxt))
        self.start(nxt)
        self.emit("add.i", index, (Local(index), Const(1)), position)
        self.terminate(Jump(head))
        self.start(end)
        return Local(result)

    def extreme(self, name, arguments, position):
        """min / max like Python: take the first, then replace it only by a strictly smaller
        (larger) one. That decides ties and nan the same way."""
        kinds = {self.kind(argument) for argument in arguments}
        if len(kinds) != 1 or kinds.pop() not in (I64, F64, STR):
            raise NotLowered(f"{name}() of these values is not lowered yet", position)
        kind = self.kind(arguments[0])
        operands = [self.expr(argument) for argument in arguments]  # all of them, first
        suffix = {I64: "i", F64: "f", STR: "s"}[kind]
        test = f"{'lt' if name == 'min' else 'gt'}.{suffix}"
        result = self.temp(kind)
        self.emit("copy", result, (operands[0],))
        base, number = self.label(name)
        for index, operand in enumerate(operands[1:], 1):
            better = self.value(test, (operand, Local(result)), BOOL)
            take, after = f"{base}{number}_take{index}", f"{base}{number}_next{index}"
            self.terminate(Branch(better, take, after))
            self.start(take)
            self.emit("copy", result, (operand,))
            self.terminate(Jump(after))
            self.start(after)
        return Local(result)

    # ----- statements -----

    def block(self, node):
        self.scopes.append({})
        for statement in node[1:]:
            if self.terminated:  # after return / break / continue: unreachable, dropped
                break
            self.statement(statement)
        self.scopes.pop()

    def statement(self, node):
        label, *children = node
        self.here = checker.position(node) or self.here
        if label.startswith(("let ", "letmut ")):
            self.let(node, label.startswith("letmut "), label.split()[1], children)
        elif label.startswith("set "):
            self.assign(node, label.split()[1], children)
        elif label == "print":
            self.print_values([children[0]])
        elif label == "printn":
            self.print_values(children[1:])
        elif label in ("do call", "do expr"):
            call = children[0]
            if call[0] == "mcall":
                self.method(call, call[1:], None, statement=True)
            elif call[0].startswith("call "):
                self.call(call, call[0].split()[1], call[1:], None, statement=True)
            else:
                raise NotLowered("this statement is not lowered yet", checker.position(call))
        elif label == "set_item":
            self.set_item(children)
        elif label == "if":
            self.if_statement(children)
        elif label == "while":
            self.while_statement(children)
        elif label.startswith("for "):
            self.for_statement(label.split()[1], children)
        elif label == "break":
            self.terminate(Jump(self.loops[-1][1]))
        elif label == "continue":
            self.terminate(Jump(self.loops[-1][0]))
        elif label == "pass":
            pass
        elif label == "match":
            self.match(children)
        elif label == "return":
            self.return_statement(children)
        else:
            raise NotLowered(f"the statement `{label.split()[0]}` is not lowered yet",
                             checker.position(node))

    def let(self, node, mutable, name, children):
        expression, line, declared = children
        kind = core_type(declared or self.typed.type_of(expression), f"the variable `{name}`")
        slot, new = self.variable_slot(name, kind, mutable, line)
        if not mutable and holds_list(kind):
            # `let` keeps a frozen deep copy (SPEC.md section 6), also through Some/Ok/Err
            self.emit("freeze", slot, (self.expr(expression, expect=kind),))
        elif mutable and kind.name == "list" and expression[0] != "list":
            # `let mut` needs a changeable list; only known at run time (a new [..] always is)
            value = self.expr(expression, expect=kind)
            self.not_frozen(value, "let_mut_frozen", name, line)
            self.store(slot, value)
        else:
            self.store(slot, self.expr(expression, slot, expect=kind))
        if new:  # a new name is visible only after its value is made (`let x = x + 1`)
            self.declare(name, slot, kind, mutable)

    def assign(self, node, name, children):
        slot, kind, mutable = self.lookup(name, node)
        if not mutable:
            raise NotLowered(f"assignment to `{name}`, which is not `let mut` (check refuses "
                             "it unless another path makes it with `let mut`)", children[1])
        if kind.name == "list" and children[0][0] != "list":
            value = self.expr(children[0])
            self.not_frozen(value, "give_frozen", name, children[1])
            self.store(slot, value)
            return
        self.store(slot, self.expr(children[0], slot, expect=kind))

    def not_frozen(self, value, kind, name, position):
        """Trap `kind` (let_mut_frozen / give_frozen) when the list `value` is frozen."""
        frozen = self.value("list.is_frozen", (value,), BOOL)
        base, number = self.label("frozen")
        stop, fine = f"{base}{number}_trap", f"{base}{number}_ok"
        self.terminate(Branch(frozen, stop, fine))
        self.start(stop)
        self.terminate(Trap(kind, (Const(name),), *where(position)))
        self.start(fine)

    def set_item(self, children):
        """`xs[i] = v`: the list, the index, the value, in that order (like the interpreter),
        then list.set (frozen, then bounds)."""
        target, index, value, position = children
        kind = self.kind(target)
        if kind.name != "list":
            raise NotLowered(f"changing an item of {kind} is not lowered", position)
        items, number = self.expr(target), self.expr(index)
        item = self.expr(value, expect=kind.args[0])
        self.emit("list.set", None, (items, number, item), position, name=root_name(target))

    def print_values(self, parts):
        operands = []
        for part in parts:
            # print([]), print(None), print(Ok(1)): the unknown part of the type does not change
            # what is shown, so any type will do there (i64)
            kind = self.kind_or(part, printable(self.typed.type_of(part)))
            if kind == UNIT:
                raise NotLowered("print of None is not lowered", checker.position(part))
            operands.append(self.expr(part, expect=kind))
        self.emit("print", None, operands)

    def if_statement(self, children):
        condition, then_block, *else_block = children
        name, number = self.label("if")
        then, other, end = (f"{name}{number}_{part}" for part in ("then", "else", "end"))
        self.condition(condition, then, other if else_block else end)
        self.start(then)
        self.block(then_block)
        self.terminate(Jump(end))
        if else_block:
            self.start(other)
            self.block(else_block[0])
            self.terminate(Jump(end))
        self.start(end)

    def while_statement(self, children):
        condition, body = children
        name, number = self.label("while")
        head, inside, end = (f"{name}{number}_{part}" for part in ("head", "body", "end"))
        self.terminate(Jump(head))
        self.start(head)
        self.condition(condition, inside, end)
        self.start(inside)
        self.loops.append((head, end))
        self.block(body)
        self.loops.pop()
        self.terminate(Jump(head))
        self.start(end)

    def for_statement(self, variable, children):
        items, body, line = children
        if items[0] != "call range":
            self.for_list(variable, items, body, line)
            return
        position, arguments = items[1], items[2:]
        if not 1 <= len(arguments) <= 3:
            raise NotLowered("range() needs one to three arguments", position)
        operands = [self.expr(argument) for argument in arguments]
        if len(operands) == 1:
            operands = [Const(0), operands[0], Const(1)]
        elif len(operands) == 2:
            operands.append(Const(1))
        start, stop, step = operands
        name, number = self.label("for")
        head, inside, nxt, advance, end = (f"{name}{number}_{part}" for part in
                                          ("head", "body", "next", "step", "end"))
        count = self.value("range.len", (start, stop, step), I64, None, position)
        # the loop keeps its own counter and its own copy of the current number, so a body
        # that changes `a` or `step` (if they are `let mut`) cannot disturb the loop; and the
        # step is added only when another round follows (so it can never overflow)
        current, index = self.temp(I64), self.temp(I64)
        if isinstance(step, Local):
            step = self.value("copy", (step,), I64)
        self.emit("copy", current, (start,))
        self.emit("copy", index, (Const(0),))
        self.terminate(Jump(head))
        self.start(head)
        more = self.value("lt.i", (Local(index), count), BOOL)
        self.terminate(Branch(more, inside, end))
        self.start(inside)
        slot, new = self.variable_slot(variable, I64, False, line)
        self.emit("copy", slot, (Local(current),))
        self.scopes.append({})
        if new:
            self.declare(variable, slot, I64, False)
        self.loops.append((nxt, end))
        self.block(body)
        self.loops.pop()
        self.scopes.pop()
        self.terminate(Jump(nxt))
        self.start(nxt)
        self.emit("add.i", index, (Local(index), Const(1)), position)
        again = self.value("lt.i", (Local(index), count), BOOL)
        self.terminate(Branch(again, advance, end))
        self.start(advance)
        self.emit("add.i", current, (Local(current), step), position)
        self.terminate(Jump(inside))
        self.start(end)

    def for_list(self, variable, items, body, line):
        """`for x in xs`: the interpreter loops over a COPY of the list made when the loop
        starts (interpreter.iterate), so a body that appends to xs or changes its items does
        not change the loop. `list.copy` makes that copy (the items are shared, as in the
        interpreter's list(items)), then a counter runs over it."""
        kind = self.kind(items)
        if kind.name != "list":
            raise NotLowered(f"`for` over {kind} is not lowered", line)
        item_kind = kind.args[0]
        source = self.expr(items)
        name, number = self.label("for")
        test, inside, nxt, end = (f"{name}{number}_{part}"
                                  for part in ("test", "body", "next", "end"))
        snapshot, count, index = self.temp(kind), self.temp(I64), self.temp(I64)
        self.emit("list.copy", snapshot, (source,), line)
        self.emit("list.len", count, (Local(snapshot),))
        self.emit("copy", index, (Const(0),))
        self.terminate(Jump(test))
        self.start(test)
        more = self.value("lt.i", (Local(index), Local(count)), BOOL)
        self.terminate(Branch(more, inside, end))
        self.start(inside)
        slot, new = self.variable_slot(variable, item_kind, False, line)
        self.emit("list.get", slot, (Local(snapshot), Local(index)), line)
        self.scopes.append({})
        if new:
            self.declare(variable, slot, item_kind, False)
        self.loops.append((nxt, end))
        self.block(body)
        self.loops.pop()
        self.scopes.pop()
        self.terminate(Jump(nxt))
        self.start(nxt)
        self.emit("add.i", index, (Local(index), Const(1)), line)
        self.terminate(Jump(test))
        self.start(end)

    def match(self, children):
        """`match`: the subject is computed once; then, for each case in order, a test that
        goes to the case's body or to the next test. A name in a pattern is bound with `copy`
        (or `unwrap`/`unwrap_err` inside Some/Ok/Err). The checker makes every match in
        annotated code complete, so the last "next" block can never be reached."""
        subject_node, cases, line = children
        kind = self.kind(subject_node)
        subject = self.temp(kind)
        self.store(subject, self.expr(subject_node, subject))
        name, number = self.label("match")
        end = f"{name}{number}_end"
        cases = cases[1:]
        for index, (_, pattern, guard, body) in enumerate(cases, 1):
            if guard is not None:
                raise NotLowered("a `match` case with `if` is not lowered", line)
            inside, after = f"{name}{number}_case{index}", f"{name}{number}_test{index + 1}"
            # a name the pattern binds exists only if this case ran: like a `let` inside an
            # `if`, reading it after the match is not lowered (see `lookup`)
            self.scopes.append({})
            self.pattern(pattern, Local(subject), kind, inside, after, line)
            self.start(inside)
            self.block(body)
            self.scopes.pop()
            self.terminate(Jump(end))
            self.start(after)
        self.terminate(Trap("internal"))  # never reached: the match is complete
        self.start(end)

    def pattern(self, pattern, value, kind, yes, no, line):
        """Branch to `yes` when `value` (of IR type `kind`) fits the pattern, else to `no`.
        Names in the pattern are given their value on the way to `yes`."""
        tag = pattern[0]
        if tag == "p_wild":
            self.terminate(Jump(yes))
        elif tag == "p_name":
            slot, new = self.variable_slot(pattern[1], kind, False, line)
            self.emit("copy", slot, (value,))
            if new:
                self.declare(pattern[1], slot, kind, False)
            self.terminate(Jump(yes))
        elif tag == "p_lit":
            literal = pattern[1]
            if not isinstance(literal, (bool, int, float, str)):  # case None
                if kind.name != "option":
                    self.terminate(Jump(no))  # None never equals a value of another type
                    return
                full = self.value("is_some", (value,), BOOL)
                self.terminate(Branch(full, no, yes))
                return
            if Const(literal).type != kind:  # a literal of another type never matches
                self.terminate(Jump(no))
                return
            same = self.value("eq", (value, Const(literal)), BOOL)
            self.terminate(Branch(same, yes, no))
        elif tag == "p_ctor" and pattern[1] in ("Some", "Ok", "Err") and len(pattern) == 4:
            constructor, inner = pattern[1], pattern[3]
            test = "is_some" if constructor == "Some" else "is_ok"
            if kind.name != ("option" if constructor == "Some" else "result"):
                self.terminate(Jump(no))
                return
            fits = self.value(test, (value,), BOOL)
            base, count = self.label("unwrap")
            middle = f"{base}{count}"
            self.terminate(Branch(fits, no, middle) if constructor == "Err"
                           else Branch(fits, middle, no))
            self.start(middle)
            side = kind.args[1] if constructor == "Err" else kind.args[0]
            if inner[0] == "p_wild":
                self.terminate(Jump(yes))
                return
            held = self.value("unwrap_err" if constructor == "Err" else "unwrap", (value,), side)
            self.pattern(inner, held, side, yes, no, line)
        else:
            raise NotLowered(f"the pattern `{tag}` is not lowered", line)

    def return_statement(self, children):
        value = children[0]
        if value[0] == "noval" or (self.returns == UNIT and value[0] == "const"
                                   and not isinstance(value[1], bool)):
            self.terminate(Ret())  # `return` or `return None` in a `-> None` function
            return
        self.terminate(Ret(self.expr(value, expect=self.returns)))

    # ----- the whole function -----

    def lower(self):
        self.start("entry")
        self.block(self.node[2])
        if not self.terminated:
            self.terminate(Ret() if self.returns == UNIT else Trap("internal"))
        return Function(self.name, list(self.params), self.returns, self.locals,
                        self.prune(self.blocks))

    @staticmethod
    def prune(blocks):
        """Keep only the blocks that can be reached from the first one."""
        by_label = {block.label: block for block in blocks}
        seen, todo = set(), [blocks[0].label]
        while todo:
            label = todo.pop()
            if label in seen:
                continue
            seen.add(label)
            term = by_label[label].terminator
            if isinstance(term, Jump):
                todo.append(term.target)
            elif isinstance(term, Branch):
                todo += [term.then, term.otherwise]
        return [block for block in blocks if block.label in seen]


# ----- the whole program -----

class Lowered:
    """The result: `program` (the functions that were lowered), and `skipped`: name -> why not."""

    def __init__(self, program, skipped):
        self.program = program
        self.skipped = skipped


def lower_program(tree, typed, reports=None, verify=False):
    """Lower every function that `check --native` calls compilable and that only uses the
    core. A function that calls one that is not lowered is not lowered either (repeated until
    nothing changes). With `verify`, the finished program must pass the verifier."""
    if reports is None:
        reports = nativecheck.analyse(tree, typed)
    nodes = {s[0].split()[1]: s for s in tree[1:] if s[0].startswith("fn ")}
    skipped = {}
    candidates = {}
    for report in reports:
        if report.name not in nodes:  # a method
            skipped[report.name] = "classes and objects are not lowered"
        elif not report.compilable:
            skipped[report.name] = "not compilable: " + report.reasons[0].message
        else:
            found, why = signature(nodes[report.name])
            if found is None:
                skipped[report.name] = f"not lowered yet: {why}"
            else:
                candidates[report.name] = found
    lowered = {}
    while True:
        failed = {}
        lowered = {}
        for name in candidates:
            try:
                lowered[name] = FunctionLowerer(nodes[name], typed, candidates, set(nodes)).lower()
            except NotLowered as problem:
                failed[name] = problem
        if not failed:
            break
        for name, problem in failed.items():
            where_ = f" (line {problem.line})" if problem.line else ""
            skipped[name] = f"not lowered yet: {problem.reason}{where_}"
            del candidates[name]
    program = Program([lowered[name] for name in nodes if name in lowered])
    if verify:
        errors = irverify.verify(program)
        if errors:
            raise LoweringBug("the IR made by lowering is not well formed:\n  "
                              + "\n  ".join(str(error) for error in errors))
    return Lowered(program, skipped)


def lower_source(code, verify=False):
    """Read, check and lower a program given as text (used by tests and `ramen ir`)."""
    from lexer import lex
    from parser import parse
    from typedtree import TypedTree
    tree = parse(lex(code))
    typed = TypedTree()
    checker.check(tree, typed=typed)
    return lower_program(tree, typed, verify=verify)

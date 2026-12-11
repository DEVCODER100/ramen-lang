"""The IR verifier (IR.md): is a Program well formed? `verify(program)` returns a list of
VerifyErrors (empty when it is fine); each one says the function, the block and the
instruction. `check(program)` raises the first. Rules checked:

  1. every block ends in exactly one terminator, and has a unique label
  2. jumps and branches go to blocks that exist
  3. every slot is declared once, with a well-formed type
  4. every slot is defined before it is used, on EVERY path from the entry
  5. every instruction is known and its operands and result match its type rule
  6. calls match the callee's signature, and `ret` matches the return type
  7. an instruction that can trap says its source line; `name` is given exactly where needed
"""

from ir import (BOOL, F64, I64, STR, TERMINATORS, TRAP_KINDS, UNIT, Branch, Const, Instr, Jump,
                Local, Ret, Trap, Type, type_problem)


class VerifyError(Exception):
    def __init__(self, function, block, index, instr, message):
        self.function, self.block, self.index, self.instr, self.message = (
            function, block, index, instr, message)
        where = f"fn {function}" if function else "program"
        if block is not None:
            where += f", block {block}"
        if index is not None:
            where += f", instruction {index}" if index >= 0 else ", terminator"
        if instr:
            where += f" ({instr})"
        super().__init__(f"{where}: {message}")


# ----- the type rules -----

FIXED = {}  # op -> (operand types, result type)
for _op in ("add.i", "sub.i", "mul.i", "floordiv.i", "mod.i"):
    FIXED[_op] = ((I64, I64), I64)
FIXED["neg.i"] = ((I64,), I64)
FIXED["truediv.i"] = ((I64, I64), F64)
for _op in ("add.f", "sub.f", "mul.f", "div.f", "floordiv.f", "mod.f"):
    FIXED[_op] = ((F64, F64), F64)
FIXED["neg.f"] = ((F64,), F64)
for _suffix, _kind in (("i", I64), ("f", F64), ("s", STR)):
    for _op in ("lt", "le", "gt", "ge"):
        FIXED[f"{_op}.{_suffix}"] = ((_kind, _kind), BOOL)
FIXED["not"] = ((BOOL,), BOOL)
FIXED["i2f"] = ((I64,), F64)
FIXED["f2i"] = ((F64,), I64)
FIXED["round"] = ((F64,), I64)
FIXED["range.len"] = ((I64, I64, I64), I64)
FIXED["str.concat"] = ((STR, STR), STR)
FIXED["str.len"] = ((STR,), I64)
FIXED["str.get"] = ((STR, I64), STR)

# these have a type rule that depends on the operand types: checked in `generic`
GENERIC = ("copy", "eq", "ne", "tostr", "list.new", "list.push", "list.get", "list.set",
           "list.pop", "list.len", "list.is_frozen", "list.copy", "freeze", "some", "none", "ok", "err",
           "is_some", "is_ok",
           "unwrap", "unwrap_err", "call", "print")

NEEDS_NAME = ("list.push", "list.set", "list.pop")  # the variable a change went through

# instructions that can trap, so must say where they came from
TRAPPING = ("add.i", "sub.i", "mul.i", "neg.i", "floordiv.i", "mod.i", "truediv.i", "div.f",
            "floordiv.f", "mod.f", "f2i", "round", "range.len", "str.concat", "str.get",
            "list.push", "list.get", "list.set", "list.pop", "call")

KNOWN = set(FIXED) | set(GENERIC)


class Checker:
    """Verifies one function."""

    def __init__(self, program, function, errors):
        self.program, self.function, self.errors = program, function, errors
        self.slots = {}
        self.block = None
        self.index = None
        self.instr = None

    def report(self, message):
        self.errors.append(VerifyError(self.function.name, self.block, self.index,
                                       self.instr, message))

    # ----- the function as a whole -----

    def run(self):
        function = self.function
        problem = type_problem(function.returns)
        if problem:
            self.report(f"the return type: {problem}")
        for name, kind in list(function.params) + list(function.locals):
            if name in self.slots:
                self.report(f"the slot {name!r} is declared twice")
            problem = type_problem(kind)
            if problem:
                self.report(f"slot {name!r}: {problem}")
            elif kind == UNIT:
                self.report(f"slot {name!r} cannot have type unit")
            self.slots[name] = kind
        if not function.blocks:
            self.report("the function has no blocks")
            return
        labels = {}
        for block in function.blocks:
            if block.label in labels:
                self.block = block.label
                self.report("two blocks have this label")
            labels[block.label] = block
        self.labels = labels
        for block in function.blocks:
            self.block, self.index, self.instr = block.label, None, None
            for number, instr in enumerate(block.instrs):
                self.index, self.instr = number, getattr(instr, "op", None)
                if not isinstance(instr, Instr):
                    self.report("only the last item of a block may be a terminator")
                    continue
                self.instruction(instr)
            self.index, self.instr = -1, None
            self.terminator(block.terminator)
        self.block, self.index, self.instr = None, None, None
        self.definitions()

    # ----- operands -----

    def type_of(self, operand):
        """The type of an operand, or None (after reporting the problem)."""
        if isinstance(operand, Local):
            if operand.name not in self.slots:
                self.report(f"the slot {operand.name!r} is not declared")
                return None
            return self.slots[operand.name]
        if isinstance(operand, Const):
            if operand.type is None:
                self.report(f"{operand.value!r} is not a constant of any IR type")
            return operand.type
        self.report(f"{operand!r} is not an operand (a slot or a constant)")
        return None

    def types_of(self, operands):
        found = [self.type_of(o) for o in operands]
        return None if None in found else found

    # ----- instructions -----

    def instruction(self, instr):
        op = instr.op
        if op not in KNOWN:
            self.report(f"unknown instruction {op!r}")
            return
        if op == "call":
            if instr.callee is None:
                self.report("a call must name the function it calls")
        elif instr.callee is not None:
            self.report("only `call` has a callee")
        if op in NEEDS_NAME:
            if not isinstance(instr.name, str):  # "" when the list has no name ("a value")
                self.report("it must say the name of the variable it changes (name=...)")
        elif instr.name is not None:
            self.report("only list.push, list.set and list.pop have a name")
        if op in TRAPPING and instr.line is None:
            self.report("an instruction that can trap must say its source line")
        if instr.dst is not None and instr.dst not in self.slots:
            self.report(f"the result slot {instr.dst!r} is not declared")
        types = self.types_of(instr.args)
        if types is None:
            return
        if op in FIXED:
            wanted, result = FIXED[op]
            self.arguments(types, list(wanted))
            self.result(instr, result)
        else:
            self.generic(instr, types)

    def arguments(self, found, wanted):
        if len(found) != len(wanted):
            self.report(f"it takes {len(wanted)} operand(s), not {len(found)}")
            return False
        for number, (got, want) in enumerate(zip(found, wanted), 1):
            if got != want:
                self.report(f"operand {number} is {got}, but {want} is needed")
                return False
        return True

    def result(self, instr, result):
        """The result slot: present with this type, or absent when `result` is None."""
        if result is None:
            if instr.dst is not None:
                self.report("this instruction gives no result, but has a result slot")
            return
        if instr.dst is None:
            self.report("this instruction gives a result, but has no result slot")
        elif instr.dst in self.slots and self.slots[instr.dst] != result:
            self.report(f"the result is {result}, but the slot {instr.dst!r} is "
                        f"{self.slots[instr.dst]}")

    def dst_kind(self, instr, head):
        """The type of the result slot, which must be of kind `head` (list, option, ...)."""
        kind = self.slots.get(instr.dst)
        if instr.dst is None:
            self.report("this instruction gives a result, but has no result slot")
        elif kind is not None and kind.name != head:
            self.report(f"the result slot {instr.dst!r} is {kind}, but a {head} is needed")
            return None
        return kind

    def generic(self, instr, types):
        op = instr.op
        count = len(types)

        def need(*counts):
            if count not in counts:
                self.report("it takes " + " or ".join(str(c) for c in counts)
                            + f" operand(s), not {count}")
                return False
            return True

        if op == "copy":
            if need(1):
                self.result(instr, types[0])
        elif op in ("eq", "ne"):
            if need(2):
                if types[0] != types[1]:
                    self.report(f"it compares {types[0]} with {types[1]}: the types must be equal")
                self.result(instr, BOOL)
        elif op == "tostr":  # any type but unit (widened in 3c: lists, options, results too)
            if need(1):
                if types[0] == UNIT:
                    self.report("tostr cannot take unit")
                self.result(instr, STR)
        elif op == "list.new":
            if need(0):
                self.dst_kind(instr, "list")
        elif op in ("list.push", "list.get", "list.set", "list.pop", "list.len",
                    "list.is_frozen", "list.copy"):
            self.list_instruction(instr, types, need)
        elif op == "freeze":
            if need(1):
                self.result(instr, types[0])
        elif op == "some":
            if need(1):
                self.result(instr, Type("option", (types[0],)))
        elif op == "none":
            if need(0):
                self.dst_kind(instr, "option")
        elif op in ("ok", "err"):
            if need(1):
                kind = self.dst_kind(instr, "result")
                if kind is not None and len(kind.args) == 2:
                    side = kind.args[0 if op == "ok" else 1]
                    if side != types[0]:
                        self.report(f"{op} holds {types[0]}, but the result slot wants {side}")
        elif op in ("is_some", "is_ok"):
            if need(1):
                head = "option" if op == "is_some" else "result"
                if types[0].name != head:
                    self.report(f"{op} takes an {head}, not {types[0]}")
                self.result(instr, BOOL)
        elif op in ("unwrap", "unwrap_err"):
            if need(1):
                if types[0].name == "option" and op == "unwrap":
                    self.result(instr, types[0].args[0])
                elif types[0].name == "result":
                    self.result(instr, types[0].args[0 if op == "unwrap" else 1])
                else:
                    self.report(f"{op} takes an option or a result, not {types[0]}")
        elif op == "call":
            self.call(instr, types)
        elif op == "print":
            self.result(instr, None)
            for number, kind in enumerate(types, 1):
                if kind == UNIT:
                    self.report(f"operand {number} is unit, which cannot be printed")

    def list_instruction(self, instr, types, need):
        op = instr.op
        counts = {"list.push": (2,), "list.get": (2,), "list.set": (3,), "list.pop": (1, 2),
                  "list.len": (1,), "list.is_frozen": (1,), "list.copy": (1,)}[op]
        if not need(*counts):
            return
        if types[0].name != "list":
            self.report(f"{op} takes a list as its first operand, not {types[0]}")
            return
        item = types[0].args[0]
        if op in ("list.get", "list.set", "list.pop") and len(types) > 1 and types[1] != I64:
            self.report(f"the index is {types[1]}, but i64 is needed")
        if op == "list.push" and types[1] != item:
            self.report(f"{types[0]} holds {item}, but {types[1]} is pushed")
        if op == "list.set" and types[2] != item:
            self.report(f"{types[0]} holds {item}, but {types[2]} is stored")
        if op in ("list.push", "list.set"):
            self.result(instr, None)
        elif op == "list.len":
            self.result(instr, I64)
        elif op == "list.is_frozen":
            self.result(instr, BOOL)
        elif op == "list.copy":
            self.result(instr, types[0])
        else:
            self.result(instr, item)

    def call(self, instr, types):
        target = self.program.function(instr.callee) if instr.callee else None
        if target is None:
            if instr.callee is not None:
                self.report(f"the function {instr.callee!r} does not exist")
            return
        if self.arguments(types, [kind for _, kind in target.params]):
            pass
        self.result(instr, None if target.returns == UNIT else target.returns)

    # ----- terminators -----

    def target(self, label):
        if label not in self.labels:
            self.report(f"it goes to the block {label!r}, which does not exist")

    def terminator(self, term):
        if term is None:
            self.report("the block has no terminator")
        elif not isinstance(term, TERMINATORS):
            self.report(f"{term!r} is not a terminator")
        elif isinstance(term, Jump):
            self.instr = "jump"
            self.target(term.target)
        elif isinstance(term, Branch):
            self.instr = "branch"
            kind = self.type_of(term.cond)
            if kind is not None and kind != BOOL:
                self.report(f"the condition is {kind}, but bool is needed")
            self.target(term.then)
            self.target(term.otherwise)
        elif isinstance(term, Ret):
            self.instr = "ret"
            if term.value is None:
                if self.function.returns != UNIT:
                    self.report(f"the function returns {self.function.returns}, "
                                "so ret needs a value")
            else:
                kind = self.type_of(term.value)
                if self.function.returns == UNIT:
                    self.report("the function returns unit, so ret takes no value")
                elif kind is not None and kind != self.function.returns:
                    self.report(f"the function returns {self.function.returns}, "
                                f"but ret gives {kind}")
        elif isinstance(term, Trap):
            self.instr = "trap"
            if term.kind not in TRAP_KINDS:
                self.report(f"unknown trap kind {term.kind!r}")
            if term.line is None and term.kind != "internal":
                self.report("a trap must say its source line")
            self.types_of(term.args)

    # ----- defined before use, on every path -----

    def definitions(self):
        """Dataflow: the slots that are certainly defined at the start of each block."""
        function = self.function
        blocks = {b.label: b for b in function.blocks}
        successors = {}
        for label, block in blocks.items():
            term = block.terminator
            successors[label] = [t for t in (
                [term.target] if isinstance(term, Jump) else
                [term.then, term.otherwise] if isinstance(term, Branch) else [])
                if t in blocks]
        entry = function.blocks[0].label
        reachable, todo = set(), [entry]
        while todo:
            label = todo.pop()
            if label not in reachable:
                reachable.add(label)
                todo.extend(successors[label])
        everything = set(self.slots)
        start = {label: set(everything) for label in reachable}
        start[entry] = {name for name, _ in function.params}
        made = {label: {i.dst for i in blocks[label].instrs
                        if isinstance(i, Instr) and i.dst is not None}
                for label in reachable}
        changed = True
        while changed:
            changed = False
            for label in reachable:
                after = start[label] | made[label]
                for follower in successors[label]:
                    if follower != entry and not start[follower] <= after:
                        start[follower] &= after
                        changed = True
        for label in function.blocks:
            label = label.label
            if label not in reachable:
                continue
            self.block = label
            defined = set(start[label])
            for number, instr in enumerate(blocks[label].instrs):
                if not isinstance(instr, Instr):
                    continue
                self.index, self.instr = number, instr.op
                self.uses(instr.args, defined)
                if instr.dst is not None:
                    defined.add(instr.dst)
            self.index, self.instr = -1, None
            term = blocks[label].terminator
            if isinstance(term, Branch):
                self.uses((term.cond,), defined)
            elif isinstance(term, Ret) and term.value is not None:
                self.uses((term.value,), defined)
            elif isinstance(term, Trap):
                self.uses(term.args, defined)

    def uses(self, operands, defined):
        for operand in operands:
            if isinstance(operand, Local) and operand.name in self.slots \
                    and operand.name not in defined:
                self.report(f"the slot {operand.name!r} may be used before it is defined "
                            "(some path to here never assigns it)")


def verify(program):
    """A list of VerifyErrors; empty when the program is well formed."""
    errors = []
    names = set()
    for function in program.functions:
        if function.name in names:
            errors.append(VerifyError(function.name, None, None, None,
                                      "two functions have this name"))
        names.add(function.name)
    for function in program.functions:
        Checker(program, function, errors).run()
    return errors


def check(program):
    """Raise the first VerifyError, if there is one."""
    errors = verify(program)
    if errors:
        raise errors[0]

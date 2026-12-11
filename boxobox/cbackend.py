"""The C backend: the IR of numbers, strings and lists -> one C file (CBACKEND.md; for
strings and lists STAGE5_DESIGN.md, for their memory STAGE6_DESIGN.md).

`main` and every function it calls become C functions; basic blocks become labels and
`goto`s; each IR slot becomes a typed C local. The rules (checked arithmetic, floor division,
float printing, the 100-deep call limit, strings, lists, the error text) live in
runtime/ramen_rt.h; this file only translates instructions, writes one line for each list type
the program uses, the string literals, and the table of error texts.

The error texts are made here, at build time, with the same rules as ramen.print_problem, so a
compiled program prints exactly what `ramen run --ir` prints. Only the file name (relative to
the folder the program runs in) and the numbers inside some messages are filled in at run time.

Memory is reference counted, and one rule says where: every slot holds one count on the string
or list in it. Writing a slot releases what was there; leaving a function releases every slot
except the value it gives back. A parameter is the exception: the caller's slot holds the value
for the whole call, so it is only counted when the function writes to it.

Translated: int (i64), float (f64), bool, unit, str, list<T>, option<T> and result<T, E>
(STAGE7_DESIGN.md). An Option or a Result is a small C struct passed by value; the slot that
holds one owns one count on the string or list inside it, so the rule above is the same.
"""

import functools
import re
import sys

import irinterp
from interpreter import MAX_DEPTH, MAX_LENGTH, MAX_RANGE
from ir import BOOL, F64, I64, STR, UNIT, Branch, Const, Jump, Local, Ret, Trap

# the C type of each simple IR type (a list's type is made by `list_name`)
C_TYPES = {I64: "int64_t", F64: "double", BOOL: "bool", STR: "rt_str *", UNIT: "void"}
# what the runtime calls each simple type in the names of its helpers (rt_i64_show, ...)
SHORT = {I64: "i64", F64: "f64", BOOL: "bool", STR: "str"}

CONTAINERS = ("list", "option", "result")  # the types made of other types

CHECKED_INT = {"add.i": "rt_add_i", "sub.i": "rt_sub_i", "mul.i": "rt_mul_i",
               "floordiv.i": "rt_floordiv_i", "mod.i": "rt_mod_i", "truediv.i": "rt_truediv_i",
               "div.f": "rt_div_f", "floordiv.f": "rt_floordiv_f", "mod.f": "rt_mod_f"}
PLAIN_FLOAT = {"add.f": "+", "sub.f": "-", "mul.f": "*"}
COMPARE = {"lt": "<", "le": "<=", "gt": ">", "ge": ">=", "eq": "==", "ne": "!="}
LIST_OPS = {"list.new", "list.push", "list.get", "list.set", "list.pop", "list.len",
            "list.is_frozen", "list.copy", "freeze"}
VARIANT_OPS = {"some", "none", "ok", "err", "is_some", "is_ok", "unwrap", "unwrap_err"}
SUPPORTED_OPS = ({"copy", "i2f", "f2i", "round", "neg.i", "neg.f", "not", "call", "print",
                  "range.len", "str.concat", "str.len", "str.get", "tostr", "eq", "ne"}
                 | set(CHECKED_INT) | set(PLAIN_FLOAT) | LIST_OPS | VARIANT_OPS
                 | {f"{c}.{t}" for c in ("lt", "le", "gt", "ge") for t in ("i", "f", "s")})

# the trap kinds of ramen_rt.h, in its order
KINDS = ("overflow", "div_zero", "convert", "round", "range_step", "range_big", "too_deep",
         "index", "pop_empty", "pop_index", "too_big", "at_site", "no_memory")
C_KINDS = {"overflow": "RT_OVERFLOW", "div_zero": "RT_DIV_ZERO", "range_step": "RT_RANGE_STEP",
           "range_big": "RT_RANGE_BIG"}
NAMED_TRAPS = ("let_mut_frozen", "give_frozen", "empty")  # their message has a name in it


class Unsupported(Exception):
    """The program uses something the C backend does not translate yet."""

    def __init__(self, what, function, line):
        where = f"in {function}" + (f", line {line}" if line else "")
        super().__init__(f"the C backend does not support {what} yet ({where})")
        self.what, self.function, self.line = what, function, line


# ----- types -----

def innermost(kind):
    """The type inside all the lists: list<list<str>> -> str."""
    while kind.name == "list":
        kind = kind.args[0]
    return kind


def depth(kind):
    """How many lists are around the innermost type."""
    n = 0
    while kind.name == "list":
        kind, n = kind.args[0], n + 1
    return n


def supported(kind):
    """Can the backend translate this type? (Every type of the IR but `unit` inside another.)"""
    if kind.name in CONTAINERS:
        return all(supported(part) for part in kind.args)
    return kind in C_TYPES


def type_word(kind):
    return str(kind)


def type_name(kind):
    """The C name of a list, option or result type, built from its parts, inner types first:
    list<i64> -> list_i64, list<list<str>> -> list_list_str, option<list<i64>> -> opt_list_i64,
    result<i64, str> -> res_i64_str, list<option<i64>> -> list_opt_i64. (The part of a name
    can always be read back: every type has a known number of parts.)"""
    if kind.name == "list":
        n, base = depth(kind), type_name(innermost(kind)) if innermost(kind).name in (
            "option", "result") else SHORT[innermost(kind)]
        return "list_" * n + base if n <= 4 else f"list{n}_{base}"
    if kind.name == "option":
        return "opt_" + part_name(kind.args[0])
    if kind.name == "result":
        return "res_" + part_name(kind.args[0]) + "_" + part_name(kind.args[1])
    return SHORT[kind]


def part_name(kind):
    return type_name(kind) if kind.name in CONTAINERS else SHORT[kind]


list_name = type_name  # the old name, for lists


def c_type(kind):
    """The C type: a list is a pointer, an option or a result is a struct, the rest is simple."""
    if kind.name == "list":
        return f"{type_name(kind)} *"
    if kind.name in CONTAINERS:
        return type_name(kind)
    return C_TYPES[kind]


def zero(kind):
    """What a slot of this type starts as."""
    return "{0}" if kind.name in ("option", "result") else "0"


def counted(kind):
    """Is a value of this type reference counted (so a slot must retain and release it)? A
    string and a list are; an option or a result is if something inside it is."""
    if kind.name in ("option", "result"):
        return any(counted(part) for part in kind.args)
    return kind == STR or kind.name == "list"


def helper(kind, what):
    """The function that does `eq`, `show`, `freeze`, `retain`, `release` or `move` for values
    of this type."""
    return f"{type_name(kind)}_{what}" if kind.name in CONTAINERS else f"rt_{SHORT[kind]}_{what}"


def container_types(functions):
    """Every list, option and result type the functions use, inner types first, each once."""
    found = {}

    def visit(kind):
        if kind.name in CONTAINERS:
            for part in kind.args:
                visit(part)
            found.setdefault(type_name(kind), kind)

    for function in functions:
        for kind in [function.returns] + [k for _, k in function.params + function.locals]:
            visit(kind)
    return list(found.values())


def holds_string(kind):
    """Is there a string anywhere inside this type (it is then shown with quotes)?"""
    return kind == STR or any(holds_string(part) for part in kind.args)


# ----- which functions, and can they be translated? -----

def reachable(program, start="main"):
    """`start` and every function it calls (directly or not), in program order."""
    seen, todo = set(), [start]
    while todo:
        name = todo.pop()
        function = program.function(name)
        if name in seen or function is None:
            continue
        seen.add(name)
        todo.extend(i.callee for b in function.blocks for i in b.instrs if i.op == "call")
    return [f for f in program.functions if f.name in seen]


def check_supported(functions, function_lines):
    """Raise Unsupported for the first thing that cannot be translated."""
    for function in functions:
        fn_line = function_lines.get(function.name)
        slots = function.slots()
        for _, kind in function.params:
            if not supported(kind) or kind == UNIT:
                raise Unsupported(type_word(kind), function.name, fn_line)
        if not supported(function.returns):
            raise Unsupported(type_word(function.returns), function.name, fn_line)
        near = fn_line
        for block in function.blocks:
            for instr in block.instrs:
                near = instr.line or near
                for operand in list(instr.args) + ([Local(instr.dst)] if instr.dst else []):
                    kind = (slots[operand.name] if isinstance(operand, Local)
                            else operand.type)
                    if not supported(kind):
                        raise Unsupported(type_word(kind), function.name, near)
                if instr.op not in SUPPORTED_OPS:
                    raise Unsupported(f"the instruction {instr.op}", function.name, near)
            term = block.terminator
            near = getattr(term, "line", None) or near
            if isinstance(term, Trap) and term.kind not in (*C_KINDS, *NAMED_TRAPS, "internal"):
                raise Unsupported(f"the trap {term.kind}", function.name, near)
        for _, kind in function.locals:  # a slot no instruction touches
            if not supported(kind):
                raise Unsupported(type_word(kind), function.name, fn_line)


# ----- C text helpers -----

@functools.lru_cache(maxsize=None)
def unprintable_ranges():
    """The code points from 128 up that repr() writes as an escape, as (first, last) pairs.
    Asked of the Python doing the build, because the Unicode tables differ between Python
    versions: the compiled program then quotes strings like `ramen run` on the same computer."""
    pairs = []
    for code in range(128, sys.maxunicode + 1):
        if not chr(code).isprintable():
            if pairs and pairs[-1][1] == code - 1:
                pairs[-1][1] = code
            else:
                pairs.append([code, code])
    return tuple((first, last) for first, last in pairs)


def c_string(text):
    """A C string literal of `text` (UTF-8, escaped so any byte is safe)."""
    out = []
    for byte in text.encode("utf-8"):
        char = chr(byte)
        if char == "\\" or char == '"':
            out.append("\\" + char)
        elif char == "\n":
            out.append("\\n")
        elif 32 <= byte < 127 and char != "?":  # "?" too: no trigraphs
            out.append(char)
        else:
            out.append(f"\\{byte:03o}")
    return '"' + "".join(out) + '"'


def c_name(prefix, name):
    """A C identifier for a RAMEN name: letters, digits and _ stay, anything else is _xHH."""
    return prefix + re.sub(r"[^A-Za-z0-9_]", lambda m: f"_x{ord(m.group()):x}", name)


def c_const(const):
    value = const.value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return "INT64_MIN" if value == -2**63 else f"INT64_C({value})"
    if value != value:
        return "NAN"
    if value in (float("inf"), float("-inf")):
        return "INFINITY" if value > 0 else "(-INFINITY)"
    return f"{value.hex()} /* {value!r} */" if value.hex() != "0x0.0p+0" else "0.0"


LONGEST_STRING = 4000  # C compilers need not accept a longer "..." (and zig warns above 4095)


def byte_array(name, data):
    """`data` (bytes) as a C array that ends in 0: for a text too long for "..."."""
    return f"static const unsigned char {name}[] = {{{', '.join(map(str, data))}, 0}};"


class Literals:
    """The string literals of a program. Each text is made once: a fixed rt_str in the program
    (not `const`: its position table may be filled in while it runs)."""

    def __init__(self, prefix):
        self.prefix = prefix
        self.numbers = {}  # text -> number

    def operand(self, text):
        return f"(&{self.prefix}S{self.numbers.setdefault(text, len(self.numbers))})"

    def cleanup(self):
        """C that frees the position tables the literals may have got while the program ran."""
        return [f"    rt_str_forget_table(&{self.prefix}S{number});"
                for text, number in self.numbers.items() if not text.isascii()]

    def definitions(self):
        out = []
        for text, number in self.numbers.items():
            name, data = f"{self.prefix}S{number}", text.encode("utf-8")
            if len(data) <= LONGEST_STRING:
                source = c_string(text)
            else:
                out.append(byte_array(f"{name}_bytes", data))
                source = f"(const char *){name}_bytes"
            # the first 0: never counted, never freed; the second: no room to grow
            out.append(f"static rt_str {name} = {{0, {len(text)}, {len(data)}, 0, {source}, "
                       "NULL};")
        return out


# ----- the error texts (the same rules as ramen.print_problem) -----

class Texts:
    """Builds the table of sites: each place that can trap, and each call."""

    def __init__(self, source_lines, prefix=""):
        self.source = source_lines
        self.prefix = prefix
        self.sites = []  # C initialisers, in site number order
        self.long = []  # definitions of the texts too long for "...", used by the sites

    def c_text(self, text):
        """C for one text of a site (a very long source line is part of its error text)."""
        data = text.encode("utf-8")
        if len(data) <= LONGEST_STRING:
            return c_string(text)
        name = f"{self.prefix}T{len(self.long)}"
        self.long.append(byte_array(name, data))
        return f"(const char *){name}"

    def line_text(self, line):
        """What ramen.source_line gives: the line, rstripped, tabs as spaces; None if absent."""
        if not line or line > len(self.source):
            return None
        return self.source[line - 1].rstrip().replace("\t", " ")

    def arrow(self, line, column, function):
        """The text after `  --> FILE` (ramen.print_problem and ramen.pointer)."""
        where = f"line {line}" + (f", column {column}" if column else "")
        inside = f" (in {function})" if function != "<program>" else ""
        text = f", {where}{inside}\n"
        shown = self.line_text(line)
        if shown is not None:
            if column:
                text += f"    {shown}\n    {' ' * (column - 1)}^\n"
            else:
                text += f"    {shown.strip()}\n"
        return text

    def frame(self, line, caller):
        """A call trail line after `  File "FILE` (ramen.print_problem)."""
        text = f'", line {line}, in {caller}\n'
        shown = self.line_text(line)
        if shown and shown.strip():
            text += f"    {shown.strip()}\n"
        return text

    def add(self, line, column, function, callee=None, message=None):
        """A new site; returns its number. `callee`: the function a call site calls.
        `message`: the whole error text, for a trap with a name in it."""
        line = int(line) if line else 0
        column = int(column) if column else 0
        frame = self.frame(line, function) if line else ""
        arrow = self.arrow(line, column, function) if line else "\n"
        if callee is not None:
            message = irinterp.MESSAGES["too_deep"](callee)
        own = f"{self.c_text(message)}, {self.c_text(fix_for(message))}" if message else "0, 0"
        self.sites.append(f"{{{line}, {column}, {self.c_text(frame)}, {self.c_text(arrow)}, "
                          f"{own}}}")
        return len(self.sites) - 1


def fix_for(message):
    """The `Fix:` text ramen.describe chooses for a message."""
    from ramen import describe
    return describe("RuntimeError", message)["fix"]


class Marker:
    """Stands for the number in a message, to split the message around it."""

    def __repr__(self):
        return "\0"

    __str__ = __repr__


def message_parts():
    """(before, middle, after, fix) of every trap kind, in ramen_rt.h's order."""
    marker = Marker()
    parts = []
    for kind in KINDS:
        if kind in ("too_deep", "at_site", "no_memory"):  # the site or the runtime has the text
            parts.append(("", "", "", ""))
            continue
        if kind == "round":  # irinterp.compute, op "round": f"cannot round {x}"
            pieces = ["cannot round ", ""]
        elif kind in ("index", "pop_index"):
            pieces = irinterp.MESSAGES[kind](marker, marker).split("\0")
        elif kind == "convert":
            pieces = irinterp.MESSAGES[kind](marker).split("\0")
        else:
            pieces = [irinterp.MESSAGES[kind]()]
        sample = ("inf" if kind in ("convert", "round") else "1").join(pieces)
        middle = pieces[1] if len(pieces) == 3 else ""
        after = pieces[-1] if len(pieces) > 1 else ""
        parts.append((pieces[0], middle, after, fix_for(sample)))
    return parts


# ----- one function -----

class FunctionWriter:
    def __init__(self, function, texts, line, literals=None):
        self.function = function
        self.texts = texts
        self.line = line
        self.literals = literals
        self.slots = function.slots()
        self.names = {}
        for name in self.slots:
            self.names[name] = c_name("v_", name)
        written = {i.dst for b in function.blocks for i in b.instrs if i.dst}
        # the slots that hold a count of their own (a parameter only if it is written to)
        self.owned = [name for name, kind in function.params + function.locals
                      if counted(kind) and (name in written or name not in dict(function.params))]
        self.out = []

    def operand(self, operand):
        if isinstance(operand, Local):
            return self.names[operand.name]
        if operand.type == STR:
            return self.literals.operand(operand.value)
        return c_const(operand)

    def kind_of(self, operand):
        return self.slots[operand.name] if isinstance(operand, Local) else operand.type

    def signature(self):
        function = self.function
        params = ", ".join(f"{c_type(kind)} {self.names[name]}"
                           for name, kind in function.params) or "void"
        # Not `static`, on purpose (RESEARCH_LOG H13, LLVM issue 219503): for a recursive static
        # function, LLVM's ipsccp pass could guess too small a range for an argument (4 at most,
        # when the recursion passes 10) and the program printed `:` for 10. A function with external
        # linkage gets no guess. Remove this when our zig ships LLVM 23.1.7 or newer,
        # but keep the test (tests/test_c_h13.py).
        return f"{c_type(function.returns)} {c_name('r_', function.name)}({params})"

    def site(self, instr, callee=None, message=None):
        return self.texts.add(instr.line, instr.column, self.function.name, callee, message)

    def write(self):
        function, out = self.function, self.out
        params = ", ".join(f"{name}: {kind}" for name, kind in function.params)
        out.append(f"/* fn {function.name}({params}) -> {function.returns}"
                   + (f"   (line {self.line})" if self.line else "") + " */")
        out.append(self.signature() + " {")
        for name, kind in function.locals:
            if kind != UNIT:
                out.append(f"    {c_type(kind)} {self.names[name]} = {zero(kind)};")
        for name, kind in function.params:
            # a parameter nobody reads must not make the C compiler warn
            out.append(f"    (void){self.names[name]};")
            if name in self.owned:
                out.append(f"    {helper(kind, 'retain')}({self.names[name]});")
        for block in function.blocks:
            out.append(f"{c_name('L_', block.label)}:;")
            for instr in block.instrs:
                self.instruction(instr)
            self.terminator(block.terminator)
        out.append("}")
        return out

    def emit(self, text, line=None):
        self.out.append(f"    {text}" + (f"  /* line {line} */" if line else ""))

    def store(self, instr, value, new=True, line=None):
        """`dst = value`. For a string or list: `new` says the value is already counted for
        this slot (a new one, or one a list or call handed over); otherwise it is someone
        else's and is retained. Then the slot's old value is released."""
        kind, dst = self.slots[instr.dst], self.names[instr.dst]
        if counted(kind):
            if not new:
                value = f"{helper(kind, 'retain')}({value})"
            value = f"{helper(kind, 'move')}({dst}, {value})"
        self.emit(f"{dst} = {value};", line)

    def instruction(self, instr):
        op, args = instr.op, [self.operand(a) for a in instr.args]
        dst = self.names.get(instr.dst) if instr.dst else None
        if op == "copy":
            self.store(instr, args[0], new=False)
        elif op == "i2f":
            self.emit(f"{dst} = (double){args[0]};")
        elif op in ("f2i", "round"):
            helper_name = "rt_f2i" if op == "f2i" else "rt_round"
            self.emit(f"{dst} = {helper_name}({args[0]}, {self.site(instr)});", instr.line)
        elif op in CHECKED_INT:
            self.emit(f"{dst} = {CHECKED_INT[op]}({args[0]}, {args[1]}, {self.site(instr)});",
                      instr.line)
        elif op == "neg.i":
            self.emit(f"{dst} = rt_neg_i({args[0]}, {self.site(instr)});", instr.line)
        elif op in PLAIN_FLOAT:
            self.emit(f"{dst} = {args[0]} {PLAIN_FLOAT[op]} {args[1]};")
        elif op == "neg.f":
            self.emit(f"{dst} = -({args[0]});")
        elif op in ("eq", "ne"):
            kind = self.kind_of(instr.args[0])
            if kind == STR or kind.name in CONTAINERS:  # by what is in them, not by the pointer
                no = "!" if op == "ne" else ""
                self.emit(f"{dst} = {no}{helper(kind, 'eq')}({args[0]}, {args[1]});")
            else:
                self.emit(f"{dst} = {args[0]} {COMPARE[op]} {args[1]};")
        elif op.endswith(".s") and op[:-2] in COMPARE:
            self.emit(f"{dst} = rt_str_cmp({args[0]}, {args[1]}) {COMPARE[op[:-2]]} 0;")
        elif op.split(".")[0] in COMPARE:
            self.emit(f"{dst} = {args[0]} {COMPARE[op.split('.')[0]]} {args[1]};")
        elif op == "not":
            self.emit(f"{dst} = !{args[0]};")
        elif op == "range.len":
            self.emit(f"{dst} = rt_range_len({args[0]}, {args[1]}, {args[2]}, "
                      f"{self.site(instr)});", instr.line)
        elif op == "str.concat":
            if instr.args[0] == Local(instr.dst):  # `s += x`: may make s longer in place
                self.emit(f"{dst} = rt_str_append({args[0]}, {args[1]}, {self.site(instr)});",
                          instr.line)
            else:
                self.store(instr, f"rt_str_concat({args[0]}, {args[1]}, {self.site(instr)})",
                           line=instr.line)
        elif op == "str.len":
            self.emit(f"{dst} = {args[0]}->chars;")
        elif op == "str.get":
            self.store(instr, f"rt_str_get({args[0]}, {args[1]}, {self.site(instr)})",
                       line=instr.line)
        elif op == "tostr":
            self.to_string(instr, args[0])
        elif op in LIST_OPS:
            self.list_instruction(instr, args)
        elif op in VARIANT_OPS:
            self.variant_instruction(instr, args)
        elif op == "call":
            site = self.site(instr, instr.callee)
            call = f"{c_name('r_', instr.callee)}({', '.join(args)})"
            self.emit(f"rt_push({site});", instr.line)
            if dst:  # what a function gives back is already counted for the caller
                self.store(instr, call)
            else:
                self.emit(f"{call};")
            self.emit("rt_pop();")
        elif op == "print":
            self.print_values(instr)
        else:  # check_supported refuses everything else first
            raise AssertionError(f"not a translated instruction: {op}")

    def to_string(self, instr, value):
        """str(x): the text print shows."""
        kind = self.kind_of(instr.args[0])
        if kind == STR:
            self.store(instr, value, new=False)
        elif kind == BOOL:
            self.store(instr, f"rt_bool_tostr({value})")
        elif kind in (I64, F64):
            self.store(instr, f"rt_{SHORT[kind]}_tostr({value}, {self.site(instr)})",
                       line=instr.line)
        else:
            site = self.site(instr)
            self.emit(f"rt_text_start({site});", instr.line)
            self.emit(f"{helper(kind, 'show')}(&rt_text, {value});")
            self.store(instr, f"rt_text_string({site})")

    def variant_instruction(self, instr, args):
        """Option and Result (STAGE7_DESIGN.md section 6). A new struct takes a count of its
        own on what it is given, so `some x` retains `x`; `unwrap` gives the struct's own
        inside, which the slot then retains."""
        op, kind = instr.op, self.slots[instr.dst]
        if op in ("some", "ok", "err"):
            given = self.kind_of(instr.args[0])
            value = f"{helper(given, 'retain')}({args[0]})" if counted(given) else args[0]
            self.store(instr, f"{type_name(kind)}_{op}({value})")
        elif op == "none":
            self.store(instr, f"{type_name(kind)}_none()")
        elif op in ("is_some", "is_ok"):
            self.emit(f"{self.names[instr.dst]} = {args[0]}.{op[3:]};")
        else:  # unwrap, unwrap_err
            side = "value" if op == "unwrap" else "error"
            self.store(instr, f"{args[0]}.{side}", new=False)

    def list_instruction(self, instr, args):
        op = instr.op
        if op == "freeze":
            kind = self.kind_of(instr.args[0])
            if kind.name in CONTAINERS:
                self.store(instr, f"{helper(kind, 'freeze')}({args[0]}, {self.site(instr)})",
                           line=instr.line)
            else:  # nothing in a number or a string can change
                self.store(instr, args[0], new=False)
            return
        if op == "list.new":
            self.store(instr, f"{list_name(self.slots[instr.dst])}_new({self.site(instr)})",
                       line=instr.line)
            return
        name = list_name(self.kind_of(instr.args[0]))
        if op == "list.len":
            self.store(instr, f"{args[0]}->length")
        elif op == "list.is_frozen":
            self.store(instr, f"{args[0]}->frozen")
        elif op in ("list.get", "list.copy"):  # get gives the list's own item, copy a new list
            what = op.split(".")[1]
            self.store(instr, f"{name}_{what}({', '.join(args)}, {self.site(instr)})",
                       new=op == "list.copy", line=instr.line)
        else:  # a change: its site holds the "frozen" message, with the variable's name
            site = self.site(instr, message=irinterp.MESSAGES["frozen"](instr.name))
            if op == "list.pop" and len(args) == 1:
                args = [*args, "-1"]
            call = f"{name}_{op.split('.')[1]}({', '.join(args)}, {site})"
            if instr.dst:  # pop: the list's count on the item comes with it
                self.store(instr, call, line=instr.line)
            else:
                self.emit(f"{call};", instr.line)

    def print_values(self, instr):
        for position, operand in enumerate(instr.args):
            if position:
                self.emit("rt_print_sp();")
            kind = self.kind_of(operand)
            value = self.operand(operand)
            if kind.name in CONTAINERS:
                self.emit(f"rt_text_start({self.site(instr)});", instr.line)
                self.emit(f"{helper(kind, 'show')}(&rt_text, {value});")
                self.emit("rt_text_print();")
            else:
                function = {I64: "rt_print_i", F64: "rt_print_f", BOOL: "rt_print_b",
                            STR: "rt_print_s"}[kind]
                self.emit(f"{function}({value});")
        self.emit("rt_print_nl();")

    def terminator(self, term):
        if isinstance(term, Jump):
            self.emit(f"goto {c_name('L_', term.target)};")
        elif isinstance(term, Branch):
            self.emit(f"if ({self.operand(term.cond)}) goto {c_name('L_', term.then)}; "
                      f"else goto {c_name('L_', term.otherwise)};")
        elif isinstance(term, Ret):
            self.leave(term)
        elif isinstance(term, Trap):
            if term.kind == "internal":  # after a match that cannot miss: never reached
                self.emit("rt_internal();")
            elif term.kind in NAMED_TRAPS:
                message = irinterp.MESSAGES[term.kind](*(a.value for a in term.args))
                site = self.texts.add(term.line, term.column, self.function.name, message=message)
                self.emit(f"rt_fail({site}, RT_AT_SITE, NULL);", term.line)
            else:
                site = self.texts.add(term.line, term.column, self.function.name)
                self.emit(f"rt_fail({site}, {C_KINDS[term.kind]}, NULL);", term.line)

    def leave(self, term):
        """`ret`: release every slot's count, but give the returned value's to the caller."""
        returns = self.function.returns
        value = None if term.value is None or returns == UNIT else self.operand(term.value)
        keep = None
        if value is not None and counted(returns):
            if isinstance(term.value, Local) and term.value.name in self.owned:
                keep = term.value.name  # this slot's count goes to the caller
            else:  # a parameter or a literal: count it once for the caller
                self.emit(f"{helper(returns, 'retain')}({value});")
        slots = self.slots
        for name in self.owned:
            if name != keep:
                self.emit(f"{helper(slots[name], 'release')}({self.names[name]});")
        self.emit("return;" if value is None else f"return {value};")


# ----- the whole program -----

def generate(program, path_in_program, source, main_call=(None, None), function_lines=None,
             file_name=None, prefix="", everything=False):
    """The C text of `main` and what it calls. `path_in_program`: the full path the program
    shows in its errors (Windows or WSL form). `source`: the text of the .rmn file (for the
    lines shown under an error). `main_call`: (line, column) of the top-level `main()`.
    `prefix` (for the batched random tests) makes every C name of this program unique and
    turns the C `main` into `<prefix>run`. `everything` translates every function of the
    program, not only `main` and what it calls (the coverage test of Stage 7 uses it: "compilable
    but not buildable" is about functions), and then a program without `main` is allowed.
    Raises Unsupported."""
    function_lines = function_lines or {}
    functions = list(program.functions) if everything else reachable(program)
    if not functions:
        raise Unsupported("a program without `fn main`", "main", None)
    check_supported(functions, function_lines)
    texts = Texts(source.split("\n"), prefix)
    texts.add(main_call[0], main_call[1], "<program>", "main")  # site 0: the main() line
    literals = Literals(prefix)
    bodies = []
    for function in functions:
        writer = FunctionWriter(function, texts, function_lines.get(function.name), literals)
        bodies.append("\n".join(writer.write()))
    types = container_types(functions)
    declarations = [FunctionWriter(f, texts, None).signature() + ";" for f in functions]

    def rename(text):
        return re.sub(r"\b(r_|v_|L_)", lambda m: m.group(1) + prefix, text) if prefix else text

    parts = message_parts()
    quoted = any(holds_string(kind) for kind in types)  # a string shown inside another type
    name = file_name or path_in_program
    table = [
        f"static const rt_site {prefix}SITES[] = {{",
        *(f"    {site}," for site in texts.sites),
        "};",
        f"static const rt_program {prefix}PROGRAM = {{",
        f"    {c_string(path_in_program)},",
        f"    {prefix}SITES,",
        *("    {" + ", ".join(c_string(part[k]) for part in parts) + "}," for k in range(4)),
        f"    {c_string(name)},",
        "    RT_UNPRINTABLE," if quoted else "    0,",
        f"    {len(unprintable_ranges()) if quoted else 0},",
        "};",
    ]
    entry = f"int {prefix}run(void)" if prefix else "int main(void)"
    text = [
        f"/* {prefix}made by `ramen build` from {name} -- do not edit */",
        *([] if prefix else [f"#define RAMEN_MAX_DEPTH {MAX_DEPTH}",
                             f"#define RAMEN_MAX_RANGE {MAX_RANGE}",
                             f"#define RAMEN_MAX_LENGTH {MAX_LENGTH}",
                             '#include "ramen_rt.h"']),
        "",
        *type_definitions(types),
        *(unprintable_definition() if quoted else []),
        *literals.definitions(),
        "",
        "/* the error texts: one site for each place that can stop the program */",
        *texts.long,
        *table,
        "",
        *(rename(d) for d in declarations),
        "",
        *(rename(b) + "\n" for b in bodies),
        f"{entry} {{",
        f"    rt_start(&{prefix}PROGRAM);",
        *(["    rt_push(0);", f"    {rename(c_name('r_', 'main'))}();", "    rt_pop();"]
          if program.function("main") else []),
        *literals.cleanup(),
        "    return rt_finish();",
        "}",
        "",
    ]
    return "\n".join(text)


def once(name, lines):
    """C lines that are kept only the first time, when many programs share one file."""
    return [f"#ifndef RT_HAS_{name}", f"#define RT_HAS_{name}", *lines, "#endif"]


def type_definitions(types):
    """One RT_LIST, RT_OPTION or RT_RESULT line for each type (the runtime has the code)."""
    out = []
    for kind in types:
        name = type_name(kind)
        parts = [part for item in kind.args for part in (c_type(item),)]
        helpers = ", ".join(helper(item, what) for item in kind.args
                            for what in ("eq", "show", "freeze", "retain", "release"))
        macro = {"list": "RT_LIST", "option": "RT_OPTION", "result": "RT_RESULT"}[kind.name]
        out += once(name, [f"{macro}({name}, {', '.join(parts)}, {helpers})"])
    return out


def unprintable_definition():
    pairs = unprintable_ranges()
    rows = ["    " + " ".join(f"{a}, {b}," for a, b in pairs[i:i + 5])
            for i in range(0, len(pairs), 5)]
    return once("UNPRINTABLE", ["static const uint32_t RT_UNPRINTABLE[] = {", *rows, "};"])


class NotBuildable(Exception):
    """The file has errors, or `main` cannot be lowered (the words `ramen run --ir` uses)."""

    def __init__(self, problem):
        super().__init__(problem.get("message", ""))
        self.problem = problem


def c_from_file(path, target="windows", prefix=""):
    """Check and lower a .rmn file, then give back its C text. Raises NotBuildable (with the
    same problem `ramen run --ir` would report) or Unsupported."""
    import os

    from boxobox import ctools
    import lower
    import nativecheck
    from checker import check
    from lexer import lex
    from parser import parse
    from ramen import check_file, describe
    from typedtree import TypedTree

    problems = check_file(path)
    if problems:
        raise NotBuildable(problems[0])
    with open(path, encoding="utf-8-sig") as file:
        source = file.read()
    tree = parse(lex(source))
    typed = TypedTree()
    check(tree, typed=typed)
    reports = nativecheck.analyse(tree, typed)
    lowered = lower.lower_program(tree, typed, reports, verify=True)
    ok, why = reports.entry
    if ok and "main" in lowered.skipped:
        ok, why = False, "`main` is " + lowered.skipped["main"]
    if not ok:
        problem = describe("BuildError", f"cannot build: {why}")
        problem["fix"] = "Write `fn main() -> None:` using only what `ramen ir` can lower."
        raise NotBuildable(problem)
    call = next((s for s in tree[1:] if s[0] == "do call" and s[1][0] == "call main"), None)
    main_call = lower.where(call[1][1] if call else None)
    full = os.path.abspath(path)
    shown = ctools.wsl_path(full) if target == "linux" else full
    function_lines = {f.name: f.line for f in typed.functions}
    return generate(lowered.program, shown, source, main_call, function_lines,
                    os.path.basename(path), prefix)

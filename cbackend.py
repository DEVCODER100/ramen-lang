"""The C backend, part 4a: the IR of the numeric core -> one C file (CBACKEND.md).

`main` and every function it calls become C functions; basic blocks become labels and
`goto`s; each IR slot becomes a typed C local. The rules (checked arithmetic, floor division,
float printing, the 100-deep call limit, the error text) live in runtime/ramen_rt.h; this file
only translates instructions and writes the table of error texts.

The error texts are made here, at build time, with the same rules as ramen.print_problem, so a
compiled program prints exactly what `ramen run --ir` prints. Only the file name (relative to
the folder the program runs in) and the numbers inside some messages are filled in at run time.

Only the numeric core is translated: int (i64), float (f64), bool and unit. Anything else gives
`Unsupported`: "the C backend does not support strings yet (in greet, line 7)".
"""

import re

import irinterp
from interpreter import MAX_DEPTH, MAX_RANGE
from ir import BOOL, F64, I64, UNIT, Branch, Const, Jump, Local, Ret, Trap

C_TYPES = {I64: "int64_t", F64: "double", BOOL: "bool", UNIT: "void"}

# what each type outside the core is called in a "does not support" message
TYPE_WORDS = {"str": "strings", "list": "lists", "option": "Option", "result": "Result"}

CHECKED_INT = {"add.i": "rt_add_i", "sub.i": "rt_sub_i", "mul.i": "rt_mul_i",
               "floordiv.i": "rt_floordiv_i", "mod.i": "rt_mod_i", "truediv.i": "rt_truediv_i",
               "div.f": "rt_div_f", "floordiv.f": "rt_floordiv_f", "mod.f": "rt_mod_f"}
PLAIN_FLOAT = {"add.f": "+", "sub.f": "-", "mul.f": "*"}
COMPARE = {"lt": "<", "le": "<=", "gt": ">", "ge": ">=", "eq": "==", "ne": "!="}
CORE_OPS = ({"copy", "i2f", "f2i", "round", "neg.i", "neg.f", "not", "call", "print",
             "range.len"} | set(CHECKED_INT) | set(PLAIN_FLOAT) | {"eq", "ne"}
            | {f"{c}.{t}" for c in ("lt", "le", "gt", "ge") for t in ("i", "f")})

# the trap kinds of ramen_rt.h, in its order
KINDS = ("overflow", "div_zero", "convert", "round", "range_step", "range_big", "too_deep")
C_KINDS = {"overflow": "RT_OVERFLOW", "div_zero": "RT_DIV_ZERO", "range_step": "RT_RANGE_STEP",
           "range_big": "RT_RANGE_BIG"}


class Unsupported(Exception):
    """The program uses something the C backend does not translate yet."""

    def __init__(self, what, function, line):
        where = f"in {function}" + (f", line {line}" if line else "")
        super().__init__(f"the C backend does not support {what} yet ({where})")
        self.what, self.function, self.line = what, function, line


# ----- which functions, and are they in the core? -----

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


def type_word(kind):
    return TYPE_WORDS.get(kind.name, str(kind))


def check_core(functions, function_lines):
    """Raise Unsupported for the first thing outside the numeric core."""
    for function in functions:
        fn_line = function_lines.get(function.name)
        slots = function.slots()
        for _, kind in function.params:
            if kind not in C_TYPES or kind == UNIT:
                raise Unsupported(type_word(kind), function.name, fn_line)
        if function.returns not in C_TYPES:
            raise Unsupported(type_word(function.returns), function.name, fn_line)
        near = fn_line
        for block in function.blocks:
            for instr in block.instrs:
                near = instr.line or near
                if instr.op not in CORE_OPS:
                    raise Unsupported(f"the instruction {instr.op}", function.name, near)
                for operand in list(instr.args) + ([Local(instr.dst)] if instr.dst else []):
                    kind = (slots[operand.name] if isinstance(operand, Local)
                            else operand.type)
                    if kind not in C_TYPES:
                        raise Unsupported(type_word(kind), function.name, near)
            term = block.terminator
            near = getattr(term, "line", None) or near
            if isinstance(term, Trap) and term.kind not in C_KINDS:
                raise Unsupported(f"the trap {term.kind}", function.name, near)
        for _, kind in function.locals:  # a slot no instruction touches
            if kind not in C_TYPES:
                raise Unsupported(type_word(kind), function.name, fn_line)


# ----- C text helpers -----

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


# ----- the error texts (the same rules as ramen.print_problem) -----

class Texts:
    """Builds the table of sites: each place that can trap, and each call."""

    def __init__(self, source_lines):
        self.source = source_lines
        self.sites = []  # C initialisers, in site number order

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

    def add(self, line, column, function, callee=None):
        """A new site; returns its number. `callee`: the function a call site calls."""
        line = int(line) if line else 0
        column = int(column) if column else 0
        frame = self.frame(line, function) if line else ""
        arrow = self.arrow(line, column, function) if line else "\n"
        if callee is not None:
            message = irinterp.MESSAGES["too_deep"](callee)
            deep = f"{c_string(message)}, {c_string(fix_for(message))}"
        else:
            deep = "0, 0"
        self.sites.append(f"{{{line}, {column}, {c_string(frame)}, {c_string(arrow)}, {deep}}}")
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
    """(before, after, fix) of every trap kind, in ramen_rt.h's order."""
    convert = irinterp.MESSAGES["convert"](Marker()).split("\0")
    rounding = "cannot round \0".split("\0")  # irinterp.compute, op "round": f"cannot round {x}"
    parts = []
    for kind in KINDS:
        if kind == "convert":
            before, after, sample = convert[0], convert[1], convert[0] + "inf" + convert[1]
        elif kind == "round":
            before, after, sample = rounding[0], rounding[1], "cannot round inf"
        elif kind == "too_deep":
            before, after, sample = "", "", None  # per call site: it names the function
        else:
            before = sample = irinterp.MESSAGES[kind]()
            after = ""
        parts.append((before, after, fix_for(sample) if sample else ""))
    return parts


# ----- one function -----

class FunctionWriter:
    def __init__(self, function, texts, line):
        self.function = function
        self.texts = texts
        self.line = line
        self.slots = function.slots()
        self.names = {}
        for name in self.slots:
            self.names[name] = c_name("v_", name)
        self.out = []

    def operand(self, operand):
        if isinstance(operand, Local):
            return self.names[operand.name]
        return c_const(operand)

    def signature(self):
        function = self.function
        params = ", ".join(f"{C_TYPES[kind]} {self.names[name]}"
                           for name, kind in function.params) or "void"
        # Not `static`, on purpose (RESEARCH_LOG H13, LLVM issue 219503): for a recursive static
        # function, LLVM's ipsccp pass could guess too small a range for an argument (4 at most,
        # when the recursion passes 10) and the program printed `:` for 10. A function with external
        # linkage gets no guess. Remove this when our zig ships LLVM 23.1.7 or newer,
        # but keep the test (tests/test_c_h13.py).
        return f"{C_TYPES[function.returns]} {c_name('r_', function.name)}({params})"

    def site(self, instr, callee=None):
        return self.texts.add(instr.line, instr.column, self.function.name, callee)

    def write(self):
        function, out = self.function, self.out
        params = ", ".join(f"{name}: {kind}" for name, kind in function.params)
        out.append(f"/* fn {function.name}({params}) -> {function.returns}"
                   + (f"   (line {self.line})" if self.line else "") + " */")
        out.append(self.signature() + " {")
        for name, kind in function.locals:
            if kind != UNIT:
                out.append(f"    {C_TYPES[kind]} {self.names[name]} = 0;")
        for name, _ in function.params:  # a parameter nobody reads must not make the C compiler warn
            out.append(f"    (void){self.names[name]};")
        for block in function.blocks:
            out.append(f"{c_name('L_', block.label)}:;")
            for instr in block.instrs:
                self.instruction(instr)
            self.terminator(block.terminator)
        out.append("}")
        return out

    def emit(self, text, line=None):
        self.out.append(f"    {text}" + (f"  /* line {line} */" if line else ""))

    def instruction(self, instr):
        op, args = instr.op, [self.operand(a) for a in instr.args]
        dst = self.names.get(instr.dst) if instr.dst else None
        if op == "copy":
            self.emit(f"{dst} = {args[0]};")
        elif op == "i2f":
            self.emit(f"{dst} = (double){args[0]};")
        elif op in ("f2i", "round"):
            helper = "rt_f2i" if op == "f2i" else "rt_round"
            self.emit(f"{dst} = {helper}({args[0]}, {self.site(instr)});", instr.line)
        elif op in CHECKED_INT:
            self.emit(f"{dst} = {CHECKED_INT[op]}({args[0]}, {args[1]}, {self.site(instr)});",
                      instr.line)
        elif op == "neg.i":
            self.emit(f"{dst} = rt_neg_i({args[0]}, {self.site(instr)});", instr.line)
        elif op in PLAIN_FLOAT:
            self.emit(f"{dst} = {args[0]} {PLAIN_FLOAT[op]} {args[1]};")
        elif op == "neg.f":
            self.emit(f"{dst} = -({args[0]});")
        elif op.split(".")[0] in COMPARE:
            self.emit(f"{dst} = {args[0]} {COMPARE[op.split('.')[0]]} {args[1]};")
        elif op == "not":
            self.emit(f"{dst} = !{args[0]};")
        elif op == "range.len":
            self.emit(f"{dst} = rt_range_len({args[0]}, {args[1]}, {args[2]}, "
                      f"{self.site(instr)});", instr.line)
        elif op == "call":
            site = self.site(instr, instr.callee)
            call = f"{c_name('r_', instr.callee)}({', '.join(args)})"
            self.emit(f"rt_push({site});", instr.line)
            self.emit(f"{dst} = {call};" if dst else f"{call};")
            self.emit("rt_pop();")
        elif op == "print":
            self.print_values(instr)
        else:  # check_core refuses everything else first
            raise AssertionError(f"not a core instruction: {op}")

    def print_values(self, instr):
        for position, operand in enumerate(instr.args):
            if position:
                self.emit("rt_print_sp();")
            kind = self.slots[operand.name] if isinstance(operand, Local) else operand.type
            helper = {I64: "rt_print_i", F64: "rt_print_f", BOOL: "rt_print_b"}[kind]
            self.emit(f"{helper}({self.operand(operand)});")
        self.emit("rt_print_nl();")

    def terminator(self, term):
        if isinstance(term, Jump):
            self.emit(f"goto {c_name('L_', term.target)};")
        elif isinstance(term, Branch):
            self.emit(f"if ({self.operand(term.cond)}) goto {c_name('L_', term.then)}; "
                      f"else goto {c_name('L_', term.otherwise)};")
        elif isinstance(term, Ret):
            self.emit("return;" if term.value is None or self.function.returns == UNIT
                      else f"return {self.operand(term.value)};")
        elif isinstance(term, Trap):
            site = self.texts.add(term.line, term.column, self.function.name)
            self.emit(f"rt_fail({site}, {C_KINDS[term.kind]}, NULL);", term.line)


# ----- the whole program -----

def generate(program, path_in_program, source, main_call=(None, None), function_lines=None,
             file_name=None, prefix=""):
    """The C text of `main` and what it calls. `path_in_program`: the full path the program
    shows in its errors (Windows or WSL form). `source`: the text of the .rmn file (for the
    lines shown under an error). `main_call`: (line, column) of the top-level `main()`.
    `prefix` (for the batched random tests) makes every C name of this program unique and
    turns the C `main` into `<prefix>run`. Raises Unsupported."""
    function_lines = function_lines or {}
    functions = reachable(program)
    if not functions:
        raise Unsupported("a program without `fn main`", "main", None)
    check_core(functions, function_lines)
    texts = Texts(source.split("\n"))
    texts.add(main_call[0], main_call[1], "<program>", "main")  # site 0: the main() line
    bodies = []
    for function in functions:
        writer = FunctionWriter(function, texts, function_lines.get(function.name))
        bodies.append("\n".join(writer.write()))
    declarations = [FunctionWriter(f, texts, None).signature() + ";" for f in functions]

    def rename(text):
        return re.sub(r"\b(r_|v_|L_)", lambda m: m.group(1) + prefix, text) if prefix else text

    parts = message_parts()
    table = [
        f"static const rt_site {prefix}SITES[] = {{",
        *(f"    {site}," for site in texts.sites),
        "};",
        f"static const rt_program {prefix}PROGRAM = {{",
        f"    {c_string(path_in_program)},",
        f"    {prefix}SITES,",
        "    {" + ", ".join(c_string(b) for b, _, _ in parts) + "},",
        "    {" + ", ".join(c_string(a) for _, a, _ in parts) + "},",
        "    {" + ", ".join(c_string(f) for _, _, f in parts) + "},",
        "};",
    ]
    entry = f"int {prefix}run(void)" if prefix else "int main(void)"
    text = [
        f"/* {prefix}made by `ramen build` from {file_name or path_in_program} -- do not edit */",
        *([] if prefix else [f"#define RAMEN_MAX_DEPTH {MAX_DEPTH}",
                             f"#define RAMEN_MAX_RANGE {MAX_RANGE}",
                             '#include "ramen_rt.h"']),
        "",
        "/* the error texts: one site for each place that can stop the program */",
        *table,
        "",
        *(rename(d) for d in declarations),
        "",
        *(rename(b) + "\n" for b in bodies),
        f"{entry} {{",
        f"    rt_start(&{prefix}PROGRAM);",
        "    rt_push(0);",
        f"    {rename(c_name('r_', 'main'))}();",
        "    rt_pop();",
        "    return rt_finish();",
        "}",
        "",
    ]
    return "\n".join(text)


class NotBuildable(Exception):
    """The file has errors, or `main` cannot be lowered (the words `ramen run --ir` uses)."""

    def __init__(self, problem):
        super().__init__(problem.get("message", ""))
        self.problem = problem


def c_from_file(path, target="windows", prefix=""):
    """Check and lower a .rmn file, then give back its C text. Raises NotBuildable (with the
    same problem `ramen run --ir` would report) or Unsupported."""
    import os

    import ctools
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

"""`ramen check --native`: which functions could a compiler compile? (SPEC.md, "Native subset v1")

This only READS a program. It never runs it and builds nothing. For every function of the
file it collects the reasons why the function is NOT in the native subset. A function with no
reason is compilable.

How it works:
1. The checker has already run with a TypedTree, so every expression of an annotated function
   has a known type (typedtree.py).
2. Each function is walked once. Only what the subset allows passes; everything else adds a
   reason that names the construct (an "allow list": a construct nobody thought of is refused).
3. A function that calls a not compilable function is not compilable either. This is
   repeated until nothing changes (a fixed point), so recursion and mutual recursion are fine
   when everything else is.
"""

import checker
import stdlib
import typedtree

SIMPLE_TYPES = ("int", "float", "bool", "str")
CONTAINERS = ("list", "Option", "Result")
SAME_PROGRAM_CALLS = ("len", "range", "str", "int", "float", "abs", "min", "max", "sum",
                      "round", "Some", "Ok", "Err")
LIST_METHODS = ("append", "pop", "len")
OTHER_BUILTINS = ("input", "type", "sorted", "enumerate", "parse_int", "parse_float", "Error")
LITERAL_PATTERN = "p_lit"
MIXED_COMPARE = "mixed int/float comparison; convert with float(...) first"


def mixed_numbers(left, right):
    """Do two types compare an int with a float somewhere? `int` and `float`, or the same
    container with such a pair inside (`list[int]` and `list[float]`). Python compares an int
    and a float exactly, which a compiled program would not do with a simple conversion."""
    if not left or not right:
        return False
    if {left, right} == {"int", "float"}:
        return True
    (name, inside), (other, inside2) = checker.split_type(left), checker.split_type(right)
    return name == other and len(inside) == len(inside2) and any(
        mixed_numbers(a, b) for a, b in zip(inside, inside2))


class Reason:
    """One reason why a function is not compilable."""

    def __init__(self, rule, line, message):
        self.rule = rule  # a short name for the rule, used to count reasons
        self.line = int(line) if line else 0
        self.column = getattr(line, "column", None)
        self.message = message

    def as_dict(self):
        return {"line": self.line, "column": self.column, "message": self.message}


class FunctionReport:
    def __init__(self, name, line):
        self.name = name  # a method is "Class.method"
        self.line = int(line)
        self.reasons = []
        self.calls = []  # [(callee name, line)] calls of functions of the same file

    @property
    def compilable(self):
        return not self.reasons

    def add(self, rule, line, message):
        for old in self.reasons:  # the same rule on the same line is one reason
            if old.rule == rule and old.line == int(line or 0) and old.message == message:
                return
        self.reasons.append(Reason(rule, line, message))

    def add_type(self, found, line, what):
        """A type that is not in the subset. Said once for the function (at its first line),
        however many variables and expressions have that type."""
        rule, words = found
        message = f"{what}: {words}" if rule == "unknown-type" else words
        if not any(old.rule == rule and old.message == message for old in self.reasons):
            self.reasons.append(Reason(rule, line, message))


def type_problem(kind):
    """None when this type is in the subset; otherwise (rule, words)."""
    if kind is None or kind == "any":
        return "unknown-type", "a value of unknown type"
    name, inside = checker.split_type(kind)
    if name in SIMPLE_TYPES or name == "None":
        return None
    if name == "dict":
        return "dict", "dicts are not supported yet"
    if name == "Error":
        return "error-type", "Error values are not supported yet"
    if name in CONTAINERS:
        if not inside:
            return "unknown-type", f"{name} with unknown contents"
        for part in inside:
            found = type_problem(part)
            if found:
                return found
        return None
    return "object", f"classes and objects are not supported yet (type {kind})"


class Program:
    """What the whole file says that every function needs to know."""

    def __init__(self, tree, typed):
        self.typed = typed
        self.functions = {}  # name -> the ("fn name", ...) node
        self.classes = set()
        self.stdlib_modules = set()  # math, io ... (import math)
        self.file_modules = set()  # modules that are other .rmn files
        self.from_imports = {}  # name -> module (from math import sqrt)
        self.python = checker.python_names(tree[1:], set())  # also pyimport inside functions
        for statement in tree[1:]:
            label = statement[0]
            if label.startswith("fn "):
                self.functions[label.split()[1]] = statement
            elif label.startswith("class "):
                self.classes.add(label.split()[1])
            elif label.startswith("use "):
                module = label.split()[1]
                (self.stdlib_modules if module in stdlib.MODULES else self.file_modules).add(module)
            elif label.startswith("from "):
                for name in statement[2]:
                    self.from_imports[name] = label.split()[1]


# ----- finding a function's own variables -----

def local_names(function_node):
    """Every name a function makes itself: parameters, let, for, case, comprehension, except."""
    found = {name for name, _ in function_node[1][1:]}

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
            return
        if not isinstance(node, tuple):
            return
        if node and isinstance(node[0], str):
            label = node[0]
            if label.startswith(("let ", "letmut ")):
                found.add(label.split()[1])
            elif label.startswith("for "):
                found.update(label.split()[1].split(","))
            elif label == "p_name":
                found.add(node[1])
            elif label == "listcomp":
                found.add(node[2])
            elif label == "try" and len(node) == 5 and isinstance(node[2], tuple)                     and len(node[2]) == 2 and isinstance(node[2][1], tuple)                     and node[2][1][0] == "except" and node[2][0]:
                found.add(node[2][0])  # try ... except e: ...
        for child in node:
            walk(child)

    walk(function_node[2])
    return found


# ----- the walk over one function -----

class Walker:
    def __init__(self, program, report, locals_, annotated):
        self.program = program
        self.report = report
        self.locals = locals_
        self.annotated = annotated  # only annotated functions have recorded types
        self.where = report.line  # the line of the statement being looked at
        self.on_its_own_line = None  # id of a call written as a statement

    # --- helpers ---

    def add(self, rule, node, message):
        position = checker.position(node) if node is not None else None
        self.report.add(rule, position or self.where, message)

    def kind_of(self, node):
        return self.program.typed.type_of(node) if self.annotated else None

    def check_type(self, kind, line, what):
        found = type_problem(kind)
        if found:
            self.report.add_type(found, line, what)

    # --- statements ---

    def block(self, block):
        for statement in block[1:]:
            self.statement(statement)

    def statement(self, node):
        label, *children = node
        own = checker.position(node)
        if own is not None:
            self.where = own
        if label.startswith(("let ", "letmut ", "set ")):
            self.expression(children[0])
        elif label == "set_item":
            for part in children[:3]:
                self.expression(part)
        elif label == "set_attr":
            self.add("object", node, "assigning to a field (`obj.name = ...`) needs classes and "
                                     "objects, which are not supported yet")
            for part in children[:3]:
                if isinstance(part, tuple):
                    self.expression(part)
        elif label == "print":
            self.expression(children[0])
        elif label == "printn":
            for part in children[1:]:
                self.expression(part)
        elif label in ("do call", "do expr"):
            self.on_its_own_line = id(children[0])  # its result is thrown away: no type needed
            self.expression(children[0])
        elif label == "if":
            self.expression(children[0])
            for part in children[1:]:
                self.block(part)
        elif label == "while":
            self.expression(children[0])
            self.block(children[1])
        elif label.startswith("for "):
            self.loop(node, label.split()[1], children)
        elif label.startswith(("pyimport ", "usepy ")):
            self.add("python", node, "Python imports (pyimport / import py) are not supported")
        elif label in ("break", "continue", "pass"):
            pass
        elif label == "return":
            self.expression(children[0])
        elif label == "match":
            self.match(node, children)
        elif label == "try":
            self.add("try", node, "try/except/finally is not supported yet")
            body, handler, final, _ = children
            self.block(body)
            if handler:
                self.block(handler[1])
            if final:
                self.block(final)
        elif label == "raise":
            self.add("raise", node, "raise is not supported yet")
            if children[0] is not None:
                self.expression(children[0])
        elif label == "assert":
            self.add("assert", node, "assert is not supported yet")
            for part in children[:2]:
                if part is not None:
                    self.expression(part)
        else:
            self.add("statement", node, f"the statement `{label.split()[0]}` is not supported yet")

    def loop(self, node, names, children):
        items, body, line = children
        self.where = line
        if "," in names:
            self.add("for-pairs", items, "a `for` with two names (`d.items()`, `enumerate`) "
                                         "is not supported yet")
        elif items[0] != "call range":
            kind = self.kind_of(items)
            if kind is None or checker.head(kind) != "list":
                what = f"a {checker.head(kind)}" if kind else "this value"
                self.add("for-over", items, f"`for` over {what} is not supported yet "
                                            "(only range(...) or a list)")
        self.expression(items)
        self.block(body)

    def match(self, node, children):
        subject, cases, line = children
        self.where = line
        self.expression(subject)
        kind = self.kind_of(subject)
        for _, pattern, guard, block in cases[1:]:
            self.pattern(pattern, line)
            self.literal_against(pattern, kind, line)
            if guard is not None:
                self.report.add("match-guard", line, "a `match` case with `if` is not supported yet")
                self.expression(guard)
            self.block(block)

    def literal_against(self, pattern, kind, line):
        """`case 1:` on a float (or `case 1.0:` on an int) is a mixed int/float comparison too,
        also inside `Some(...)`, `Ok(...)` and `Err(...)`."""
        if not kind:
            return
        if pattern[0] == LITERAL_PATTERN:
            value = pattern[1]
            literal = None if isinstance(value, bool) else "int" if isinstance(value, int)                 else "float" if isinstance(value, float) else None
            if literal and mixed_numbers(literal, kind):
                self.report.add("mixed-compare", pattern[2], MIXED_COMPARE)
        elif pattern[0] == "p_ctor" and len(pattern) == 4:
            name, inside = checker.split_type(kind)
            where = {"Some": 0, "Ok": 0, "Err": 1}.get(pattern[1])
            if where is not None and name in ("Option", "Result") and len(inside) > where:
                self.literal_against(pattern[3], inside[where], line)

    def pattern(self, pattern, line):
        tag = pattern[0]
        if tag in ("p_wild", "p_name", LITERAL_PATTERN):
            return
        if tag == "p_ctor":
            name, position, *inner = pattern[1:]
            if name not in ("Some", "Ok", "Err"):
                self.report.add("object", position, f"the pattern `{name}(...)` needs classes and "
                                                    "objects, which are not supported yet")
            elif len(inner) != 1 or inner[0][0] not in ("p_name", "p_wild", LITERAL_PATTERN):
                self.report.add("match-pattern", position, f"a pattern inside `{name}(...)` must "
                                "be a name, `_` or a literal in native code")
            return
        what = "a pattern with `|`" if tag == "p_or" else "a list pattern"
        self.report.add("match-pattern", line, f"{what} is not supported yet")

    # --- expressions ---

    def expression(self, node):
        if not (isinstance(node, tuple) and node and isinstance(node[0], str)):
            return
        label, *children = node
        self.where = checker.position(node) or self.where
        self.expression_type(node)

        if label.startswith(("string ", "number", "bignum", "float")) or label in ("const", "noval"):
            return
        if label.startswith("name "):
            self.name(node, label.split()[1])
        elif label.startswith("call "):
            self.call(node, label.split()[1], children)
        elif label == "mcall":
            self.method(node, children)
        elif label in ("in", "not in"):
            self.add("in", node, "`in` / `not in` is not supported yet")
            self.operands(children[:2])
        elif label in ("+", "*") and self.operator_on_containers(node, label, children):
            self.operands(children[:2])
        elif label in checker.BINARY or label in ("and", "or"):
            if label in checker.COMPARE and mixed_numbers(self.kind_of(children[0]),
                                                          self.kind_of(children[1])):
                self.add("mixed-compare", node, MIXED_COMPARE)
            self.operands(children[:2])
        elif label in ("not", "neg"):
            self.expression(children[0])
        elif label == "list":
            self.operands(children)
        elif label == "dict":
            self.report.add_type(("dict", "dicts are not supported yet"), self.where, "")
            for pair in children[1:]:
                self.operands(pair[1:3])
        elif label == "index":
            self.operands(children[:2])
        elif label == "slice":
            self.add("slice", node, "slices (`xs[a:b]`) are not supported yet")
            self.operands(children[:4])
        elif label == "attr":
            self.add("object", node, f"reading the field `{children[1]}` needs classes and "
                                     "objects, which are not supported yet")
            self.expression(children[0])
        elif label == "listcomp":
            self.add("comprehension", node, "list comprehensions are not supported yet")
            self.operands(children[:4])
        elif label == "fstr":
            self.add("fstring", node, "f-strings are not supported yet (for now)")
            for part in children[1:]:
                self.expression(part[1] if part[0] == "fmt" else part)
        else:
            self.add("expression", node, f"`{label.split()[0]}` is not supported yet")

    def operands(self, nodes):
        for part in nodes:
            if isinstance(part, tuple):
                self.expression(part)

    def expression_type(self, node):
        """The type of this expression must be in the subset (an annotated function only)."""
        typed = self.program.typed
        if not self.annotated or not typed.has(node) or checker.exempt(node):
            return
        if id(node) in checker.UNKNOWN_OK or id(node) in checker.NOTHING_OK                 or id(node) == self.on_its_own_line:
            return  # the checker allowed it: a typed let or a call on its own line
        text = typedtree.show_expression(node)
        self.check_type(typed.type_of(node), checker.position(node) or self.where,
                        f"`{text}`")

    def operator_on_containers(self, node, label, children):
        """`+` and `*` on lists, and `*` on a string, are not in the subset. True if reported."""
        kinds = [checker.head(self.kind_of(part) or "") for part in children[:2]]
        if "list" in kinds:
            self.add("list-operator", node, f"`{label}` on lists is not supported yet")
            return True
        if label == "*" and "str" in kinds:
            self.add("str-operator", node, "`*` on a string is not supported yet")
            return True
        return False

    def name(self, node, name):
        if "." in name:  # math.pi
            self.module_use(node, name)
        elif name in self.locals or name in self.program.functions:
            return
        elif name in self.program.from_imports and name not in self.locals:
            self.module_use(node, f"{self.program.from_imports[name]}.{name}")  # from math import pi
        elif name in self.program.python:
            self.add("python", node, f"`{name}` comes from Python (pyimport), which is not "
                                     "supported")
        else:
            self.add("global", node, f"reads the file-level variable `{name}`; variables "
                                     "outside functions are not supported yet")

    def module_use(self, node, name):
        module = name.split(".")[0]
        if module in self.program.python:
            self.add("python", node, f"`{name}` comes from Python (pyimport / import py), "
                                     "which is not supported")
        elif module in self.program.file_modules:
            self.add("other-file", node, f"`{name}` is in another file; only the same "
                                         "program is supported")
        elif module == "math":
            self.add("stdlib-math", node, f"standard library, not yet supported: `{name}` "
                                          "(a good candidate for the compiler later)")
        else:
            self.add("stdlib", node, f"standard library module `{module}` is not supported "
                                     f"(`{name}`)")

    def call(self, node, name, children):
        self.operands(children[1:])
        if "." in name:
            self.module_use(node, name)
        elif name in self.program.functions:
            self.report.calls.append((name, checker.position(node) or self.where))
        elif name in self.program.classes:
            self.add("object", node, f"creating an object (`{name}(...)`) needs classes and "
                                     "objects, which are not supported yet")
        elif name == "round" and len(children) > 2:
            self.add("round-digits", node, "round with digits is not supported yet")
        elif name == "sum":
            # the interpreter adds exactly and checks for overflow only at the end
            # (sum([MAX, 1, -1]) is MAX), which a loop of checked additions cannot copy
            self.add("sum", node, "sum is not supported yet")
        elif (name in ("int", "float") and len(children) == 2
              and self.kind_of(children[1]) == "str"):
            self.add("str-convert", node, f"{name}() of a str is not supported yet (parse_int "
                                          "and string conversions come later)")
        elif name in SAME_PROGRAM_CALLS:
            return
        elif name in OTHER_BUILTINS:
            self.add("builtin", node, f"the built-in `{name}` is not supported yet")
        elif name in self.program.from_imports:
            self.module_use(node, f"{self.program.from_imports[name]}.{name}")
        elif name in self.program.python:
            self.add("python", node, f"`{name}` comes from Python, which is not supported")
        else:
            self.add("unknown-call", node, f"the call `{name}(...)` cannot be resolved here")

    def method(self, node, children):
        target, name, _, *arguments = children
        self.operands([target, *arguments])
        kind = checker.head(self.kind_of(target) or "")
        if kind == "list":
            if name not in LIST_METHODS:
                self.add("list-method", node, f"the list method `{name}` is not supported yet "
                                              "(only append, pop and len)")
        elif kind == "str":
            self.add("str-method", node, f"the str method `{name}` is not supported yet")
        elif kind in ("Option", "Result"):
            self.add("option-method", node, f"the {kind} method `{name}` is not supported yet")
        elif kind == "dict":
            self.report.add_type(("dict", "dicts are not supported yet"), self.where, "")
        elif kind:
            self.add("object", node, f"the method `{name}` of an object needs classes and "
                                     "objects, which are not supported yet")
        elif self.annotated:
            self.add("unknown-type", node, f"the method `{name}` is called on a value of "
                                           "unknown type")


# ----- the whole file -----

def annotated(node):
    params = [kind for _, kind in node[1][1:]]
    return bool(node[4]) and all(params)


def analyse_function(program, node, typed_functions):
    name = node[0].split()[1]
    report = FunctionReport(name, node[3])
    is_annotated = annotated(node)
    if not is_annotated:
        missing = [n for n, kind in node[1][1:] if not kind]
        if missing:
            report.add("not-annotated", node[3], f"not annotated: parameter `{missing[0]}` "
                                                 "has no type")
        else:
            report.add("not-annotated", node[3], "not annotated: it has no `->` return type")
    for parameter, kind in node[1][1:]:
        if kind:
            found = type_problem(kind)
            if found:
                report.add_type(found, node[3], f"parameter `{parameter}`")
    if node[4]:
        found = type_problem(node[4])
        if found:
            report.add_type(found, node[3], "the return type")
    walker = Walker(program, report, local_names(node), is_annotated)
    walker.block(node[2])
    if is_annotated:
        for variable, line, kind, _ in typed_functions[name].variables:
            walker.check_type(kind, line, f"variable `{variable}`")
    return report


def analyse_method(class_name, node):
    report = FunctionReport(f"{class_name}.{node[0].split()[1]}", node[3])
    report.add("object", node[3], f"a method of the class `{class_name}`: classes and objects "
                                  "are not supported yet")
    return report


def analyse(tree, typed):
    """A report for every function and method of a checked program (check() filled `typed`)."""
    program = Program(tree, typed)
    by_name = {function.name: function for function in typed.functions}
    reports = []
    for statement in tree[1:]:
        if statement[0].startswith("fn "):
            reports.append(analyse_function(program, statement, by_name))
        elif statement[0].startswith("class "):
            for member in statement[3][1:]:
                if member[0].startswith("fn "):
                    reports.append(analyse_method(statement[0].split()[1], member))
    spread(reports)
    reports = Reports(reports)
    reports.entry = entry_point(tree, reports)
    return reports


def spread(reports):
    """A function that calls a function that is not compilable is not compilable. Repeat until
    nothing changes (a fixed point). Then say so in each caller, once for each bad function it
    calls. A function that calls itself, or two that call each other, are not bad for that."""
    bad = {report.name for report in reports if report.reasons}
    changed = True
    while changed:
        changed = False
        for report in reports:
            if report.name not in bad and any(callee in bad for callee, _ in report.calls):
                bad.add(report.name)
                changed = True
    for report in reports:
        told = set()
        for callee, line in report.calls:
            if callee in bad and callee != report.name and callee not in told:
                told.add(callee)
                report.reasons.append(Reason("calls", line, f"calls `{callee}`, which is not "
                                                            "compilable"))


# ----- the entry point -----

class Reports(list):
    """The list of FunctionReports of a file, plus `entry`: the result of entry_point."""
    entry = None


def entry_point(tree, reports):
    """Can a compiled program start? It starts at `fn main() -> None:` (no parameters) that is
    compilable. Returns (ok, why not or ""). Top-level statements are never compiled."""
    node = next((s for s in tree[1:] if s[0] == "fn main"), None)
    if node is None:
        return False, "there is no `fn main() -> None:`"
    if node[1][1:]:
        return False, "`main` must take no parameters"
    if node[4] != "None":
        return False, "`main` must be written `-> None`"
    report = next(r for r in reports if r.name == "main")
    if not report.compilable:
        return False, "`main` is not compilable: " + "; ".join(
            f"{reason.message} (line {reason.line})" for reason in report.reasons)
    return True, ""


# ----- showing the result -----

def as_data(reports):
    """The JSON shape: a list of {function, compilable, reasons: [{line, column, message}]}."""
    return [{"function": report.name, "compilable": report.compilable,
             "reasons": [reason.as_dict() for reason in report.reasons]}
            for report in reports]


def as_text(reports):
    """One line per function: a tick, or a cross with the reasons and their lines, then a last
    line saying whether a compiled program could start (`reports.entry`, from entry_point)."""
    lines = []
    for report in reports:
        if report.compilable:
            lines.append(f"✓ {report.name}")
        else:
            reasons = "; ".join(f"{reason.message} (line {reason.line})"
                                for reason in report.reasons)
            lines.append(f"✗ {report.name}: {reasons}")
    good = sum(report.compilable for report in reports)
    lines.append(f"{good} of {len(reports)} functions can be compiled")
    entry = getattr(reports, "entry", None)
    if entry is not None:
        lines.append("entry point: main ✓" if entry[0] else f"entry point: ✗ {entry[1]}")
    return "\n".join(lines)

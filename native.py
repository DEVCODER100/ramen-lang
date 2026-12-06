"""Compile RAMEN to real machine code with LLVM, then run it.

Supported: integers, variables, if, while, for ... in range(...), functions
and print. Anything else is refused with a clear error BEFORE running.

Needs llvmlite:  python -m pip install llvmlite
"""

import ctypes
import operator

import llvmlite.binding as llvm
from llvmlite import ir

from checker import always_returns
from interpreter import BUILTINS, MAX_DEPTH, MAX_RANGE, RamenError
from lexer import lex

INT = ir.IntType(64)  # RAMEN numbers become 64-bit machine integers
BIGGEST = 2 ** 63 - 1
COMPARE = ("==", "!=", "<", ">", "<=", ">=")

# Problems that can only happen while the machine code is running
FAILURES = {
    1: "the number is too big for native mode (64-bit limit)",
    2: "too many calls inside each other",
    3: f"range is too big (limit {MAX_RANGE})",
}


class NativeError(Exception):
    """Something native mode cannot compile."""


def refuse(line, what):
    raise NativeError(f"Line {line}: native compilation does not support {what}")


# The only kinds of token native mode understands (RAMEN grew many more later)
NATIVE_TOKENS = {"INDENT", "DEDENT", "NAME", "NUMBER", "EQUALS", "PLUS", "STAR",
                 "LPAREN", "RPAREN", "COLON", "COMMA", "COMPARE", "ARROW", "IF",
                 "ELIF", "ELSE", "WHILE", "FN", "RETURN", "FOR", "IN", "LET", "MUT",
                 "STRING", "LBRACKET", "RBRACKET", "DOT", "IMPORT"}  # the last 5: refused below

NICE_NAMES = {"MINUS": "subtraction and negative numbers", "SLASH": "division",
              "DSLASH": "division", "PERCENT": "the % operator", "AUGMENT": "'+=' and friends",
              "LBRACE": "dictionaries", "FSTRING": "f-strings", "AND": "'and'",
              "OR": "'or'", "NOT": "'not'", "TRUE": "True and False",
              "FALSE": "True and False", "NONE": "None", "CLASS": "classes",
              "TRY": "try/except", "RAISE": "raise", "BREAK": "break",
              "CONTINUE": "continue", "PASS": "pass", "MATCH": "match",
              "ASSERT": "assert", "PYIMPORT": "pyimport", "FROM": "from-imports"}


NOT_NATIVE = {"MINUS": "subtraction or negative numbers"}


def scan(source):
    """Find unsupported features in the tokens, which all have line numbers."""
    tokens = lex(source)
    for position, (kind, text, line) in enumerate(tokens):
        if kind not in NATIVE_TOKENS:
            refuse(line, NICE_NAMES.get(kind, f"this syntax ({kind.lower()})"))
        if kind == "NUMBER" and "." in text:
            refuse(line, "decimal numbers")
        before = tokens[position - 1][0] if position else None
        after = tokens[position + 1][0] if position + 1 < len(tokens) else None
        if kind in NOT_NATIVE:
            refuse(line, NOT_NATIVE[kind])
        if kind == "STRING":
            refuse(line, "strings")
        if kind == "LBRACKET":
            refuse(line, "lists or indexing")
        if kind in ("IMPORT", "DOT"):
            refuse(line, "imports")
        if kind == "NAME" and text in ("len", "str") and after == "LPAREN":
            refuse(line, f"the built-in {text!r}")
        if kind == "NAME" and text in ("str", "bool", "list") \
                and before in ("COLON", "ARROW"):
            refuse(line, f"the type {text!r}")
        if kind == "NUMBER" and int(text) > BIGGEST:
            refuse(line, "numbers this large")


# ----- information gathered before compiling -----

def calls_in(node):
    """The names of all functions called anywhere inside a node."""
    if not isinstance(node, tuple) or not node:
        return set()
    found = set()
    if isinstance(node[0], str) and node[0].startswith("call "):
        found.add(node[0].split()[1])
    for child in node:
        found |= calls_in(child)
    return found


def declarations(node, found):
    """Which names are created in this code, and are they changeable?"""
    if not isinstance(node, tuple) or not node or not isinstance(node[0], str):
        return found
    words = node[0].split()
    if words[0] in ("let", "letmut", "for") and len(words) == 2:
        found.setdefault(words[1], set()).add(words[0] == "letmut")
    if words[0] != "fn":  # a function's variables are its own
        for child in node[1:]:
            declarations(child, found)
    return found


def has_return(node):
    if not isinstance(node, tuple) or not node:
        return False
    return node[0] == "return" or any(has_return(child) for child in node[1:])


class Compiler:
    def __init__(self, tree):
        self.places = []  # where each possible run-time failure is
        self.module = ir.Module(name="ramen")
        self.module.triple = llvm.get_default_triple()
        self.failed = self.global_number("failed")
        self.depth = self.global_number("depth")
        self.print_function = ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), [INT]), "ramen_print")
        self.fail_function = ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), [INT, INT]), "ramen_fail")

        self.functions = {}  # name -> (llvm function, tree node, gives value?)
        for statement in tree[1:]:
            if statement[0].startswith("fn "):
                self.declare_function(statement)

        self.compile_main(tree)
        for name, (function, node, _) in self.functions.items():
            self.compile_function(function, node)

    def global_number(self, name):
        variable = ir.GlobalVariable(self.module, INT, name)
        variable.initializer = ir.Constant(INT, 0)
        variable.linkage = "internal"
        return variable

    def declare_function(self, node):
        name = node[0].split()[1]
        params, body, line = node[1], node[2], node[3]
        if name in BUILTINS:
            raise NativeError(f"Line {line}: {name!r} is a built-in function")
        if name in self.functions:
            raise NativeError(f"Line {line}: function {name!r} already exists")
        gives_value = has_return(body)
        if gives_value and not always_returns(body):
            refuse(line, f"{name!r} returning a value on only some paths")
        kind = ir.FunctionType(INT, [INT] * (len(params) - 1))
        function = ir.Function(self.module, kind, "fn_" + name)
        self.functions[name] = (function, node, gives_value)

    # ----- one function at a time -----

    def start_function(self, function, body, parameters):
        self.function = function
        self.entry = function.append_basic_block("entry")
        code = function.append_basic_block("code")
        self.builder = ir.IRBuilder(code)

        found = declarations(body, {name: {False} for name in parameters})
        self.mutable = {}
        self.slots = {}  # name -> where the variable lives in memory
        slots = ir.IRBuilder(self.entry)
        for name, kinds in found.items():
            if len(kinds) > 1:
                refuse(self.line, f"{name!r} being both 'let' and 'let mut'")
            self.mutable[name] = True in kinds
            self.slots[name] = slots.alloca(INT, name=name)
        self.entry_end = code

    def finish_function(self):
        if not self.builder.block.is_terminated:
            self.builder.ret(ir.Constant(INT, 0))
        # Close the entry block last, after every variable has been added
        last = ir.IRBuilder(self.entry)
        last.position_at_end(self.entry)
        last.branch(self.entry_end)

    def compile_main(self, tree):
        self.line = 1
        self.in_main = True
        self.defined_functions = set()
        function = ir.Function(self.module, ir.FunctionType(INT, []), "ramen_main")
        self.start_function(function, tree, [])
        self.block(tree, set())
        self.finish_function()

    def compile_function(self, function, node):
        params, body, self.line = node[1], node[2], node[3]
        self.in_main = False
        names = [parameter[0] for parameter in params[1:]]
        self.start_function(function, body, names)
        for name, argument in zip(names, function.args):
            self.builder.store(argument, self.slots[name])
        self.block(body, set(names))
        self.finish_function()

    # ----- errors while running -----

    def stop_if(self, condition, code, line):
        """If 'condition' is true: report the problem and leave."""
        with self.builder.if_then(condition, likely=False):
            # Machine code only passes numbers, so pass an index into 'places'
            self.places.append(line)
            self.builder.call(self.fail_function,
                              [ir.Constant(INT, code),
                               ir.Constant(INT, len(self.places) - 1)])
            self.builder.store(ir.Constant(INT, 1), self.failed)
            self.builder.ret(ir.Constant(INT, 0))

    # ----- expressions -----

    def value(self, node, defined):
        """Instructions that produce an integer."""
        label, *children = node

        if label in ("+", "*"):
            left, right, line = children
            left = self.value(left, defined)
            right = self.value(right, defined)
            checked = (self.builder.sadd_with_overflow if label == "+"
                       else self.builder.smul_with_overflow)
            pair = checked(left, right)
            self.stop_if(self.builder.extract_value(pair, 1), 1, line)
            return self.builder.extract_value(pair, 0)

        if label in COMPARE:
            refuse(children[2], "true/false values outside 'if' and 'while'")

        kind, text = label.split()
        if kind == "number":
            return ir.Constant(INT, int(text))
        if kind == "call":
            line, *arguments = children
            return self.call(text, line, arguments, defined, needs_value=True)

        line = children[0]
        if text not in defined:
            raise NativeError(
                f"Line {line}: variable {text!r} does not exist here (native mode "
                "needs it to be created on every path before it is used)")
        return self.builder.load(self.slots[text])

    def condition(self, node, defined):
        """Instructions that produce true or false."""
        if node[0] in COMPARE:
            left = self.value(node[1], defined)
            right = self.value(node[2], defined)
            return self.builder.icmp_signed(node[0], left, right)
        number = self.value(node, defined)
        return self.builder.icmp_signed("!=", number, ir.Constant(INT, 0))

    def call(self, name, line, arguments, defined, needs_value):
        if name not in self.functions:
            raise NativeError(f"Line {line}: function {name!r} does not exist")
        function, node, gives_value = self.functions[name]
        if len(arguments) != len(function.args):
            raise NativeError(f"Line {line}: {name!r} needs {len(function.args)} "
                              f"argument(s), but got {len(arguments)}")
        if needs_value and not gives_value:
            raise NativeError(f"Line {line}: function {name!r} did not return a value")
        if self.in_main:
            self.require_defined(name, line, set())

        depth = self.builder.load(self.depth)
        limit = ir.Constant(INT, MAX_DEPTH)
        self.stop_if(self.builder.icmp_signed(">=", depth, limit), 2, line)
        values = [self.value(argument, defined) for argument in arguments]

        depth = self.builder.load(self.depth)
        one = ir.Constant(INT, 1)
        self.builder.store(self.builder.add(depth, one), self.depth)
        result = self.builder.call(function, values)
        self.builder.store(depth, self.depth)

        # If something failed inside, leave this function too
        failed = self.builder.load(self.failed)
        with self.builder.if_then(
                self.builder.icmp_signed("!=", failed, ir.Constant(INT, 0)),
                likely=False):
            self.builder.ret(ir.Constant(INT, 0))
        return result

    def require_defined(self, name, line, seen):
        """Top-level code may only call functions written above it."""
        if name in seen or name not in self.functions:
            return
        seen.add(name)
        if name not in self.defined_functions:
            raise NativeError(f"Line {line}: function {name!r} does not exist yet "
                              "(define it above this line)")
        for other in calls_in(self.functions[name][1][2]):
            self.require_defined(other, line, seen)

    # ----- statements -----

    def block(self, block, defined):
        """Compile statements. Returns the names that surely exist after."""
        for statement in block[1:]:
            if self.builder.block.is_terminated:
                break  # nothing after 'return' can run
            defined = self.statement(statement, defined)
        return defined

    def statement(self, statement, defined):
        label, *children = statement
        builder = self.builder

        if label == "print":
            number = self.value(children[0], defined)
            builder.call(self.print_function, [number])
        elif label == "if":
            return self.if_statement(children, defined)
        elif label == "while":
            self.while_loop(children, defined)
        elif label.startswith("for "):
            self.for_loop(label.split()[1], children, defined)
        elif label.startswith("fn "):
            self.defined_functions.add(label.split()[1])
        elif label == "return":
            builder.ret(self.value(children[0], defined))
        elif label == "do call":
            call, line, *arguments = children[0]
            self.call(call.split()[1], line, arguments, defined, needs_value=False)
        else:  # "let NAME", "letmut NAME" or "set NAME"
            keyword, name = label.split()
            value = self.value(children[0], defined)
            if keyword == "set":
                line = children[1]
                if name not in defined:
                    raise NativeError(f"Line {line}: variable {name!r} does not "
                                      "exist (create it with 'let' first)")
                if not self.mutable[name]:
                    raise NativeError(f"Line {line}: cannot change {name!r} "
                                      "(declare it with 'let mut' to allow changes)")
            builder.store(value, self.slots[name])
            return defined | {name}
        return defined

    def if_statement(self, children, defined):
        test = self.condition(children[0], defined)
        then_block = self.function.append_basic_block("then")
        else_block = self.function.append_basic_block("else")
        end = self.function.append_basic_block("endif")
        self.builder.cbranch(test, then_block, else_block)

        results = []  # what exists after each path that carries on
        for start, body in ((then_block, children[1]),
                            (else_block, children[2] if len(children) == 3 else None)):
            self.builder.position_at_end(start)
            after = self.block(body, defined) if body else defined
            if not self.builder.block.is_terminated:
                results.append(after)
                self.builder.branch(end)

        self.builder.position_at_end(end)
        if not results:  # both paths returned
            self.builder.unreachable()
            return defined
        return set.intersection(*results)

    def while_loop(self, children, defined):
        test_block = self.function.append_basic_block("while")
        body_block = self.function.append_basic_block("do")
        end = self.function.append_basic_block("endwhile")
        self.builder.branch(test_block)

        self.builder.position_at_end(test_block)
        self.builder.cbranch(self.condition(children[0], defined), body_block, end)

        self.builder.position_at_end(body_block)
        self.block(children[1], defined)
        if not self.builder.block.is_terminated:
            self.builder.branch(test_block)
        self.builder.position_at_end(end)

    def for_loop(self, name, children, defined):
        items, body, line = children
        if items[0] != "call range" or len(items) not in (3, 4):
            refuse(line, "'for' over anything except range(...)")
        numbers = [self.value(argument, defined) for argument in items[2:]]
        start, stop = numbers if len(numbers) == 2 else (ir.Constant(INT, 0), numbers[0])
        size = self.builder.sub(stop, start)
        limit = ir.Constant(INT, MAX_RANGE)
        self.stop_if(self.builder.icmp_signed(">", size, limit), 3, line)

        # A hidden counter, so each loop keeps its own place
        at_start = ir.IRBuilder(self.entry)
        at_start.position_at_start(self.entry)
        counter = at_start.alloca(INT)
        self.builder.store(start, counter)
        test_block = self.function.append_basic_block("for")
        body_block = self.function.append_basic_block("do")
        end = self.function.append_basic_block("endfor")
        self.builder.branch(test_block)

        self.builder.position_at_end(test_block)
        current = self.builder.load(counter)
        self.builder.cbranch(self.builder.icmp_signed("<", current, stop),
                             body_block, end)

        self.builder.position_at_end(body_block)
        self.builder.store(current, self.slots[name])
        self.builder.store(self.builder.add(current, ir.Constant(INT, 1)), counter)
        self.block(body, defined | {name})
        if not self.builder.block.is_terminated:
            self.builder.branch(test_block)
        self.builder.position_at_end(end)


# ----- turning LLVM code into machine code and running it -----

problems = []  # filled in by the machine code when something goes wrong

PRINT_TYPE = ctypes.CFUNCTYPE(None, ctypes.c_int64)
FAIL_TYPE = ctypes.CFUNCTYPE(None, ctypes.c_int64, ctypes.c_int64)

# These let machine code call back into Python
print_callback = PRINT_TYPE(lambda number: print(number))
fail_callback = FAIL_TYPE(lambda code, place: problems.append((code, place)))


def to_llvm(tree, source):
    """The LLVM code (called IR) for a program, as text."""
    return str(build(tree, source).module)


def refuse_labels(node):
    """Tree shapes that the tokens alone do not give away."""
    if isinstance(node, tuple) and node and isinstance(node[0], str):
        if node[0] == "printn":
            refuse(node[1], "print with several values")
        if node[0] == "noval":
            refuse(0, "a 'return' without a value")
        for child in node[1:]:
            refuse_labels(child)


def build(tree, source):
    scan(source)
    refuse_labels(tree)
    return Compiler(tree)


def run(tree, source):
    """Compile to machine code in memory and run it."""
    compiler = build(tree, source)
    text = str(compiler.module)

    llvm.initialize_native_target()
    llvm.initialize_native_asmprinter()
    machine = llvm.Target.from_default_triple().create_target_machine(opt=2)
    module = llvm.parse_assembly(text)
    module.verify()

    # Let LLVM make the code faster
    options = llvm.create_pipeline_tuning_options(speed_level=2)
    passes = llvm.create_pass_builder(machine, options)
    passes.getModulePassManager().run(module, passes)

    llvm.add_symbol("ramen_print",
                    ctypes.cast(print_callback, ctypes.c_void_p).value)
    llvm.add_symbol("ramen_fail",
                    ctypes.cast(fail_callback, ctypes.c_void_p).value)
    engine = llvm.create_mcjit_compiler(module, machine)
    engine.finalize_object()
    address = engine.get_function_address("ramen_main")

    problems.clear()
    ctypes.CFUNCTYPE(ctypes.c_int64)(address)()
    if problems:
        code, place = problems[0]
        raise RamenError(f"Line {compiler.places[place]}: {FAILURES[code]}")

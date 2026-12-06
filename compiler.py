"""Turn a syntax tree into bytecode: a flat list of simple instructions.

Each instruction is a tuple: (operation, argument, line number).
"""

import sys

from checker import BINARY, DEEP_LETS, STRICT_GETS, RamenTypeError, check
from interpreter import root_name
from lexer import lex
from parser import parse


class Compiler:
    """Holds the code being built and the loops and 'try' blocks we are inside."""

    def __init__(self):
        self.code = []
        self.blocks = []  # entries for loops and try blocks, innermost last

    # ----- helpers -----

    def emit(self, op, arg=None, line=None):
        """Add one instruction and return its position."""
        self.code.append((op, arg, line))
        return len(self.code) - 1

    def here(self):
        return len(self.code)

    def jump_here(self, position):
        """Point an earlier jump at the next instruction."""
        op, arg, line = self.code[position]
        if op == "FOR_NEXT":
            self.code[position] = (op, (arg, self.here()), line)  # keep the names
        else:
            self.code[position] = (op, self.here(), line)

    def sub_code(self, node):
        """Compile an expression into its own little piece of code."""
        inner = Compiler()
        inner.expression(node)
        inner.emit("RETURN")
        return inner.code

    # ----- expressions: leave one value on the stack -----

    def expression(self, node):
        label, *children = node

        if label in BINARY:
            left, right, line = children
            self.expression(left)
            self.expression(right)
            self.emit("BINARY", label, line)
        elif label.startswith("string "):
            self.emit("CONST", children[0])
        elif label == "const":
            self.emit("CONST", children[0])
        elif label == "and" or label == "or":
            self.expression(children[0])
            end = self.emit("JUMP_IF_FALSE_OR_POP" if label == "and"
                            else "JUMP_IF_TRUE_OR_POP")
            self.expression(children[1])
            self.jump_here(end)
        elif label == "not":
            self.expression(children[0])
            self.emit("NOT")
        elif label == "neg":
            self.expression(children[0])
            self.emit("NEG", None, children[1])
        elif label == "list":
            for item in children:
                self.expression(item)
            self.emit("BUILD_LIST", len(children))
        elif label == "dict":
            line, *pairs = children
            for pair in pairs:
                self.expression(pair[1])
                self.expression(pair[2])
            self.emit("BUILD_DICT", len(pairs), line)
        elif label == "index":
            target, index, line = children
            self.expression(target)
            self.expression(index)
            self.emit("INDEX", None, line)
        elif label == "slice":
            target, start, stop, step, line = children
            self.expression(target)
            present = []
            for part in (start, stop, step):
                present.append(part is not None)
                if part is not None:
                    self.expression(part)
            self.emit("SLICE", tuple(present), line)
        elif label == "attr":
            target, name, line = children
            self.expression(target)
            self.emit("ATTR", name, line)
        elif label == "mcall":
            self.method_call(node, needs_value=True)
        elif label == "fstr":
            line, *parts = children
            for part in parts:
                if part[0] == "fmt":
                    self.expression(part[1])
                    self.emit("FORMAT", part[2], part[3])
                elif part[0].startswith("string "):
                    self.emit("CONST", part[1])
                else:
                    self.expression(part)
                    self.emit("FORMAT", None, line)
            self.emit("JOIN", len(parts))
        elif label == "listcomp":
            element, name, items, condition, line = children
            self.expression(items)
            condition_code = self.sub_code(condition) if condition is not None else None
            self.emit("LIST_COMP", (name, self.sub_code(element), condition_code), line)
        elif label == "noval":
            self.emit("CONST", None)
        else:
            kind, text = label.split()
            if kind == "number":
                self.emit("CONST", int(text))
            elif kind == "bignum":
                self.emit("OVERFLOW", None, children[0])
            elif kind == "float":
                self.emit("CONST", float(text))
            elif kind == "call":
                self.call(node, needs_value=True)
            else:
                self.emit("LOAD", text, children[0])

    def call(self, node, needs_value):
        label, line, *arguments = node
        for argument in arguments:
            self.expression(argument)
        self.emit("CALL", (label.split()[1], len(arguments), needs_value), line)

    def method_call(self, node, needs_value):
        _, target, name, line, *arguments = node
        if id(node) in STRICT_GETS:  # d.get(k) in annotated code gives an Option
            name = "try_get"
        self.expression(target)
        for argument in arguments:
            self.expression(argument)
        self.emit("MCALL", (name, len(arguments), root_name(target), needs_value), line)

    # ----- break, continue and return must leave 'try' blocks properly -----

    def leave_try_blocks(self, until):
        """Emit what it takes to jump out of every 'try' above blocks[until]."""
        saved = self.blocks
        for position in range(len(saved) - 1, until, -1):
            entry = saved[position]
            if entry["kind"] != "try":
                continue
            stage = entry["stage"]
            if stage == "body":
                for _ in range(entry["handlers"]):
                    self.emit("POP_TRY")
            elif stage == "handler":
                self.emit("END_HANDLER")
                if entry["final"] is not None:
                    self.emit("POP_TRY")
            if entry["final"] is not None and stage != "final":
                self.blocks = saved[:position]  # the finally code is outside the try
                self.block(entry["final"])
                self.blocks = saved

    def innermost_loop(self):
        for position in range(len(self.blocks) - 1, -1, -1):
            if self.blocks[position]["kind"] == "loop":
                return position
        raise RamenTypeError("'break' and 'continue' only work inside a loop")

    # ----- statements -----

    def block(self, block):
        for statement in block[1:]:
            self.statement(statement)

    def statement(self, statement):
        label, *children = statement

        if label == "print":
            self.expression(children[0])
            self.emit("PRINT")

        elif label == "printn":
            line, *parts = children
            for part in parts:
                self.expression(part)
            self.emit("PRINTN", len(parts), line)

        elif label == "if":
            self.expression(children[0])
            skip_then = self.emit("JUMP_IF_FALSE")
            self.block(children[1])
            if len(children) == 3:  # there is an 'else'
                skip_else = self.emit("JUMP")
                self.jump_here(skip_then)
                self.block(children[2])
                self.jump_here(skip_else)
            else:
                self.jump_here(skip_then)

        elif label == "while":
            start = self.here()
            self.expression(children[0])
            leave = self.emit("JUMP_IF_FALSE")
            entry = {"kind": "loop", "for": False, "start": start, "breaks": []}
            self.blocks.append(entry)
            self.block(children[1])
            self.blocks.pop()
            self.emit("JUMP", start)
            self.jump_here(leave)
            for position in entry["breaks"]:
                self.jump_here(position)

        elif label.startswith("for "):
            items, body, line = children
            self.expression(items)
            self.emit("FOR_START", None, line)
            start = self.emit("FOR_NEXT", label.split()[1], line)
            entry = {"kind": "loop", "for": True, "start": start, "breaks": []}
            self.blocks.append(entry)
            self.block(body)
            self.blocks.pop()
            self.emit("JUMP", start)
            self.jump_here(start)
            for position in entry["breaks"]:
                self.jump_here(position)

        elif label in ("break", "continue"):
            loop = self.innermost_loop()
            entry = self.blocks[loop]
            self.leave_try_blocks(loop)
            if label == "continue":
                self.emit("JUMP", entry["start"])
            else:
                if entry["for"]:
                    self.emit("POP")  # the loop's iterator
                entry["breaks"].append(self.emit("JUMP"))

        elif label == "pass":
            pass

        elif label.startswith("fn "):
            self.emit("MAKE_FUNCTION", self.function(label.split()[1], children),
                      children[2])

        elif label.startswith("class "):
            self.class_definition(label, children)

        elif label == "return":
            self.expression(children[0])
            self.leave_try_blocks(-1)
            self.emit("RETURN", None, children[1])

        elif label == "do call":
            self.call(children[0], needs_value=False)
            self.emit("POP")  # nobody uses the value

        elif label == "do expr":
            self.method_call(children[0], needs_value=False)
            self.emit("POP")

        elif label == "set_item":
            target, index, value, line = children
            self.expression(target)
            self.expression(index)
            self.expression(value)
            self.emit("STORE_ITEM", root_name(target), line)

        elif label == "set_attr":
            target, name, value, line = children
            self.expression(target)
            self.expression(value)
            self.emit("STORE_ATTR", (name, root_name(target)), line)

        elif label == "try":
            self.try_statement(children)

        elif label == "raise":
            value, line = children
            if value is not None:
                self.expression(value)
            self.emit("RAISE", value is not None, line)

        elif label == "assert":
            condition, message, line = children
            self.expression(condition)
            if message is not None:
                self.expression(message)
            self.emit("ASSERT", message is not None, line)

        elif label == "match":
            self.match_statement(children)

        elif label.startswith("use "):
            self.emit("IMPORT", label.split()[1], children[0])

        elif label.startswith("usepy "):
            self.emit("IMPORT_PY", label.split()[1], children[0])

        elif label.startswith("from "):
            self.emit("IMPORT_FROM", (label.split()[1], children[1]), children[0])

        elif label.startswith("pyimport "):
            self.emit("PYIMPORT", (label.split()[1], children[1]), children[0])

        else:  # "let NAME", "letmut NAME" or "set NAME"
            keyword, name = label.split()
            self.expression(children[0])
            line = children[1]
            if keyword == "set":
                self.emit("STORE", name, line)
            else:
                self.emit("DECLARE", (name, keyword == "letmut", children[2],
                                      id(statement) in DEEP_LETS), line)

    def function(self, name, children):
        """(name, parameters, return type, code) of a 'fn' node."""
        params, body, line, return_type = children
        inner = Compiler()
        inner.block(body)
        inner.emit("END")
        return (name, list(params[1:]), return_type, inner.code)

    def class_definition(self, label, children):
        base, line, members = children
        methods, fields = [], []
        for member in members[1:]:
            if member[0].startswith("fn "):
                methods.append(self.function(member[0].split()[1], member[1:]))
            else:
                fields.append((member[0].split()[1], member[3],
                               self.sub_code(member[1])))
        self.emit("MAKE_CLASS", (label.split()[1], base, methods, fields), line)

    def try_statement(self, children):
        body, handler, final, line = children
        entry = {"kind": "try", "stage": "body", "final": final,
                 "handlers": (handler is not None) + (final is not None)}
        outer = self.emit("SETUP_TRY") if final else None
        inner = self.emit("SETUP_TRY") if handler else None
        self.blocks.append(entry)
        self.block(body)
        skip = None
        if handler:
            self.emit("POP_TRY")
            skip = self.emit("JUMP")
            self.jump_here(inner)
            entry["stage"] = "handler"
            self.emit("STORE_ERROR", handler[0], line)
            self.block(handler[1])
            self.emit("END_HANDLER")
            self.jump_here(skip)
        if final:
            self.emit("POP_TRY")
        self.blocks.pop()
        if final:
            self.block(final)
            end = self.emit("JUMP")
            self.jump_here(outer)  # an error got through: run 'finally', then go on
            self.block(final)
            self.emit("RERAISE", None, line)
            self.jump_here(end)

    def match_statement(self, children):
        subject, cases, line = children
        self.expression(subject)
        ends = []
        for _, pattern, guard, block in cases[1:]:
            self.emit("DUP")
            self.emit("MATCH", pattern, line)
            skip = [self.emit("JUMP_IF_FALSE")]
            if guard is not None:
                self.expression(guard)
                skip.append(self.emit("JUMP_IF_FALSE"))
            self.emit("POP")  # the subject
            self.block(block)
            ends.append(self.emit("JUMP"))
            for position in skip:
                self.jump_here(position)
        self.emit("NO_MATCH", None, line)
        for position in ends:
            self.jump_here(position)


def compile_program(tree):
    compiler = Compiler()
    compiler.block(tree)
    compiler.emit("END")
    return compiler.code


def show(code, title="program"):
    """Print bytecode so that a person can read it."""
    print(f"--- {title} ---")
    pieces = []
    for position, (op, arg, line) in enumerate(code):
        if op == "MAKE_FUNCTION":
            pieces.append((f"fn {arg[0]}", arg[3]))
            arg = arg[0]
        elif op == "MAKE_CLASS":
            for method in arg[2]:
                pieces.append((f"fn {arg[0]}.{method[0]}", method[3]))
            arg = arg[0]
        elif op == "LIST_COMP":
            pieces.append(("list comprehension", arg[1]))
            arg = arg[0]
        text = "" if arg is None else repr(arg)
        print(f"{position:4}  {op:14} {text}")
    for name, body in pieces:
        print()
        show(body, name)


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python compiler.py file.rmn")

    try:
        with open(sys.argv[1], encoding="utf-8-sig") as file:
            tree = parse(lex(file.read()))
        check(tree)
    except OSError:
        sys.exit(f"Error: cannot read {sys.argv[1]}")
    except (SyntaxError, RamenTypeError) as error:
        sys.exit(f"Error: {error}")

    show(compile_program(tree))


if __name__ == "__main__":
    main()

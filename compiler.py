"""Turn a syntax tree into bytecode: a flat list of simple instructions.

Each instruction is a tuple: (operation, argument, line number).
"""

import sys

from checker import COMPARE, RamenTypeError, check
from lexer import lex
from parser import parse


def emit(code, op, arg=None, line=None):
    """Add one instruction and return its position."""
    code.append((op, arg, line))
    return len(code) - 1


def jump_here(code, position):
    """Point an earlier jump at the next instruction."""
    op, arg, line = code[position]
    if op == "FOR_NEXT":
        code[position] = (op, (arg, len(code)), line)  # keep the variable name
    else:
        code[position] = (op, len(code), line)


def compile_expression(node, code):
    """Instructions that leave the value of 'node' on top of the stack."""
    label, *children = node

    if label in ("+", "*") or label in COMPARE:
        left, right, line = children
        compile_expression(left, code)
        compile_expression(right, code)
        emit(code, "BINARY", label, line)
    elif label == "list":
        for item in children:
            compile_expression(item, code)
        emit(code, "BUILD_LIST", len(children))
    elif label == "index":
        target, index, line = children
        compile_expression(target, code)
        compile_expression(index, code)
        emit(code, "INDEX", None, line)
    elif label.startswith("string "):
        emit(code, "CONST", children[0])
    else:
        kind, text = label.split()
        if kind == "number":
            emit(code, "CONST", int(text))
        elif kind == "call":
            compile_call(node, code, needs_value=True)
        else:
            op = "LOAD_MEMBER" if "." in text else "LOAD"
            emit(code, op, text, children[0])


def compile_call(node, code, needs_value):
    label, line, *arguments = node
    name = label.split()[1]
    emit(code, "PREPARE_CALL", (name, len(arguments)), line)
    for number, argument in enumerate(arguments):
        compile_expression(argument, code)
        emit(code, "CHECK_ARG", number, line)
    emit(code, "CALL", (len(arguments), needs_value), line)


def compile_block(block, code):
    for statement in block[1:]:
        compile_statement(statement, code)


def compile_statement(statement, code):
    label, *children = statement

    if label == "print":
        compile_expression(children[0], code)
        emit(code, "PRINT")

    elif label == "if":
        compile_expression(children[0], code)
        skip_then = emit(code, "JUMP_IF_FALSE")
        compile_block(children[1], code)
        if len(children) == 3:  # there is an 'else'
            skip_else = emit(code, "JUMP")
            jump_here(code, skip_then)
            compile_block(children[2], code)
            jump_here(code, skip_else)
        else:
            jump_here(code, skip_then)

    elif label == "while":
        start = len(code)
        compile_expression(children[0], code)
        leave = emit(code, "JUMP_IF_FALSE")
        compile_block(children[1], code)
        emit(code, "JUMP", start)
        jump_here(code, leave)

    elif label.startswith("for "):
        items, body, line = children
        compile_expression(items, code)
        emit(code, "FOR_START", None, line)
        start = emit(code, "FOR_NEXT", label.split()[1])
        compile_block(body, code)
        emit(code, "JUMP", start)
        jump_here(code, start)

    elif label.startswith("fn "):
        params, body, line, return_type = children
        body_code = []
        compile_block(body, body_code)
        emit(body_code, "END")
        function = (label.split()[1], params[1:], return_type, body_code)
        emit(code, "MAKE_FUNCTION", function, line)

    elif label == "return":
        compile_expression(children[0], code)
        emit(code, "RETURN", None, children[1])

    elif label == "do call":
        compile_call(children[0], code, needs_value=False)
        emit(code, "POP")  # nobody uses the value

    elif label.startswith("use "):
        emit(code, "IMPORT", label.split()[1], children[0])

    elif label.startswith("usepy "):
        emit(code, "IMPORT_PY", label.split()[1], children[0])

    else:  # "let NAME", "letmut NAME" or "set NAME"
        keyword, name = label.split()
        compile_expression(children[0], code)
        line = children[1]
        if keyword == "set":
            emit(code, "STORE", name, line)
        else:
            emit(code, "DECLARE", (name, keyword == "letmut", children[2]), line)


def compile_program(tree):
    code = []
    compile_block(tree, code)
    emit(code, "END")
    return code


def show(code, title="program"):
    """Print bytecode so that a person can read it."""
    print(f"--- {title} ---")
    functions = []
    for position, (op, arg, line) in enumerate(code):
        if op == "MAKE_FUNCTION":
            functions.append(arg)
            arg = arg[0]
        text = "" if arg is None else repr(arg)
        print(f"{position:4}  {op:14} {text}")
    for name, params, return_type, body in functions:
        print()
        show(body, f"fn {name}")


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

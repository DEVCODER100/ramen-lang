"""A small virtual machine that runs RAMEN bytecode.

It works with a 'stack': a pile of values. Instructions push values onto
the pile and take them off the top.

The rules of the language (what '+' allows, the built-ins, imports) come
from interpreter.py, so both ways of running behave the same.
"""

import interpreter as base
from compiler import compile_program
from interpreter import RamenError

# What PREPARE_CALL leaves on the stack for each sort of function
BUILTIN, PYTHON, RAMEN = "builtin", "python", "ramen"


def prepare_call(name, count, line):
    """Find the function BEFORE its arguments are worked out."""
    if name in base.BUILTINS:
        return (BUILTIN, name)

    home, member = base.current, name
    if "." in name:
        module_name, member, home = base.find_import(name, line)
        if home == "python":
            return (PYTHON, module_name, member)
    if member not in home["functions"]:
        raise RamenError(f"Line {line}: function {name!r} does not exist")

    parameters, return_type, code = home["functions"][member]
    if count != len(parameters):
        raise RamenError(f"Line {line}: {name!r} needs {len(parameters)} "
                         f"argument(s), but got {count}")
    if base.depth >= base.MAX_DEPTH:
        raise RamenError(f"Line {line}: too many calls inside each other "
                         f"(does {name!r} ever stop?)")
    return (RAMEN, name, home, parameters, return_type, code)


def call(target, values, line):
    if target[0] == BUILTIN:
        return base.call_builtin(target[1], values, line)
    if target[0] == PYTHON:
        return base.call_python(target[1], target[2], values, line)

    _, name, home, parameters, return_type, code = target
    local_variables = {}
    for (parameter, wanted), value in zip(parameters, values):
        local_variables[parameter] = (value, False, None)

    def run_body():
        return execute(code, local_variables, return_type)

    previous, base.current = base.current, home
    base.depth += 1
    try:
        if home is previous:
            return run_body()
        return base.inside_file(home["filename"], run_body)
    finally:
        base.current = previous
        base.depth -= 1


def run_module(tree, module):
    """How an imported file is run by the VM."""
    execute(compile_program(tree), module["variables"])


def execute(code, variables, return_type=None):
    """Run instructions one at a time. 'position' says which is next."""
    stack = []
    position = 0

    while True:
        op, arg, line = code[position]
        position += 1

        if op == "LOAD":
            if arg not in variables:
                raise RamenError(f"Line {line}: variable {arg!r} does not exist")
            stack.append(variables[arg][0])

        elif op == "CONST":
            stack.append(arg)

        elif op == "BINARY":
            right = stack.pop()
            left = stack.pop()
            stack.append(base.apply_operator(arg, left, right, line))

        elif op == "STORE":
            value = stack.pop()
            base.change_variable(variables, arg, value, line)

        elif op == "JUMP_IF_FALSE":
            if not stack.pop():
                position = arg

        elif op == "JUMP":
            position = arg

        elif op == "FOR_NEXT":
            name, end = arg
            try:
                variables[name] = (next(stack[-1]), False, None)
            except StopIteration:
                stack.pop()  # the loop is over
                position = end

        elif op == "DECLARE":
            name, mutable, declared = arg
            value = stack.pop()
            base.require(value, declared, line, f"{name!r}")
            variables[name] = (value, mutable, declared)

        elif op == "PRINT":
            print(stack.pop())

        elif op == "PREPARE_CALL":
            name, count = arg
            stack.append(prepare_call(name, count, line))

        elif op == "CHECK_ARG":
            target = stack[-(arg + 2)]  # it sits under the arguments so far
            if target[0] == RAMEN:
                parameter, wanted = target[3][arg]
                base.require(stack[-1], wanted, line, f"{parameter!r}")

        elif op == "CALL":
            count, needs_value = arg
            values = stack[len(stack) - count:]
            del stack[len(stack) - count:]
            target = stack.pop()
            result = call(target, values, line)
            if needs_value and result is None:
                raise RamenError(f"Line {line}: function {target[1]!r} "
                                 "did not return a value")
            stack.append(result)

        elif op == "POP":
            stack.pop()

        elif op == "RETURN":
            value = stack.pop()
            base.require(value, return_type, line, "the returned value")
            return value

        elif op == "END":
            return None

        elif op == "BUILD_LIST":
            items = stack[len(stack) - arg:]
            del stack[len(stack) - arg:]
            stack.append(items)

        elif op == "INDEX":
            index = stack.pop()
            items = stack.pop()
            stack.append(base.get_item(items, index, line))

        elif op == "LOAD_MEMBER":
            stack.append(base.get_member(arg, line))

        elif op == "FOR_START":
            items = stack.pop()
            base.require_loopable(items, line)
            stack.append(iter(items))

        elif op == "MAKE_FUNCTION":
            name, parameters, wanted, body = arg
            base.define_function(name, (parameters, wanted, body), line)

        elif op == "IMPORT":
            base.current["imports"][arg] = base.load_module(arg, line, run_module)

        elif op == "IMPORT_PY":
            base.import_python(arg, line)


def run(tree, path):
    """Compile the program read from 'path', then run it."""
    base.start(path)
    execute(compile_program(tree), base.current["variables"])

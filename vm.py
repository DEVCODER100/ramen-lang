"""A small virtual machine that runs RAMEN bytecode.

It works with a 'stack': a pile of values. Instructions push values onto
the pile and take them off the top.

The rules of the language (what '+' allows, the built-ins, methods, imports,
classes) come from interpreter.py, so both ways of running behave the same.
"""

import operator

import interpreter as base
from compiler import compile_program
from interpreter import BORROWED, RamenError
from values import INT_MAX, INT_MIN, Function

# Whole-number maths is the most common thing a program does: skip the checks.
INT_OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul,
           "<": operator.lt, ">": operator.gt, "<=": operator.le,
           ">=": operator.ge, "==": operator.eq, "!=": operator.ne}


def make_function(name, params, return_type, code):
    """A Function whose body is bytecode."""
    def run(local_variables):
        return execute(code, local_variables, return_type)

    return Function(name, list(params), return_type, base.current, run)


def run_module(tree, module):
    """How an imported file is run by the VM."""
    execute(compile_program(tree), module["variables"])


def make_class(arg, line):
    name, base_name, method_codes, field_codes = arg
    made = [(method[0], make_function(*method)) for method in method_codes]
    fields = [(fname, declared, lambda code=code: execute(code, {}))
              for fname, declared, code in field_codes]
    base.define_class(name, base_name, line, made, fields)


def execute(code, variables, return_type=None):
    """Run instructions one at a time. 'position' says which is next."""
    stack = []
    push = stack.append
    pop = stack.pop
    position = 0
    handlers = []  # (where to jump, stack size) of each open 'try'

    while True:
        try:
            while True:
                op, arg, line = code[position]
                position += 1

                if op == "LOAD":
                    if arg in variables:
                        push(variables[arg][0])
                    else:
                        push(base.lookup_name(arg, variables, line))

                elif op == "CONST":
                    push(arg)

                elif op == "BINARY":
                    right = pop()
                    left = pop()
                    if type(left) is int and type(right) is int and arg in INT_OPS:
                        result = INT_OPS[arg](left, right)  # a bool also fits
                        if INT_MIN <= result <= INT_MAX:
                            push(result)
                        else:
                            base.overflow(line)
                    else:
                        push(base.apply_operator(arg, left, right, line))

                elif op == "STORE":
                    base.change_variable(variables, arg, pop(), line)

                elif op == "JUMP_IF_FALSE":
                    if not pop():
                        position = arg

                elif op == "JUMP":
                    position = arg

                elif op == "FOR_NEXT":
                    names, end = arg
                    try:
                        item = next(stack[-1])
                    except StopIteration:
                        pop()  # the loop is over
                        position = end
                    else:
                        if "," in names:
                            base.bind_loop(variables, names, item, line)
                        else:
                            variables[names] = (item, BORROWED, None)

                elif op == "DECLARE":
                    name, mutable, declared, inside = arg
                    value = pop()
                    base.require(value, declared, line, f"{name!r}")
                    if inside:
                        base.require_inside(value, declared, line, f"{name!r}")
                    value = base.bind_value(name, value, mutable, line)
                    variables[name] = (value, mutable, declared)

                elif op == "CALL":
                    name, count, needs_value = arg
                    values = stack[len(stack) - count:] if count else []
                    if count:
                        del stack[len(stack) - count:]
                    result = base.call_named(name, values, line)
                    if needs_value and result is None:
                        raise RamenError(f"Line {line}: function {name!r} "
                                         "did not return a value")
                    push(result)

                elif op == "MCALL":
                    name, count, root, needs_value = arg
                    values = stack[len(stack) - count:] if count else []
                    if count:
                        del stack[len(stack) - count:]
                    result = base.call_method(pop(), name, values, line,
                                              variables, root)
                    if needs_value and result is None:
                        raise RamenError(f"Line {line}: method {name!r} "
                                         "did not return a value")
                    push(result)

                elif op == "PRINT":
                    print(base.show(pop()))

                elif op == "POP":
                    pop()

                elif op == "RETURN":
                    value = pop()
                    base.require(value, return_type, line, "the returned value")
                    return value

                elif op == "END":
                    return None

                elif op == "BUILD_LIST":
                    items = stack[len(stack) - arg:] if arg else []
                    if arg:
                        del stack[len(stack) - arg:]
                    push(items)

                elif op == "INDEX":
                    index = pop()
                    items = pop()
                    push(base.get_item(items, index, line))

                elif op == "ATTR":
                    push(base.get_attr(pop(), arg, line))

                elif op == "NOT":
                    push(not pop())

                elif op == "JUMP_IF_FALSE_OR_POP":
                    if not stack[-1]:
                        position = arg
                    else:
                        pop()

                elif op == "JUMP_IF_TRUE_OR_POP":
                    if stack[-1]:
                        position = arg
                    else:
                        pop()

                elif op == "OVERFLOW":
                    base.overflow(line)

                elif op == "NEG":
                    push(base.negate(pop(), line))

                elif op == "FOR_START":
                    push(iter(base.iterate(pop(), line)))

                elif op == "STORE_ITEM":
                    value = pop()
                    index = pop()
                    base.set_item(pop(), index, value, line, variables, arg)

                elif op == "STORE_ATTR":
                    value = pop()
                    base.set_attr(pop(), arg[0], value, line, variables, arg[1])

                elif op == "SLICE":
                    parts = [None, None, None]
                    for number in (2, 1, 0):
                        if arg[number]:
                            parts[number] = pop()
                    push(base.get_slice(pop(), *parts, line))

                elif op == "BUILD_DICT":
                    flat = stack[len(stack) - 2 * arg:] if arg else []
                    if arg:
                        del stack[len(stack) - 2 * arg:]
                    push(base.build_dict(list(zip(flat[::2], flat[1::2])), line))

                elif op == "FORMAT":
                    push(base.make_text(pop(), arg, line))

                elif op == "JOIN":
                    parts = stack[len(stack) - arg:]
                    del stack[len(stack) - arg:]
                    push("".join(parts))

                elif op == "PRINTN":
                    parts = stack[len(stack) - arg:] if arg else []
                    if arg:
                        del stack[len(stack) - arg:]
                    print(" ".join(base.show(part) for part in parts))

                elif op == "LIST_COMP":
                    name, element_code, condition_code = arg
                    scope = dict(variables)
                    result = []
                    for item in base.iterate(pop(), line):
                        scope[name] = (item, BORROWED, None)
                        if condition_code is None or execute(condition_code, scope):
                            result.append(execute(element_code, scope))
                    push(result)

                elif op == "MAKE_FUNCTION":
                    base.define_function(arg[0], make_function(*arg), line)

                elif op == "MAKE_CLASS":
                    make_class(arg, line)

                elif op == "SETUP_TRY":
                    handlers.append((arg, len(stack)))

                elif op == "POP_TRY":
                    handlers.pop()

                elif op == "STORE_ERROR":
                    error = pop()
                    if arg:
                        variables[arg] = (base.error_value(error), BORROWED, None)
                    base.handling.append(error)

                elif op == "END_HANDLER":
                    base.handling.pop()

                elif op == "RERAISE":
                    raise pop()

                elif op == "RAISE":
                    if arg:
                        raise base.make_raise(pop(), line)
                    if not base.handling:
                        raise RamenError(f"Line {line}: there is no error "
                                         "to raise again")
                    raise base.handling[-1]

                elif op == "ASSERT":
                    message = pop() if arg else None
                    if not pop():
                        text = "" if message is None else ": " + base.show(message)
                        raise RamenError(f"Line {line}: assertion failed{text}")

                elif op == "DUP":
                    push(stack[-1])

                elif op == "MATCH":
                    bindings = {}
                    matched = base.match_pattern(arg, pop(), bindings, line)
                    if matched:
                        for name, value in bindings.items():
                            variables[name] = (value, BORROWED, None)
                    push(matched)

                elif op == "NO_MATCH":
                    base.no_case_matched(pop(), line)

                elif op == "IMPORT":
                    base.current["imports"][arg] = base.load_module(
                        arg, line, run_module)

                elif op == "IMPORT_PY":
                    base.import_python(arg, line)

                elif op == "IMPORT_FROM":
                    base.import_from(arg[0], arg[1], line, run_module)

                elif op == "PYIMPORT":
                    base.import_python_module(arg[0], arg[1], line)

                else:
                    raise AssertionError(f"the VM does not know the instruction {op}")

        except RamenError as error:
            if not handlers:
                raise
            where, size = handlers.pop()
            del stack[size:]
            push(error)
            position = where


def run(tree, path, args=None):
    """Compile the program read from 'path', then run it."""
    base.start(path, args)
    execute(compile_program(tree), base.current["variables"])

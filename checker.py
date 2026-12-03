"""Check the types in a syntax tree BEFORE the program runs.

A type is "int", "str", "bool" or "list". None means "can't tell yet".
The checker only complains when it is sure something is wrong.
"""

COMPARE = ("==", "!=", "<", ">", "<=", ">=")
BUILTIN_RETURNS = {"len": "int", "range": "list", "str": "str"}


class RamenTypeError(Exception):
    pass


def fail(line, message):
    raise RamenTypeError(f"Line {line}: {message}")


def type_of(node, env, signatures):
    """Work out the type of an expression without running it."""
    label, *children = node

    if label.startswith("string "):
        return "str"

    if label == "list":
        for item in children:
            type_of(item, env, signatures)
        return "list"

    if label in ("+", "*") or label in COMPARE:
        left, right, line = children
        left = type_of(left, env, signatures)
        right = type_of(right, env, signatures)
        return operator_type(label, left, right, line)

    if label == "index":
        target, index, line = children
        target = type_of(target, env, signatures)
        index = type_of(index, env, signatures)
        if target not in (None, "str", "list"):
            fail(line, f"cannot index type {target}")
        if index not in (None, "int"):
            fail(line, f"index must be an int, not {index}")
        return "str" if target == "str" else None

    kind, name = label.split()

    if kind == "number":
        return "int"
    if kind == "name":
        return env.get(name)
    return check_call(name, children[0], children[1:], env, signatures)


def operator_type(label, left, right, line):
    if label in ("==", "!="):
        return "bool"

    known = {left, right} - {None}
    allowed = {"+": {"int", "str", "list"}, "*": {"int"}}.get(label, {"int", "str"})
    if len(known) > 1 or not known <= allowed:
        fail(line, f"cannot use {label!r} between "
                   f"{left or 'unknown'} and {right or 'unknown'}")

    if label == "*":
        return "int"
    if label == "+":
        return known.pop() if known else None
    return "bool"


def check_call(name, line, arguments, env, signatures):
    """Check the arguments of a call and return the type it gives back."""
    types = [type_of(argument, env, signatures) for argument in arguments]

    if name in BUILTIN_RETURNS:
        if name == "len" and len(types) == 1 and types[0] in ("int", "bool"):
            fail(line, f"len needs a string or list, not {types[0]}")
        if name == "range" and any(t not in (None, "int") for t in types):
            fail(line, "range needs ints")
        return BUILTIN_RETURNS[name]

    if name not in signatures:
        return None  # the interpreter reports missing functions

    parameters, return_type = signatures[name]
    if len(types) != len(parameters):
        fail(line, f"{name!r} needs {len(parameters)} argument(s), "
                   f"but got {len(types)}")
    for (parameter, wanted), got in zip(parameters, types):
        if wanted and got and wanted != got:
            fail(line, f"{name!r} needs {parameter!r} to be {wanted}, "
                       f"but got {got}")
    return return_type


def check_block(block, env, signatures, return_type):
    for statement in block[1:]:
        check_statement(statement, env, signatures, return_type)


def merge(env, first, second):
    """After a branch, a name is only certain if both paths agree."""
    for name in first.keys() | second.keys():
        a = first.get(name, second.get(name))
        b = second.get(name, a)
        env[name] = a if a == b else None


def check_statement(statement, env, signatures, return_type):
    label, *children = statement

    if label.startswith(("use ", "usepy ")):
        return  # imported files are checked when they are loaded

    if label == "print":
        type_of(children[0], env, signatures)

    elif label == "do call":
        type_of(children[0], env, signatures)

    elif label == "if":
        condition, *blocks = children
        type_of(condition, env, signatures)
        then_env, else_env = dict(env), dict(env)
        check_block(blocks[0], then_env, signatures, return_type)
        if len(blocks) == 2:
            check_block(blocks[1], else_env, signatures, return_type)
        merge(env, then_env, else_env)

    elif label == "while":
        condition, body = children
        type_of(condition, env, signatures)
        body_env = dict(env)
        check_block(body, body_env, signatures, return_type)
        merge(env, dict(env), body_env)

    elif label.startswith("for "):
        name = label.split()[1]
        items, body, line = children
        items_type = type_of(items, env, signatures)
        if items_type not in (None, "str", "list"):
            fail(line, f"'for' needs a list or string, not {items_type}")
        body_env = dict(env)
        if items_type == "str":
            body_env[name] = "str"
        elif items[0] == "call range":
            body_env[name] = "int"
        else:
            body_env[name] = None
        check_block(body, body_env, signatures, return_type)
        merge(env, dict(env), body_env)

    elif label.startswith("fn "):
        name = label.split()[1]
        parameters, wanted = signatures[name]
        body, line = children[1], children[2]
        # a function only sees its own parameters and variables
        check_block(body, dict(parameters), signatures, wanted)
        if wanted and not always_returns(body):
            fail(line, f"{name!r} promises to return {wanted}, "
                       "but can end without 'return'")

    elif label == "return":
        value, line = children
        got = type_of(value, env, signatures)
        if return_type and got and got != return_type:
            fail(line, f"this function must return {return_type}, not {got}")

    else:  # "let NAME", "letmut NAME" or "set NAME"
        keyword, name = label.split()
        got = type_of(children[0], env, signatures)
        line = children[1]

        if keyword == "set":
            wanted = env.get(name)
            if wanted and got and wanted != got:
                fail(line, f"{name!r} is {wanted}, so it cannot be given {got}")
        else:
            wanted = children[2]  # the written type, or None
            if wanted and got and wanted != got:
                fail(line, f"{name!r} is declared {wanted}, but the value is {got}")
            env[name] = wanted or got


def always_returns(block):
    """Does every path through this block reach a 'return'?"""
    for statement in block[1:]:
        if statement[0] == "return":
            return True
        if statement[0] == "if" and len(statement) == 4:
            if always_returns(statement[2]) and always_returns(statement[3]):
                return True
    return False


def check(tree, env=None, signatures=None):
    """Check a program. The REPL passes in what it already knows."""
    env = {} if env is None else env
    signatures = {} if signatures is None else signatures
    # First collect every function's types, so calls can be checked anywhere
    for statement in tree[1:]:
        if statement[0].startswith("fn "):
            name = statement[0].split()[1]
            parameters = [(p[0], p[1]) for p in statement[1][1:]]
            signatures[name] = (parameters, statement[4])
    check_block(tree, env, signatures, None)

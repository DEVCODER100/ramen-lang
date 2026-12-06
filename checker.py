"""Check the types in a syntax tree BEFORE the program runs.

A type is a word: "int", "float", "str", "bool", "list", "dict", "Option",
"Result", "Error", or the name of a class. None means "can't tell yet".
The checker only complains when it is sure something is wrong.
"""

import methods
from values import NONE

COMPARE = ("==", "!=", "<", ">", "<=", ">=")
BINARY = COMPARE + ("+", "-", "*", "/", "//", "%", "in", "not in")
BASE_TYPES = {"int", "float", "str", "bool", "list", "dict", "Option", "Result",
              "Error", "any"}
NUMBERS = {"int", "float"}

BUILTIN_RETURNS = {"len": "int", "range": "list", "str": "str", "int": "int",
                   "float": "float", "input": "str", "type": "str", "enumerate": "list",
                   "sorted": "list", "Some": "Option", "Ok": "Result", "Err": "Result",
                   "Error": "Error", "parse_int": "Result", "parse_float": "Result",
                   "min": None, "max": None, "sum": None, "abs": None, "round": None}


class RamenTypeError(Exception):
    pass


class ClassInfo:
    """What the checker knows about a class."""

    def __init__(self, name, base):
        self.name = name
        self.base = base  # a class name, or None
        self.fields = {}  # name -> declared type
        self.methods = {}  # name -> (parameters without self, return type)


def head(name):
    """list[int] -> list. (Only the first word is understood for now.)"""
    return name.split("[")[0] if name else name


def fail(line, message):
    raise RamenTypeError(f"Line {line}: {message}")


def ancestors(name, signatures):
    """The class and its parents, nearest first."""
    result = []
    while name in signatures and isinstance(signatures[name], ClassInfo) \
            and name not in result:
        result.append(name)
        name = signatures[name].base
    return result


def find_method(class_name, method, signatures):
    for name in ancestors(class_name, signatures):
        if method in signatures[name].methods:
            return signatures[name].methods[method]
    return None


def known_type(name, signatures):
    return name in BASE_TYPES or isinstance(signatures.get(name), ClassInfo)


def compatible(wanted, got, signatures):
    """Can a value of type 'got' go where 'wanted' is expected?"""
    if not wanted or not got or wanted == got or wanted == "any" or got == "any":
        return True
    if wanted in ancestors(got, signatures):
        return True
    # a class from another file that we cannot see: allow it
    return not (known_type(wanted, signatures) and known_type(got, signatures))


def check_type_name(name, line, signatures):
    if name and not known_type(name, signatures) and not signatures.get("\0imports"):
        fail(line, f"unknown type {name!r} (use int, float, str, bool, list, "
                   "dict, Option, Result or a class name)")


def type_of(node, env, signatures):
    """Work out the type of an expression without running it."""
    label, *children = node

    if label.startswith("string "):
        return "str"

    if label in BINARY:
        left, right, line = children
        left = type_of(left, env, signatures)
        right = type_of(right, env, signatures)
        return operator_type(label, left, right, line)

    if label == "const":
        value = children[0]
        return "Option" if value is NONE else "bool"

    if label == "list":
        for item in children:
            type_of(item, env, signatures)
        return "list"

    if label == "dict":
        for pair in children[1:]:
            type_of(pair[1], env, signatures)
            type_of(pair[2], env, signatures)
        return "dict"

    if label == "fstr":
        for part in children[1:]:
            type_of(part[1] if part[0] == "fmt" else part, env, signatures)
        return "str"

    if label == "listcomp":
        element, name, items, condition, line = children
        items_type = type_of(items, env, signatures)
        if items_type not in (None, "str", "list", "dict"):
            fail(line, f"cannot loop over type {items_type}")
        scope = dict(env)
        scope[name] = "str" if items_type == "str" else (
            "int" if items[0] == "call range" else None)
        if condition is not None:
            type_of(condition, scope, signatures)
        type_of(element, scope, signatures)
        return "list"

    if label in ("and", "or"):
        left = type_of(children[0], env, signatures)
        right = type_of(children[1], env, signatures)
        return left if left == right else None

    if label == "not":
        type_of(children[0], env, signatures)
        return "bool"

    if label == "neg":
        operand = type_of(children[0], env, signatures)
        if operand not in (None, "int", "float"):
            fail(children[1], f"cannot use '-' on {operand}")
        return operand

    if label == "index":
        target, index, line = children
        target = type_of(target, env, signatures)
        index = type_of(index, env, signatures)
        if target not in (None, "str", "list", "dict"):
            fail(line, f"cannot index type {target}")
        if target in ("str", "list") and index not in (None, "int"):
            fail(line, f"index must be an int, not {index}")
        return "str" if target == "str" else None

    if label == "slice":
        target, start, stop, step, line = children
        target = type_of(target, env, signatures)
        for part in (start, stop, step):
            if part is not None and type_of(part, env, signatures) not in (None, "int"):
                fail(line, "a slice needs whole numbers")
        if target not in (None, "str", "list"):
            fail(line, f"cannot slice type {target}")
        return target

    if label == "attr":
        target, name, line = children
        target = type_of(target, env, signatures)
        if target == "Error":
            if name not in ("message", "line", "file"):
                fail(line, f"Error has no field {name!r}")
            return "str" if name == "message" else None
        if target in ("int", "float", "str", "bool", "list", "dict", "Option", "Result"):
            fail(line, f"{target} has no field {name!r}")
        for owner in ancestors(target, signatures):
            if name in signatures[owner].fields:
                return signatures[owner].fields[name]
        return None

    if label == "mcall":
        return check_method_call(node, env, signatures)

    if label == "noval":
        return None

    kind, name = label.split()

    if kind in ("number", "bignum"):
        return "int"
    if kind == "float":
        return "float"
    if kind == "name":
        return env.get(name)
    return check_call(name, children[0], children[1:], env, signatures)


def check_method_call(node, env, signatures, as_value=True):
    _, target_node, name, line, *argument_nodes = node
    target = type_of(target_node, env, signatures)
    if as_value and target == "list" and name == "append":
        fail(line, "'append' is a statement and gives no value (write it on its own line)")
    types = [type_of(argument, env, signatures) for argument in argument_nodes]

    if target in methods.TABLE:
        table = methods.TABLE[target]
        if name not in table:
            fail(line, f"{target} has no method {name!r}")
        _, low, high, returns, _ = table[name]
        if not low <= len(types) <= high:
            wanted = f"{low}" if low == high else f"{low} to {high}"
            fail(line, f"{name} needs {wanted} argument(s), but got {len(types)}")
        return returns

    if target in ("int", "float", "bool", "Error"):
        fail(line, f"{target} has no method {name!r}")

    if isinstance(signatures.get(target), ClassInfo):
        found = find_method(target, name, signatures)
        if found is None and name == "copy" and not argument_nodes:
            return target  # every object has .copy(), unless the class writes its own
        if found is None:
            if signatures.get("\0imports"):
                return None  # it may come from a parent class in another file
            fail(line, f"{target!r} has no method {name!r}")
        parameters, return_type = found
        check_arguments(f"{target}.{name}", parameters, types, line, signatures)
        return return_type
    return None


def check_arguments(name, parameters, types, line, signatures):
    if len(types) != len(parameters):
        fail(line, f"{name!r} needs {len(parameters)} argument(s), "
                   f"but got {len(types)}")
    for (parameter, wanted), got in zip(parameters, types):
        if not compatible(wanted, got, signatures):
            fail(line, f"{name!r} needs {parameter!r} to be {wanted}, but got {got}")


def operator_type(label, left, right, line):
    if label in ("==", "!="):
        return "bool"

    def bad():
        fail(line, f"cannot use {label!r} between {left or 'unknown'} "
                   f"and {right or 'unknown'}")

    if label in ("in", "not in"):
        if right not in (None, "list", "str", "dict"):
            bad()
        return "bool"

    known = {left, right} - {None}
    both = left is not None and right is not None
    kinds = {"list", "str"}

    if label == "+":
        if both:
            if left in NUMBERS and right in NUMBERS:
                return "float" if "float" in known else "int"
            if left == right and left in kinds:
                return left
            bad()
        if known <= NUMBERS:
            return None
        if known <= kinds:
            return known.pop()
        bad()

    if label in ("-", "/", "//", "%"):
        if not known <= NUMBERS:
            bad()
        if label == "/":
            return "float"
        return ("float" if "float" in known else "int") if both else None

    if label == "*":
        if both:
            if left in NUMBERS and right in NUMBERS:
                return "float" if "float" in known else "int"
            if (left in kinds and right == "int") or (right in kinds and left == "int"):
                return left if left in kinds else right
            bad()
        if known <= NUMBERS or known <= kinds:
            return None
        bad()

    # < > <= >=
    if both and not ((left in NUMBERS and right in NUMBERS) or (left == right == "str")):
        bad()
    if known and not (known <= NUMBERS or known == {"str"}):
        bad()
    return "bool"


def check_call(name, line, arguments, env, signatures):
    """Check the arguments of a call and return the type it gives back."""
    types = [type_of(argument, env, signatures) for argument in arguments]

    if name in BUILTIN_RETURNS:
        if name == "len" and len(types) == 1 and types[0] in ("int", "bool", "float"):
            fail(line, f"len needs a string, list or dict, not {types[0]}")
        if name == "range" and any(t not in (None, "int") for t in types):
            fail(line, "range needs ints")
        return BUILTIN_RETURNS[name]

    info = signatures.get(name)
    if isinstance(info, ClassInfo):
        init = find_method(name, "init", signatures)
        check_arguments(name, init[0] if init else [], types, line, signatures)
        return name

    if info is None:
        return None  # the interpreter reports missing functions

    parameters, return_type = info
    check_arguments(name, parameters, types, line, signatures)
    return return_type


FOUND = None  # a list while check_all() runs: mistakes are noted, not raised


def check_block(block, env, signatures, return_type):
    for statement in block[1:]:
        try:
            check_statement(statement, env, signatures, return_type)
        except RamenTypeError as error:
            if FOUND is None:
                raise
            FOUND.append(error)  # one mistake per statement, then carry on


def merge(env, first, second):
    """After a branch, a name is only certain if both paths agree."""
    for name in first.keys() | second.keys():
        a = first.get(name, second.get(name))
        b = second.get(name, a)
        env[name] = a if a == b else None


def pattern_names(pattern):
    """Every name that a pattern creates."""
    tag = pattern[0]
    if tag == "p_name":
        return [pattern[1]]
    if tag in ("p_or", "p_list"):
        return [n for sub in pattern[1:] for n in pattern_names(sub)]
    if tag == "p_ctor":
        return [n for sub in pattern[3:] for n in pattern_names(sub)]
    return []


def pattern_heads(pattern):
    """The words a pattern needs to see: 'Some', 'None', or '_' for anything."""
    tag = pattern[0]
    if tag in ("p_wild", "p_name"):
        return {"_"}
    if tag == "p_lit":
        return {"None"} if pattern[1] is NONE else set()
    if tag == "p_ctor":
        irrefutable = all(pattern_heads(sub) == {"_"} for sub in pattern[3:])
        return {pattern[1]} if irrefutable else set()
    if tag == "p_or":
        return set().union(*(pattern_heads(sub) for sub in pattern[1:]))
    return set()


def covers_everything(cases):
    """Do these cases cover every Option or every Result (or have a catch-all)?"""
    heads = set()
    for _, pattern, guard, _ in cases:
        if guard is None:
            heads |= pattern_heads(pattern)
    return "_" in heads or {"Some", "None"} <= heads or {"Ok", "Err"} <= heads


def check_pattern(pattern, subject, line, signatures):
    tag = pattern[0]
    if tag == "p_ctor":
        name = pattern[1]
        if name in ("Some",) and subject in ("Result", "int", "str", "list", "dict"):
            fail(pattern[2], f"'Some' cannot match a {subject}")
        if name in ("Ok", "Err") and subject in ("Option", "int", "str", "list", "dict"):
            fail(pattern[2], f"{name!r} cannot match an {subject}")
        if name not in ("Some", "Ok", "Err") and not isinstance(
                signatures.get(name), ClassInfo) and not signatures.get("\0imports"):
            fail(pattern[2], f"unknown pattern {name!r}")
        for sub in pattern[3:]:
            check_pattern(sub, None, line, signatures)
    elif tag in ("p_or", "p_list"):
        for sub in pattern[1:]:
            check_pattern(sub, None if tag == "p_list" else subject, line, signatures)
    elif tag == "p_lit" and pattern[1] is NONE and subject in (
            "Result", "int", "str", "list", "dict"):
        fail(pattern[2], f"'None' cannot match a {subject}")


def check_statement(statement, env, signatures, return_type):
    label, *children = statement

    if label.startswith(("use ", "usepy ", "from ", "pyimport ")):
        return  # imported files are checked when they are loaded

    if label == "print":
        type_of(children[0], env, signatures)

    elif label == "printn":
        for part in children[1:]:
            type_of(part, env, signatures)

    elif label == "do call":
        type_of(children[0], env, signatures)

    elif label == "do expr":
        check_method_call(children[0], env, signatures, as_value=False)

    elif label in ("pass", "break", "continue"):
        pass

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
        names = label.split()[1]
        items, body, line = children
        items_type = type_of(items, env, signatures)
        if items_type not in (None, "str", "list", "dict"):
            fail(line, f"'for' needs a list, string or dict, not {items_type}")
        body_env = dict(env)
        if "," in names:
            for name in names.split(","):
                body_env[name] = None
        elif items_type == "str":
            body_env[names] = "str"
        elif items[0] == "call range":
            body_env[names] = "int"
        else:
            body_env[names] = None
        check_block(body, body_env, signatures, return_type)
        merge(env, dict(env), body_env)

    elif label.startswith("fn "):
        name = label.split()[1]
        parameters, wanted = signatures[name]
        body, line = children[1], children[2]
        for parameter, written in parameters:
            check_type_name(written, line, signatures)
        check_type_name(wanted, line, signatures)
        scope = dict(env)  # a function can read file-level variables
        scope.update(parameters)
        check_block(body, scope, signatures, wanted)
        if wanted and not always_returns(body):
            fail(line, f"{name!r} promises to return {wanted}, "
                       "but can end without 'return'")

    elif label.startswith("class "):
        check_class(label.split()[1], children, env, signatures)

    elif label == "return":
        value, line = children
        got = type_of(value, env, signatures)
        if return_type and value[0] != "noval" and not compatible(return_type, got,
                                                                  signatures):
            fail(line, f"this function must return {return_type}, not {got}")

    elif label == "set_item":
        target, index, value, line = children
        kind = type_of(target, env, signatures)
        position = type_of(index, env, signatures)
        type_of(value, env, signatures)
        if kind not in (None, "list", "dict"):
            fail(line, f"cannot change an item of type {kind}")
        if kind == "list" and position not in (None, "int"):
            fail(line, f"index must be an int, not {position}")

    elif label == "set_attr":
        target, name, value, line = children
        kind = type_of(target, env, signatures)
        got = type_of(value, env, signatures)
        for owner in ancestors(kind, signatures):
            wanted = signatures[owner].fields.get(name)
            if wanted and not compatible(wanted, got, signatures):
                fail(line, f"field {name!r} is {wanted}, so it cannot be given {got}")

    elif label == "try":
        body, handler, final, line = children
        try_env, handler_env = dict(env), dict(env)
        check_block(body, try_env, signatures, return_type)
        if handler:
            if handler[0]:
                handler_env[handler[0]] = "Error"
            check_block(handler[1], handler_env, signatures, return_type)
        merge(env, try_env, handler_env)
        if final:
            check_block(final, dict(env), signatures, return_type)

    elif label == "raise":
        if children[0] is not None:
            type_of(children[0], env, signatures)

    elif label == "assert":
        type_of(children[0], env, signatures)
        if children[1] is not None:
            type_of(children[1], env, signatures)

    elif label == "match":
        subject_node, cases, line = children
        subject = type_of(subject_node, env, signatures)
        cases = cases[1:]
        if subject in ("Option", "Result") and not covers_everything(cases):
            need = "Some and None" if subject == "Option" else "Ok and Err"
            fail(line, f"this match on a {subject} must handle {need} "
                       "(or end with 'case _:')")
        result = None
        for _, pattern, guard, block in cases:
            check_pattern(pattern, subject, line, signatures)
            case_env = dict(env)
            for name in pattern_names(pattern):
                case_env[name] = None
            if guard is not None:
                type_of(guard, case_env, signatures)
            check_block(block, case_env, signatures, return_type)
            merge(env, dict(env) if result is None else env, case_env)
            result = True

    else:  # "let NAME", "letmut NAME" or "set NAME"
        keyword, name = label.split()
        got = type_of(children[0], env, signatures)
        line = children[1]

        if keyword == "set":
            wanted = env.get(name)
            if not compatible(wanted, got, signatures):
                fail(line, f"{name!r} is {wanted}, so it cannot be given {got}")
        else:
            wanted = head(children[2])  # the written type, or None
            check_type_name(wanted, line, signatures)
            if not compatible(wanted, got, signatures):
                fail(line, f"{name!r} is declared {wanted}, but the value is {got}")
            env[name] = wanted or got


def check_class(name, children, env, signatures):
    base, line, members = children
    if base and base.split(".")[-1] not in signatures and not signatures.get("\0imports"):
        fail(line, f"the parent class {base!r} does not exist")
    for member in members[1:]:
        if member[0].startswith("fn "):
            method = member[0].split()[1]
            params, body, fn_line, wanted = member[1:]
            wanted = head(wanted)
            parameters = [(p[0], head(p[1])) for p in params[1:]]
            if not parameters or parameters[0][0] != "self":
                fail(fn_line, f"method {method!r} of {name!r} must start with 'self'")
            for _, written in parameters:
                check_type_name(written, fn_line, signatures)
            check_type_name(wanted, fn_line, signatures)
            scope = dict(env)
            scope.update(parameters)
            scope["self"] = name
            check_block(body, scope, signatures, wanted)
            if wanted and not always_returns(body):
                fail(fn_line, f"{method!r} promises to return {wanted}, "
                              "but can end without 'return'")
        else:
            node, field_line, declared = member[1:]
            declared = head(declared)
            check_type_name(declared, field_line, signatures)
            got = type_of(node, env, signatures)
            if not compatible(declared, got, signatures):
                fail(field_line, f"field {member[0].split()[1]!r} is declared "
                                 f"{declared}, but the value is {got}")


def always_returns(block):
    """Does every path through this block reach a 'return' (or a 'raise')?"""
    for statement in block[1:]:
        label = statement[0]
        if label in ("return", "raise"):
            return True
        if label == "if" and len(statement) == 4:
            if always_returns(statement[2]) and always_returns(statement[3]):
                return True
        if label == "match":
            cases = statement[2][1:]
            if covers_everything(cases) and all(always_returns(c[3]) for c in cases):
                return True
        if label == "try":
            body, handler, final, _ = statement[1:]
            if final and always_returns(final):
                return True
            if always_returns(body) and (handler is None or always_returns(handler[1])):
                return True
    return False


def collect(tree, signatures):
    """Gather the types of every function and class first, so that calls can
    be checked anywhere in the file."""
    for statement in tree[1:]:
        label = statement[0]
        if label.startswith(("use ", "from ", "pyimport ")):
            signatures["\0imports"] = True
        if label.startswith("fn "):
            name = label.split()[1]
            parameters = [(p[0], head(p[1])) for p in statement[1][1:]]
            signatures[name] = (parameters, head(statement[4]))
        elif label.startswith("class "):
            name = label.split()[1]
            info = ClassInfo(name, statement[1].split(".")[-1] if statement[1] else None)
            for member in statement[3][1:]:
                if member[0].startswith("fn "):
                    params = [(p[0], head(p[1])) for p in member[1][1:]][1:]  # without self
                    info.methods[member[0].split()[1]] = (params, head(member[4]))
                else:
                    if member[3]:
                        info.fields[member[0].split()[1]] = head(member[3])
            signatures[name] = info


def check_all(tree):
    """Like check(), but return EVERY type error (a list, empty if none)."""
    global FOUND
    FOUND = []
    try:
        check(tree)
        return FOUND
    except RamenTypeError as error:  # the first pass over functions and classes
        return FOUND + [error]
    finally:
        FOUND = None


def check(tree, env=None, signatures=None):
    """Check a program. The REPL passes in what it already knows."""
    env = {} if env is None else env
    signatures = {} if signatures is None else signatures
    collect(tree, signatures)
    check_block(tree, env, signatures, None)

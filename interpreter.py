import operator
import sys

from checker import RamenTypeError, check
from lexer import lex
from parser import parse


# Which Python function does each comparison
COMPARISONS = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
}


class RamenError(Exception):
    """A mistake found while the program is running."""


class ReturnSignal(Exception):
    """Used by 'return' to jump out of a function."""

    def __init__(self, value, line):
        self.value = value
        self.line = line


functions = {}  # name -> ((name, type) parameters, body, return type)
MAX_DEPTH = 100  # how many calls can be inside each other
MAX_RANGE = 1_000_000  # the longest list range() will make
depth = 0


# What RAMEN calls each kind of value
TYPE_NAMES = {int: "int", str: "str", bool: "bool", list: "list"}


def type_name(value):
    return TYPE_NAMES[type(value)]


def apply_operator(label, left, right, line):
    """Do +, * or a comparison, but only between types that make sense."""
    kinds = (type(left), type(right))
    same = type(left) is type(right)

    if label == "+" and same and kinds[0] in (int, str, list):
        return left + right
    if label == "*" and kinds == (int, int):
        return left * right
    if label == "==":
        return same and left == right
    if label == "!=":
        return not (same and left == right)
    if label in ("<", ">", "<=", ">=") and same and kinds[0] in (int, str):
        return COMPARISONS[label](left, right)

    raise RamenError(f"Line {line}: cannot use {label!r} between "
                     f"{type_name(left)} and {type_name(right)}")


def call_builtin(name, values, line):
    """The functions that come with RAMEN: len, range and str."""
    kinds = [type(value) for value in values]

    if name == "len":
        if len(values) == 1 and kinds[0] in (str, list):
            return len(values[0])
        raise RamenError(f"Line {line}: len needs one string or list")

    if name == "range":
        if len(values) in (1, 2) and all(kind is int for kind in kinds):
            numbers = range(*values)
            if numbers.stop - numbers.start > MAX_RANGE:
                raise RamenError(f"Line {line}: range is too big (limit {MAX_RANGE})")
            return list(numbers)
        raise RamenError(f"Line {line}: range needs one or two ints")

    if len(values) == 1:  # str
        return str(values[0])
    raise RamenError(f"Line {line}: str needs one value")


BUILTINS = ("len", "range", "str")


def require(value, wanted, line, what):
    """Make sure a value really has the type that was written."""
    if wanted and type_name(value) != wanted:
        raise RamenError(f"Line {line}: {what} must be {wanted}, "
                         f"but got {type_name(value)}")


# 'variables' maps each name to: (value, can it change?, written type)
def evaluate(node, variables):
    """Work out the value of an expression node."""
    label, *children = node

    if label in ("+", "*") or label in COMPARISONS:
        left, right, line = children
        return apply_operator(label, evaluate(left, variables),
                              evaluate(right, variables), line)

    if label == "list":
        return [evaluate(item, variables) for item in children]

    if label == "index":
        target, index, line = children
        items = evaluate(target, variables)
        position = evaluate(index, variables)
        if type(items) not in (str, list):
            raise RamenError(f"Line {line}: cannot index type {type_name(items)}")
        if type(position) is not int:
            raise RamenError(f"Line {line}: index must be an int")
        if not 0 <= position < len(items):
            raise RamenError(f"Line {line}: index {position} is out of range "
                             f"(length is {len(items)})")
        return items[position]

    if label.startswith("string "):
        return children[0]

    kind, text = label.split()

    if kind == "call":
        line, *arguments = children
        value = call_function(text, line, arguments, variables)
        if value is None:
            raise RamenError(f"Line {line}: function {text!r} did not return a value")
        return value

    if kind == "number":
        return int(text)

    # Otherwise it is a name: look up the variable
    if text not in variables:
        line = children[0]
        raise RamenError(f"Line {line}: variable {text!r} does not exist")
    return variables[text][0]


def call_function(name, line, arguments, variables):
    global depth
    if name in BUILTINS:
        values = [evaluate(argument, variables) for argument in arguments]
        return call_builtin(name, values, line)
    if name not in functions:
        raise RamenError(f"Line {line}: function {name!r} does not exist")
    parameters, body, return_type = functions[name]
    if len(arguments) != len(parameters):
        raise RamenError(f"Line {line}: {name!r} needs {len(parameters)} "
                         f"argument(s), but got {len(arguments)}")
    if depth >= MAX_DEPTH:
        raise RamenError(f"Line {line}: too many calls inside each other "
                         f"(does {name!r} ever stop?)")

    # A brand new dictionary: these are the function's local variables
    local_variables = {}
    for (parameter, wanted), argument in zip(parameters, arguments):
        value = evaluate(argument, variables)
        require(value, wanted, line, f"{parameter!r}")
        local_variables[parameter] = (value, False, None)

    depth += 1
    try:
        run_block(body, local_variables)
    except ReturnSignal as signal:
        require(signal.value, return_type, signal.line, "the returned value")
        return signal.value
    finally:
        depth -= 1
    return None  # the function ended without 'return'


def execute(statement, variables):
    """Carry out one statement."""
    label, *children = statement

    if label == "print":
        print(evaluate(children[0], variables))
    elif label == "if":
        condition, then_block, *else_block = children
        if evaluate(condition, variables):
            run_block(then_block, variables)
        elif else_block:
            run_block(else_block[0], variables)
    elif label.startswith("fn "):
        name = label.split()[1]
        params, body, line, return_type = children
        if name in BUILTINS:
            raise RamenError(f"Line {line}: {name!r} is a built-in function")
        if name in functions:
            raise RamenError(f"Line {line}: function {name!r} already exists")
        functions[name] = (params[1:], body, return_type)
    elif label == "return":
        raise ReturnSignal(evaluate(children[0], variables), children[1])
    elif label == "do call":
        call, line, *arguments = children[0]
        name = call.split()[1]
        call_function(name, line, arguments, variables)
    elif label.startswith("for "):
        name = label.split()[1]
        items_node, body, line = children
        items = evaluate(items_node, variables)
        if type(items) not in (str, list):
            raise RamenError(f"Line {line}: 'for' needs a list or string, "
                             f"not {type_name(items)}")
        for item in items:
            variables[name] = (item, False, None)
            run_block(body, variables)
    elif label == "while":
        condition, body = children
        while evaluate(condition, variables):
            run_block(body, variables)
    else:  # "let NAME", "letmut NAME" or "set NAME"
        keyword, name = label.split()
        value = evaluate(children[0], variables)

        if keyword == "set":
            line = children[1]
            if name not in variables:
                raise RamenError(f"Line {line}: variable {name!r} does not exist "
                                 "(create it with 'let' first)")
            if not variables[name][1]:
                raise RamenError(f"Line {line}: cannot change {name!r} "
                                 "(declare it with 'let mut' to allow changes)")
            declared = variables[name][2]
            require(value, declared, line, f"{name!r}")
            variables[name] = (value, True, declared)
        else:
            line, declared = children[1], children[2]
            require(value, declared, line, f"{name!r}")
            variables[name] = (value, keyword == "letmut", declared)


def run_block(block, variables):
    """Run each statement in a block, from top to bottom."""
    label, *statements = block
    for statement in statements:
        execute(statement, variables)


def run(tree):
    variables = {}  # the global variables
    functions.clear()
    run_block(tree, variables)


def main():
    sys.setrecursionlimit(10000)  # room for MAX_DEPTH RAMEN calls
    if len(sys.argv) != 2:
        sys.exit("Usage: python interpreter.py file.rmn")

    try:
        with open(sys.argv[1], encoding="utf-8-sig") as file:
            code = file.read()
        tree = parse(lex(code))
        check(tree)  # find type mistakes before anything runs
        run(tree)
    except FileNotFoundError:
        sys.exit(f"Error: file not found: {sys.argv[1]}")
    except (SyntaxError, RamenTypeError, RamenError) as error:
        sys.exit(f"Error: {error}")
    except RecursionError:
        sys.exit("Error: the program is nested too deeply")
    except KeyboardInterrupt:  # Ctrl+C stops a loop that never ends
        sys.exit("Stopped.")


if __name__ == "__main__":
    main()

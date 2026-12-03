import operator
import sys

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

    def __init__(self, value):
        self.value = value


functions = {}  # name -> (parameter names, body)
MAX_DEPTH = 100  # how many calls can be inside each other
depth = 0


# 'variables' maps each name to a pair: (value, can it change?)
def evaluate(node, variables):
    """Work out the value of an expression node."""
    label, *children = node

    if label == "+":
        left, right = children
        return evaluate(left, variables) + evaluate(right, variables)

    if label == "*":
        left, right = children
        return evaluate(left, variables) * evaluate(right, variables)

    if label in COMPARISONS:
        left, right = children
        compare = COMPARISONS[label]
        return compare(evaluate(left, variables), evaluate(right, variables))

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
    value, mutable = variables[text]
    return value


def call_function(name, line, arguments, variables):
    global depth
    if name not in functions:
        raise RamenError(f"Line {line}: function {name!r} does not exist")
    parameters, body = functions[name]
    if len(arguments) != len(parameters):
        raise RamenError(f"Line {line}: {name!r} needs {len(parameters)} "
                         f"argument(s), but got {len(arguments)}")
    if depth >= MAX_DEPTH:
        raise RamenError(f"Line {line}: too many calls inside each other "
                         f"(does {name!r} ever stop?)")

    # A brand new dictionary: these are the function's local variables
    local_variables = {}
    for parameter, argument in zip(parameters, arguments):
        local_variables[parameter] = (evaluate(argument, variables), False)

    depth += 1
    try:
        run_block(body, local_variables)
    except ReturnSignal as signal:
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
        params, body, line = children
        if name in functions:
            raise RamenError(f"Line {line}: function {name!r} already exists")
        functions[name] = ([p[0] for p in params[1:]], body)
    elif label == "return":
        raise ReturnSignal(evaluate(children[0], variables))
    elif label == "do call":
        call, line, *arguments = children[0]
        name = call.split()[1]
        call_function(name, line, arguments, variables)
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
            variables[name] = (value, True)
        else:
            variables[name] = (value, keyword == "letmut")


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
        run(parse(lex(code)))
    except FileNotFoundError:
        sys.exit(f"Error: file not found: {sys.argv[1]}")
    except (SyntaxError, RamenError) as error:
        sys.exit(f"Error: {error}")
    except RecursionError:
        sys.exit("Error: the program is nested too deeply")
    except KeyboardInterrupt:  # Ctrl+C stops a loop that never ends
        sys.exit("Stopped.")


if __name__ == "__main__":
    main()

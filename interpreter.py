import operator
import os
import sys

from checker import RamenTypeError, check
from lexer import lex
from parser import parse
from pymodules import ALLOWED, is_ramen_value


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




def new_module(folder):
    """Everything that belongs to one .rmn file."""
    return {
        "folder": folder,  # where its imports are looked for
        "variables": {},
        "functions": {},  # name -> ((name, type) parameters, body, return type)
        "imports": {},  # name -> a module, or "python"
    }


current = new_module(".")  # the file whose code is running now
loaded = {}  # path -> module, so each file runs only once
loading = set()  # paths being loaded right now (to catch circles)
MAX_DEPTH = 100  # how many calls can be inside each other
MAX_RANGE = 1_000_000  # the longest list range() will make
MAX_LENGTH = 10_000_000  # the longest string or list '+' will make
depth = 0


# What RAMEN calls each kind of value
TYPE_NAMES = {int: "int", str: "str", bool: "bool", list: "list"}


def type_name(value):
    return TYPE_NAMES[type(value)]


def equal(left, right):
    """Equal only if the types match too, also for items inside lists."""
    if type(left) is not type(right):
        return False
    if type(left) is list:
        return len(left) == len(right) and all(map(equal, left, right))
    return left == right


def apply_operator(label, left, right, line):
    """Do +, * or a comparison, but only between types that make sense."""
    kinds = (type(left), type(right))
    same = type(left) is type(right)

    if label == "+" and same and kinds[0] in (int, str, list):
        if kinds[0] is not int and len(left) + len(right) > MAX_LENGTH:
            raise RamenError(f"Line {line}: the result is too big "
                             f"(limit {MAX_LENGTH} items)")
        return left + right
    if label == "*" and kinds == (int, int):
        return left * right
    if label == "==":
        return equal(left, right)
    if label == "!=":
        return not equal(left, right)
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


def inside_file(filename, action):
    """Do something in an imported file, naming that file in any error."""
    try:
        return action()
    except (SyntaxError, RamenTypeError, RamenError) as error:
        start, _, message = str(error).partition(": ")
        if message.startswith("in "):
            raise  # already names the file where it happened
        raise type(error)(f"{start}: in {filename}: {message}") from None


def load_module(name, line, runner=None):
    """Run name.rmn (from the same folder) and return what it defines.
    'runner' says how to run it; the VM passes its own."""
    global current
    filename = name + ".rmn"
    path = os.path.abspath(os.path.join(current["folder"], filename))
    if path in loaded:
        return loaded[path]
    if path in loading:
        raise RamenError(f"Line {line}: files import each other in a circle "
                         f"(at {filename})")
    try:
        with open(path, encoding="utf-8-sig") as file:
            code = file.read()
    except (OSError, UnicodeDecodeError):
        raise RamenError(f"Line {line}: cannot find or read {filename!r}") from None

    def load():
        tree = parse(lex(code))
        check(tree)
        if runner:
            runner(tree, module)
        else:
            run_block(tree, module["variables"])

    module = new_module(os.path.dirname(path))
    previous, current = current, module
    loading.add(path)
    try:
        inside_file(filename, load)
    finally:
        current = previous
        loading.discard(path)
    module["filename"] = filename
    loaded[path] = module
    return module


def find_import(name, line):
    """Split 'math.gcd' and find what was imported as 'math'."""
    module_name, member = name.split(".")
    if module_name not in current["imports"]:
        raise RamenError(f"Line {line}: {module_name!r} is not imported")
    return module_name, member, current["imports"][module_name]


def get_member(name, line):
    """The value of 'module.name'."""
    module_name, member, module = find_import(name, line)
    if module == "python" or member not in module["variables"]:
        raise RamenError(f"Line {line}: {module_name!r} has no value {member!r}")
    return module["variables"][member][0]


def get_item(items, position, line):
    if type(items) not in (str, list):
        raise RamenError(f"Line {line}: cannot index type {type_name(items)}")
    if type(position) is not int:
        raise RamenError(f"Line {line}: index must be an int")
    if not 0 <= position < len(items):
        raise RamenError(f"Line {line}: index {position} is out of range "
                         f"(length is {len(items)})")
    return items[position]


def require_loopable(items, line):
    if type(items) not in (str, list):
        raise RamenError(f"Line {line}: 'for' needs a list or string, "
                         f"not {type_name(items)}")


def define_function(name, details, line):
    if name in BUILTINS:
        raise RamenError(f"Line {line}: {name!r} is a built-in function")
    if name in current["functions"]:
        raise RamenError(f"Line {line}: function {name!r} already exists")
    current["functions"][name] = details


def import_python(name, line):
    if name not in ALLOWED:
        raise RamenError(f"Line {line}: Python module {name!r} is not "
                         "in the allowed list")
    current["imports"][name] = "python"


def change_variable(variables, name, value, line):
    """What 'name = value' does."""
    if name not in variables:
        raise RamenError(f"Line {line}: variable {name!r} does not exist "
                         "(create it with 'let' first)")
    if not variables[name][1]:
        raise RamenError(f"Line {line}: cannot change {name!r} "
                         "(declare it with 'let mut' to allow changes)")
    declared = variables[name][2]
    require(value, declared, line, f"{name!r}")
    variables[name] = (value, True, declared)


def call_python(module_name, member, values, line):
    name = f"{module_name}.{member}"
    if member not in ALLOWED[module_name]:
        raise RamenError(f"Line {line}: {name!r} is not in the allowed list")
    function, wanted = ALLOWED[module_name][member]
    if len(values) != len(wanted):
        raise RamenError(f"Line {line}: {name!r} needs {len(wanted)} "
                         f"argument(s), but got {len(values)}")
    if any(type(value) not in types for value, types in zip(values, wanted)):
        raise RamenError(f"Line {line}: {name!r} got the wrong type of value")
    try:
        result = function(*values)
        usable = is_ramen_value(result)
    except (ValueError, OverflowError, RecursionError) as error:
        raise RamenError(f"Line {line}: {name} failed: {error}") from None
    if not usable:
        raise RamenError(f"Line {line}: {name} returned something RAMEN "
                         "cannot hold (a decimal, null or object)")
    return result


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
        return get_item(items, evaluate(index, variables), line)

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
    if "." in text:
        return get_member(text, children[0])
    if text not in variables:
        line = children[0]
        raise RamenError(f"Line {line}: variable {text!r} does not exist")
    return variables[text][0]


def call_function(name, line, arguments, variables):
    global current, depth
    if name in BUILTINS:
        values = [evaluate(argument, variables) for argument in arguments]
        return call_builtin(name, values, line)

    home, member = current, name  # the file that owns the function
    if "." in name:
        module_name, member, home = find_import(name, line)
        if home == "python":
            values = [evaluate(argument, variables) for argument in arguments]
            return call_python(module_name, member, values, line)
    if member not in home["functions"]:
        raise RamenError(f"Line {line}: function {name!r} does not exist")
    parameters, body, return_type = home["functions"][member]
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

    def run_body():
        try:
            run_block(body, local_variables)
        except ReturnSignal as signal:
            require(signal.value, return_type, signal.line, "the returned value")
            return signal.value
        return None  # the function ended without 'return'

    previous, current = current, home  # the body sees its own file's names
    depth += 1
    try:
        if home is previous:
            return run_body()
        return inside_file(home["filename"], run_body)
    finally:
        current = previous
        depth -= 1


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
    elif label.startswith("use "):
        name = label.split()[1]
        current["imports"][name] = load_module(name, children[0])
    elif label.startswith("usepy "):
        import_python(label.split()[1], children[0])
    elif label.startswith("fn "):
        name = label.split()[1]
        params, body, line, return_type = children
        define_function(name, (params[1:], body, return_type), line)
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
        require_loopable(items, line)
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
            change_variable(variables, name, value, children[1])
        else:
            line, declared = children[1], children[2]
            require(value, declared, line, f"{name!r}")
            variables[name] = (value, keyword == "letmut", declared)


def run_block(block, variables):
    """Run each statement in a block, from top to bottom."""
    label, *statements = block
    for statement in statements:
        execute(statement, variables)


def start(path):
    """Forget any earlier run and get ready to run the file at 'path'."""
    global current, depth
    current = new_module(os.path.dirname(os.path.abspath(path)))
    depth = 0
    loaded.clear()
    loading.clear()
    loading.add(os.path.abspath(path))


def run(tree, path):
    """Run the program that was read from 'path'."""
    start(path)
    run_block(tree, current["variables"])


def main():
    sys.setrecursionlimit(10000)  # room for MAX_DEPTH RAMEN calls
    if len(sys.argv) != 2:
        sys.exit("Usage: python interpreter.py file.rmn")

    try:
        with open(sys.argv[1], encoding="utf-8-sig") as file:
            code = file.read()
        tree = parse(lex(code))
        check(tree)  # find type mistakes before anything runs
        run(tree, sys.argv[1])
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

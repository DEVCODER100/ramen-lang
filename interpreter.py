"""The tree-walking interpreter, and the rules of the language that the
bytecode VM (vm.py) shares with it.

A program is a tree of tuples. 'evaluate' finds the value of an expression
node and 'execute' carries out a statement node. Whatever must behave the
same in the VM (operators, methods, calls, imports, classes, errors) is a
plain function in this file that both of them call.
"""

import os
import re
import sys

import methods
import pyffi
import stdlib
import values as v
import runtime_types
from checker import DEEP_LETS, STRICT_GETS, RamenTypeError, check
from lexer import lex
from parser import parse
from pymodules import ALLOWED, is_ramen_value
from values import (INT_MAX, INT_MIN, NONE, ClassDef, Err, ErrorValue, Function, Instance, Ok,
                    PyObject, Some, base_type, equal, freeze, has_type, is_frozen, show,
                    thaw, type_name)

COMPARISONS = ("==", "!=", "<", ">", "<=", ">=")
BINARY = COMPARISONS + ("+", "-", "*", "/", "//", "%", "in", "not in")

# How a variable may be changed. A variable is (value, flag, written type).
FIXED = False  # 'let': cannot be given a new value
MUTABLE = True  # 'let mut'
BORROWED = "borrowed"  # a parameter or loop variable: its contents may change

RAMEN_HOME = os.path.dirname(os.path.abspath(__file__))
MAX_DEPTH = 100  # how many calls can be inside each other
# Python's own limit, with room for MAX_DEPTH RAMEN calls. Before Python 3.11 each Python call
# also uses the C stack, which runs out (a crash) before 10000: 8000 still crashes on 3.10.
RECURSION_LIMIT = 10000 if sys.version_info >= (3, 11) else 4000
MAX_RANGE = 1_000_000  # the longest list range() will make
MAX_LENGTH = 10_000_000  # the longest string or list '+' will make

BUILTINS = ("len", "range", "str", "int", "float", "input", "type", "min", "max",
            "sum", "abs", "round", "enumerate", "sorted", "Some", "Ok", "Err",
            "Error", "parse_int", "parse_float")


class RamenError(Exception):
    """A mistake found while the program is running (or a 'raise')."""

    def __init__(self, message=""):
        super().__init__(message)
        self.value = None  # the ErrorValue given to 'except e'
        self.path = None  # the file where it happened
        self.frames = []  # (file, line, function) of each call it passed through
        self.innermost = None  # the function it happened in


class ReturnSignal(Exception):
    """Used by 'return' to jump out of a function."""

    def __init__(self, value, line):
        self.value = value
        self.line = line


class BreakSignal(Exception):
    pass


class ContinueSignal(Exception):
    pass


def new_module(folder, path=None):
    """Everything that belongs to one .rmn file."""
    return {
        "folder": folder,  # where its imports are looked for
        "path": path,
        "filename": os.path.basename(path) if path else "<repl>",
        "variables": {},
        "functions": {},  # name -> Function
        "classes": {},  # name -> ClassDef
        "aliases": {},  # from-imports: name -> (module, real name)
        "imports": {},  # name -> a module, or "python"
    }


current = new_module(".")  # the file whose code is running now
loaded = {}  # path -> module, so each file runs only once
loading = set()  # paths being loaded right now (to catch circles)
call_stack = []  # names of the functions being run, for stack traces
in_strict = False  # is the code running right now inside an annotated function?
handling = []  # errors being handled by an 'except' (for a bare 'raise')
entry_folder = "."
depth = 0


# ----- values -----

def show_object(obj):
    method = obj.cls.find_method("to_str")
    if method:
        text = invoke(method, [obj], 0)
        if type(text) is not str:
            raise RamenError(f"to_str of {obj.cls.name} must return a str")
        return text
    fields = ", ".join(f"{k}={show(x, True)}" for k, x in obj.fields.items())
    return f"{obj.cls.name}({fields})"


v.SHOW_OBJECT = show_object


def range_length(*args):
    """How many numbers range(*args) has (step not 0). Counted with plain int maths, because
    Python's len(range(...)) fails above 2^63 - 1 numbers (bug H1)."""
    start, stop, step = (0, args[0], 1) if len(args) == 1 else (*args, 1)[:3]
    if step > 0:
        return max(0, (stop - start + step - 1) // step)
    return max(0, (start - stop - step - 1) // -step)


def is_number(value):
    return type(value) in (int, float)


def overflow(line):
    raise RamenError(f"Line {line}: integer overflow (ints are 64-bit: "
                     f"{INT_MIN} to {INT_MAX})")


def fit(value, line):
    """An int result must fit in 64 bits. Anything else passes through."""
    if type(value) is int and not INT_MIN <= value <= INT_MAX:
        overflow(line)
    return value


def apply_operator(label, left, right, line):
    """Do an operator, but only between types that make sense."""
    kinds = (base_type(left), base_type(right))
    numbers = kinds[0] in (int, float) and kinds[1] in (int, float)

    if label == "==":
        return equal(left, right)
    if label == "!=":
        return not equal(left, right)
    if label == "+":
        if numbers:
            return fit(left + right, line)
        if kinds[0] is kinds[1] and kinds[0] in (str, list):
            if len(left) + len(right) > MAX_LENGTH:
                raise RamenError(f"Line {line}: the result is too big "
                                 f"(limit {MAX_LENGTH} items)")
            return left + right
    elif label == "-":
        if numbers:
            return fit(left - right, line)
    elif label == "*":
        if numbers:
            return fit(left * right, line)
        if (kinds[0] in (str, list) and kinds[1] is int) or \
                (kinds[1] in (str, list) and kinds[0] is int):
            sequence, count = (left, right) if kinds[1] is int else (right, left)
            if len(sequence) * max(count, 0) > MAX_LENGTH:
                raise RamenError(f"Line {line}: the result is too big "
                                 f"(limit {MAX_LENGTH} items)")
            return left * right
    elif label in ("/", "//", "%"):
        if numbers:
            if right == 0:
                raise RamenError(f"Line {line}: division by zero")
            if label == "/":
                return left / right
            return fit(left // right if label == "//" else left % right, line)
    elif label in ("<", ">", "<=", ">="):
        if numbers or (kinds[0] is kinds[1] and kinds[0] is str):
            return {"<": left < right, ">": left > right,
                    "<=": left <= right, ">=": left >= right}[label]
    elif label in ("in", "not in"):
        found = contains(right, left, line)
        return found if label == "in" else not found

    raise RamenError(f"Line {line}: cannot use {label!r} between "
                     f"{type_name(left)} and {type_name(right)}")


def contains(container, item, line):
    kind = base_type(container)
    if kind is list:
        return any(equal(entry, item) for entry in container)
    if kind is str and type(item) is str:
        return item in container
    if kind is dict:
        return methods.hashable(item) and item in container
    raise RamenError(f"Line {line}: cannot use 'in' between "
                     f"{type_name(item)} and {type_name(container)}")


def negate(value, line):
    if not is_number(value):
        raise RamenError(f"Line {line}: cannot use '-' on {type_name(value)}")
    return fit(-value, line)


def make_text(value, spec, line):
    """One {part} of an f-string."""
    if spec is None:
        return show(value)
    try:
        return format(value if is_number(value) or type(value) is str
                      else show(value), spec)
    except ValueError:
        raise RamenError(f"Line {line}: the format {spec!r} does not "
                         f"fit {type_name(value)}") from None


def build_dict(pairs, line):
    table = {}
    for key, value in pairs:
        if not methods.hashable(key):
            raise RamenError(f"Line {line}: a dict key must be an int, float, "
                             f"str or bool, not {type_name(key)}")
        table[key] = value
    return table


# ----- items, slices and fields -----

def get_item(items, position, line):
    kind = base_type(items)
    if kind is dict:
        if not methods.hashable(position):
            raise RamenError(f"Line {line}: a dict key must be an int, float, "
                             f"str or bool, not {type_name(position)}")
        if position not in items:
            raise RamenError(f"Line {line}: the key {show(position, True)} "
                             "is not in the dict")
        return items[position]
    if kind is PyObject:
        return call_python_bridge(line, pyffi.get_item, items, position)
    if kind not in (str, list):
        raise RamenError(f"Line {line}: cannot index type {type_name(items)}")
    if type(position) is not int:
        raise RamenError(f"Line {line}: index must be an int")
    if not -len(items) <= position < len(items):
        raise RamenError(f"Line {line}: index {position} is out of range "
                         f"(length is {len(items)})")
    return items[position]


def get_slice(items, start, stop, step, line):
    if base_type(items) not in (str, list):
        raise RamenError(f"Line {line}: cannot slice type {type_name(items)}")
    for part in (start, stop, step):
        if part is not None and type(part) is not int:
            raise RamenError(f"Line {line}: a slice needs whole numbers")
    if step == 0:
        raise RamenError(f"Line {line}: a slice step cannot be 0")
    return items[start:stop:step]


def root_name(node):
    """The variable at the start of 'a.b[0].c', or None."""
    label = node[0]
    if label.startswith("name ") and "." not in label:
        return label.split()[1]
    if label in ("attr", "index", "slice"):
        return root_name(node[1])
    return None


def lookup_flag(variables, name):
    if name in variables:
        return variables[name][1]
    entry = current["variables"].get(name)
    return entry[1] if entry else BORROWED


def check_changeable(target, variables, root, line):
    """Refuse to change a frozen value, or the inside of a 'let' variable."""
    if is_frozen(target):
        who = f"{root!r}" if root else "a value"
        raise RamenError(f"Line {line}: cannot change {who}: the value is frozen "
                         "(it was made with 'let'; change a .copy() or use 'let mut')")
    check_mutable(variables, root, line)


def bind_value(name, value, mutable, line):
    """What 'let' and 'let mut' keep: 'let' freezes a copy; 'let mut' needs a changeable value."""
    if not mutable:
        return freeze(value)
    if is_frozen(value):
        raise RamenError(f"Line {line}: cannot make {name!r} with 'let mut': the value "
                         "is frozen (use .copy() to get a changeable copy)")
    return value


def check_mutable(variables, root, line):
    """Changing the inside of a 'let' variable is refused."""
    if root and lookup_flag(variables, root) is FIXED:
        raise RamenError(f"Line {line}: cannot change {root!r} "
                         "(declare it with 'let mut' to allow changes)")


def set_item(target, position, value, line, variables, root):
    check_changeable(target, variables, root, line)
    kind = base_type(target)
    if kind is list:
        if type(position) is not int:
            raise RamenError(f"Line {line}: index must be an int")
        if not -len(target) <= position < len(target):
            raise RamenError(f"Line {line}: index {position} is out of range "
                             f"(length is {len(target)})")
        target[position] = value
    elif kind is dict:
        if not methods.hashable(position):
            raise RamenError(f"Line {line}: a dict key must be an int, float, "
                             f"str or bool, not {type_name(position)}")
        target[position] = value
    elif kind is PyObject:
        call_python_bridge(line, pyffi.set_item, target, position, value)
    else:
        raise RamenError(f"Line {line}: cannot change an item of "
                         f"type {type_name(target)}")


def get_attr(target, name, line):
    kind = type(target)
    if kind is Instance:
        if name in target.fields:
            return target.fields[name]
        raise RamenError(f"Line {line}: {target.cls.name!r} has no field {name!r}")
    if kind is ErrorValue and name in ("message", "line", "file"):
        value = getattr(target, name)
        return NONE if value is None else value
    if kind is PyObject:
        return call_python_bridge(line, pyffi.get_attr, target, name)
    raise RamenError(f"Line {line}: {type_name(target)} has no field {name!r}")


def field_type(cls, name):
    while cls:
        for field, declared, _ in cls.fields:
            if field == name:
                return declared
        cls = cls.base
    return None


def set_attr(target, name, value, line, variables, root):
    check_changeable(target, variables, root, line)
    if type(target) is Instance:
        declared = field_type(target.cls, name)
        require(value, declared, line, f"field {name!r}")
        target.fields[name] = value
    elif type(target) is PyObject:
        call_python_bridge(line, pyffi.set_attr, target, name, value)
    else:
        raise RamenError(f"Line {line}: cannot set a field on {type_name(target)}")


def call_python_bridge(line, function, *arguments):
    try:
        return function(*arguments)
    except pyffi.BridgeError as error:
        raise RamenError(f"Line {line}: {error}") from None


def iterate(items, line):
    """What a 'for' loop goes over."""
    kind = base_type(items)
    if kind in (str, list):
        return list(items) if kind is list else items
    if kind is dict:
        return list(items)
    if kind is PyObject:
        return call_python_bridge(line, pyffi.iterate, items)
    raise RamenError(f"Line {line}: 'for' needs a list, string or dict, "
                     f"not {type_name(items)}")


def bind_loop(variables, names, item, line):
    """Give the loop variable(s) their value. 'k,v' unpacks a pair."""
    if "," not in names:
        variables[names] = (item, BORROWED, None)
        return
    parts = names.split(",")
    if base_type(item) is not list or len(item) != len(parts):
        raise RamenError(f"Line {line}: cannot split {show(item, True)} "
                         f"into {len(parts)} names")
    for part, piece in zip(parts, item):
        variables[part] = (piece, BORROWED, None)


# ----- built-in functions and methods -----

def call_builtin(name, args, line):
    """The functions that come with RAMEN."""
    return run_builtin(name, args, line)


def run_builtin(name, args, line):
    kinds = [base_type(value) for value in args]
    count = len(args)

    def need(low, high, what):
        if not low <= count <= high:
            raise RamenError(f"Line {line}: {name} needs {what}")

    if name == "len":
        need(1, 1, "one string, list or dict")
        if kinds[0] in (str, list, dict):
            return len(args[0])
        if kinds[0] is PyObject:
            return call_python_bridge(line, pyffi.length, args[0])
        raise RamenError(f"Line {line}: len needs one string, list or dict")

    if name == "range":
        if 1 <= count <= 3 and all(kind is int for kind in kinds):
            if count == 3 and args[2] == 0:
                raise RamenError(f"Line {line}: range step cannot be 0")
            numbers = range(*args)
            if range_length(*args) > MAX_RANGE:
                raise RamenError(f"Line {line}: range is too big (limit {MAX_RANGE})")
            return list(numbers)
        raise RamenError(f"Line {line}: range needs one to three ints")

    if name == "str":
        need(1, 1, "one value")
        return show(args[0])

    if name == "int":
        need(1, 1, "one value")
        value = args[0]
        if kinds[0] is str:
            try:
                return fit(int(value.strip()), line)
            except ValueError:
                if value.strip().lstrip("+-").isdigit():  # too many digits
                    overflow(line)
                raise RamenError(f"Line {line}: cannot turn {value!r} "
                                 "into an int") from None
        if kinds[0] in (int, float, bool):
            try:
                return fit(int(value), line)
            except (ValueError, OverflowError):  # nan or infinity
                raise RamenError(f"Line {line}: cannot turn {value!r} "
                                 "into an int") from None
        raise RamenError(f"Line {line}: cannot turn {type_name(value)} into an int")

    if name == "float":
        need(1, 1, "one value")
        value = args[0]
        if kinds[0] is str:
            try:
                return float(value.strip())
            except ValueError:
                raise RamenError(f"Line {line}: cannot turn {value!r} "
                                 "into a float") from None
        if kinds[0] in (int, float, bool):
            return float(value)
        raise RamenError(f"Line {line}: cannot turn {type_name(value)} into a float")

    if name == "parse_int":
        need(1, 1, "one string")
        try:
            number = int(args[0].strip())
        except ValueError:
            return Err(f"{args[0]!r} is not a whole number")
        if not INT_MIN <= number <= INT_MAX:
            return Err(f"{args[0]!r} does not fit in 64 bits")
        return Ok(number)

    if name == "parse_float":
        need(1, 1, "one string")
        try:
            return Ok(float(args[0].strip()))
        except ValueError:
            return Err(f"{args[0]!r} is not a number")

    if name == "input":
        need(0, 1, "at most one prompt")
        sys.stdout.write(args[0] if args else "")
        sys.stdout.flush()
        text = sys.stdin.readline()
        if text == "":
            raise RamenError(f"Line {line}: input() reached the end of the input")
        return text.rstrip("\r\n")

    if name == "type":
        need(1, 1, "one value")
        return type_name(args[0])

    if name in ("min", "max"):
        items = args[0] if count == 1 and kinds[0] is list else args
        if not items:
            raise RamenError(f"Line {line}: {name} needs at least one value")
        if not all(is_number(x) for x in items) and \
                not all(type(x) is str for x in items):
            raise RamenError(f"Line {line}: {name} needs all numbers or all strings")
        return (min if name == "min" else max)(items)

    if name == "sum":
        need(1, 1, "one list of numbers")
        if kinds[0] is not list or not all(is_number(x) for x in args[0]):
            raise RamenError(f"Line {line}: sum needs a list of numbers")
        return fit(sum(args[0]), line)

    if name == "abs":
        need(1, 1, "one number")
        if not is_number(args[0]):
            raise RamenError(f"Line {line}: abs needs a number")
        return fit(abs(args[0]), line)

    if name == "round":
        need(1, 2, "a number and maybe the digits")
        if not is_number(args[0]) or (count == 2 and kinds[1] is not int):
            raise RamenError(f"Line {line}: round needs a number")
        try:
            return fit(round(*args), line)
        except (ValueError, OverflowError):  # nan or infinity
            raise RamenError(f"Line {line}: cannot round {show(args[0])}") from None

    if name == "enumerate":
        need(1, 1, "one list")
        return [[i, item] for i, item in enumerate(iterate(args[0], line))]

    if name == "sorted":
        need(1, 1, "one list")
        copy = list(iterate(args[0], line))
        try:
            copy.sort()
        except TypeError:
            raise RamenError(f"Line {line}: sorted needs items that can be "
                             "compared") from None
        return copy

    if name in ("Some", "Ok", "Err"):
        need(1, 1, "one value")
        return {"Some": Some, "Ok": Ok, "Err": Err}[name](args[0])

    if name == "Error":
        need(1, 1, "one message")
        return ErrorValue(show(args[0]))

    raise RamenError(f"Line {line}: {name!r} is not a built-in function")


def call_method(target, name, args, line, variables, root):
    """target.name(args). Which one depends on the kind of target."""
    kind = base_type(target)

    if kind is Instance:
        method = target.cls.find_method(name)
        if method is None and name == "copy" and not args:
            return thaw(target)
        if method is None:
            raise RamenError(f"Line {line}: {target.cls.name!r} has no "
                             f"method {name!r}")
        return invoke(method, [target] + args, line)

    if kind is ClassDef:  # Animal.speak(self): call a parent's method directly
        method = target.find_method(name)
        if method is None:
            raise RamenError(f"Line {line}: {target.name!r} has no method {name!r}")
        return invoke(method, args, line)

    if kind is PyObject:
        return call_python_bridge(line, pyffi.call_method, target, name, args)

    table = methods.table_for(target)
    if table is None or name not in table:
        raise RamenError(f"Line {line}: {type_name(target)} has no method {name!r}")
    function, low, high, _, changes = table[name]
    if not low <= len(args) <= high:
        wanted = f"{low}" if low == high else f"{low} to {high}"
        raise RamenError(f"Line {line}: {name} needs {wanted} argument(s), "
                         f"but got {len(args)}")
    if changes:
        check_changeable(target, variables, root, line)
    try:
        return function(target, *args)
    except methods.MethodError as error:
        raise RamenError(f"Line {line}: {name} failed: {error}") from None


# ----- types -----

def require(value, wanted, line, what):
    """Make sure a value really has the type that was written.
    Only the first word is checked at run time: list[int] is checked as list."""
    wanted = wanted.split("[")[0] if wanted else wanted
    if wanted and wanted != "None" and not has_type(value, wanted):
        shown = type_name(value) if value is not None else "no value"
        raise RamenError(f"Line {line}: {what} must be {wanted}, but got {shown}")


def require_inside(value, wanted, line, what):
    """Like require, but also looks inside lists, dicts, Some, Ok and Err."""
    problem = runtime_types.mismatch(value, wanted)
    if problem:
        raise RamenError(f"Line {line}: {what} must be {wanted}, but {problem}")


# ----- Python modules the old way: 'import py math' -----

def import_python(name, line):
    if name not in ALLOWED:
        raise RamenError(f"Line {line}: Python module {name!r} is not "
                         "in the allowed list")
    current["imports"][name] = "python"


def call_python(module_name, member, args, line):
    name = f"{module_name}.{member}"
    if member not in ALLOWED[module_name]:
        raise RamenError(f"Line {line}: {name!r} is not in the allowed list")
    function, wanted = ALLOWED[module_name][member]
    if len(args) != len(wanted):
        raise RamenError(f"Line {line}: {name!r} needs {len(wanted)} "
                         f"argument(s), but got {len(args)}")
    if any(base_type(value) not in types for value, types in zip(args, wanted)):
        raise RamenError(f"Line {line}: {name!r} got the wrong type of value")
    try:
        result = function(*args)
        usable = is_ramen_value(result)
    except (ValueError, OverflowError, RecursionError) as error:
        raise RamenError(f"Line {line}: {name} failed: {error}") from None
    if not usable:
        raise RamenError(f"Line {line}: {name} returned something RAMEN "
                         "cannot hold (a decimal, null or object)")
    return fit(result, line)


# ----- modules -----

def inside_file(module, action):
    """Do something in an imported file, naming that file in any error."""
    try:
        return action()
    except (SyntaxError, RamenTypeError, RamenError) as error:
        start, _, message = str(error).partition(": ")
        if message.startswith("in "):
            raise  # already names the file where it happened
        filename = module["filename"]
        changed = type(error)(f"{start}: in {filename}: {message}")
        changed.__dict__.update(error.__dict__)
        if getattr(changed, "path", None) is None:
            changed.path = module["path"]
        raise changed from None


def search_folders():
    """Where 'import name' looks for name.rmn, in order."""
    folders = [current["folder"], os.path.join(current["folder"], "lib")]
    for root in (entry_folder, os.getcwd(), RAMEN_HOME):
        folders.append(os.path.join(root, "lib"))
        packages = os.path.join(root, "packages")
        folders.append(packages)
        if os.path.isdir(packages):
            for package in sorted(os.listdir(packages)):
                folders.append(os.path.join(packages, package))
                folders.append(os.path.join(packages, package, "lib"))
    seen, unique = set(), []
    for folder in folders:
        folder = os.path.abspath(folder)
        if folder not in seen:
            seen.add(folder)
            unique.append(folder)
    return unique


def find_module_file(name):
    for folder in search_folders():
        path = os.path.join(folder, name + ".rmn")
        if os.path.isfile(path):
            return path
    return None


def native_module(name, members, line):
    key = "native:" + name
    if key not in loaded:
        loaded[key] = {"native": True, "name": name, "members": members}
    return loaded[key]


def load_module(name, line, runner=None):
    """Run name.rmn (found in the search folders) and return what it defines.
    'runner' says how to run it; the VM passes its own."""
    global current
    filename = name + ".rmn"
    path = find_module_file(name)
    if path is None:
        members = stdlib.get_module(name)
        if members is not None:
            return native_module(name, members, line)
        raise RamenError(f"Line {line}: cannot find or read {filename!r}")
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

    module = new_module(os.path.dirname(path), path)

    def load():
        tree = parse(lex(code))
        check(tree)
        if runner:
            runner(tree, module)
        else:
            run_block(tree, module["variables"])

    caller_module, caller = current, (call_stack[-1] if call_stack else "<program>")
    current = module
    loading.add(path)
    call_stack.append(f"<module {name}>")
    try:
        inside_file(module, load)
    except RamenError as error:
        note_frame(error, f"<module {name}>", caller_module, line, caller)
        raise
    finally:
        current = caller_module
        loading.discard(path)
        call_stack.pop()
    loaded[path] = module
    return module


def import_python_module(name, alias, line):
    """pyimport name as alias: any Python module (not limited by an allow list)."""
    try:
        module = pyffi.load(name)
    except pyffi.BridgeError as error:
        raise RamenError(f"Line {line}: {error}") from None
    current["imports"][alias or name] = {"native": True, "name": name, "py": module}


def import_from(module_name, names, line, runner=None):
    module = load_module(module_name, line, runner)
    for name in names:
        if is_native(module):
            if "py" in module or name not in module["members"]:
                raise RamenError(f"Line {line}: {module_name!r} has no value {name!r}")
        elif not (name in module["functions"] or name in module["variables"]
                  or name in module["classes"]):
            raise RamenError(f"Line {line}: {module_name!r} has no value {name!r}")
        current["aliases"][name] = (module, name)


def is_native(module):
    return type(module) is dict and module.get("native", False)


def find_import(name, line):
    """Split 'math.gcd' and find what was imported as 'math'."""
    module_name, member = name.split(".")
    if module_name not in current["imports"]:
        raise RamenError(f"Line {line}: {module_name!r} is not imported")
    return module_name, member, current["imports"][module_name]


def get_member(name, line):
    """The value of 'module.name'."""
    module_name, member, module = find_import(name, line)
    if module == "python":
        raise RamenError(f"Line {line}: {module_name!r} has no value {member!r}")
    if is_native(module):
        if "py" in module:
            return call_python_bridge(line, pyffi.get_attr, module["py"], member)
        if member in module["members"]:
            return module["members"][member]
    else:
        if member in module["variables"]:
            return module["variables"][member][0]
        if member in module["classes"]:
            return module["classes"][member]
    raise RamenError(f"Line {line}: {module_name!r} has no value {member!r}")


def lookup_name(text, variables, line):
    """The value of a plain name: local, then file-level, then classes."""
    if text in variables:
        return variables[text][0]
    if "." in text:
        return get_member(text, line)
    home = current["variables"]
    if text in home:
        return home[text][0]
    if text in current["classes"]:
        return current["classes"][text]
    if text in current["aliases"]:
        module, real = current["aliases"][text]
        if is_native(module):
            return module["members"][real]
        if real in module["variables"]:
            return module["variables"][real][0]
        if real in module["classes"]:
            return module["classes"][real]
    raise RamenError(f"Line {line}: variable {text!r} does not exist")


# ----- functions and classes -----

def define_function(name, function, line):
    if name in BUILTINS:
        raise RamenError(f"Line {line}: {name!r} is a built-in function")
    if name in current["functions"] or name in current["classes"]:
        raise RamenError(f"Line {line}: function {name!r} already exists")
    current["functions"][name] = function


def find_class(name, line):
    if "." in name:
        module_name, member, module = find_import(name, line)
        if is_native(module) or module == "python" or member not in module["classes"]:
            raise RamenError(f"Line {line}: {name!r} is not a class")
        return module["classes"][member]
    if name in current["classes"]:
        return current["classes"][name]
    if name in current["aliases"]:
        module, real = current["aliases"][name]
        if not is_native(module) and real in module["classes"]:
            return module["classes"][real]
    raise RamenError(f"Line {line}: class {name!r} does not exist")


def define_class(name, base_name, line, methods_made, fields):
    """Register a class. methods_made: [(name, Function)]; fields: [(name, type, make)]."""
    if name in BUILTINS or name in current["functions"] or name in current["classes"]:
        raise RamenError(f"Line {line}: {name!r} already exists")
    base = find_class(base_name, line) if base_name else None
    cls = ClassDef(name, base, current)
    for method_name, function in methods_made:
        if not function.params or function.params[0][0] != "self":
            raise RamenError(f"Line {line}: method {method_name!r} of {name!r} "
                             "must start with 'self'")
        function.owner = cls
        function.display = f"{name}.{method_name}"
        cls.methods[method_name] = function
    cls.fields = list(fields)
    current["classes"][name] = cls


def instantiate(cls, args, line):
    global current
    obj = Instance(cls)
    chain = []
    parent = cls
    while parent:
        chain.append(parent)
        parent = parent.base
    for owner in reversed(chain):
        for name, declared, make in owner.fields:
            previous, current = current, owner.home
            try:
                value = make()
            finally:
                current = previous
            require(value, declared, line, f"field {name!r}")
            obj.fields[name] = value
    init = cls.find_method("init")
    if init:
        invoke(init, [obj] + args, line)
    elif args:
        raise RamenError(f"Line {line}: {cls.name!r} needs 0 argument(s), "
                         f"but got {len(args)}")
    return obj


def note_frame(error, name, caller_module, line, caller):
    """An error passes through a call: remember it for the stack trace."""
    if error.innermost is None:
        error.innermost = name
    if error.path is None:
        error.path = current["path"]
    error.frames.append((caller_module["path"], int(line or 0), caller))


def invoke(function, args, line):
    """Call a RAMEN function: check, run the body, give back what it returns."""
    global current, depth, in_strict
    parameters = function.params
    shown = function.display
    if len(args) != len(parameters):
        skip = 1 if function.owner else 0
        raise RamenError(f"Line {line}: {shown!r} needs {len(parameters) - skip} "
                         f"argument(s), but got {len(args) - skip}")
    if depth >= MAX_DEPTH:
        raise RamenError(f"Line {line}: too many calls inside each other "
                         f"(does {shown!r} ever stop?)")

    # A brand new dictionary: these are the function's local variables
    local_variables = {}
    for (parameter, wanted), value in zip(parameters, args):
        require(value, wanted, line, f"{parameter!r}")
        local_variables[parameter] = (value, BORROWED, None)
    if function.deep and not in_strict:
        # loose code calls annotated code: look inside the lists and dicts it passes
        for (parameter, wanted), value in zip(parameters, args):
            if wanted and "[" in wanted:
                require_inside(value, wanted, line, f"{parameter!r}")

    previous = current
    previous_strict, in_strict = in_strict, function.strict
    caller = call_stack[-1] if call_stack else "<program>"
    current = function.home
    call_stack.append(shown)
    depth += 1
    try:
        if function.home is previous:
            return function.run(local_variables)
        return inside_file(function.home, lambda: function.run(local_variables))
    except RamenError as error:
        note_frame(error, shown, previous, line, caller)
        raise
    finally:
        current = previous
        in_strict = previous_strict
        depth -= 1
        call_stack.pop()


def call_native(module, module_name, member, args, line):
    name = f"{module_name}.{member}"
    if "py" in module:
        return call_python_bridge(line, pyffi.call_function, module["py"], member, args)
    function = module["members"].get(member)
    if function is None or not callable(function):
        raise RamenError(f"Line {line}: {module_name!r} has no function {member!r}")
    problem = stdlib.arity_problem(function, len(args))
    if problem:
        raise RamenError(f"Line {line}: {name} failed: {problem}")
    try:
        return function(*args)
    except stdlib.StdlibError as error:
        raise RamenError(f"Line {line}: {name} failed: {error}") from None
    except OSError as error:  # the file, folder or network said no
        raise RamenError(f"Line {line}: {name} failed: "
                         f"{error.strerror or error}") from None


def call_named(name, args, line):
    """Call something by its name: built-in, function, class or module member."""
    if name in BUILTINS:
        return call_builtin(name, args, line)

    home, member = current, name
    if "." in name:
        module_name, member, home = find_import(name, line)
        if home == "python":
            return call_python(module_name, member, args, line)
        if is_native(home):
            return call_native(home, module_name, member, args, line)
    if member in home["functions"]:
        return invoke(home["functions"][member], args, line)
    if member in home["classes"]:
        return instantiate(home["classes"][member], args, line)
    if member in home["aliases"]:
        module, real = home["aliases"][member]
        if is_native(module):
            return call_native(module, module["name"], real, args, line)
        if real in module["functions"]:
            return invoke(module["functions"][real], args, line)
        if real in module["classes"]:
            return instantiate(module["classes"][real], args, line)
    raise RamenError(f"Line {line}: function {name!r} does not exist")


def call_function(name, line, arguments, variables):
    """Used by the REPL: work out the arguments, then call."""
    args = [evaluate(argument, variables) for argument in arguments]
    return call_named(name, args, line)


# ----- errors and match -----

def error_value(error):
    """What 'except e' gives you for an error."""
    if error.value is not None:
        return error.value
    text = str(error)
    match = re.match(r"Line (\d+)(?:, column \d+)?: (?:in \S+: )?(.*)", text, re.DOTALL)
    line = int(match.group(1)) if match else None
    message = match.group(2) if match else text
    return ErrorValue(message, line, error.path or current["filename"])


def make_raise(value, line):
    """The error that 'raise value' throws."""
    if type(value) is ErrorValue:
        message = value.message
        error_object = value
        if error_object.line is None:
            error_object.line = int(line)
            error_object.file = current["filename"]
    else:
        message = show(value)
        error_object = ErrorValue(message, int(line), current["filename"])
    error = RamenError(f"Line {line}: {message}")
    error.value = error_object
    return error


def match_pattern(pattern, value, bindings, line):
    """Does 'value' fit the pattern? Names in it are put in 'bindings'."""
    tag = pattern[0]
    if tag == "p_wild":
        return True
    if tag == "p_name":
        bindings[pattern[1]] = value
        return True
    if tag == "p_lit":
        return equal(pattern[1], value)
    if tag == "p_or":
        return any(match_pattern(option, value, bindings, line) for option in pattern[1:])
    if tag == "p_list":
        subs = pattern[1:]
        return base_type(value) is list and len(value) == len(subs) and all(
            match_pattern(sub, item, bindings, line) for sub, item in zip(subs, value))
    # p_ctor: Some(x), Ok(x), Err(e), or a class
    name, subs = pattern[1], pattern[3:]
    if name in ("Some", "Ok", "Err"):
        kinds = {"Some": Some, "Ok": Ok, "Err": Err}
        return (type(value) is kinds[name] and len(subs) == 1
                and match_pattern(subs[0], value.value, bindings, line))
    if type(value) is Instance and value.cls.is_a(name):
        fields = list(value.fields.values())
        return len(subs) <= len(fields) and all(
            match_pattern(sub, item, bindings, line) for sub, item in zip(subs, fields))
    return False


def run_match(subject, cases, line, variables, evaluate_guard, run_body):
    """Try each case in turn. Used by the tree walker; the VM compiles its own."""
    for _, pattern, guard, block in cases:
        bindings = {}
        if match_pattern(pattern, subject, bindings, line):
            for name, value in bindings.items():
                variables[name] = (value, BORROWED, None)
            if guard is None or evaluate_guard(guard):
                run_body(block)
                return
    no_case_matched(subject, line)


def no_case_matched(subject, line):
    raise RamenError(f"Line {line}: no case matches the value {show(subject, True)}")


# ----- the tree walker -----

def change_variable(variables, name, value, line):
    """What 'name = value' does."""
    if name not in variables:
        raise RamenError(f"Line {line}: variable {name!r} does not exist "
                         "(create it with 'let' first)")
    if variables[name][1] is not MUTABLE:
        raise RamenError(f"Line {line}: cannot change {name!r} "
                         "(declare it with 'let mut' to allow changes)")
    declared = variables[name][2]
    require(value, declared, line, f"{name!r}")
    if is_frozen(value):
        raise RamenError(f"Line {line}: cannot give {name!r} a frozen value: "
                         "it must stay changeable (use .copy() to get a changeable copy)")
    variables[name] = (value, MUTABLE, declared)


def evaluate(node, variables):
    """Work out the value of an expression node."""
    label, *children = node

    if label in BINARY:
        left, right, line = children
        return apply_operator(label, evaluate(left, variables),
                              evaluate(right, variables), line)

    if label.startswith("string "):
        return children[0]

    if label == "and":
        left = evaluate(children[0], variables)
        return evaluate(children[1], variables) if left else left
    if label == "or":
        left = evaluate(children[0], variables)
        return left if left else evaluate(children[1], variables)
    if label == "not":
        return not evaluate(children[0], variables)
    if label == "neg":
        return negate(evaluate(children[0], variables), children[1])
    if label == "const":
        return children[0]

    if label == "list":
        return [evaluate(item, variables) for item in children]

    if label == "dict":
        line, *pairs = children
        return build_dict([(evaluate(pair[1], variables), evaluate(pair[2], variables))
                           for pair in pairs], line)

    if label == "index":
        target, index, line = children
        items = evaluate(target, variables)
        return get_item(items, evaluate(index, variables), line)

    if label == "slice":
        target, start, stop, step, line = children
        return get_slice(evaluate(target, variables),
                         *[None if part is None else evaluate(part, variables)
                           for part in (start, stop, step)], line)

    if label == "attr":
        target, name, line = children
        return get_attr(evaluate(target, variables), name, line)

    if label == "mcall":
        value = evaluate_method_call(node, variables)
        if value is None:
            raise RamenError(f"Line {children[2]}: method {children[1]!r} "
                             "did not return a value")
        return value

    if label == "fstr":
        line, *parts = children
        return "".join(
            make_text(evaluate(part[1], variables), part[2], part[3])
            if part[0] == "fmt" else show(evaluate(part, variables))
            for part in parts)

    if label == "listcomp":
        element, name, items, condition, line = children
        scope = dict(variables)
        result = []
        for item in iterate(evaluate(items, variables), line):
            scope[name] = (item, BORROWED, None)
            if condition is None or evaluate(condition, scope):
                result.append(evaluate(element, scope))
        return result

    if label == "noval":
        return None

    kind, text = label.split()

    if kind == "call":
        line, *arguments = children
        value = call_function(text, line, arguments, variables)
        if value is None:
            raise RamenError(f"Line {line}: function {text!r} did not return a value")
        return value

    if kind == "number":
        return int(text)

    if kind == "bignum":  # a whole number that does not fit in 64 bits
        overflow(children[0])

    if kind == "float":
        return float(text)

    return lookup_name(text, variables, children[0])


def evaluate_method_call(node, variables):
    """target.name(arguments), which may give back nothing."""
    _, target_node, name, line, *argument_nodes = node
    target = evaluate(target_node, variables)
    args = [evaluate(argument, variables) for argument in argument_nodes]
    if id(node) in STRICT_GETS:  # d.get(k) in annotated code gives an Option
        name = "try_get"
    return call_method(target, name, args, line, variables, root_name(target_node))


def make_function(name, params, return_type, body):
    """A Function whose body is a block of the syntax tree."""
    def run(local_variables):
        try:
            run_block(body, local_variables)
        except ReturnSignal as signal:
            require(signal.value, return_type, signal.line, "the returned value")
            return signal.value
        return None  # the function ended without 'return'

    return Function(name, params, return_type, current, run)


def build_class(label, children):
    name = label.split()[1]
    base_name, line, members = children
    made, fields = [], []
    for member in members[1:]:
        if member[0].startswith("fn "):
            params, body, _, return_type = member[1:]
            fname = member[0].split()[1]
            made.append((fname, make_function(fname, list(params[1:]), return_type, body)))
        else:
            field = member[0].split()[1]
            node, _, declared = member[1:]
            fields.append((field, declared, lambda node=node: evaluate(node, {})))
    define_class(name, base_name, line, made, fields)


def execute(statement, variables):
    """Carry out one statement."""
    label, *children = statement

    if label == "print":
        print(show(evaluate(children[0], variables)))
    elif label == "if":
        condition, then_block, *else_block = children
        if evaluate(condition, variables):
            run_block(then_block, variables)
        elif else_block:
            run_block(else_block[0], variables)
    elif label == "do call":
        call, line, *arguments = children[0]
        call_function(call.split()[1], line, arguments, variables)
    elif label.startswith("for "):
        names = label.split()[1]
        items_node, body, line = children
        for item in iterate(evaluate(items_node, variables), line):
            bind_loop(variables, names, item, line)
            try:
                run_block(body, variables)
            except ContinueSignal:
                continue
            except BreakSignal:
                break
    elif label == "while":
        condition, body = children
        while evaluate(condition, variables):
            try:
                run_block(body, variables)
            except ContinueSignal:
                continue
            except BreakSignal:
                break
    elif label.startswith("fn "):
        name = label.split()[1]
        params, body, line, return_type = children
        define_function(name, make_function(name, list(params[1:]), return_type, body),
                        line)
    elif label == "return":
        raise ReturnSignal(evaluate(children[0], variables), children[1])
    elif label == "set_item":
        target_node, index, value, line = children
        set_item(evaluate(target_node, variables), evaluate(index, variables),
                 evaluate(value, variables), line, variables, root_name(target_node))
    elif label == "set_attr":
        target_node, name, value, line = children
        set_attr(evaluate(target_node, variables), name, evaluate(value, variables),
                 line, variables, root_name(target_node))
    elif label == "do expr":
        evaluate_method_call(children[0], variables)
    elif label == "printn":
        line, *parts = children
        # evaluate every argument first, then turn them into text (like the VM and Python)
        values = [evaluate(part, variables) for part in parts]
        print(" ".join(show(value) for value in values))
    elif label == "break":
        raise BreakSignal()
    elif label == "continue":
        raise ContinueSignal()
    elif label == "pass":
        pass
    elif label == "try":
        run_try(children, variables)
    elif label == "raise":
        value_node, line = children
        if value_node is None:
            if not handling:
                raise RamenError(f"Line {line}: there is no error to raise again")
            raise handling[-1]
        raise make_raise(evaluate(value_node, variables), line)
    elif label == "assert":
        condition, message, line = children
        if not evaluate(condition, variables):
            text = "" if message is None else ": " + show(evaluate(message, variables))
            raise RamenError(f"Line {line}: assertion failed{text}")
    elif label == "match":
        subject_node, cases, line = children
        run_match(evaluate(subject_node, variables), cases[1:], line, variables,
                  lambda guard: evaluate(guard, variables),
                  lambda block: run_block(block, variables))
    elif label.startswith("class "):
        build_class(label, children)
    elif label.startswith("use "):
        name = label.split()[1]
        current["imports"][name] = load_module(name, children[0])
    elif label.startswith("usepy "):
        import_python(label.split()[1], children[0])
    elif label.startswith("from "):
        import_from(label.split()[1], children[1], children[0])
    elif label.startswith("pyimport "):
        import_python_module(label.split()[1], children[1], children[0])
    else:  # "let NAME", "letmut NAME" or "set NAME"
        keyword, name = label.split()
        value = evaluate(children[0], variables)

        if keyword == "set":
            change_variable(variables, name, value, children[1])
        else:
            line, declared = children[1], children[2]
            require(value, declared, line, f"{name!r}")
            if id(statement) in DEEP_LETS:
                require_inside(value, declared, line, f"{name!r}")
            value = bind_value(name, value, keyword == "letmut", line)
            variables[name] = (value, keyword == "letmut", declared)


def run_try(children, variables):
    body, handler, final, line = children
    try:
        try:
            run_block(body, variables)
        except RamenError as error:
            if handler is None:
                raise
            name, block = handler
            if name:
                variables[name] = (error_value(error), BORROWED, None)
            handling.append(error)
            try:
                run_block(block, variables)
            finally:
                handling.pop()
    finally:
        if final:
            run_block(final, variables)


def run_block(block, variables):
    """Run each statement in a block, from top to bottom."""
    label, *statements = block
    for statement in statements:
        execute(statement, variables)


def start(path, args=None):
    """Forget any earlier run and get ready to run the file at 'path'."""
    global current, depth, entry_folder
    absolute = os.path.abspath(path)
    entry_folder = os.path.dirname(absolute)
    current = new_module(entry_folder, absolute)
    depth = 0
    loaded.clear()
    loading.clear()
    call_stack.clear()
    handling.clear()
    loading.add(absolute)
    stdlib.set_args(args or [])


def run(tree, path, args=None):
    """Run the program that was read from 'path'."""
    start(path, args)
    run_block(tree, current["variables"])


def main():
    sys.setrecursionlimit(RECURSION_LIMIT)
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

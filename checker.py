"""Check the types in a syntax tree BEFORE the program runs.

A type is a word: "int", "float", "str", "bool", "list", "dict", "Option",
"Result", "Error", or the name of a class. list, dict, Option and Result can carry
type arguments, written as text: "list[int]", "dict[str, list[int]]". Without
arguments ("list") the contents are unknown. None means "can't tell yet".
The checker only complains when it is sure something is wrong.
"""

import re
from functools import lru_cache

import methods
import stdtypes
import typedtree
from values import NONE

COMPARE = ("==", "!=", "<", ">", "<=", ">=")
BINARY = COMPARE + ("+", "-", "*", "/", "//", "%", "in", "not in")
BASE_TYPES = {"int", "float", "str", "bool", "list", "dict", "Option", "Result",
              "Error", "any"}
LETTER = re.compile(r"\b[TKVE]\b")
NUMBERS = {"int", "float"}
KEY_TYPES = {"int", "float", "str", "bool", "any"}

BUILTIN_RETURNS = {"len": "int", "range": "list[int]", "str": "str", "int": "int",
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
        self.inferred = {}  # name -> type found from what init assigns (annotated code only)
        self.methods = {}  # name -> (parameters without self, return type)


@lru_cache(maxsize=None)
def split_type(name):
    """'dict[str, list[int]]' -> ('dict', ('str', 'list[int]')). No arguments: ()."""
    if not name or "[" not in name:
        return name, ()
    first = name.index("[")
    pieces, depth, start = [], 0, first + 1
    for position in range(first + 1, len(name) - 1):
        letter = name[position]
        depth += letter == "["
        depth -= letter == "]"
        if letter == "," and depth == 0:
            pieces.append(name[start:position].strip())
            start = position + 1
    pieces.append(name[start:len(name) - 1].strip())
    return name[:first], tuple(pieces)


def head(name):
    """list[int] -> list"""
    return split_type(name)[0]


def arguments_of(name):
    """list[int] -> ('int',)"""
    return split_type(name)[1]


def make_type(kind, *arguments):
    """make_type('dict', 'str', None) -> 'dict[str, any]'. Nothing known: just 'dict'."""
    if all(a in (None, "any") for a in arguments):
        return kind
    return f"{kind}[{', '.join(a or 'any' for a in arguments)}]"


def bare(name):
    """list[int] -> list: forget what is inside."""
    return head(name)


def element_of(name):
    """What you get from 'for x in <name>' or <name>[i]: list[int] -> int,
    dict[str, int] -> str (a dict gives its keys), str -> str. None: not known."""
    kind, inside = split_type(name)
    if kind == "str":
        return "str"
    if kind in ("list", "dict") and inside and inside[0] != "any":
        return inside[0]
    return None


def uniform(types):
    """The one type that all of these are, or None (mixed, or one is unknown)."""
    first = types[0] if types else None
    if first is not None and all(t == first for t in types):
        return first
    return None


def fail(line, message):
    """`line` is None where the tree has none (a `print` of literals only): say nothing about
    the line then, never "Line None"."""
    raise RamenTypeError(f"Line {line}: {message}" if line is not None else message)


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
    name = head(name)
    return name in BASE_TYPES or isinstance(signatures.get(name), ClassInfo)


def compatible(wanted, got, signatures):
    """Can a value of type 'got' go where 'wanted' is expected?
    list[int] and list[str] are different; a plain 'list' (contents unknown)
    fits any list[...], both ways."""
    if not wanted or not got or wanted == got or wanted == "any" or got == "any":
        return True
    wanted_head, wanted_args = split_type(wanted)
    got_head, got_args = split_type(got)
    if wanted_head != got_head:
        if wanted_head in ancestors(got_head, signatures):
            return True
        # a class from another file that we cannot see: allow it
        return not (known_type(wanted_head, signatures) and known_type(got_head, signatures))
    if not wanted_args or not got_args or len(wanted_args) != len(got_args):
        return True
    if wanted_head in ("Option", "Result"):  # read-only: a Dog may stand in for an Animal
        return all(compatible(w, g, signatures) for w, g in zip(wanted_args, got_args))
    return all(same_type(w, g, signatures) for w, g in zip(wanted_args, got_args))


def same_type(first, second, signatures):
    """The same type, or one that is not known well enough to tell. (A mutable
    list[Dog] is NOT a list[Animal]: someone could append a Cat.)"""
    if first in (None, "any") or second in (None, "any") or first == second:
        return True
    first_head, first_args = split_type(first)
    second_head, second_args = split_type(second)
    if first_head != second_head:
        # a class from another file that we cannot see: allow it
        return not (known_type(first_head, signatures) and known_type(second_head, signatures))
    if not first_args or not second_args or len(first_args) != len(second_args):
        return True
    return all(same_type(a, b, signatures) for a, b in zip(first_args, second_args))


def check_type_name(name, line, signatures):
    """Every name inside a written type must be a type. A dict key must be
    something that can be a key."""
    if not name or name == "None":  # '-> None': the function gives back nothing
        return
    kind, inside = split_type(name)
    if not known_type(kind, signatures) and not signatures.get("\0imports"):
        fail(line, f"unknown type {kind!r} (use int, float, str, bool, list, "
                   "dict, Option, Result or a class name)")
    for argument in inside:
        check_type_name(argument, line, signatures)
    if kind == "dict" and inside and head(inside[0]) not in KEY_TYPES \
            and known_type(inside[0], signatures):
        fail(line, f"a dict key must be int, float, str or bool, not {inside[0]}")


ENFORCE = True  # the strict rules for annotated code (tests switch it off to look at inference)
CURRENT = [None]  # the statement being checked, for its line number
PYTHON = set()  # names made by pyimport / import py in the file being checked
IN_FUNCTION = False  # True inside any function or method
STRICT_GETS = {}  # id -> d.get(k) call in annotated code: the engines run it as try_get
DEEP_LETS = {}  # id -> let statement: its value must be checked inside the container at run time
STRICT = False  # True while the body of an annotated function is being checked
# in an annotated function: every name it makes with 'let mut' (a set), or its body, until
# the first assignment needs the names (most functions never do: walking every body was slow)
CHANGEABLE = set()
FIELD_SINK = None  # a dict while infer_fields() reads an init method: field -> [types]
UNKNOWN_OK = {}  # id -> node whose unknown type is fine (a typed let vouches for it)
NOTHING_OK = {}  # id -> call node, for calls written on their own line (kept alive so ids stay unique)
TYPED = None  # a TypedTree while a caller wants the types recorded (see typedtree.py)


def type_of(node, env, signatures):
    """Work out the type of an expression without running it. When a TypedTree is being
    filled, the answer is also recorded (only inside annotated functions)."""
    if STRICT and PYTHON and node[0].startswith(("name ", "call ")):
        root = node[0].split()[1].split(".")[0]
        if root in PYTHON:
            fail(position(node) or position(CURRENT[0]),
                 f"`{root}` comes from pyimport (Python), so it cannot be used in annotated "
                 "code; put this code in a function without a '->' return type")
    result = find_type(node, env, signatures)
    if result == "None" and id(node) not in NOTHING_OK:
        label = node[0]
        line, name = (node[3], node[2]) if label == "mcall" else (node[1], label.split()[1])
        fail(line, f"{name!r} returns nothing (it is declared '-> None'), so its "
                   "result cannot be used as a value")
    if STRICT and ENFORCE and unknown(result) and id(node) not in NOTHING_OK             and id(node) not in UNKNOWN_OK and not exempt(node):
        fail(position(node) or position(CURRENT[0]), unknown_message(node, result, signatures))
    if TYPED is not None:
        TYPED.record(node, result)
    return result


def position(node):
    """The line (with its column) that a node carries, or the first one found inside it."""
    found = None
    for child in node[1:]:
        if isinstance(child, int) and not isinstance(child, bool):
            found = child
    if found is not None:
        return found
    for child in node[1:]:
        if isinstance(child, tuple) and child and isinstance(child[0], str):
            found = position(child)
            if found is not None:
                return found
    return None


def need_bool(kind, node, what):
    """Annotated code has no 'truthiness': conditions and and/or/not take a bool."""
    if STRICT and kind is not None and kind != "bool":
        fail(position(node) or position(CURRENT[0]), f"{what} must be a bool, not {kind}; "
                             "write a comparison, such as `x != 0` or `len(xs) > 0`")


@lru_cache(maxsize=None)
def unknown(kind):
    """Is this type unknown, or a container whose contents are unknown (list, dict[str, any])?"""
    if kind is None or kind == "any":
        return True
    name, inside = split_type(kind)
    if name in ("list", "dict", "Option", "Result") and not inside:
        return True
    return any(unknown(part) for part in inside)


def exempt(node):
    """Expressions that may be unknown on their own, because the place they stand in says
    what they are: a bare 'return', None, [] and {}, and Some(x), Ok(x), Err(x)."""
    label = node[0]
    if label in ("noval", "call Some", "call Ok", "call Err"):
        return True
    if label == "const":
        return node[1] is NONE
    return label == "list" and len(node) == 1 or label == "dict" and len(node) == 2


def check_written(written, who, line):
    """In annotated code a written type must say everything: not list but list[int]."""
    if STRICT and ENFORCE and written and written != "None" and unknown(written):
        example = {"list": "list[int]", "dict": "dict[str, int]", "Option": "Option[int]",
                   "Result": "Result[int, str]"}.get(head(written), "a full type")
        fail(line, f"{who} has the type {written}, which does not say what is inside; "
                   f"write the full type, for example {example}")


def unknown_message(node, kind, signatures):
    text = typedtree.show_expression(node)
    label = node[0]
    known = f"has the type {kind}, which does not say what is inside" if kind else None
    if label.startswith("call ") and kind is None and isinstance(
            signatures.get(label.split()[1]), tuple):
        return (f"its type is unknown: `{text}` calls an untyped function; "
                f"write the call in a typed let, for example `let result: int = {text}`")
    if label.startswith("name "):
        return (f"its type is unknown: the type of `{text}` is not known here; "
                f"add a type to `let {text}`")
    if label == "attr":
        return (f"its type is unknown: field `{text}` has no known type; assign it a typed "
                "value in `init`, or write the field with a type")
    return (f"its type is unknown: `{text}` " + (known or "has no known type")
            + "; write the type you expect in a typed let")


def find_type(node, env, signatures):
    label, *children = node

    if label.startswith("string "):
        return "str"

    if label in BINARY:
        left, right, line = children
        left = type_of(left, env, signatures)
        right = type_of(right, env, signatures)
        return operator_type(label, left, right, line, signatures)

    if label == "const":
        value = children[0]
        return "Option" if value is NONE else "bool"

    if label == "list":
        # [1, 2] is list[int]; a mixed list, or an empty one, has unknown contents
        return make_type("list", uniform([type_of(item, env, signatures)
                                          for item in children]))

    if label == "dict":
        keys, values = [], []
        for pair in children[1:]:
            keys.append(type_of(pair[1], env, signatures))
            values.append(type_of(pair[2], env, signatures))
        return make_type("dict", uniform(keys), uniform(values))

    if label == "fstr":
        for part in children[1:]:
            type_of(part[1] if part[0] == "fmt" else part, env, signatures)
        return "str"

    if label == "listcomp":
        element, name, items, condition, line = children
        items_type = type_of(items, env, signatures)
        if head(items_type) not in (None, "str", "list", "dict"):
            fail(line, f"cannot loop over type {items_type}")
        scope = dict(env)
        scope[name] = "int" if items[0] == "call range" else element_of(items_type)
        if TYPED:
            TYPED.variable(name, line, scope[name], "comprehension")
        if condition is not None:
            type_of(condition, scope, signatures)
        return make_type("list", type_of(element, scope, signatures))

    if label in ("and", "or"):
        left = type_of(children[0], env, signatures)
        right = type_of(children[1], env, signatures)
        need_bool(left, children[0], f"the left side of '{label}'")
        need_bool(right, children[1], f"the right side of '{label}'")
        return left if left == right else None

    if label == "not":
        inner = type_of(children[0], env, signatures)
        need_bool(inner, children[0], "the operand of 'not'")
        return "bool"

    if label == "neg":
        operand = type_of(children[0], env, signatures)
        if head(operand) not in (None, "int", "float"):
            fail(children[1], f"cannot use '-' on {operand}")
        return operand

    if label == "index":
        target, index, line = children
        target = type_of(target, env, signatures)
        index = type_of(index, env, signatures)
        kind = head(target)
        if kind not in (None, "str", "list", "dict"):
            fail(line, f"cannot index type {target}")
        if kind in ("str", "list") and index not in (None, "int"):
            fail(line, f"index must be an int, not {index}")
        if kind == "dict":
            keys, values = (arguments_of(target) + (None, None))[:2]
            return values if values != "any" else None
        return element_of(target)

    if label == "slice":
        target, start, stop, step, line = children
        target = type_of(target, env, signatures)
        for part in (start, stop, step):
            if part is not None and type_of(part, env, signatures) not in (None, "int"):
                fail(line, "a slice needs whole numbers")
        if head(target) not in (None, "str", "list"):
            fail(line, f"cannot slice type {target}")
        return target

    if label == "attr":
        target, name, line = children
        target = type_of(target, env, signatures)
        if target == "Error":
            if name not in ("message", "line", "file"):
                fail(line, f"Error has no field {name!r}")
            return "str" if name == "message" else None
        if head(target) in ("int", "float", "str", "bool", "list", "dict", "Option", "Result"):
            fail(line, f"{target} has no field {name!r}")
        for owner in ancestors(target, signatures):
            if name in signatures[owner].fields:
                return signatures[owner].fields[name]
        if STRICT:  # a field with no written type: what init gives it
            for owner in ancestors(target, signatures):
                if name in signatures[owner].inferred:
                    return signatures[owner].inferred[name]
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
        found = env.get(name)
        if found is None and "." in name:  # math.pi
            module, member = name.split(".", 1)
            if STRICT and module in signatures.get("\0stdlib", ()):
                return stdtypes.value_type(module, member)
        return found
    return check_call(name, children[0], children[1:], env, signatures)


def check_method_call(node, env, signatures, as_value=True):
    _, target_node, name, line, *argument_nodes = node
    class_name = target_node[0].split()[1] if target_node[0].startswith("name ") else None
    if STRICT and isinstance(signatures.get(class_name), ClassInfo) and class_name not in env:
        return check_parent_call(class_name, name, line, argument_nodes, env, signatures)
    target = type_of(target_node, env, signatures)
    kind = head(target)
    if as_value and kind == "list" and name == "append":
        fail(line, "'append' is a statement and gives no value (write it on its own line)")
    types = [type_of(argument, env, signatures) for argument in argument_nodes]

    if kind in methods.TABLE:
        table = methods.TABLE[kind]
        if name not in table:
            fail(line, f"{target} has no method {name!r}")
        _, low, high, returns, _ = table[name]
        if not low <= len(types) <= high:
            wanted = f"{low}" if low == high else f"{low} to {high}"
            fail(line, f"{name} needs {wanted} argument(s), but got {len(types)}")
        letters = dict(zip(methods.LETTERS.get(kind, ""), arguments_of(target)))
        for number, (want, got) in enumerate(
                zip(methods.PARAMS.get(kind, {}).get(name, ()), types), 1):
            want = fill_in(want, letters)
            if not compatible(want, got, signatures):
                fail(line, f"{target}.{name} needs {want} for argument {number}, "
                           f"but got {got}")
        result = fill_in(returns, letters)
        # d.get(k) is the value or None, so loose code gives it no type. Annotated code gets
        # an Option (the engines run it as try_get). With a default it is the contents type,
        # if the default fits.
        if name == "get":
            if STRICT and len(types) == 1:
                STRICT_GETS[id(node)] = node
                result = fill_in("Option[V]", letters)
            else:
                result = letters.get("V") if len(types) == 2 and compatible(
                    letters.get("V"), types[1], signatures) else None
        if name == "unwrap_or" and not compatible(result, types[0], signatures):
            result = None  # the default is not the contents type: the answer could be either
        return result

    if kind in ("int", "float", "bool", "Error"):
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


def check_parent_call(class_name, name, line, argument_nodes, env, signatures):
    """Animal.init(self, name): a method called through its class, with self as the first
    argument. Checked like a normal method call."""
    types = [type_of(argument, env, signatures) for argument in argument_nodes]
    found = find_method(class_name, name, signatures)
    if found is None:
        fail(line, f"{class_name!r} has no method {name!r}")
    if not types or not compatible(class_name, types[0], signatures):
        fail(line, f"{class_name}.{name} needs an object of the class {class_name} "
                   f"as its first argument (self), but got {types[0] if types else 'nothing'}")
    parameters, return_type = found
    check_arguments(f"{class_name}.{name}", parameters, types[1:], line, signatures)
    return return_type


def fill_in(text, letters):
    """'Option[T]' with T = int is 'Option[int]'. A letter we do not know is
    "any" (so 'T' alone is not known: None)."""
    if text is None:
        return None
    filled = LETTER.sub(lambda found: letters.get(found.group(), "any"), text)
    return normalise(filled)


def normalise(name):
    """Forget 'any' where it is all that is known: 'list[any]' is 'list'."""
    kind, inside = split_type(name)
    if kind == "any":
        return None
    if not inside:
        return name
    return make_type(kind, *(normalise(part) for part in inside))


def check_arguments(name, parameters, types, line, signatures):
    if len(types) != len(parameters):
        fail(line, f"{name!r} needs {len(parameters)} argument(s), "
                   f"but got {len(types)}")
    for (parameter, wanted), got in zip(parameters, types):
        if not compatible(wanted, got, signatures):
            fail(line, f"{name!r} needs {parameter!r} to be {wanted}, but got {got}")


def list_sum(left, right):
    """list[int] + list[int] is list[int]. Anything else (list[int] + list[str],
    or a list with unknown contents) is a list whose contents are unknown:
    [1] + ["a"] runs fine, so it is not an error."""
    return left if left == right else "list"


def operator_type(label, left, right, line, signatures):
    if label in ("==", "!="):
        return "bool"
    full_left, full_right = left, right
    left, right = head(left), head(right)  # the rules below look at the first word

    def bad():
        fail(line, f"cannot use {label!r} between {full_left or 'unknown'} "
                   f"and {full_right or 'unknown'}")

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
                if left == "list":
                    return list_sum(full_left, full_right)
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
                return full_left if left in kinds else full_right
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
        if name == "Some" and len(types) == 1:
            return make_type("Option", types[0])
        if name == "Ok" and len(types) == 1:
            return make_type("Result", types[0], None)
        if name == "Err" and len(types) == 1:
            return make_type("Result", None, types[0])
        if name == "parse_int":
            return "Result[int, str]"
        if name == "parse_float":
            return "Result[float, str]"
        if name == "sorted" and len(types) == 1 and head(types[0]) == "list":
            return types[0]
        if name in ("abs", "round", "sum", "min", "max"):
            return number_builtin(name, types) if STRICT else None  # loose code is unchanged
        return BUILTIN_RETURNS[name]

    info = signatures.get(name)
    if isinstance(info, ClassInfo):
        init = find_method(name, "init", signatures)
        check_arguments(name, init[0] if init else [], types, line, signatures)
        return name

    if info is None:
        return standard_call(name, types, signatures)  # or None: the interpreter reports it

    parameters, return_type = info
    check_arguments(name, parameters, types, line, signatures)
    return return_type


def number_builtin(name, types):
    """abs, round, sum, min and max, when the argument types make the answer certain.
    sum of a list[float] stays unknown: sum([]) is the int 0, not a float."""
    first = types[0] if types else None
    if name == "abs":
        return first if len(types) == 1 and first in NUMBERS else None
    if name == "round":
        if len(types) == 1 and first in NUMBERS:
            return "int"
        return first if len(types) == 2 and first in NUMBERS and types[1] == "int" else None
    if name == "sum":
        return "int" if len(types) == 1 and first == "list[int]" else None
    if len(types) == 1 and head(first) == "list":  # min or max
        inside = element_of(first)
        return inside if inside in ("int", "float", "str") else None
    if len(types) >= 2 and first in ("int", "float", "str") and set(types) == {first}:
        return first
    return None


def standard_call(name, types, signatures):
    """The type of math.sqrt(x), or of sqrt(x) after 'from math import sqrt'."""
    if not STRICT:  # loose code does not learn library types
        return None
    if "." in name:
        module, member = name.split(".", 1)
        if module in signatures.get("\0stdlib", ()):
            return stdtypes.return_type(module, member, types)
        return None
    found = signatures.get("\0from", {}).get(name)
    return stdtypes.return_type(*found, types) if found else None


FOUND = None  # a list while check_all() runs: mistakes are noted, not raised


def check_block(block, env, signatures, return_type):
    for statement in block[1:]:
        CURRENT[0] = statement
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
        if pattern[1] is NONE:
            return {"None"}
        if isinstance(pattern[1], bool):  # True and False together cover every bool
            return {str(pattern[1])}
        return set()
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
    return ("_" in heads or {"Some", "None"} <= heads or {"Ok", "Err"} <= heads
            or {"True", "False"} <= heads)


def check_pattern(pattern, subject, line, signatures):
    subject = head(subject)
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


def check_literal(node, wanted, who, line, env, signatures):
    """A list or dict written out where a type is declared: look at every item,
    so that [1, "a"] is refused for list[int] (and [Dog()] is fine for list[Animal])."""
    kind, inside = split_type(wanted)

    def check_item(item, inner, what):
        if inner == "any":
            type_of(item, env, signatures)
        elif item[0] in ("list", "dict") and head(inner) == item[0] and arguments_of(inner):
            check_literal(item, inner, who, line, env, signatures)
        else:
            got = type_of(item, env, signatures)
            if not compatible(inner, got, signatures):
                fail(line, f"{who}, but {what} is {got}")

    if node[0] == "list":
        for number, item in enumerate(node[1:], 1):
            check_item(item, inside[0], f"item {number}")
    else:
        for number, pair in enumerate(node[2:], 1):
            check_item(pair[1], inside[0], f"the key of pair {number}")
            check_item(pair[2], inside[1], f"the value of pair {number}")


def vouch_for_lists(node, wanted):
    """The type written in a typed let also says what the lists inside lists hold, so one that
    cannot tell by itself, such as [[1], []] inside [[[1], []], [[2, 3]]], is fine. Their items
    are still checked one by one (check_literal)."""
    if node[0] == "list" and head(wanted) == "list" and arguments_of(wanted):
        inner = arguments_of(wanted)[0]
        for item in node[1:]:
            if item[0] == "list" and head(inner) == "list":
                UNKNOWN_OK[id(item)] = item
                vouch_for_lists(item, inner)


def check_assignable(node, wanted, got, line, env, signatures, problem, who):
    """Can the value 'node' (of type 'got') go where 'wanted' is expected?
    'problem' is the message to give if not; 'who' starts the message that
    names the wrong item of a list or dict written out."""
    if wanted and node[0] in ("list", "dict") and head(wanted) == node[0]             and arguments_of(wanted):
        check_literal(node, wanted, who, line, env, signatures)
    elif not compatible(wanted, got, signatures):
        fail(line, problem)
    if TYPED and wanted and node[0] in ("list", "dict") and head(wanted) == node[0] \
            and arguments_of(wanted):
        refine_literal(node, wanted)  # [] written where a list[int] is declared is list[int]


def refine_literal(node, wanted):
    """Give a list or dict literal (and the ones inside it) the type it was declared as,
    but only where it was not already known better, e.g. [] or [[], [1]] or [[], []]."""
    if not unknown(TYPED.type_of(node)):
        return
    TYPED.refine(node, wanted)
    inside = arguments_of(wanted)
    if node[0] == "list":
        pairs = [(item, inside[0]) for item in node[1:]]
    else:
        pairs = [(part, inside[number]) for pair in node[2:]
                 for number, part in ((0, pair[1]), (1, pair[2]))]
    for item, inner in pairs:
        if item[0] in ("list", "dict") and head(inner) == item[0] and arguments_of(inner):
            refine_literal(item, inner)


def pattern_types(pattern, subject):
    """The type of each name a pattern creates, where we can tell:
    'case Some(x)' on an Option[int] makes x an int."""
    tag = pattern[0]
    if tag == "p_name":
        return {pattern[1]: subject}
    if tag == "p_ctor" and len(pattern) == 4 and pattern[3][0] == "p_name":
        kind, inside = split_type(subject)
        wanted = None
        if pattern[1] in ("Some", "Ok") and inside and kind in ("Option", "Result"):
            wanted = inside[0]
        elif pattern[1] == "Err" and kind == "Result" and len(inside) == 2:
            wanted = inside[1]
        return {pattern[3][1]: None if wanted == "any" else wanted}
    return {}


def changeable(name):
    """Is `name` made with 'let mut' in the annotated function being checked?"""
    global CHANGEABLE
    if not isinstance(CHANGEABLE, set):
        CHANGEABLE = letmut_names(CHANGEABLE)
    return name in CHANGEABLE


# the nodes a statement can be inside (an expression never holds a statement)
STATEMENT_HOLDERS = {"body", "then", "elif", "else", "do", "if", "while", "for", "match",
                     "cases", "case", "try", "except", "finally"}


def letmut_names(body):
    """Every name a function body makes with 'let mut' (anywhere in it: RAMEN has one scope
    per function). Only the nodes that can hold statements are walked, not expressions."""
    found = set()

    def walk(node):
        for child in node:
            if isinstance(child, tuple) and child and isinstance(child[0], str):
                first = child[0].split(" ", 1)[0]
                if first == "letmut":
                    found.add(child[0].split()[1])
                elif first in STATEMENT_HOLDERS:
                    walk(child)

    walk(body)
    return found


def check_statement(statement, env, signatures, return_type):
    global STRICT, IN_FUNCTION, CHANGEABLE
    label, *children = statement

    if label.startswith(("use ", "usepy ", "from ", "pyimport ")):
        return  # imported files are checked when they are loaded

    if label == "print":
        type_of(children[0], env, signatures)

    elif label == "printn":
        for part in children[1:]:
            type_of(part, env, signatures)

    elif label == "do call":
        NOTHING_OK[id(children[0])] = children[0]
        type_of(children[0], env, signatures)

    elif label == "do expr":
        result = check_method_call(children[0], env, signatures, as_value=False)
        if TYPED is not None:
            TYPED.record(children[0], result)

    elif label in ("pass", "break", "continue"):
        pass

    elif label == "if":
        condition, *blocks = children
        need_bool(type_of(condition, env, signatures), condition, "the condition of 'if'")
        then_env, else_env = dict(env), dict(env)
        check_block(blocks[0], then_env, signatures, return_type)
        if len(blocks) == 2:
            check_block(blocks[1], else_env, signatures, return_type)
        merge(env, then_env, else_env)

    elif label == "while":
        condition, body = children
        need_bool(type_of(condition, env, signatures), condition, "the condition of 'while'")
        body_env = dict(env)
        check_block(body, body_env, signatures, return_type)
        merge(env, dict(env), body_env)

    elif label.startswith("for "):
        names = label.split()[1]
        items, body, line = children
        pair = pair_types(items, env, signatures) if STRICT and "," in names else None
        if pair:
            UNKNOWN_OK[id(items)] = items  # d.items() and enumerate(xs): the loop takes them apart
        items_type = type_of(items, env, signatures)
        if head(items_type) not in (None, "str", "list", "dict"):
            fail(line, f"'for' needs a list, string or dict, not {items_type}")
        body_env = dict(env)
        if "," in names:
            parts = names.split(",")
            for number, name in enumerate(parts):
                body_env[name] = pair[number] if pair and len(parts) == 2 else None
        elif head(items_type) == "str":
            body_env[names] = "str"
        elif items[0] == "call range":
            body_env[names] = "int"
        else:
            body_env[names] = element_of(items_type)
        if TYPED:
            for name in names.split(","):
                TYPED.variable(name, line, body_env[name], "for")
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
        before = TYPED.begin_function(name, line, parameters, wanted, body) if TYPED else None
        saved_strict, STRICT = STRICT, is_annotated(parameters, wanted)
        saved_in, IN_FUNCTION = IN_FUNCTION, True
        saved_changeable, CHANGEABLE = CHANGEABLE, body
        try:
            for parameter, written in parameters:
                check_written(written, f"parameter {parameter!r}", line)
            check_written(wanted, "the return type", line)
            check_block(body, scope, signatures, wanted)
            if wanted and wanted != "None" and not always_returns(body):
                fail(line, f"{name!r} promises to return {wanted}, "
                           "but can end without 'return'")
        finally:
            STRICT, IN_FUNCTION, CHANGEABLE = saved_strict, saved_in, saved_changeable
            if TYPED:
                TYPED.end_function(before)

    elif label.startswith("class "):
        check_class(label.split()[1], children, env, signatures)

    elif label == "return":
        value, line = children
        got = type_of(value, env, signatures)
        if return_type == "None":
            if value[0] != "noval":
                fail(line, "this function is declared '-> None', so it cannot return a "
                           "value; write just 'return'")
        elif return_type and value[0] == "noval" and STRICT:
            fail(line, f"this function returns {return_type}, so return needs a value; "
                       "write 'return' followed by a value")
        elif return_type and value[0] != "noval":
            check_assignable(value, return_type, got, line, env, signatures,
                             f"this function must return {return_type}, not {got}",
                             f"this function must return {return_type}")

    elif label == "set_item":
        target, index, value, line = children
        kind = type_of(target, env, signatures)
        position = type_of(index, env, signatures)
        got = type_of(value, env, signatures)
        if head(kind) not in (None, "list", "dict"):
            fail(line, f"cannot change an item of type {kind}")
        if head(kind) == "list" and position not in (None, "int"):
            fail(line, f"index must be an int, not {position}")
        inside = arguments_of(kind)
        if head(kind) == "list" and inside:
            check_assignable(value, inside[0], got, line, env, signatures,
                             f"this list holds {inside[0]}, so an item cannot be given {got}",
                             f"this list holds {inside[0]}")
        elif head(kind) == "dict" and inside:
            if not compatible(inside[0], position, signatures):
                fail(line, f"this dict needs {inside[0]} keys, but the key is {position}")
            check_assignable(value, inside[1], got, line, env, signatures,
                             f"this dict holds {inside[1]} values, so a value cannot be "
                             f"given {got}", f"this dict holds {inside[1]} values")

    elif label == "set_attr":
        target, name, value, line = children
        kind = type_of(target, env, signatures)
        got = type_of(value, env, signatures)
        if FIELD_SINK is not None and target[0] == "name self":
            FIELD_SINK.setdefault(name, []).append(got)
        for owner in ancestors(kind, signatures):
            wanted = signatures[owner].fields.get(name)
            if wanted is None and STRICT:
                wanted = signatures[owner].inferred.get(name)
            if wanted and not compatible(wanted, got, signatures):
                fail(line, f"field {name!r} is {wanted}, so it cannot be given {got}")

    elif label == "try":
        body, handler, final, line = children
        try_env, handler_env = dict(env), dict(env)
        check_block(body, try_env, signatures, return_type)
        if handler:
            if handler[0]:
                handler_env[handler[0]] = "Error"
                if TYPED:
                    TYPED.variable(handler[0], line, "Error", "except")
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
        if head(subject) in ("Option", "Result") and not covers_everything(cases):
            need = "Some and None" if head(subject) == "Option" else "Ok and Err"
            article = "an" if head(subject) == "Option" else "a"
            fail(line, f"this match on {article} {head(subject)} must handle {need} "
                       "(or end with 'case _:')")
        elif STRICT and ENFORCE and subject and not covers_everything(cases):
            # annotated code: like Rust, a match must handle every value, so it can never
            # stop with "no case matches" (loose code still can)
            if subject == "bool":
                fail(line, "this match on a bool must handle True and False "
                           "(or end with 'case _:')")
            fail(line, f"this match on {'an' if subject[0] in 'aeiou' else 'a'} {subject} must "
                       "handle every value: end it with 'case _:' (or a name)")
        result = None
        for _, pattern, guard, block in cases:
            check_pattern(pattern, subject, line, signatures)
            case_env = dict(env)
            for name in pattern_names(pattern):
                case_env[name] = None
            case_env.update(pattern_types(pattern, subject))
            if TYPED:
                for name in pattern_names(pattern):
                    TYPED.variable(name, line, case_env[name], "case")
            if guard is not None:
                type_of(guard, case_env, signatures)
            check_block(block, case_env, signatures, return_type)
            merge(env, dict(env) if result is None else env, case_env)
            result = True

    else:  # "let NAME", "letmut NAME" or "set NAME"
        keyword, name = label.split()
        if keyword != "set" and children[2]:  # a typed let vouches for what it is given
            UNKNOWN_OK[id(children[0])] = children[0]
            vouch_for_lists(children[0], children[2])
        try:
            got = type_of(children[0], env, signatures)
        except RamenTypeError:
            if keyword != "set" and children[2]:
                env[name] = children[2]  # one mistake, not a second one at every later use
            raise
        line = children[1]

        if keyword == "set":
            if STRICT and ENFORCE and not changeable(name):
                # strict mode: found now, not when the line runs (loose code: a runtime error)
                fail(line, f"cannot change {name!r} here: only a 'let mut' variable can be "
                           "given a new value")
            wanted = env.get(name)
            check_assignable(children[0], wanted, got, line, env, signatures,
                             f"{name!r} is {wanted}, so it cannot be given {got}",
                             f"{name!r} is {wanted}")
        else:
            wanted = children[2]  # the written type, or None
            check_type_name(wanted, line, signatures)
            check_written(wanted, f"{name!r}", line)
            check_assignable(children[0], wanted, got, line, env, signatures,
                             f"{name!r} is declared {wanted}, but the value is {got}",
                             f"{name!r} is declared {wanted}")
            if wanted and arguments_of(wanted) and got != wanted                     and (STRICT or not IN_FUNCTION):
                DEEP_LETS[id(statement)] = statement  # the value is not known to be right
            if wanted:
                env[name] = wanted
            elif keyword == "letmut" and not STRICT:
                env[name] = bare(got)  # a changeable value may hold anything later
            else:
                env[name] = got
            if TYPED:
                TYPED.variable(name, line, env[name],
                               "let mut" if keyword == "letmut" else "let")


def check_class(name, children, env, signatures):
    base, line, members = children
    if base and base.split(".")[-1] not in signatures and not signatures.get("\0imports"):
        fail(line, f"the parent class {base!r} does not exist")
    for member in members[1:]:
        if member[0].startswith("fn "):
            method = member[0].split()[1]
            params, body, fn_line, wanted = member[1:]
            parameters = [(p[0], p[1]) for p in params[1:]]
            if not parameters or parameters[0][0] != "self":
                fail(fn_line, f"method {method!r} of {name!r} must start with 'self'")
            for _, written in parameters:
                check_type_name(written, fn_line, signatures)
            check_type_name(wanted, fn_line, signatures)
            scope = dict(env)
            scope.update(parameters)
            scope["self"] = name
            before = None
            if TYPED:  # 'self' is the class; the other parameters must be written
                before = TYPED.begin_function(f"{name}.{method}", fn_line,
                                              [("self", name)] + parameters[1:], wanted,
                                              body, owner=name)
            global STRICT, IN_FUNCTION, CHANGEABLE
            saved_strict, STRICT = STRICT, is_annotated(parameters[1:], wanted)
            saved_in, IN_FUNCTION = IN_FUNCTION, True
            saved_changeable, CHANGEABLE = CHANGEABLE, body
            try:
                for parameter, written in parameters[1:]:
                    check_written(written, f"parameter {parameter!r}", fn_line)
                check_written(wanted, "the return type", fn_line)
                check_block(body, scope, signatures, wanted)
                if wanted and wanted != "None" and not always_returns(body):
                    fail(fn_line, f"{method!r} promises to return {wanted}, "
                                  "but can end without 'return'")
            finally:
                STRICT, IN_FUNCTION, CHANGEABLE = saved_strict, saved_in, saved_changeable
                if TYPED:
                    TYPED.end_function(before)
        else:
            node, field_line, declared = member[1:]
            check_type_name(declared, field_line, signatures)
            got = type_of(node, env, signatures)
            if not compatible(declared, got, signatures):
                fail(field_line, f"field {member[0].split()[1]!r} is declared "
                                 f"{declared}, but the value is {got}")


def pair_types(items, env, signatures):
    """The types of k and v in 'for k, v in d.items()' and of i and x in
    'for i, x in enumerate(xs)', or None. Only annotated code uses this."""
    if items[0] == "mcall" and items[2] == "items" and len(items) == 4:
        kind = type_of(items[1], env, signatures)
        if head(kind) == "dict" and len(arguments_of(kind)) == 2                 and not unknown(kind):
            return arguments_of(kind)
    if items[0] == "call enumerate" and len(items) == 3:
        kind = type_of(items[2], env, signatures)
        if head(kind) == "list" and not unknown(kind):
            return ("int", element_of(kind))
    return None


def is_annotated(parameters, return_type):
    """Every parameter has a written type and there is a written '->' type."""
    return bool(return_type) and all(written for _, written in parameters)


def infer_fields(tree, env, signatures):
    """Give each class the types of the fields that have no written type: what 'init' assigns
    to them (self.title = title, with title: str, makes title a str) or their default value
    (let legs = 4). A field assigned different types, or something of unknown type, stays
    unknown. The init body is read with the real checker, but nothing it finds is reported."""
    global FOUND, TYPED, STRICT, FIELD_SINK, IN_FUNCTION
    saved = FOUND, TYPED, STRICT, FIELD_SINK, IN_FUNCTION
    try:
        for statement in tree[1:]:
            if not statement[0].startswith("class "):
                continue
            name = statement[0].split()[1]
            sink = {}
            FOUND, TYPED, STRICT, FIELD_SINK, IN_FUNCTION = [], None, False, sink, True
            for member in statement[3][1:]:
                if member[0] == "fn init":
                    scope = dict(env)
                    scope.update((p[0], p[1]) for p in member[1][1:])
                    scope["self"] = name
                    check_block(member[2], scope, signatures, None)
                elif member[0].startswith("field ") and not member[3]:
                    try:
                        sink.setdefault(member[0].split()[1], []).append(
                            type_of(member[1], dict(env), signatures))
                    except RamenTypeError:
                        sink.setdefault(member[0].split()[1], []).append(None)
            signatures[name].inferred = {
                field: kind for field, types in sink.items()
                if (kind := uniform(types)) is not None and field not in signatures[name].fields}
    finally:
        FOUND, TYPED, STRICT, FIELD_SINK, IN_FUNCTION = saved


def flow(block):
    """Reachability for one block: (can_finish, can_break).
    can_finish: can control reach the end of the block and carry on after it?
    can_break:  is a 'break' for the nearest enclosing loop reachable inside it?
    A statement after 'return', 'raise', 'break' or 'continue' can never run, so it is ignored."""
    breaks = False
    for statement in block[1:]:
        label = statement[0]
        if label in ("return", "raise", "continue"):
            return False, breaks
        if label == "break":
            return False, True
        finishes, stops = flow_of(statement)
        breaks = breaks or stops
        if not finishes:
            return False, breaks
    return True, breaks


def flow_of(statement):
    """(can_finish, can_break) for one statement that is not return/raise/break/continue."""
    label = statement[0]
    if label == "if":
        then_finishes, then_breaks = flow(statement[2])
        if len(statement) < 4:
            return True, then_breaks
        else_finishes, else_breaks = flow(statement[3])
        return then_finishes or else_finishes, then_breaks or else_breaks
    if label == "while":
        _, stops = flow(statement[2])
        forever = statement[1] == ("const", True)
        return (stops if forever else True), False  # a 'break' here ends only this loop
    if label.startswith("for "):
        return True, False  # the list can be empty, and a 'break' ends only this loop
    if label == "match":
        cases = statement[2][1:]
        results = [flow(case[3]) for case in cases]
        stops = any(r[1] for r in results)
        if covers_everything(cases):
            return any(r[0] for r in results), stops
        return True, stops
    if label == "try":
        body, handler, final, _ = statement[1:]
        results = [flow(body)] + ([flow(handler[1])] if handler else [])
        finishes = any(r[0] for r in results)
        stops = any(r[1] for r in results)
        if final:
            final_finishes, final_stops = flow(final)
            return finishes and final_finishes, stops or final_stops
        return finishes, stops
    return True, False


def always_returns(block):
    """Does every REACHABLE path through this block end in a 'return' (or 'raise')? A
    'while true' with no 'break' never ends, so nothing after it needs a 'return'."""
    return not flow(block)[0]


def python_names(block, found):
    """Every name made by 'pyimport x as y' or 'import py x', anywhere in the file."""
    for statement in block:
        if not isinstance(statement, tuple) or not statement or not isinstance(statement[0], str):
            continue
        label = statement[0]
        if label.startswith("pyimport "):
            found.add(statement[2] or label.split()[1])
        elif label.startswith("usepy "):
            found.add(label.split()[1])
        for child in statement[1:]:
            if isinstance(child, tuple) and child and isinstance(child[0], str)                     and child[0] in ("body", "then", "else", "try", "except", "finally", "members"):
                python_names(child[1:], found)
            elif isinstance(child, tuple) and child and isinstance(child[0], tuple):
                python_names(child, found)
    return found


def collect(tree, signatures):
    """Gather the types of every function and class first, so that calls can
    be checked anywhere in the file."""
    signatures.setdefault("\0python", set()).update(python_names(tree[1:], set()))
    for statement in tree[1:]:
        label = statement[0]
        if label.startswith(("use ", "from ", "pyimport ")):
            signatures["\0imports"] = True
        if label.startswith("use ") and label.split()[1] in stdtypes.MODULES:
            signatures.setdefault("\0stdlib", set()).add(label.split()[1])
        if label.startswith("from ") and label.split()[1] in stdtypes.MODULES:
            for imported in statement[2]:
                signatures.setdefault("\0from", {})[imported] = (label.split()[1], imported)
        if label.startswith("fn "):
            name = label.split()[1]
            parameters = [(p[0], p[1]) for p in statement[1][1:]]
            signatures[name] = (parameters, statement[4])
        elif label.startswith("class "):
            name = label.split()[1]
            info = ClassInfo(name, statement[1].split(".")[-1] if statement[1] else None)
            for member in statement[3][1:]:
                if member[0].startswith("fn "):
                    params = [(p[0], p[1]) for p in member[1][1:]][1:]  # without self
                    info.methods[member[0].split()[1]] = (params, member[4])
                else:
                    if member[3]:
                        info.fields[member[0].split()[1]] = member[3]
            signatures[name] = info


def check_all(tree, typed=None):
    """Like check(), but return EVERY type error (a list, empty if none)."""
    global FOUND
    FOUND = []
    try:
        check(tree, typed=typed)
        return FOUND
    except RamenTypeError as error:  # the first pass over functions and classes
        return FOUND + [error]
    finally:
        FOUND = None


def check(tree, env=None, signatures=None, typed=None):
    """Check a program. The REPL passes in what it already knows. Pass a TypedTree as
    'typed' to have the types of annotated functions recorded into it."""
    global TYPED, PYTHON
    env = {} if env is None else env
    signatures = {} if signatures is None else signatures
    saved, TYPED = TYPED, typed
    NOTHING_OK.clear()
    UNKNOWN_OK.clear()
    try:
        collect(tree, signatures)
        PYTHON = signatures["\0python"]
        infer_fields(tree, env, signatures)
        check_block(tree, env, signatures, None)
    finally:
        TYPED = saved

"""The kinds of value a RAMEN program can hold, and how to print them.

Plain Python types stand for most of them:
    int, float, str, bool, list, dict
The special ones are classes in this file: None, Some, Ok, Err, objects,
classes, errors and Python objects.
"""


class NoneType:
    """RAMEN's one 'no value'. It is also the empty case of an Option."""

    def __repr__(self):
        return "None"

    def __bool__(self):
        return False


NONE = NoneType()

# RAMEN ints are 64-bit signed numbers
INT_MIN = -2 ** 63
INT_MAX = 2 ** 63 - 1


class Some:
    """An Option that holds a value."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return type(other) is Some and equal(self.value, other.value)

    __hash__ = None


class Ok:
    """A Result that worked."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return type(other) is Ok and equal(self.value, other.value)

    __hash__ = None


class Err:
    """A Result that failed."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return type(other) is Err and equal(self.value, other.value)

    __hash__ = None


class ErrorValue:
    """What 'except e:' gives you. It has .message, .line and .file."""

    def __init__(self, message, line=None, file=None):
        self.message = message
        self.line = line
        self.file = file


class Function:
    """A function or a method. 'run' does the body (the tree walker and the
    VM each supply their own)."""

    def __init__(self, name, params, return_type, home, run):
        self.name = name
        self.params = params  # list of (name, type or None)
        self.return_type = return_type
        self.home = home  # the module (file) it was written in
        self.run = run  # run(local_variables) -> the returned value
        self.owner = None  # the class, for methods
        self.display = name  # the name shown in errors and stack traces
        # Annotated: every parameter (not 'self') has a written type and so does the return.
        # Loose code that calls it gets its arguments looked at inside (see invoke).
        written = [(n, t) for n, t in params if not (n == "self" and t is None)]
        self.strict = bool(return_type) and all(t for _, t in written)
        self.deep = [(n, t) for n, t in written if t and "[" in t] if self.strict else []


class ClassDef:
    def __init__(self, name, base, home):
        self.name = name
        self.base = base  # another ClassDef, or None
        self.home = home
        self.methods = {}  # name -> Function
        self.fields = []  # (name, declared type, make_default())

    def find_method(self, name):
        cls = self
        while cls:
            if name in cls.methods:
                return cls.methods[name]
            cls = cls.base
        return None

    def is_a(self, name):
        cls = self
        while cls:
            if cls.name == name:
                return True
            cls = cls.base
        return False


class Instance:
    def __init__(self, cls):
        self.cls = cls
        self.fields = {}
        self.frozen = False  # made by 'let': its fields cannot change


class PyObject:
    """Something that came from Python and has no RAMEN form (see pyffi.py)."""

    def __init__(self, obj):
        self.obj = obj


# ----- frozen values -----
# 'let' makes a frozen, deep copy of a list, dict or object. A frozen list or dict is
# an ordinary one of a subclass, so use base_type() to ask "is it a list?".

class FrozenList(list):
    """A list that cannot be changed."""


class FrozenDict(dict):
    """A dict that cannot be changed."""


SIMPLE = (int, float, str, bool, NoneType)


def base_type(value):
    """type(value), but a frozen list or dict counts as list or dict."""
    kind = type(value)
    if kind is FrozenList:
        return list
    if kind is FrozenDict:
        return dict
    return kind


def is_frozen(value):
    kind = type(value)
    return kind is FrozenList or kind is FrozenDict or (
        kind is Instance and value.frozen)


def freeze(value, memo=None):
    """A frozen deep copy. A value that is already frozen is returned as it is."""
    kind = type(value)
    if kind in SIMPLE or is_frozen(value):
        return value
    memo = {} if memo is None else memo
    if id(value) in memo:
        return memo[id(value)]
    if kind is list:
        copy = memo[id(value)] = FrozenList()
        copy.extend(freeze(item, memo) for item in value)
        return copy
    if kind is dict:
        copy = memo[id(value)] = FrozenDict()
        for key, item in value.items():
            copy[key] = freeze(item, memo)
        return copy
    if kind is Instance:
        copy = memo[id(value)] = Instance(value.cls)
        copy.fields = {name: freeze(item, memo) for name, item in value.fields.items()}
        copy.frozen = True
        return copy
    if kind in (Some, Ok, Err):
        return kind(freeze(value.value, memo))
    return value


def thaw(value, memo=None):
    """A changeable deep copy (this is what .copy() gives)."""
    kind = base_type(value)
    if kind in SIMPLE:
        return value
    memo = {} if memo is None else memo
    if id(value) in memo:
        return memo[id(value)]
    if kind is list:
        copy = memo[id(value)] = []
        copy.extend(thaw(item, memo) for item in value)
        return copy
    if kind is dict:
        copy = memo[id(value)] = {}
        for key, item in value.items():
            copy[key] = thaw(item, memo)
        return copy
    if kind is Instance:
        copy = memo[id(value)] = Instance(value.cls)
        copy.fields = {name: thaw(item, memo) for name, item in value.fields.items()}
        return copy
    if kind in (Some, Ok, Err):
        return kind(thaw(value.value, memo))
    return value


def equal(left, right):
    """Equal only if the types match too (1 and True are different).
    A whole number and a decimal can be equal: 1 == 1.0."""
    if isinstance(left, (int, float)) and isinstance(right, (int, float)) \
            and type(left) is not bool and type(right) is not bool:
        return left == right
    if base_type(left) is not base_type(right):
        return False
    if base_type(left) is list:
        return len(left) == len(right) and all(map(equal, left, right))
    if base_type(left) is dict:
        return left.keys() == right.keys() and all(
            equal(left[key], right[key]) for key in left)
    return left == right


TYPE_NAMES = {int: "int", float: "float", str: "str", bool: "bool", list: "list",
              dict: "dict", NoneType: "Option", Some: "Option", Ok: "Result",
              Err: "Result", ErrorValue: "Error", ClassDef: "class",
              Function: "function", PyObject: "pyobject"}


def type_name(value):
    if type(value) is Instance:
        return value.cls.name
    return TYPE_NAMES.get(base_type(value), type(value).__name__)


def has_type(value, wanted):
    """Does 'value' fit the written type 'wanted'?"""
    if wanted == "any":
        return True
    if type(value) is Instance:
        return value.cls.is_a(wanted)
    return type_name(value) == wanted


def show(value, quote=False):
    """The text print() shows for a value. Strings inside lists get quotes."""
    kind = base_type(value)
    if kind is str:
        return repr(value) if quote else value
    if kind is bool:
        return "True" if value else "False"
    if kind is list:
        return "[" + ", ".join(show(item, True) for item in value) + "]"
    if kind is dict:
        return "{" + ", ".join(f"{show(k, True)}: {show(v, True)}"
                               for k, v in value.items()) + "}"
    if kind is Some:
        return f"Some({show(value.value, True)})"
    if kind is Ok:
        return f"Ok({show(value.value, True)})"
    if kind is Err:
        return f"Err({show(value.value, True)})"
    if kind is ErrorValue:
        return value.message
    if kind is Instance:
        hook = SHOW_OBJECT
        return hook(value) if hook else f"<{value.cls.name}>"
    if kind is ClassDef:
        return f"<class {value.name}>"
    if kind is Function:
        return f"<function {value.name}>"
    if kind is PyObject:
        return str(value.obj)
    return str(value)


SHOW_OBJECT = None  # set by interpreter.py: it can call a to_str method

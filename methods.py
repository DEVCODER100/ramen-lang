"""The methods of strings, lists, dicts, Options and Results.

TABLE says, for each type: method name -> (function, fewest arguments,
most arguments, type it gives back or None, does it change the value?).
The checker reads the same table, so both always agree.

The type a method gives back may use the letters of the container it is called on:
T is what a list or an Option holds (and the Ok of a Result), K and V are the key and
value of a dict, E is the Err of a Result. 'list[T]' on a list[int] means list[int].
PARAMS says what the arguments must be, with the same letters.
"""

from values import (NONE, Err, Ok, Some, base_type, equal, show, thaw)


class MethodError(Exception):
    """A method was used in a wrong way. The message says how."""


# ----- strings -----

def str_split(text, sep=None):
    if sep is not None:
        need(sep, str, "the separator")
    if sep == "":
        raise MethodError("split needs a separator that is not empty")
    return text.split(sep)


def str_join(sep, items):
    if base_type(items) is not list or any(type(i) is not str for i in items):
        raise MethodError("join needs a list of strings")
    return sep.join(items)


def str_replace(text, old, new):
    need(old, str, "the old text")
    need(new, str, "the new text")
    return text.replace(old, new)


def need(value, kind, what):
    if base_type(value) is not kind:
        raise MethodError(f"{what} must be a {kind.__name__}")
    return value


def text_method(function, count=1):
    """A str method whose arguments must all be strings."""
    def run(text, *arguments):
        for argument in arguments:
            need(argument, str, "the argument")
        return function(text, *arguments)
    return run


# ----- lists -----

def list_pop(items, index=-1):
    need(index, int, "the index")
    if not items:
        raise MethodError("cannot pop from an empty list")
    if not -len(items) <= index < len(items):
        raise MethodError(f"pop index {index} is out of range (length is {len(items)})")
    return items.pop(index)


def list_append(items, value):
    items.append(value)
    return NONE


def list_insert(items, index, value):
    need(index, int, "the index")
    items.insert(index, value)
    return NONE


def list_remove(items, value):
    for position, item in enumerate(items):
        if equal(item, value):
            del items[position]
            return NONE
    raise MethodError("the value is not in the list")


def list_index(items, value):
    for position, item in enumerate(items):
        if equal(item, value):
            return position
    raise MethodError("the value is not in the list")


def list_count(items, value):
    return sum(1 for item in items if equal(item, value))


def list_sort(items):
    try:
        items.sort()
    except TypeError:
        raise MethodError("sort needs items that can be compared "
                          "(all numbers or all strings)") from None
    return NONE


def list_reverse(items):
    items.reverse()
    return NONE


def list_extend(items, more):
    need(more, list, "the argument")
    items.extend(more)
    return NONE


def list_clear(items):
    items.clear()
    return NONE


def list_try_get(items, index):
    need(index, int, "the index")
    return Some(items[index]) if -len(items) <= index < len(items) else NONE


# ----- dicts -----

def dict_get(table, key, default=NONE):
    return table.get(key, default) if hashable(key) else default


def hashable(key):
    return type(key) in (int, float, str, bool)


def dict_pop(table, key, *default):
    if not hashable(key):
        raise MethodError("the key must be a number, string or bool")
    if key in table:
        return table.pop(key)
    if default:
        return default[0]
    raise MethodError(f"the key {show(key, True)} is not in the dict")


def dict_update(table, other):
    need(other, dict, "the argument")
    table.update(other)
    return NONE


def dict_clear(table):
    table.clear()
    return NONE


def dict_try_get(table, key):
    return Some(table[key]) if hashable(key) and key in table else NONE


# ----- Option and Result -----

def unwrap(value):
    if type(value) is Some or type(value) is Ok:
        return value.value
    if value is NONE:
        raise MethodError("called unwrap on None")
    raise MethodError(f"called unwrap on an Err: {show(value.value, True)}")


def unwrap_or(value, default):
    return value.value if type(value) in (Some, Ok) else default


def unwrap_err(value):
    if type(value) is Err:
        return value.value
    raise MethodError("called unwrap_err on an Ok")


MUT = True  # this method changes the value it is called on
SAFE = False

STR = {
    "len": (len, 0, 0, "int", SAFE),
    "upper": (str.upper, 0, 0, "str", SAFE),
    "lower": (str.lower, 0, 0, "str", SAFE),
    "strip": (str.strip, 0, 0, "str", SAFE),
    "split": (str_split, 0, 1, "list[str]", SAFE),
    "join": (str_join, 1, 1, "str", SAFE),
    "replace": (str_replace, 2, 2, "str", SAFE),
    "find": (text_method(str.find), 1, 1, "int", SAFE),
    "startswith": (text_method(str.startswith), 1, 1, "bool", SAFE),
    "endswith": (text_method(str.endswith), 1, 1, "bool", SAFE),
    "count": (text_method(str.count), 1, 1, "int", SAFE),
    "title": (str.title, 0, 0, "str", SAFE),
    "isdigit": (str.isdigit, 0, 0, "bool", SAFE),
}

LIST = {
    "len": (len, 0, 0, "int", SAFE),
    "append": (list_append, 1, 1, None, MUT),
    "pop": (list_pop, 0, 1, "T", MUT),
    "insert": (list_insert, 2, 2, None, MUT),
    "remove": (list_remove, 1, 1, None, MUT),
    "extend": (list_extend, 1, 1, None, MUT),
    "sort": (list_sort, 0, 0, None, MUT),
    "reverse": (list_reverse, 0, 0, None, MUT),
    "clear": (list_clear, 0, 0, None, MUT),
    "index": (list_index, 1, 1, "int", SAFE),
    "count": (list_count, 1, 1, "int", SAFE),
    "try_get": (list_try_get, 1, 1, "Option[T]", SAFE),
    "copy": (thaw, 0, 0, "list[T]", SAFE),
}

DICT = {
    "len": (len, 0, 0, "int", SAFE),
    "get": (dict_get, 1, 2, "V", SAFE),
    "try_get": (dict_try_get, 1, 1, "Option[V]", SAFE),
    "keys": (lambda table: list(table.keys()), 0, 0, "list[K]", SAFE),
    "values": (lambda table: list(table.values()), 0, 0, "list[V]", SAFE),
    "items": (lambda table: [[k, v] for k, v in table.items()], 0, 0, "list", SAFE),
    "pop": (dict_pop, 1, 2, "V", MUT),
    "update": (dict_update, 1, 1, None, MUT),
    "clear": (dict_clear, 0, 0, None, MUT),
    "copy": (thaw, 0, 0, "dict[K, V]", SAFE),
}

OPTION = {
    "is_some": (lambda v: type(v) is Some, 0, 0, "bool", SAFE),
    "is_none": (lambda v: v is NONE, 0, 0, "bool", SAFE),
    "unwrap": (unwrap, 0, 0, "T", SAFE),
    "unwrap_or": (unwrap_or, 1, 1, "T", SAFE),
}

RESULT = {
    "is_ok": (lambda v: type(v) is Ok, 0, 0, "bool", SAFE),
    "is_err": (lambda v: type(v) is Err, 0, 0, "bool", SAFE),
    "unwrap": (unwrap, 0, 0, "T", SAFE),
    "unwrap_or": (unwrap_or, 1, 1, "T", SAFE),
    "unwrap_err": (unwrap_err, 0, 0, "E", SAFE),
}

# What the arguments must be (only the ones that are checked), per container type.
PARAMS = {
    "list": {"append": ("T",), "insert": ("int", "T"), "remove": ("T",),
             "extend": ("list[T]",), "index": ("T",), "count": ("T",)},
    "dict": {"get": ("K",), "try_get": ("K",), "pop": ("K",), "update": ("dict[K, V]",)},
    "Option": {"unwrap_or": ("T",)},
    "Result": {"unwrap_or": ("T",)},
}

# The letters each container type gives its type arguments, in order.
LETTERS = {"list": "T", "Option": "T", "dict": "KV", "Result": "TE"}

TABLE = {"str": STR, "list": LIST, "dict": DICT, "Option": OPTION, "Result": RESULT}


def table_for(value):
    """The method table for a value, or None."""
    kind = base_type(value)
    if kind is str:
        return STR
    if kind is list:
        return LIST
    if kind is dict:
        return DICT
    if kind is Some or value is NONE:
        return OPTION
    if kind is Ok or kind is Err:
        return RESULT
    return None

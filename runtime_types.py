"""Run-time check of a value against a written type, looking inside the container.

values.has_type only looks at the first word (list[int] is checked as list). This module
goes one step further for the places that need it: a typed `let` whose value the checker
could not vouch for, and the call from loose code into an annotated function.
It checks every item of a list, every key and value of a dict, and what is inside
Some/Ok/Err. It does not change or copy anything.
"""

from checker import split_type
from values import Err, Ok, Some, base_type, has_type, type_name


SIMPLE = {"int": int, "float": float, "str": str, "bool": bool}


def all_of_type(items, wanted):
    """Is every one of these exactly an int (or float, str, bool)? Fast: no Python loop."""
    simple = SIMPLE.get(wanted)
    return simple is not None and set(map(type, items)) <= {simple}


def mismatch(value, wanted):
    """None when the value fits the type; otherwise words for what is wrong,
    such as 'item 2 is str' (or 'it is str' when the first word already differs)."""
    if not wanted or wanted == "any":
        return None
    kind, inside = split_type(wanted)
    if not has_type(value, kind):
        return f"it is {type_name(value)}"
    if not inside:
        return None
    actual = base_type(value)
    if actual is list:
        if all_of_type(value, inside[0]):
            return None
        return first_problem(((f"item {number}", item, inside[0])
                              for number, item in enumerate(value)))
    if actual is dict:
        if all_of_type(value, inside[0]) and all_of_type(value.values(), inside[1]):
            return None
        return first_problem(
            part for key, item in value.items() for part in (
                (f"key {key!r}", key, inside[0]), (f"the value of {key!r}", item, inside[1])))
    if actual is Some:
        return first_problem([("the value inside Some", value.value, inside[0])])
    if actual is Ok:
        return first_problem([("the value inside Ok", value.value, inside[0])])
    if actual is Err and len(inside) == 2:
        return first_problem([("the value inside Err", value.value, inside[1])])
    return None


def first_problem(parts):
    for where, value, wanted in parts:
        problem = mismatch(value, wanted)
        if problem:
            return f"{where} is {problem[6:]}" if problem.startswith("it is ") \
                else f"{where}: {problem}"
    return None

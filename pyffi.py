"""The bridge to Python: 'pyimport requests' lets RAMEN use any Python library.

Numbers, strings, True/False, lists and dicts are turned into their
Python twins and back. Anything else (a numpy array, a web response ...)
stays a Python object that RAMEN can hold, pass around and call methods on.

This is NOT limited by an allow list. A RAMEN program that uses pyimport
can do anything Python can. Only run programs you trust.
"""

import importlib
import os
import re
import shlex
import sys

from values import INT_MAX, INT_MIN, NONE, Err, ErrorValue, Ok, PyObject, Some, base_type


class BridgeError(Exception):
    """Something went wrong while talking to Python."""


INSTALL_MARKER = ".ramen-install"  # install.sh writes this file next to the venv it makes


def pip_command(name):
    """The command that installs a Python module where THIS RAMEN can import it. An installed
    RAMEN has its own environment, so there the plain `python` would be the wrong one."""
    python = "python"
    if os.path.isfile(os.path.join(os.path.dirname(sys.prefix), INSTALL_MARKER)):
        python = shlex.quote(sys.executable)
    return f"{python} -m pip install {name}"


def load(name):
    """Import a Python module by name, with a friendly message if it fails."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*", name):
        raise BridgeError(f"{name!r} is not a valid Python module name")
    try:
        return importlib.import_module(name)
    except ImportError:
        raise BridgeError(f"cannot import the Python module {name!r}: it is not "
                          f"installed (try: {pip_command(name)})") from None
    except Exception as error:
        raise BridgeError(f"importing the Python module {name!r} failed: "
                          f"{type(error).__name__}: {error}") from None


def to_python(value):
    """RAMEN value -> Python value."""
    if value is NONE:
        return None
    kind = base_type(value)
    if kind in (bool, int, float, str):
        return value
    if kind is list:
        return [to_python(item) for item in value]
    if kind is dict:
        return {to_python(key): to_python(item) for key, item in value.items()}
    if kind is PyObject:
        return value.obj
    if kind is Some:
        return to_python(value.value)
    if kind is ErrorValue:
        return value.message
    if kind in (Ok, Err):
        raise BridgeError("a Result cannot be given to Python (use .unwrap())")
    raise BridgeError(f"a {kind.__name__} cannot be given to Python")


def from_python(obj):
    """Python value -> RAMEN value."""
    if obj is None:
        return NONE
    kind = type(obj)
    if kind is int and not INT_MIN <= obj <= INT_MAX:
        raise BridgeError("integer overflow: a number from Python does not fit "
                          "in 64 bits")
    if kind in (bool, int, float, str):
        return obj
    if kind in (list, tuple, set, frozenset):
        return [from_python(item) for item in obj]
    if kind is dict:
        try:
            return {key if type(key) in (int, float, str, bool) else str(key):
                    from_python(item) for key, item in obj.items()}
        except Exception:
            return PyObject(obj)
    if kind.__module__.startswith("numpy") and getattr(obj, "ndim", None) == 0 \
            and hasattr(obj, "item"):
        return from_python(obj.item())  # numpy numbers
    return PyObject(obj)


def raw(target):
    return target.obj if type(target) is PyObject else target


def get_attr(target, name):
    try:
        return from_python(getattr(raw(target), name))
    except AttributeError:
        raise BridgeError(f"the Python object has no attribute {name!r}") from None
    except Exception as error:
        raise BridgeError(f"Python error: {type(error).__name__}: {error}") from None


def set_attr(target, name, value):
    try:
        setattr(raw(target), name, to_python(value))
    except Exception as error:
        raise BridgeError(f"Python error: {type(error).__name__}: {error}") from None


def call(function, args, what):
    if not callable(function):
        raise BridgeError(f"{what} is not something Python can call")
    try:
        return from_python(function(*[to_python(arg) for arg in args]))
    except BridgeError:
        raise
    except Exception as error:
        raise BridgeError(f"Python error in {what}: "
                          f"{type(error).__name__}: {error}") from None


def call_function(module, name, args):
    try:
        function = getattr(module, name)
    except AttributeError:
        raise BridgeError(f"the Python module has no function {name!r}") from None
    return call(function, args, name)


def call_method(target, name, args):
    try:
        function = getattr(raw(target), name)
    except AttributeError:
        raise BridgeError(f"the Python object has no method {name!r}") from None
    return call(function, args, name)


def get_item(target, key):
    try:
        return from_python(raw(target)[to_python(key)])
    except Exception as error:
        raise BridgeError(f"Python error: {type(error).__name__}: {error}") from None


def set_item(target, key, value):
    try:
        raw(target)[to_python(key)] = to_python(value)
    except Exception as error:
        raise BridgeError(f"Python error: {type(error).__name__}: {error}") from None


def iterate(target):
    try:
        return [from_python(item) for item in raw(target)]
    except Exception as error:
        raise BridgeError(f"Python error: {type(error).__name__}: {error}") from None


def length(target):
    try:
        return len(raw(target))
    except Exception as error:
        raise BridgeError(f"Python error: {type(error).__name__}: {error}") from None

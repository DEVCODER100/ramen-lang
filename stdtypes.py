"""The types of the standard library (math, io, os, sys, time, random), for the checker.

A function that gives back nothing useful (write_file, sleep, exit ...) has no entry:
its result is "unknown", and it is fine to write such a call on its own line.
json and http answers are not typed here: their shape is only known when the program runs,
so they enter typed code through a checked `let` (let data: dict[str, int] = json.parse(...)).
The types of the module-level values (math.pi) are in VALUES.
"""



def same_number(types):
    """abs: a number gives back the same kind of number."""
    return types[0] if len(types) == 1 and types[0] in ("int", "float") else None


def env_result(types):
    """env(name, default): a str, or the default when it is a str. Without a default the
    answer may be None, which is not a str."""
    return "str" if len(types) == 2 and types[1] == "str" else None


def choice_result(types):
    if len(types) == 1 and types[0] and types[0].startswith("list[") and types[0].endswith("]"):
        inside = types[0][5:-1]
        return None if inside == "any" else inside
    return None


ENV_ARGS = {"args": "list[str]", "env": env_result}

FUNCTIONS = {
    "math": {"sqrt": "float", "pow": "float", "floor": "int", "ceil": "int",
             "abs": same_number, "sin": "float", "cos": "float", "tan": "float",
             "log": "float", "exp": "float"},
    "io": {"read_file": "str", "exists": "bool", "input": "str"},
    "os": {**ENV_ARGS, "cwd": "str", "exists": "bool", "listdir": "list[str]"},
    "sys": dict(ENV_ARGS),
    "time": {"now": "float", "format": "str"},
    "random": {"random": "float", "randint": "int", "choice": choice_result},
}

VALUES = {"math": {"pi": "float", "e": "float"}, "sys": {"platform": "str"}}

MODULES = set(FUNCTIONS) | set(VALUES)


def return_type(module, member, argument_types):
    """The type a call like math.sqrt(x) gives back, or None when it is not known."""
    result = FUNCTIONS.get(module, {}).get(member)
    return result(argument_types) if callable(result) else result


def value_type(module, member):
    """The type of a module value such as math.pi, or None."""
    return VALUES.get(module, {}).get(member)

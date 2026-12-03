"""The ONLY parts of Python that a RAMEN program is allowed to use.

To allow something new, add it here. Nothing else can be reached.
"""

import json
import math

MAX_FACTORIAL = 1000  # bigger ones take far too long


def factorial(n):
    if n > MAX_FACTORIAL:
        raise ValueError(f"factorial is limited to {MAX_FACTORIAL}")
    return math.factorial(n)


ANY = (int, str, bool, list)

# module -> function name -> (Python function, allowed types of each argument)
ALLOWED = {
    "math": {
        "isqrt": (math.isqrt, [(int,)]),  # whole-number square root
        "gcd": (math.gcd, [(int,), (int,)]),
        "lcm": (math.lcm, [(int,), (int,)]),
        "factorial": (factorial, [(int,)]),
    },
    "json": {
        "dumps": (json.dumps, [ANY]),  # value -> JSON text
        "loads": (json.loads, [(str,)]),  # JSON text -> value
    },
}


def is_ramen_value(value):
    """RAMEN has no decimals, 'null' or dictionaries (yet)."""
    if type(value) is list:
        return all(is_ramen_value(item) for item in value)
    return type(value) in (int, str, bool)

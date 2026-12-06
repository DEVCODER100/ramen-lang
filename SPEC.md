# RAMEN language specification (v0.2.0)

This file is the single source of truth for what RAMEN programs mean. The tree walker
(`interpreter.py`), the bytecode VM (`vm.py`) and the native backend (`native.py`) must all
follow it. If a backend disagrees with this file, the backend has a bug.

Every `ramen` block below that is followed by an `Output:` block is run by
`tests/test_guide.py` on **both** the tree walker and the VM. The statements are checked by
tests, not by hope. For a short, practical page for AI models, see [GUIDE.md](GUIDE.md).

## 1. Integers

- An `int` is a **64-bit signed** number: -9223372036854775808 to 9223372036854775807.
- If any operation gives a value outside that range, the program stops with the runtime
  error `integer overflow`. Nothing ever wraps around. The operations are `+ - * //`, `%`,
  unary `-`, `int(...)`, `parse_int` (which returns `Err` instead), a number written in the
  source, `json.parse`, and numbers coming from `pyimport`.
- A number too big for 64 bits written in the source is an error **only when its line
  runs**, not when the file is read. `check` does not see it.
- `-9223372036854775808` is a valid literal. `-(-9223372036854775808)` overflows.
- `/` always gives a `float`. `//` and `%` **round down** (floor), like Python, not toward zero:

```ramen
print(7 / 2, 4 / 2)
print(7 // 2, -7 // 2, 7 // -2)
print(7 % 3, -7 % 3, 7 % -3)
print(int(-3.9), round(2.5), round(3.5))
```

Output:

```text
3.5 2.0
3 -4 -4
1 2 -2
-3 2 4
```

- `a // b` and `a % b` always satisfy `a == (a // b) * b + a % b`.
- `int(x)` of a float **truncates** toward zero. `round` rounds halves to the even number.
- Dividing by zero (`/`, `//`, `%`, for ints and floats) is the runtime error `division by zero`.
- A `float` is an IEEE 754 double. There is no float limit error: a float literal that is too
  big becomes `inf`. There are no exponent literals (`1e3` is a syntax error).
- Mixing `int` and `float` gives a `float`.

## 2. Truthiness

`if`, `while`, `not`, `and`, `or`, comprehension filters and `assert` accept **any** value.

These values are **false**: `False`, `None`, `0`, `0.0`, `""`, `[]`, `{}`.
Every other value is true. That includes `Some(0)`, `Ok(0)`, `Err("x")` and every class instance.

```ramen
for v in [0, 0.0, "", [], {}, None, False, 1, "a", [0], Some(0)]:
    if v:
        print("true", v)
    else:
        print("false", v)
```

Output:

```text
false 0
false 0.0
false 
false []
false {}
false None
false False
true 1
true a
true [0]
true Some(0)
```

- `not x` always gives a `bool`.
- `a and b` and `a or b` give **one of their operands**, not a `bool`. They stop early:
  `a and b` gives `a` if `a` is false, else `b`. `a or b` gives `a` if `a` is true, else `b`.
  The right side is not run when it is not needed.

```ramen
print(1 and 0, 0 or None, "x" and "y", None or 3, not [])
```

Output:

```text
0 None y 3 True
```

## 3. Equality and comparison

- `==` and `!=` never fail. Values of different kinds are simply not equal.
- `int` and `float` compare by value: `1 == 1.0` is `True`.
- `bool` is **not** a number: `True == 1` and `False == 0` are `False`.
- `None` is not equal to anything except `None`.
- Lists, dicts, `Some`, `Ok` and `Err` are equal when their contents are equal (deep).
  Class instances are equal only when they are the same object.
- A `float` NaN is not equal to itself.
- `<  >  <=  >=` work only on two numbers or two strings. Anything else is a type error
  (`check` finds it when the types are known, `run` otherwise). Strings compare by code point.
- Comparisons do **not** chain: `1 < 2 < 3` is a syntax error.

```ramen
print(1 == 1.0, True == 1, "1" == 1, [1, 2] == [1, 2], None == False)
print(Some(1) == Some(1), Some(1) == None, "a" < "b")
```

Output:

```text
True False False True False
True False True
```

## 4. Scoping

- A file has one **global** scope. Each function call has its own **local** scope.
  Loops, `if`, `try` and `match` do **not** create a scope: a name made with `let` inside
  them is still visible after them in the same function.
- `let x = v` makes a name that cannot change. `let mut x = v` makes one that can
  (`x = v`, `x += v`). Changing a `let` name is a runtime error.
- A second `let x` for a name that already exists **in the same scope** replaces it, even
  inside an `if` or a loop. It does not make a new inner variable. This is the current
  behaviour; do not rely on it for shadowing.
- Parameters and loop variables cannot be changed (their contents can).
- A function may **read** a global variable, also one made *after* the function was written
  (as long as it exists when the function is called). A function may **not** change a
  global: `a = 2` for a global `a` is a runtime error.
- A function that makes a `let` makes a new local; the global of the same name is untouched.
- A variable keeps its first type. The checker reports `x = "a"` after `let mut x = 1`.

```ramen
let x = 1
if True:
    let y = 5
print(y)
fn read():
    return later
let later = 7
fn local():
    let x = 99
    return x
print(read(), local(), x)
```

Output:

```text
5
7 99 1
```

## 5. Values and functions

- Values: `int float str bool None`, lists, dicts, `Some(x)`, `Ok(x)`, `Err(e)`, `Error(m)`
  and class instances. There are no tuples and no sets.
- `str(x)` gives the text a value prints as. A string inside a list or dict prints with
  Python-style single quotes: `['a']`.
- A **function is not a value**. Its name can be called, but it cannot be stored in a
  variable, put in a list or passed to another function. A name that is only a function
  (`print(f)`) is the runtime error `variable 'f' does not exist`.
- Calls take **positional arguments only**. There are no keyword arguments (`f(b=2)` is a
  syntax error) and no default values. A call with the wrong number of arguments is a type error (`check` finds it).
- Calls may be nested at most 100 deep. A deeper call is a runtime error that `try` can catch.

## 6. The error model

There are three stages, and each has a type name in the message and in `--json`.

| Stage | Error type | When | Found by |
|---|---|---|---|
| Reading | `SyntaxError` | bad characters, bad structure | `check`, `run` |
| Checking | `TypeError` | a type mismatch the checker can prove | `check`, `run` |
| Running | `RuntimeError` | everything else: overflow, division by zero, bad index, missing key, missing variable, `raise`, `assert`, library failure | `run` only |

- `run` stops at the **first** error. `check` reports **every** problem of one kind: all the
  syntax errors, or else all the type errors (at most 20).
- Every error carries a `line` and `column` (counted from 1) when known, a `message` and a `fix`.
- **Every** runtime error can be caught by `try ... except e:` — including `integer overflow`,
  `division by zero`, index and key errors, a failing library call, and a call nested too deeply.
  `e.message` is the message text. `e.line` is the line it happened on.
- `raise "text"` and `raise Error("text")` both make a runtime error with that message.
  A bare `raise` inside `except` raises it again. `finally` always runs.
- `assert cond, "m"` fails with `assertion failed: m` when `cond` is false.
- A Python exception must never escape the implementation. If one does (for example a
  `ValueError`), that is a bug in RAMEN, not an error in the program. There is no catch-all
  that turns it into a RAMEN error.
- Library failures are reported as `RuntimeError: <name> failed: <reason>`.
- The exit code is 0 for success, 1 for any error.

```ramen
try:
    print(9223372036854775807 + 1)
except e:
    print("caught:", e.message[:16])
try:
    print([1][5])
except e:
    print("caught:", e.message)
```

Output:

```text
caught: integer overflow
caught: index 5 is out of range (length is 1)
```

## 7. Missing values: `get`, `try_get`, `Option`

- `d[key]` and `items[i]` are errors when the key or index does not exist.
- `d.get(key)` gives the value, or `None` when the key is missing. `d.get(key, default)`
  gives `default`. **`get` does not return an `Option`.** This is deliberate: a value stored
  as `None` and a missing key cannot be told apart with `get`.
- When the difference matters, use `d.try_get(key)` or `items.try_get(i)`. They return
  `Some(value)` or `None` (an `Option`) and work with `match`, `is_some`, `unwrap_or`.

```ramen
let d = {"a": 1}
print(d.get("a"), d.get("b"), d.get("b", 0))
print(d.try_get("a"), d.try_get("b"), [5, 6].try_get(9))
```

Output:

```text
1 None 0
Some(1) None None
```

## 8. Backends

- The tree walker (`--tree`) and the bytecode VM (default) must give **identical output and
  identical errors** (same message, line and column) for every program. The test suite runs
  every program on both.
- The native backend (`--native`, needs `llvmlite`) supports only part of the language
  (integers). It must refuse what it cannot do with a `NativeError` on the right line, and
  it follows the integer rule: overflow stops the program. Its other rules are not checked
  against this file yet.

## 9. Decisions

Small questions that were open, and what v0.2.0 decided. Each can be revisited in a later
version; until then these are the rules.

| Question | Decision | Why |
|---|---|---|
| Does `dict.get` return an `Option`? | **No.** It returns the value or `None`. `try_get` is the `Option` version. | `try_get` already exists, so both needs are met. Changing `get` would break every lesson and example. |
| Are `and` / `or` bool-only? | **No.** They accept any value and return an operand. | Chosen by the language author on 2026-12-06, together with the truthiness list above. |
| Do functions become values? | **Not in v0.2.0.** | It needs a new value kind, a call-by-value opcode, closure rules and changes in the checker, VM and native backend. Planned for a later version. |
| Do keyword arguments come in? | **Not in v0.2.0.** | Needs parser, checker and both backends to agree on name matching and defaults. Planned for a later version, together with default values. |
| `//` and `%` on negative numbers | **Floor**, like Python. | Chosen by the language author on 2026-12-06. |
| Block scope for `let` | **None.** Names live until the end of the function or file. | It is how the implementation works today; documented, not endorsed. |

## 10. Known gaps

These are bugs or surprises that are written down so that nobody is confused by them. They
are not part of the language contract and may change.

- `check` passes `print(f)` for a function `f`, and the error appears only at run time as
  `variable 'f' does not exist`, which is misleading.
- `json.parse` of a number with 4300 or more digits leaks Python's own message text.
- `str({...})` and `str([...])` use Python-style single quotes.

# RAMEN language specification (v0.8.0)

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
  (`x = v`, `x += v`). Changing a `let` name is a runtime error in loose code, and a check
  error in an annotated function (section 14, rule 7).
- A second `let x` for a name that already exists **in the same scope** replaces it, even
  inside an `if` or a loop. It does not make a new inner variable. This is the current
  behaviour; do not rely on it for shadowing.
- Parameters and loop variables cannot be given a new value (section 6 says when their contents can change).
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

### `-> None`: a function that returns nothing

- A function that gives back nothing is declared `fn main() -> None:`. It ends without
  `return`, or with a bare `return`.
- `return None` and `return value` inside a `-> None` function are **type errors**.
- A call to a `-> None` function can only be written **on its own line**. Using it as a value
  (`let x = f()`, `print(f())`, `return f()`, an argument) is a type error, in loose and
  annotated code alike (as for `append`).
- `None` after `->` is a type only there. It cannot be used for `let`, parameters or inside
  `list[...]`; the value `None` and `Option`'s `None` are unchanged.
- A function is **annotated** only when every parameter has a type **and** it has an explicit
  `->` return type. `fn main() -> None:` is annotated; `fn main():` stays loose.
- **`init` is always `-> None`.** A method called `init` inside a class returns nothing, so
  the `->` may be left out (writing `-> None` is allowed). It counts as annotated when every
  parameter after `self` has a type, **including an `init` with no parameters but `self`**, so
  a loose caller's arguments are checked at the border (section 14, rule 5) and its body is
  strict. A value returned from `init` is a type error, in loose and annotated code alike.
- **Return rules.** A function with a `->` type other than `None` must end in a `return` on
  every path (`promises to return ...`; this applies to loose functions that write a `->`
  type too). In an **annotated** function a bare `return` is a type error
  (`this function returns int, so return needs a value`); loose code is not checked here.
- **Reachability.** "Every path" means every *reachable* path. Code after `return`, `raise`,
  `break` or `continue` in the same block can never run and is ignored by this rule. A
  `while True:` loop with no reachable `break` for that loop never ends normally, so nothing
  after it needs a `return`; with a `break` it can end. A `break` inside a nested loop ends
  only that inner loop. Any other `while` and every `for` can end (the condition can be false,
  the list can be empty). An `if` ends normally when either branch does (or has no `else`);
  a `match` that handles every case ends normally when one of its cases does.

### Typed containers (types with type arguments)

- `list`, `dict`, `Option` and `Result` can say what is inside, written like Python:
  `list[int]`, `list[list[str]]`, `dict[str, int]`, `Option[int]`, `Result[int, str]`,
  `list[Point]` (a class name). They work in `let`, parameters and return types.
  Other types take no arguments (`int[str]` is a syntax error), and the number is fixed:
  `list[]`, `dict[int]` and `list[int, str]` are syntax errors.
- A plain `list`, `dict`, `Option` or `Result` means **contents unknown**. It fits any
  `list[...]` and the other way round, so old code keeps working. A dict key must be an
  `int`, `float`, `str` or `bool`.
- This is a **checker-only** feature. At run time only the first word is checked
  (`let xs: list[int] = ...` is checked as `list`); nothing is checked per element.
- What the checker knows: `xs[0]` and `for x in xs` give the element type of `xs: list[int]`;
  for a `dict[K, V]`, `d[k]` is a `V` and `for k in d` gives a `K`. Literals have a type:
  `[1, 2]` is `list[int]`, `{"a": 1}` is `dict[str, int]`, `Some(1)` is `Option[int]`,
  `Ok(1)` is `Result[int, any]` (`any` means unknown), `parse_int(s)` is `Result[int, str]`, `range(n)` is
  `list[int]`, `str.split()` is `list[str]`.
  A mixed list (`[1, "a"]`) or an empty one (`[]`) has unknown contents. `case Some(x)` on an
  `Option[int]` makes `x` an `int`.
- Wrong use is a type error when it **puts** a wrong value in: `let xs: list[int] = ["a"]`,
  `xs.append("a")`, `xs.insert(0, "a")`, `xs.extend(["a"])`, `xs[0] = "a"`, `d["k"] = "a"` on a
  `dict[str, int]`, `return ["a"]` from `-> list[int]`, or giving a `list[str]` to a parameter
  that wants `list[int]`. A **question** is never an error, because it has a fine answer:
  `xs.count("a")` is `0`, `d.get(5)` is `None`, `[1] + ["a"]` is a list of unknown contents.
- `xs.pop()` is an `int` and `d.pop(k)` a `V`. `d.try_get(k)` is an `Option[V]`. `d.get(k)`
  has **no known type** (it gives `None` for a missing key, so `case None` must stay possible);
  `d.get(k, default)` is a `V` when the default fits. In annotated code (section 14) `get`
  returns an `Option[V]`.
- Contents are compared exactly for lists and dicts (they can change): a `list[Dog]` is **not**
  a `list[Animal]`. `Option` and `Result` are read-only, so `Option[Dog]` fits `Option[Animal]`.
  A list written out as `[Dog()]` may be given to `list[Animal]`.
- An unannotated `let mut xs = [1, 2]` keeps **unknown contents**, so it may hold anything
  later. An unannotated `let xs = [1, 2]` (frozen) is a `list[int]`. Write
  `let mut xs: list[int] = [1, 2]` to get the strict checking for a changeable list. Inside
  an annotated function `let mut` keeps the full type (section 14).

```ramen
fn total(xs: list[int]) -> int:
    let mut sum = 0
    for x in xs:
        sum = sum + x
    return sum

let scores: list[int] = [90, 75]
let table: dict[str, list[int]] = {"a": [1, 2]}
print(total(scores), table["a"][1])
```

Output:

```text
165 2
```

### The typed tree and `ramen types`

For every **annotated** function (every parameter has a type and there is a `->` return type,
which may be `-> None`; a method counts when everything except `self` is written), the checker can record the type it found for every
expression and every variable. This record is the typed tree. Loose code is not recorded at
all. Annotated code is also checked by the strict rules of section 14, so a file with unknown
types in an annotated function is reported as an error and has no typed tree.

- A type is written like an annotation (`int`, `list[int]`, `Option[int]`, a class name).
  **`?` means unknown** (`null` in JSON): the checker could not tell. In annotated code the
  only unknown expressions left are the ones section 14 allows, such as a bare `return`.
- An empty `[]` or `{}` written where a type is declared gets that type
  (`let xs: list[int] = []` records `[]` as `list[int]`). Without a declaration it is `list`
  (contents unknown).
- `ramen types file.rmn` prints, for each annotated function, its variables and then each
  source line with the expressions on it and their types (`x + 1 : int`). `--json` prints
  `{"ok": true, "file", "functions": [{function, line, parameters, return_type, variables,
  expressions: [{line, text, type}]}]}`. A file with errors prints them like `check` (exit 1).
- `x += 1` is recorded as `x + 1`, because that is how it is stored in the tree.

## 6. Mutability and frozen values

- `let x = v` makes a **frozen value**. `let` stores a frozen, deep copy of `v`, unless `v` is
  already frozen (then the same frozen value is shared). A frozen list, dict or object can
  never be changed: not through `x`, not through another name, not inside a function it is
  passed to. Frozen is deep: a list inside a frozen list is frozen too, and so are the
  fields of a frozen object and the objects inside a frozen list.
- Changing a frozen value is the runtime error `cannot change 'x': the value is frozen`. The
  name is the variable the change went through (a parameter name, `self` for a method, ...).
  The message suggests a `.copy()` or `let mut`.
- `let x = v` also stops `x` being given a new value. `let mut x = v` allows `x = v` and
  `x += v`.
- `let mut x = v` keeps `v` as it is and needs a changeable value. If `v` is frozen, it is
  an error (`cannot make 'x' with 'let mut'`): write `let mut x = v.copy()`.
- `.copy()` exists for lists, dicts and objects. It makes a deep, changeable copy
  (an object's own `copy` method wins, if the class has one).
- Because `let` copies a changeable value, `let b = m` (with `m` from `let mut`) gives `b` its
  own frozen copy. `m` stays changeable and later changes to `m` do not show in `b`.
- A value that is not bound by `let` yet (a literal, a result of a call, a slice, `a + b`,
  `sorted(a)`, `.keys()`) is a new changeable value. Inside such a value, parts that came
  from a frozen value are still frozen. `let mut` values are never frozen by anything.
- A parameter or loop variable cannot be given a new value (`n = 3` is an error). Its value
  is changeable or frozen like any other value.
- A `let mut` name can never hold a frozen value: `z = a` with a frozen `a` is an error
  (`cannot give 'z' a frozen value`), like `let mut z = a`. Use `z = a.copy()`.
- `pyimport` objects are never frozen, because they belong to Python: Python's own methods
  are not checked. A `let` name still refuses `r.x = v` (the old name rule), a `let mut` name allows it.
- A class body's `let tags = []` is a default for each new object. The field follows the
  object: it is changeable in a `let mut` object and frozen in a `let` object.
- Strings, numbers, `bool` and `None` never change. `s[i] = v` on a string is an error.
- Frozen lists and dicts behave like ordinary ones everywhere else: `==`, `in`, indexing,
  slicing, loops, printing, JSON and the standard library read them as usual.

```ramen
fn grow(xs):
    xs.append(9)

let a = [1, [2]]
try:
    grow(a)
except e:
    print(e.message[:34])
let mut m = [1]
let b = m
m.append(2)
print(m, b)
let mut c = a.copy()
c.append(5)
c[1].append(6)
print(c, a)
try:
    let mut d = a
except e:
    print(e.message[:30])
```

Output:

```text
cannot change 'xs': the value is f
[1, 2] [1]
[1, [2, 6], 5] [1, [2]]
cannot make 'd' with 'let mut'
```

## 7. Classes and Option / Result

- A class has fields (`let name = value`) and methods (`fn name(self, ...)`). `Name(args)`
  makes an object and runs `init` if there is one. `class B(A):` inherits fields and methods;
  a method of `B` replaces the one of `A` with the same name.
- `type(x)` gives the class name. Objects are equal only when they are the same object.
- `Some(x)` and `None` make an `Option`. `Ok(x)` and `Err(e)` make a `Result`. `Error(m)` makes
  an error value with a `message`. `match` takes them apart with `case Some(n):`, `case None:`,
  `case Ok(v):`, `case Err(e):`.
- `type(None)` is `Option`, the same as for `Some(x)`.

```ramen
class Animal:
    let legs = 4
    fn init(self, name):
        self.name = name
    fn speak(self):
        return self.name + " ..."
class Dog(Animal):
    fn speak(self):
        return self.name + " woof"
let d = Dog("Rex")
print(d.speak(), d.legs, type(d))
match Some(3):
    case Some(n):
        print("some", n)
    case None:
        print("none")
print(Ok(2), Err("bad"), Error("m").message)
```

Output:

```text
Rex woof 4 Dog
some 3
Ok(2) Err('bad') m
```

## 8. Modules

- `import name` runs `name.rmn` once (a second `import` reuses it) and gives its names as
  `name.f`. `from name import f, g` copies those names. Two files that import each other
  are an error.
- Search order for `name.rmn`, first match wins: (1) the folder of the file that imports,
  then its `lib/`; (2) for each of the starting file's folder, the current folder and the
  RAMEN folder: `lib/`, `packages/`, and every `packages/<package>/` with its `lib/`.
- Files are searched **before** the built-in library (`io math random time json os sys http`),
  so a file called `math.rmn` hides the built-in `math`.
- `import` is only allowed at the top level of a file, not inside a block.
- `pyimport name` loads any Python library. Its values are converted when they are numbers,
  strings, lists and dicts; anything else is a wrapped Python object. Python code is **not
  sandboxed**.

## 9. The error model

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
- When whoever reads the output stops early (`ramen run file.rmn | head -1`), the program ends
  quietly, like other Unix tools: no message, exit code 141 in a shell (on Windows: 1 from
  `ramen`; a compiled program just finishes).
- Text format, printed to stderr: `<Type>: <message>`, then `  --> file, line L, column C`,
  the source line with a `^` under the column, and `Fix: <hint>`. Errors inside functions
  also print a stack trace.
- `--json` format: both `check --json` and `run --json` print, to stdout, one report
  `{"ok": bool, "file": ..., "errors": [error, ...]}`. Each error is an object with `type`,
  `line`, `column`, `message`, `fix`, `file`, `trace` and `function`. `run --json` stops at the
  first error, so `errors` has one entry. When the program succeeds, `run --json` prints
  `{"ok": true, ..., "errors": []}`. The report is always the last line of stdout, on its own
  line (a newline is printed first if the program left a line unfinished, e.g. an `input()`
  prompt). `exit(n)` ends the program, and the report has `ok` true only for `n` = 0.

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

## 10. Missing values: `get`, `try_get`, `Option`

- `d[key]` and `items[i]` are errors when the key or index does not exist.
- `d.get(key)` gives the value, or `None` when the key is missing. `d.get(key, default)`
  gives `default`. **In loose code `get` does not return an `Option`** (annotated code does, see section 14). This is deliberate: a value stored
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

## 11. Limits

| Limit | Value | When it is hit |
|---|---|---|
| Call depth | 100 nested calls | runtime error, catchable |
| `range(...)` | at most 1,000,000 numbers | runtime error `range is too big` |
| Result of `+` and `*` on strings or lists | at most 10,000,000 items | runtime error `the result is too big` |
| Integers | 64-bit signed | `integer overflow` (section 1) |
| Errors listed by `check` | at most 20 | the rest are not shown |

```ramen
try:
    for i in range(1000001):
        pass
except e:
    print(e.message)
```

Output:

```text
range is too big (limit 1000000)
```

## 12. Backends

- The tree walker (`--tree`) and the bytecode VM (default) must give **identical output and
  identical errors** (same message, line and column) for every program. The test suite runs
  every program on both.
- The native backend (`--native`, needs `llvmlite`) supports only part of the language
  (integers). It must refuse what it cannot do with a `NativeError` on the right line, and
  it follows the integer rule: overflow stops the program. Its other rules are not checked
  against this file yet.

### Native subset v1

The subset is what a future compiler will support first. `ramen check --native file.rmn`
lists every function of the file as **compilable** or **not compilable**, with the reasons. It
only reads the program (it never runs it) and builds nothing. `native.py` (the old integer-only
LLVM backend) is not touched. A function is compilable when it is **annotated** and **strict**
(section 14: the file has no type errors) and uses only the following. Everything not listed
here is outside the subset; each such use gives a reason naming the construct, with its line.

- **Types.** `int`, `float`, `bool`, `str`, `list[T]`, `Option[T]`, `Result[T, E]`, where `T`
  and `E` are themselves in this list. `-> None` is allowed. Every parameter, return type,
  variable and expression of the function must have one of these types (the typed tree gives
  them). `Some(x)`, `Ok(x)`, `Err(e)`, `None`, `[]` and a bare `return` may be partly unknown
  on their own, as in section 14.
- **Statements.** `let`, `let mut`, assignment (`x = v`, `x += v`), writing `xs[i] = v` on a
  list, `if`/`elif`/`else`, `while`, `for` over `range(...)` or over a list, `break`,
  `continue`, `return`, `pass`, and `match` on an `Option`, a `Result` or a literal (patterns:
  `Some(x)`, `Ok(x)`, `Err(x)`, `None`, a literal, a name, `_`; no guards, no `|`, no list or
  class patterns).
- **Expressions.** Literals (`int`, `float`, `bool`, `str`, `None`), names of the function's own
  variables, `+ - * / // %` on numbers, `+` on two strings, comparisons, `and`, `or`, `not`,
  unary minus, list literals, and reading `xs[i]` (a list) or `s[i]` (a string).
- **Calls.** Another compilable function of the same file (recursion and mutual recursion are
  fine), `print`, `len`, `range`, `str`, `int`, `float`, `abs`, `min`, `max`, `round`,
  `Some`, `Ok`, `Err`, and the list methods `append`, `pop` and `len`. `round` takes one
  argument here: `round(x, digits)` is outside the subset ("round with digits is not supported
  yet"). `int(x)` and `float(x)` take a number or a bool: on a `str` they are outside the
  subset ("int() of a str is not supported yet"; `parse_int` and string conversions come
  later). `sum` is outside the subset ("sum is not supported yet": the interpreter adds
  exactly and checks for overflow only at the end, so `sum([MAX, 1, -1])` is `MAX`, which a
  compiled loop of checked additions would not give).
- **The function must be annotated** (every parameter and the return typed, section 14).
- **A function that calls a function that is not compilable is not compilable**, and its
  reason names that function. The test is "everything it uses is in the subset", so a function
  that calls itself, or two that call each other, are fine when everything else is.

Not in the subset, each with its own reason message: `dict` (as a type, a literal or any
method), classes and objects (also every method; they are listed with `Class.method`),
`try`/`except`/`finally`, `raise`, `assert`, `pyimport` and `import py`, standard library
modules (`io`, `http`, `os`, `json`, `time`, `random` and others; `math` is reported as
"standard library, not yet supported" because it is a good candidate for later), list
comprehensions, f-strings (for now), slices, `in` and `not in`, `for` over anything but
`range(...)` or a list (a string, a dict, `enumerate`, `d.items()`), `+` and `*` on lists,
`str` and `Option`/`Result` methods, comparing an `int` with a `float` (`a < b`, `a == b`, also
inside lists, Options and Results and as a `case 1:` on a float: "mixed int/float comparison;
convert with float(...) first", because Python compares them exactly), the other built-ins (`input`, `type`, `sorted`,
`enumerate`, `parse_int`, `parse_float`, `Error`), reading a file-level variable, calling a
function from another file, calling a function that is itself not compilable, any unknown
type, and a function that is not annotated.

**Entry point.** A compiled program starts at `fn main() -> None:` (no parameters) that is
itself compilable. Top-level statements are **interpreter-only for now**: a compiled program
never runs them (and `ramen run` is unchanged: it still runs the whole file from the top, so
a file that has a `main` and calls it at the bottom works on every engine). `ramen check
--native` ends with one line: `entry point: main ✓`, or `entry point: ✗ <reason>` (no `main`,
`main` takes parameters, it is not written `-> None`, or it is not compilable and why).

Output: one line per function (`✓ name` or `✗ name: reason (line N); reason (line M)`), or with
`--json` a list of `{function, compilable, reasons: [{line, column, message}]}`. The text form ends with the entry-point line; the JSON list is unchanged (it has no
entry-point field yet). The command
exits 0 when it could analyse the file, and 1 when the file has a syntax or type error (the
errors are shown as `check` shows them). Statements outside functions are not analysed.

### The IR

A compiler works from a flat, fully typed intermediate form, the **IR**, and never from the
source again. Its design, instruction list, trap messages and rules are in `IR.md`; the code is
`ir.py` (data), `irverify.py` (well-formedness) and `irprint.py` (text form, JSON form, parser).
It covers exactly Native subset v1.

**Lowering (part 3b: the core).** `lower.py` turns the typed tree of every compilable function
into IR. The core is `int`, `float`, `bool` and `None`; `let`, `let mut`, assignment;
checked arithmetic, floor division and remainder; comparisons; `and`/`or`/`not` (short
circuit); `if`/`elif`/`else`; `while`; `for` over `range(...)`; `break`, `continue`;
calls (also recursion and mutual recursion); `return`; `print` of numbers and bools; `int()`,
`float()`, `abs()`, `min()`, `max()` and `round(x)`.

**Lowering (part 3c: the rest of Native subset v1).** Also `str` (literals, `+`, `+=`, `len`,
indexing, `str(x)` of any value, comparisons, `min`/`max` of two strings), `list[T]` (literals,
indexing, `xs[i] = v`, `append`, `pop`, `len`, `for x in xs`, `==`, `min(xs)`/`max(xs)`,
`range(...)` used as a value), `Option[T]` and `Result[T, E]` (`Some`, `None`, `Ok`, `Err`,
`==`), `match` (literal, `Some`/`None`/`Ok`/`Err`, name and `_` cases, also nested), `print` of
any value, and `pass`. The frozen flag works as in the interpreter: `let` freezes the value
(also a list inside an Option or Result), and `let mut` or `=` of a frozen list stops with
an error (IR.md section 5). Every function that `check --native` calls compilable in
`examples/`, `programs/`, `tests/rmn/` and `tests/native/` is lowered
(`tests/test_lowering_coverage.py`).

Not lowered, on purpose, because the IR would not match the interpreter:
- reading a name after the block that made it (RAMEN has one scope per function, section 4,
  so the name exists only if that block ran; this includes a name made by a `case`), and
  making a name again with another `let mut`.
The things outside Native subset v1 (mixed int/float comparison, `round(x, digits)`, `sum`,
`int()`/`float()` of a string, dicts, classes...) are refused earlier, by `check --native`.

`ramen ir file.rmn [--json] [--verify]` prints the IR of every function that was lowered, and
one `# not lowered: name: reason` line for every other function (on stderr with `--json`).
`--verify` runs the verifier on the result.

`ramen run --ir file.rmn` runs `main` through the IR interpreter (`irinterp.py`), the
reference executor for later backends. Only `fn main() -> None:` and what it calls run; top-level
statements are ignored. If there is no compilable `main`, or it is not lowered, it says why.
For every program it accepts, the output, the error text (message, line, column, function, call
trail) and the exit code are those of `ramen run`; `tests/native/`, `tests/test_ir_traps*.py`
and the random programs of `tests/test_ir_fuzz.py`
check that on the tree walker, the VM and the IR interpreter.

### The C backend (numbers, strings and lists)

`ramen build file.rmn [-o out] [--emit-c] [--run] [--target windows|linux] [--memory-limit MB]`
compiles `main` and every function it calls: IR (BOXoBOX's `boxobox/cbackend.py`) -> one C file +
its `boxobox/runtime/ramen_rt.h` -> `zig cc` -> a program. The compiler is the BOXoBOX repository; its
design is in `CBACKEND.md`; for strings
and lists in `STAGE5_DESIGN.md`, and for how their memory is freed in `STAGE6_DESIGN.md`.

- **What it compiles:** `int`, `float`, `bool`, `None`, `str`, `list[T]`, `Option[T]` and
  `Result[T, E]` (also inside each other), with every IR instruction for them: everything that
  `ramen check --native` calls compilable (tested by BOXoBOX's `boxtests/test_c_coverage.py`). A program
  that uses something else, such as a dict or a class in `main`, is refused before any C is
  written, with a message that says what and where, exit code 1.
- **Same behaviour as `ramen run --ir`:** the same stdout, and on a runtime error the same
  stderr, byte for byte (call trail, message, `-->` line, the source line with `^`, `Fix:`) and
  exit code 1. The file name is shown relative to the folder the program runs in, like
  `ramen.py` does. Checked by BOXoBOX's `boxtests/test_c_differential.py` (every program of `tests/native/`
  that can be built), `boxtests/test_c_strings_lists.py` (each way a string or list operation can
  stop a program) and thousands of random programs (`boxtests/test_c_fuzz*.py`). There is one
  difference on purpose: a compiled program has a memory limit (below).
- **Rules kept exactly:** checked int arithmetic (no undefined behaviour in C), floor division
  and remainder, int `/` int exactly rounded like Python (also above 2^53), float `//` and `%`
  like CPython, `int()` and `round()` of nan, inf and too big floats, the 1,000,000 range limit,
  the 100-deep call limit, and float text exactly like Python's `repr`. A string's length and
  indexes count characters, not bytes; `+` stops above 10,000,000 characters; a string printed
  inside a list is quoted exactly like Python's `repr` (which characters are written as escapes
  comes from the Python that builds the program); `let` freezes a copy, deeply.
- **Memory:** strings and lists are reference counted, so a compiled program frees each one
  as soon as nothing can use it any more, and holds nothing when it reaches its end. It may
  hold 1024 MB at one time (`--memory-limit MB` at build time sets another number); past that it
  stops with the runtime error `out of memory: this compiled program reached its limit of 1024
  MB`, exit code 1. `ramen run` has no such limit.
- **Targets:** by default a program for the system `ramen` runs on. `--target linux` makes a
  static Linux program (`x86_64-linux-musl`; on Windows it runs in WSL), `--target windows` a
  Windows `.exe`. Windows Smart App Control (when on) refuses to start
  programs that are not signed, so on such a PC the tests run the Linux build.
- **Benchmark-only flags** (`--bench-no-overflow`, `--bench-no-positions`, `--bench-no-frozen`)
  turn checks off for speed measurements and print a warning; they are never on by default.

## 13. Decisions

Small questions that were open, and what v0.2.0 decided. Each can be revisited in a later
version; until then these are the rules.

| Question | Decision | Why |
|---|---|---|
| Does `dict.get` return an `Option`? | **In loose code, no**: it returns the value or `None`; `try_get` is the `Option` version. **In annotated code, yes** (section 14). | `try_get` already exists, so both needs are met. Changing `get` would break every lesson and example. |
| Are `and` / `or` bool-only? | **In loose code, no**: they accept any value and return an operand. **In annotated code, yes** (section 14). | Chosen by the language author on 2026-12-06, together with the truthiness list above. |
| Do functions become values? | **Not in v0.2.0.** | It needs a new value kind, a call-by-value opcode, closure rules and changes in the checker, VM and native backend. Planned for a later version. |
| Do keyword arguments come in? | **Not in v0.2.0.** | Needs parser, checker and both backends to agree on name matching and defaults. Planned for a later version, together with default values. |
| `//` and `%` on negative numbers | **Floor**, like Python. | Chosen by the language author on 2026-12-06. |
| Block scope for `let` | **None.** Names live until the end of the function or file. | It is how the implementation works today; documented, not endorsed. |

## 14. Strict mode: annotated code

A function is **annotated** when every parameter has a written type **and** it has a written
`->` return type (`-> None` for a function that returns nothing; a method does not need a type
for `self`, and `init` is always `-> None`). Everything else is **loose** and behaves exactly as in the sections above. A
`.rmn` file can mix both. `check`, `run` and `types` apply the strict rules to annotated
functions only; the errors are ordinary `TypeError`s with a line, a column and a fix.

1. **No unknown types.** Every expression inside an annotated function must have a known type.
   - An unknown type is an error such as ``its type is unknown: the type of `x` is not known
     here; add a type to `let x` ``, reported once, at the first unknown expression of a
     statement.
   - **A typed `let` vouches for a value** the checker cannot see into:
     `let n: int = untyped_fn()`. The value is checked when the line runs, on both engines;
     for `list[T]`, `dict[K, V]`, `Option[T]` and `Result[T, E]` it looks at every item.
     This also works for file-level lets (`let FILE: str = os.env("F", "x")`).
     It also vouches for the lists inside a list written out: in
     `let g: list[list[list[int]]] = [[[1], []], [[2, 3]]]` the part `[[1], []]` cannot say
     what it holds by itself, and the written type does. Every item is still checked.
   - Allowed to be unknown on their own, because the place they stand in decides: a bare
     `return`, `None`, `[]`, `{}`, `Some(x)`, `Ok(x)`, `Err(e)`, and a call on its own line
     whose result is thrown away (its arguments are still checked).
   - A type that does not say what is inside is unknown: plain `list`, `dict`, `Option`,
     `Result`, `any`, and `[1, "a"]`. Write `list[int]` and so on.
   - `let mut xs = [1, 2]` keeps its full type (`list[int]`) in annotated code, so giving it
     another type later is an error. In loose code it still forgets its contents.
   - The checker knows more here than in loose code: the fields of a class are the types
     `init` assigns (`self.title = title` with `title: str` makes `title` a `str`; two
     different types, or an unknown one, make it unknown); `for k, v in d.items()` and
     `for i, x in enumerate(xs)` type their variables.
   - Known types for `abs`, `round`, `sum` (of `list[int]`), `min`, `max`, and for `math`, `io`,
     `os`, `sys`, `time` and `random` (see `stdtypes.py`). `json` and `http` answers are
     unknown: bring them in with a typed `let`.
2. **Bool conditions.** The conditions of `if`, `elif` and `while`, and the operands of `and`,
   `or` and `not`, must be `bool` (no truthiness). Loose code keeps section 2.
3. **`dict.get(k)` is an `Option[V]`** in annotated code (the engines run it as `try_get`).
   `d.get(k, default)` still gives the value type. Loose code still gets the value or `None`.
4. **`pyimport` and `import py` values cannot be used** in annotated code (an error that
   names the value). Use them from loose functions.
5. **The boundary.** When loose code calls an annotated function (also a method or a
   constructor), the arguments are looked at inside at run time: every item of a list, every
   key and value of a dict, and what is inside `Some`/`Ok`/`Err`. A wrong one is a
   `RuntimeError` naming the parameter and the item (`'xs' must be list[int], but item 1 is
   str`). Calls from annotated code to annotated code are not checked again (the checker has
   already done it). A loose function with written parameter types keeps the old first-word
   check only.
6. **Errors.** Every strict error has a line, a column, a message and a fix, and `check
   --json` lists them like any other error.
7. **Only `let mut` names change.** Inside an annotated function, `x = v` and `x += v` are a
   check error (`cannot change 'x' here: only a 'let mut' variable can be given a new value`,
   fix "Write `let mut` ...") unless the function makes `x` with `let mut` somewhere. So a
   parameter, a loop variable, a `case` name and a plain `let` cannot be given a new value.
   Loose code is unchanged: there it is still the runtime error of section 4. (Since v0.4.0.)
8. **A match handles every value.** Inside an annotated function, a `match` on an `int`, a
   `str` or a `float` must end with a catch-all (`case _:` or a name, without `if`), and a match
   on a `bool` must handle `True` and `False` (or have a catch-all); otherwise it is a check error
   (`this match on an int must handle every value: end it with 'case _:' (or a name)`, fix "Add
   `case _:` ..."). A match on an Option or a Result already had to handle both sides. So a
   match in annotated code can never stop with `no case matches`. Loose code is unchanged.
   A complete bool match also counts as "returns on every path". (Since v0.4.0.)

Not changed in this part: functions as values, keyword and default arguments, native
compilation (`--native` refuses `-> None` and everything else it did not support).

### Planned features of the compiled program

- **Program arguments** (`main` taking the command line) and an **exit code from `main`** are
  postponed until after Stage 5 (strings and lists in native code), because both need strings
  and lists. Today `fn main() -> None:` takes nothing and a compiled program exits with 0, or 1
  after a runtime error.
- **Classes, dicts and the rest of the language in compiled programs.** (Strings and lists
  are compiled since 0.6.0, their memory is freed since 0.7.0, and `Option`, `Result` and
  `match` are compiled since 0.8.0.)

## 15. Known gaps

These are bugs or surprises that are written down so that nobody is confused by them. They
are not part of the language contract and may change.

- Giving a new value to a name that is not `let mut` is found by `check` only inside annotated
  functions (section 14, rule 7). In loose code it is still a runtime error. Inside an annotated
  function the check is per name, not per path: a function that makes `x` with `let mut` in one
  branch and with `let` in another passes `check`, and the wrong path stops at run time.
- `check` passes `print(f)` for a function `f`, and the error appears only at run time as
  `variable 'f' does not exist`, which is misleading.
- `json.parse` of a number with more than 4300 digits stops with a Python traceback
  (`ValueError`), and `try` cannot catch it.
- `check`, `types`, `ir`, `check --native` and `build` stop with a Python traceback
  (`RecursionError`) on very deeply nested source, such as 1,000 brackets inside each other.
  `run` reports `the program is nested too deeply`.
- `str({...})` and `str([...])` use Python-style single quotes.
- The check that `append` gives no value (`let y = xs.append(1)`) works only when the checker
  knows the target is a list. With an untyped parameter it is not found, and the value is
  `None` at run time.
- Freezing and copying a value that is nested very deeply is a runtime error `the program is
  nested too deeply`, not a crash. Unlike RAMEN's other limits, which are fixed, **this nesting
  limit currently depends on the platform and the engine**: on the tree walker and the VM it is
  about 1,000 levels on Windows (Python 3.12), about 3,300 on Linux with Python 3.12 and
  about 5,000 on Linux with Python 3.14; the IR
  interpreter stops at a different depth. Planned: a fixed, documented nesting limit that is the
  same on every platform and every engine, including compiled code.
- The frozen-value rule (section 6) is checked only at run time.
  `check` accepts `let xs = [1]` followed by `xs[0] = 5`.
- `check` does not look inside imported files. Their errors appear when `run` loads them.
- `sum` of an **empty** `list[float]` returns the whole number `0`, not `0.0` (it is also why
  `sum` of a `list[float]` has no known type in annotated code). A compiler needs one answer, so
  this needs a rule before compiling; probably `0.0`. The behaviour is unchanged for now.
- `native.py` uses its own wording for overflow ("the number is too big for native mode")
  instead of `integer overflow`.

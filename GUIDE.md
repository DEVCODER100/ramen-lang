# RAMEN guide for AI models

RAMEN looks like Python but is a smaller language, with Rust-like safety. **Use only what is on
this page.** Python features that are not listed here do not exist.

## Integer rule

Every `int` is a **64-bit signed** number: from -9223372036854775808 to
9223372036854775807. If any operation (`+ - * //`, `-x`, `int(...)`, a number in
the source, a library function) gives a result outside that range, the program
stops with a runtime error that says **integer overflow**, with its line and
column. Nothing wraps around. `check` cannot see it: only `run` can. Decimals
are not limited this way.

The full rules are in [SPEC.md](SPEC.md). This page is the short version for writing code.

## Workflow

1. Write `file.rmn`.
2. `python ramen.py check file.rmn --json`, fix, repeat until `"ok": true`.
3. `python ramen.py run file.rmn --json`. Some mistakes only appear here.

## Example

```ramen
fn total(numbers: list[int]) -> int:
    let mut result = 0
    for n in numbers:
        result = result + n
    return result

let name: str = "RAMEN"
let scores = [3, 4, 5]
if total(scores) >= 10:
    print(name + ": " + str(total(scores)))
else:
    print("low")
```

Output:

```text
RAMEN: 12
```

## Second example: missing values and errors

```ramen
let stock = {"apples": 3}
match stock.try_get("pears"):
    case Some(n):
        print("have", n)
    case _:
        print("no pears")

fn safe_div(a: int, b: int) -> Result[int, str]:
    try:
        return Ok(a // b)
    except e:
        return Err(e.message)

print(safe_div(7, 2), safe_div(7, 0))
print(parse_int("12"), parse_int("x1").is_err())
```

Output:

```text
no pears
Ok(3) Err('division by zero')
Ok(12) True
```

## Syntax

- Blocks: a `:` and then lines indented with **spaces**. One statement per line.
- Comments: `#` to the end of the line. A `#` inside a string is just text.
- A line continues while a `(`, `[` or `{` is open. A trailing comma is allowed.
- Variables: `let x = 1` (cannot change), `let mut x = 1` (then `x = 2`, `x += 1`).
  Optional type: `let x: int = 1`.
- `if cond:` / `elif cond:` / `else:`, `while cond:`, `for item in list_str_or_dict:`,
  `for k, v in d.items():`, `for i, x in enumerate(items):`.
  `break` and `continue` work only inside a loop. `pass` is an empty statement.
- `fn name(a: int, b) -> int:` with `return value` (or a bare `return`).
  Types are optional. Functions go at the top level of a file (or in a class).
  A function that returns nothing is written `fn main() -> None:`. It cannot `return` a
  value, and its call cannot be used as a value. A function is **annotated** (checked
  strictly later on) only when every parameter has a type and it has a `->` return type.
- `print(a, b)` prints its values separated by a space.
- Values: `1`, `2.5`, `"text"` or `'text'` (escapes `\n \t \" \' \\`), `True`,
  `False`, `None`, lists `[1, 2]`, dicts `{"a": 1}`, f-strings `f"x = {x + 1}"`
  (`{price:.2f}` formats).
- Indexing and slicing: `items[0]`, `items[-1]`, `items[1:3]`, `items[::2]`,
  `d["key"]`. Change with `items[0] = 5` or `d["k"] = v` (needs `let mut`).
  **`let` freezes the value**: a list, dict or object made with `let` can never be changed, not
  even inside a function that receives it. Use `let mut`, or `let mut b = a.copy()` for a
  changeable (deep) copy. `let mut b = a` is an error when `a` is frozen.
- List comprehension: `[x * 2 for x in nums if x > 0]` (one `for`, one optional `if`).
- Types: `int float str bool list dict Option Result` and class names. Say what is inside
  a container with `list[int]`, `dict[str, int]`, `Option[int]`, `Result[int, str]`,
  `list[list[str]]`, `list[Point]`. The checker then knows that `xs[0]` is an `int`, and
  refuses `xs.append("a")`. A plain `list` means "contents unknown" and is not checked inside.
  Only the checker looks inside; nothing extra is checked while the program runs.
- Operators: `+ - * / // % ==  != < > <= >=  and or not  in  not in`.
  `/` always gives a float. `//` and `%` round down. `str * int` and `list * int` repeat.
- Methods: str: `upper lower strip split join replace find startswith endswith count
  title isdigit len`. list: `append pop insert remove extend sort reverse clear index
  count try_get copy len`. dict: `get keys values items pop update clear try_get copy len`.
  Objects have `copy()` too.
  `d.get(key)` gives the value or `None` (not an Option); `d.get(key, default)` gives the
  default. `d.try_get(key)` and `items.try_get(i)` give `Some(value)` or `None`. A method
  that changes a list or dict needs a `let mut` variable (or a `.copy()`).
- Built-ins: `len range str int float input type min max sum abs round enumerate
  sorted Some Ok Err Error parse_int parse_float`.
- Classes: `class Dog(Animal):` with `let field = value`, `fn init(self, ...)`,
  `fn to_str(self)`. Build with `Dog("Rex")`. Call a parent's method with
  `Animal.init(self, name)`. A `let` object cannot have its fields changed.
- Errors: `try:` / `except e:` / `finally:`, `raise "message"`, `raise Error("m")`,
  bare `raise` inside `except`, `assert cond, "message"`. `e.message`, `e.line`.
- `Some(x)` / `None` is an Option, `Ok(x)` / `Err(e)` is a Result. Methods: `is_some
  is_none is_ok is_err unwrap unwrap_or unwrap_err`.
- `match value:` with `case` patterns: literals, names, `_`, `1 | 2`, `[a, b]`,
  `Some(x)`, `Ok(x)`, `Err(e)`, `ClassName(a, b)`, and a guard `case n if n > 5:`.
  A match on an Option or Result must cover both cases (or use `case _:`).
  If no case fits at run time, it is an error.

## Does NOT exist

- Default or keyword arguments (`f(a, timeout=3)`), `*args`
- Lambdas, functions as values, nested functions, closures
- Ternary `a if c else b`, `while ... else`, `del`, tuples, sets, `**`
- Chained comparisons (`1 < 2 < 3`) and exponent numbers (`1e3`)
- Dict comprehensions, several `for` clauses in one comprehension
- `global`, `import x as y` (only `pyimport x as y` has `as`)

## Rules that differ from Python

- A function can **read** top-level variables of its own file but not change them.
- Parameters and loop variables cannot be changed (their contents can).
- `if`, `while`, `not`, `and`, `or` accept any value. False values: `False None 0 0.0 "" []
  {}`. Everything else is true, also `Some(0)` and class objects. `a and b` / `a or b` give one
  of the two values, not a bool: `0 or "x"` is `"x"`.
- `True == 1` is `False`; `1 == 1.0` is `True`; `"1" == 1` is `False` (no error). `<` works
  only on two numbers or two strings.
- `//` and `%` round down: `-7 // 2` is `-4`, `-7 % 3` is `2`. `int(-3.9)` is `-3`.
  `round(2.5)` is `2`. Dividing by zero is a runtime error.
- `if`, `while` and `for` have **no scope of their own**: a `let` inside them is still
  there afterwards, and a second `let x` replaces the first. Use new names.
- Every runtime error, even `integer overflow`, can be caught with `try` / `except e:`.
- A variable keeps its first type. `"a" + 1` is an error: use `str(1)`.
- Define a function above the line that calls it at the top level.
- A function with `-> type` must return on every path.
- Calls can be nested at most 100 deep. Prefer loops to recursion.
- `range` makes at most 1,000,000 numbers.
- `match`, `case`, `class`, `try`, `except`, `finally`, `raise`, `assert`, `from`,
  `as`, `pass`, `pyimport` are keywords: do not use them as names.

## Imports and the library

```text
import helpers            # helpers.rmn: same folder, then lib/, then packages/
from helpers import f, g
import math               # built in: io math random time json os sys http
pyimport requests         # any Python library (NOT limited: only run code you trust)
import py math            # the old way: only a short allow list
```

- `import` finds files named `name.rmn` first, then the built-in library.
- Built-in modules: `io` (`read_file write_file append_file exists input`),
  `math` (`sqrt pow floor ceil abs sin cos tan log exp pi e`), `random`
  (`random randint choice seed`), `time` (`now sleep format`), `json`
  (`parse stringify`), `os`/`sys` (`args env exit`), `http` (`get get_json post serve`).
- `os.args()` is the list of arguments after the file name.
- `pyimport` values: numbers, strings, lists and dicts are converted; other
  Python objects stay opaque but you can use `.attr` and `.method()`.
- Python is limited by `import py` to `math.isqrt`, `math.gcd`, `math.lcm`,
  `math.factorial` (up to 20, because 21! overflows), `json.dumps`, `json.loads`.

## Strict mode

A function is **annotated** when every parameter has a type **and** it has a `->` return type
(`-> None` if it returns nothing). Annotated functions are checked as strictly as Rust;
functions without `->` stay loose, like Python. Both can live in the same file.

```text
fn describe(scores: dict[str, int], name: str) -> str:
    match scores.get(name):          # get gives an Option here
        case Some(points):
            return name + " has " + str(points)
        case None:
            return name + " is not playing"
```

Inside an annotated function:

- **Every expression has a known type.** `let x = untyped()` is an error. To bring in a value
  of unknown type, write the type: `let n: int = untyped()`. It is checked when it runs.
  Write full types: `list[int]`, not `list`; not `any`.
- **Conditions are `bool`.** `if n:` is an error; write `if n != 0:`. The same for `while`,
  `and`, `or`, `not`.
- **`d.get(k)` gives an `Option[V]`** (use `match` or `unwrap_or`); `d.get(k, 0)` gives the value.
- **No `pyimport` values.** Use them from a loose function.
- A call from loose code into an annotated function checks the arguments, **inside the lists
  and dicts too**, so a wrong value cannot sneak into strict code.
- **Only a `let mut` variable can be given a new value.** `x = 2` or `x += 1` on a parameter,
  a loop variable, a case name or a `let` is an error: copy it into a `let mut` first.
- **A `match` handles every value.** On an Option or Result, both cases (or `case _:`); on a
  bool, `True` and `False`; on an int, str or float, end with `case _:` (or a name).

A class method is annotated the same way (`fn bump(self, by: int) -> int`). `fn init` always
returns nothing, so you do not write `->` on it (`-> None` is allowed): when every parameter
after `self` has a type, `init` is annotated, and the lists a loose caller passes are checked
inside. The type of a field comes from what `init` assigns to it. Annotated functions also
follow two return rules: a bare `return` is only for `-> None`, and a function with a return
type must return a value on every path.

The errors say what to write. `ramen check file.rmn --json` lists them. See
`examples/strict.rmn` for a small program that uses all of this.

## Seeing the types

`ramen types file.rmn` shows what the checker knows about each **annotated** function
(every parameter and the return have types). For each source line it lists the
expressions and their types:

```text
fn add(x: int, xs: list[int]) -> int   (line 1)
  variables:
    x : int   (param, line 1)
    xs : list[int]   (param, line 1)
    y : int   (let, line 2)
  line 2:  let y = x + xs[0]
    x + xs[0] : int
    x : int
    xs[0] : int
    xs : list[int]
    0 : int
  line 3:  return y
    y : int
```

- `?` means the checker could not tell the type (only a bare `return` is left in strict code).
- Functions without full annotations are not listed.
- `--json` prints the same as one JSON object (`null` instead of `?`).
- It never runs the program. If the program has errors, it shows them like `check`.

## Which functions could be compiled?

RAMEN will get a compiler for a small part of the language, the **native subset**
(SPEC.md, "Native subset v1"). `ramen check file.rmn --native` says which of your functions
are already inside it. It only reads the program; it does not run or build anything.

```text
✓ fib
✗ hyp: standard library, not yet supported: `math.sqrt` (a good candidate for the compiler later) (line 24)
✗ uses_hyp: calls `hyp`, which is not compilable (line 27)
✗ P.init: a method of the class `P`: classes and objects are not supported yet (line 52)
1 of 4 functions can be compiled
entry point: ✗ there is no `fn main() -> None:`
```

- A function is compilable when it is **annotated** (every parameter and the return have
  types), passes the strict rules above, and uses only: `int`, `float`, `bool`, `str`,
  `list[T]`, `Option[T]`, `Result[T, E]`; `let`, `let mut`, assignment, `if`, `while`,
  `for` over `range(...)` or a list, `break`, `continue`, `return`, `match` on an Option, a
  Result or a literal; calls to other compilable functions, `print`, `len`, `range`, `str`,
  `int`, `float`, `abs`, `min`, `max`, `round(x)` and the list methods `append` and `pop`.
- Not in the subset: comparing an `int` with a `float` (write `float(n) < x`), `round(x, digits)`,
  `sum`, and `int()` / `float()` of a string.
- Each reason names what is missing and its line. A function that calls a function that is
  not compilable is not compilable either. Recursion is fine.
- Not in the subset yet: dicts, classes and objects (so every method), `try`, `raise`,
  `assert`, Python imports, the standard library, comprehensions, f-strings, slices, `in`.
- `--json` prints a list of `{function, compilable, reasons: [{line, column, message}]}`.
  If the file has errors, they are shown like `check` shows them and the exit code is 1.

## Seeing the IR

The IR is a flat, typed form of your functions that a compiler works from (IR.md). Every
compilable function (see above) is lowered to it; you can look at it and run it:

```text
ramen ir file.rmn            show the IR of every function that can be lowered
ramen ir file.rmn --verify   also check that the IR is well formed
ramen ir file.rmn --json     the same as JSON
ramen run --ir file.rmn      run `main` through the IR interpreter
```

- Only `fn main() -> None:` and what it calls run with `--ir`; statements outside functions do
  not. The output and the errors are the same as `ramen run`.
- For a function that is not lowered, `ramen ir` says `# not lowered: name: reason`. Besides
  the functions outside the subset, that is only a function that reads a name after the block
  that made it (also a `case` name after the `match`): make the name before the block; or one
  that makes the same name twice with `let mut`.

## Building a real program (`ramen build`)

`ramen build` (or `boxobox build`: the compiler is BOXoBOX, installed from its own repository) turns a program into C, compiles it with `zig cc`, and gives you a program that
runs without Python. It handles `int`, `float`, `bool`, `str`, `list[T]`, `Option[T]` and
`Result[T, E]`, `-> None` functions, `if`/`while`/`for` over `range` or a list, `match` on
`Some` / `None` / `Ok` / `Err` and on literals, calls (also recursion), `print`, `len`,
`str() int() float() abs() min() max() round(x)`, and `append` / `pop`. Design: `CBACKEND.md` in BOXoBOX.

```text
ramen build file.rmn                  make a program: file on Linux, file.exe on Windows
ramen build file.rmn -o name          choose the name
ramen build file.rmn --emit-c         also keep file.c, the C code ramen made
ramen build file.rmn --run            build it, then run it
ramen build file.rmn --target linux   make a Linux program (also: --target windows)
ramen build file.rmn --memory-limit 500    stop the program if it needs more than 500 MB
```

- You need zig (Linux: unpack it from ziglang.org/download; Windows:
  `winget install -e --id zig.zig`). ramen looks for it in `RAMEN_ZIG` (a full path to the zig
  program), then on the PATH, then (Windows) in the folder winget installs to. An installed `ramen`
  (`pip install .`) can build too.
- The program prints exactly what `ramen run --ir` prints, also when it stops with an error:
  the same call trail, message, line, column, `^` and `Fix:`, and exit code 1.
- If your Windows PC has **Smart App Control** on, Windows will not start a program you just compiled
  ("an Application Control policy has blocked this file"). Use `--target linux` and run it in
  WSL (`wsl --install -d Ubuntu` once); `--run` does that for you.
- A program that uses something else says what and where: `the C backend does not support
  Option yet (in find, line 7)` (the line is the exact line of the statement). Only `main` and
  the functions it calls are compiled.
- **Memory:** a compiled program frees strings and lists by itself; there is nothing you need
  to write. It may hold up to 1024 MB; `--memory-limit MB` when you build sets another number.
- For speed tests only: `--bench-no-overflow` (int maths wraps around instead of stopping),
  `--bench-no-positions` (an error shows only its message, line and column),
  `--bench-no-frozen` (changing a frozen list is not noticed). ramen prints a warning when you
  use them.

## Errors

`check --json` prints one JSON object:

```text
{"ok": false, "file": "a.rmn", "errors": [
  {"type": "TypeError", "line": 2, "column": 5, "message": "...", "fix": "..."}]}
```

- Each error also has `file`, `trace` (the calls that led to it) and `function`.
- `errors` lists **every** problem of one kind (at most 20), each with its own
  `line`, `column`, `message` and `fix`. They come in this order: bad characters
  or unclosed strings first; if there are none, all syntax errors; if there are
  none, all type errors. Fix them, then check again. After a mistake with an
  unclosed `(` or `[`, later errors in the file can be wrong, so fix the first.
- `check` finds syntax and type errors in that one file. It does **not** find
  missing variables or functions, changes to a `let` variable, index errors,
  or errors inside imported files. `run` finds those.
- `run --json` stops at the **first** error and prints the same kind of report as `check --json`, with one entry in `errors`, to stdout as the last line (after anything the program printed). If the program succeeds it prints `{"ok": true, ..., "errors": []}` as the last line.
- `column` counts characters from 1. `line` and `column` can be `null`.
- The exit code is 0 for success and 1 for an error.

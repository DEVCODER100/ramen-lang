# RAMEN guide for AI models

RAMEN looks like Python but is a much smaller language. **Use only what is on
this page.** Python features that are not listed here do not exist.

## Integer rule

Every `int` is a **64-bit signed** number: from -9223372036854775808 to
9223372036854775807. If any operation (`+ - * //`, `-x`, `int(...)`, a number in
the source, a library function) gives a result outside that range, the program
stops with a runtime error that says **integer overflow**, with its line and
column. Nothing wraps around. `check` cannot see it: only `run` can. Decimals
are not limited this way.

## Workflow

1. Write `file.rmn`.
2. `python ramen.py check file.rmn --json`, fix, repeat until `"ok": true`.
3. `python ramen.py run file.rmn --json`. Some mistakes only appear here.

## Example

```ramen
fn total(numbers: list) -> int:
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

## Syntax

- Blocks: a `:` and then lines indented with **spaces**. One statement per line.
- Comments: `#` to the end of the line. A `#` inside a string is just text.
- A line continues only while a `(` or `[` is open. No trailing commas.
- Variables: `let x = 1` (cannot change), `let mut x = 1` (then `x = 2`).
  Optional type: `let x: int = 1`.
- `if cond:` / `elif cond:` / `else:` (any number of `elif`, `else` is optional).
- `while cond:` and `for item in list_or_string:`.
  `break` leaves the loop and `continue` jumps to the next round. They are
  an error outside a loop (also inside a function that is only *beside* a loop).
- `fn name(a: int, b) -> int:` with `return value`. Types are optional.
- `print(value)` takes exactly one value.
- Values: whole numbers `0 1 -2`, strings `"text"` (escapes `\n \" \\`),
  lists `[1, 2]`. Index from 0: `items[0]`.
- Types: `int`, `str`, `bool`, `list`. `True` and `False` are the `bool` values,
  and a comparison makes one too. A `bool` is not an `int`: `True == 1` is
  `False` and `True + 1` is an error.
- Operators: `+` (two ints, two strings or two lists), `-` and `*` (ints),
  `-x` negates (`-2`, `5 - -3`), `//` whole division and `%` remainder (both
  round **down**: `-7 // 2` is `-4`, `-7 % 3` is `2`), `/` gives a decimal
  (`7 / 2` is `3.5`). Dividing by zero is a runtime error.
  `and`, `or`, `not` work on bools (`not` binds tightest, then `and`, then
  `or`). `and` and `or` stop early: `n != 0 and 10 // n > 1` never divides by 0.
  `== !=` (any), `< > <= >=` (two ints or two strings).
- Lists change in place, if declared `let mut`: `items[0] = 5` (negative indexes
  count from the end) and `items.append(x)`. A bad index is a runtime error.
  `append` is a statement: `let y = items.append(1)` is an error.
- Built-ins: `len(x)`, `range(stop)`, `range(start, stop)`, `str(x)`.

## Does NOT exist

- Decimal literals (`1.5`)
- `None`
- `pass`, empty blocks
- Single-quoted strings, f-strings
- Dictionaries, tuples, classes (not described in this guide)

## Rules that differ from Python

- A function sees only its parameters, its own variables, its file's functions
  and imports. **It cannot read top-level variables**: pass them as arguments.
- Parameters and loop variables cannot be changed.
- A variable keeps its first type. `"a" + 1` is an error: use `str(1)`.
- Define a function above the line that calls it at the top level.
- A function with `-> type` must return on every path.
- Calls can be nested at most 100 deep. Prefer loops to recursion.
- `range` makes at most 1,000,000 numbers.

## Imports

```text
import helpers
import py math
```

- `import helpers` loads `helpers.rmn` from the same folder; use
  `helpers.name(...)`. Imports go outside all blocks.
- Python is limited to `math.isqrt`, `math.gcd`, `math.lcm`, `math.factorial`
  (up to 20, because 21! overflows), `json.dumps`, `json.loads`.

## Errors

`check --json` prints one JSON object:

```text
{"ok": false, "file": "a.rmn", "errors": [
  {"type": "TypeError", "line": 2, "column": 5, "message": "...", "fix": "..."}]}
```

- `errors` lists **every** problem of one kind (at most 20), each with its own
  `line`, `column`, `message` and `fix`. They come in this order: bad characters
  or unclosed strings first; if there are none, all syntax errors; if there are
  none, all type errors. Fix them, then check again. After a mistake with an
  unclosed `(` or `[`, later errors in the file can be wrong, so fix the first.
- `check` finds syntax and type errors in that one file. It does **not** find
  missing variables or functions, changes to a `let` variable, index errors,
  or errors inside imported files. `run` finds those.
- `run --json` stops at the **first** error and prints a single error object (no `ok` or `errors`) to stderr.
- `column` counts characters from 1. `line` and `column` can be `null`.
- The exit code is 0 for success and 1 for an error.

# RAMEN

A small learning programming language (`.rmn` files) with Python-like syntax
and a few Rust-like safety ideas. It is written in Python.

## Setup

You need Python 3.10 or newer (developed on 3.12). Nothing else to install.
Run all commands from this folder.

Native compilation is optional and needs one extra package:
`python -m pip install llvmlite` (tested with 0.50.0).

## Commands

| Command | What it does |
|---|---|
| `python ramen.py run hello.rmn` | Run a program |
| `python ramen.py run hello.rmn --vm` | Run it with the bytecode virtual machine |
| `python ramen.py check hello.rmn` | Find syntax and type errors without running |
| `python ramen.py bytecode hello.rmn` | Show the compiled bytecode |
| `python ramen.py run examples/native.rmn --native` | Compile to machine code and run |
| `python ramen.py llvm hello.rmn` | Show the LLVM code |
| `python ramen.py repl` | Type RAMEN interactively (`exit` to leave) |
| `python -m unittest` | Run the automated tests |
| `python compare.py` | Compare the interpreter and the VM |

Add `--json` to `run` or `check` to get errors as JSON with `type`, `line`,
`column`, `message` and `fix`.

`check --json` prints `{"ok": ..., "file": ..., "errors": [...]}`.

**Using an AI assistant?** Give it [GUIDE.md](GUIDE.md), a one-page guide to
writing RAMEN.

## A taste of the language

```
let name = "RAMEN"
let mut total = 0

fn add(a: int, b: int) -> int:
    return a + b

for n in range(1, 4):
    total = add(total, n)

if total > 5:
    print(name + " " + str(total))
else:
    print("small")
```

This prints `RAMEN 6`.

- **Variables:** `let` cannot be changed; `let mut` can.
- **Types:** `int`, `str`, `bool`, `list`. Writing them is optional, and a
  variable keeps the type it starts with.
- **Blocks:** indent with spaces, as in Python.
- **Control:** `if` / `else`, `while`, `for ... in`.
- **Functions:** `fn`, `return`. A function sees only its parameters, its own
  variables, imports and other functions in its file.
- **Operators:** `+`, `*`, `==`, `!=`, `<`, `>`, `<=`, `>=`.
- **Built-ins:** `print`, `len`, `range`, `str`.

## Imports

```
import shapes
import py math
```

- `import shapes` loads `shapes.rmn` from the same folder. Use it as
  `shapes.square_area(5)`.
- `import py math` uses allow-listed Python functions only:
  - `math`: `isqrt`, `gcd`, `lcm`, `factorial` (up to 1000)
  - `json`: `dumps`, `loads`

The list lives in `pymodules.py`.

## Examples

See the `examples` folder. `error_demo.rmn` fails on purpose.

## VS Code highlighting

The `vscode-ramen` folder is a small extension. To try it without installing,
run this from the RAMEN folder (it opens a new VS Code window):

```
code --extensionDevelopmentPath="$PWD\vscode-ramen" .
```

That command is for PowerShell. Open any `.rmn` file in the new window.

## Native mode

`--native` supports only integers, variables, `if`, `while`,
`for ... in range(...)`, functions and `print`. Differences from normal mode:

- Numbers are limited to 64 bits; going over is an error.
- A variable must be created on every path before it is used.
- A name cannot be both `let` and `let mut` in one function.
- A function returns a value on every path, or never.
- Some mistakes are reported before anything runs.
- Ctrl+C may not stop an endless loop; close the terminal instead.
- It runs the program straight away; it does not make an `.exe` file.

## Not supported yet

Subtraction and division, negative numbers, decimals, comments, dictionaries,
changing one item of a list, and `elif`.

RAMEN is a learning project. Do not rely on it to run untrusted code.

## Project files

| File | Job |
|---|---|
| `lexer.py` | Text to tokens |
| `parser.py` | Tokens to syntax tree |
| `checker.py` | Type checks before running |
| `interpreter.py` | Walks the tree; also holds the shared language rules |
| `compiler.py` | Tree to bytecode |
| `vm.py` | Runs bytecode |
| `native.py` | Tree to machine code with LLVM |
| `pymodules.py` | Allowed Python functions |
| `ramen.py` | The command line |
| `repl.py` | The interactive prompt |
| `tests/` | Automated tests |
| `vscode-ramen/` | VS Code syntax highlighting |

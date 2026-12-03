# RAMEN v0.1

A small learning programming language (`.rmn` files) with Python-like syntax
and a few Rust-like safety ideas, written in Python. It is an early version for
learning, not for real products.

## Setup

You need Python 3.10 or newer (developed and tested on 3.12, on Windows).

### Type `ramen` (Windows, nothing to install)

Open PowerShell in this folder, then:

```powershell
$env:Path += ";$PWD"
```

```powershell
ramen run hello.rmn
```

The first line lasts only for that PowerShell window. To keep it, add this
folder to your user `Path` in Windows "Edit environment variables".
Without it, type `.\ramen run hello.rmn` from this folder.

`python ramen.py run hello.rmn` always works too, on any system.

### Install as a Python package (optional)

`pyproject.toml` lets `pip install .` create a `ramen` command. Use a virtual
environment, because RAMEN's files have general names such as `parser`.
Windows Application Control may block the `ramen.exe` that pip creates; in
that case use `python -m ramen run hello.rmn` or the method above.

### Native mode (optional)

Needs one extra package: `python -m pip install llvmlite` (tested: 0.50.0).

## Commands

| Command | What it does |
|---|---|
| `ramen run file.rmn` | Run a program |
| `ramen run file.rmn --vm` | Run with the bytecode virtual machine |
| `ramen run file.rmn --native` | Compile to machine code and run |
| `ramen check file.rmn` | Find syntax and type errors without running |
| `ramen bytecode file.rmn` | Show the bytecode |
| `ramen llvm file.rmn` | Show the LLVM code |
| `ramen repl` | Type RAMEN interactively (`exit` to leave) |
| `ramen --version` | Show the version |

Errors show the line, the column and a suggested fix. Add `--json` to `run` or
`check` for JSON. `check --json` prints `{"ok", "file", "errors"}`.

**Using an AI assistant?** Give it [GUIDE.md](GUIDE.md).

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
- **Blocks:** indent with spaces.
- **Control:** `if` / `else`, `while`, `for ... in`.
- **Functions:** `fn` and `return`. A function sees only its parameters, its
  own variables, imports and the functions in its file.
- **Operators:** `+`, `*`, `==`, `!=`, `<`, `>`, `<=`, `>=`.
- **Built-ins:** `print`, `len`, `range`, `str`.

## Imports

```
import shapes
import py math
```

- `import shapes` loads `shapes.rmn` from the same folder.
- `import py ...` reaches only the functions listed in `pymodules.py`:
  `math.isqrt`, `math.gcd`, `math.lcm`, `math.factorial` (up to 1000),
  `json.dumps`, `json.loads`.

## What RAMEN cannot do yet

**Language**

- No subtraction, division, remainder, negative numbers or decimals.
- No comments.
- No `True`, `False`, `None`, `and`, `or`, `not`.
- No `elif`, `break`, `continue`.
- No dictionaries, classes, or changing one item of a list.
- Lists do not record what type their items are.
- No keyboard input and no reading or writing files (imports only read `.rmn`).
- Calls can be nested at most 100 deep.

**Tools**

- Only the first error is reported.
- `check` does not find missing names, changes to a `let` variable, or errors
  in imported files. Running the program does.
- No debugger, formatter or package manager.
- VS Code support is highlighting only: no error underlines or completion.

**Native mode** supports only integers, variables, `if`, `while`,
`for ... in range(...)`, functions and `print`. In it:

- Numbers are limited to 64 bits.
- A variable must be created on every path before use.
- A name cannot be both `let` and `let mut` in one function.
- A function returns a value on every path, or never.
- Ctrl+C may not stop an endless loop; close the terminal.
- No `.exe` is produced.

**Security:** the Python allow list limits what a program can call, but RAMEN
is not a sandbox. A program can still use up time and memory. Do not run code
you do not trust.

## VS Code highlighting

To try the extension without installing it, run in PowerShell from this folder:

```powershell
code --extensionDevelopmentPath="$PWD\vscode-ramen" .
```

## Development

```powershell
python -m unittest
```

```powershell
python compare.py
```

| File | Job |
|---|---|
| `lexer.py` | Text to tokens |
| `parser.py` | Tokens to syntax tree |
| `checker.py` | Type checks before running |
| `interpreter.py` | Walks the tree; holds the shared language rules |
| `compiler.py`, `vm.py` | Bytecode and the virtual machine |
| `native.py` | Machine code with LLVM |
| `pymodules.py` | Allowed Python functions |
| `ramen.py`, `ramen.cmd` | The command line |
| `repl.py` | The interactive prompt |
| `examples/` | Example programs (`error_demo.rmn` fails on purpose) |
| `tests/` | Automated tests |
| `vscode-ramen/` | VS Code highlighting |

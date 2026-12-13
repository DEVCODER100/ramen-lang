# RAMEN v0.9.1

[![tests](https://github.com/DEVCODER100/ramen-lang/actions/workflows/tests.yml/badge.svg)](https://github.com/DEVCODER100/ramen-lang/actions/workflows/tests.yml)

A small programming language (`.rmn` files) with Python-like syntax and a few
Rust-like safety ideas (types, `Option`, `Result`, `match`, immutable by
default). It is written in Python, using only the standard library.

## Download and install

For Linux. You need Python 3.10 or newer. You do not need `sudo`, and the install does not use
the internet.

Download the release file and its checksum:

```bash
wget https://github.com/DEVCODER100/ramen-lang/releases/latest/download/ramen-linux.tar.gz
```

```bash
wget https://github.com/DEVCODER100/ramen-lang/releases/latest/download/ramen-linux.tar.gz.sha256
```

Check it, extract it and install:

```bash
sha256sum -c ramen-linux.tar.gz.sha256
```

```bash
tar -xzf ramen-linux.tar.gz
```

```bash
cd ramen-linux
```

```bash
./install.sh
```

If a system package is missing, `install.sh` prints the `sudo apt install ...` command and
stops. RAMEN goes to `~/.local/share/ramen/`, and the command is `~/.local/bin/ramen`. If your
terminal then says `ramen: command not found`, log out and in again.

Your first program:

```bash
ramen run examples/functions.rmn
```

Or write your own. Put this in `hello.rmn`:

```
fn greet(name: str) -> None:
    print("Hello, " + name + "!")

greet("RAMEN")
```

```bash
ramen run hello.rmn
```

**Upgrade:** download the new release and run its `./install.sh`.
**Remove:** run `./uninstall.sh`.

**Python libraries.** The installed RAMEN has its own Python environment, so `pyimport` sees
what you add to it (not the system's Python libraries):

```bash
~/.local/share/ramen/venv/bin/python -m pip install requests
```

**From the source code** (`git clone`), `./install.sh` works too. It needs the internet once,
because pip downloads a build tool.

**Building programs** (`ramen build`) also needs BOXoBOX, the compiler, and zig 0.17.1: see
[Build a real program](#build-a-real-program-ramen-build).

## Setup for working on RAMEN

You need Python 3.10 or newer (developed on Linux Mint with 3.12; tested on Linux and Windows
with 3.12, and on Linux with 3.10). With 3.10 the tests also need `pip install tomli`.

### Linux

Tools: `git`, `python3` with `venv` (on Ubuntu or Mint, if `venv` is missing:
`sudo apt install python3-venv`), and zig 0.17.1 (only for `ramen build` and its tests). With
`gcc` installed too, the tests also check compiled programs for memory mistakes.

Install zig: get `zig-x86_64-linux-0.17.1.tar.xz` from
[ziglang.org/download](https://ziglang.org/download/), compare its checksum with the one shown
there, then:

```bash
sha256sum zig-x86_64-linux-0.17.1.tar.xz
```

```bash
mkdir -p ~/.local/zig-0.17.1 ~/.local/bin
```

```bash
tar -xJf zig-x86_64-linux-0.17.1.tar.xz -C ~/.local/zig-0.17.1 --strip-components=1
```

```bash
ln -s ~/.local/zig-0.17.1/zig ~/.local/bin/zig
```

If `zig version` says "command not found", add this line to `~/.bashrc` and open a new terminal:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Then get the code:

```bash
git clone https://github.com/DEVCODER100/ramen-lang.git
```

```bash
cd ramen-lang
```

Then, in the project folder:

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -e . setuptools wheel pytest pyflakes llvmlite numpy requests
```

```bash
ramen run examples/functions.rmn
```

Run all the tests (under a minute):

```bash
python tools/run_chunked.py tests
```

```bash
python tools/run_chunked.py compare
```

### Type `ramen` (Windows, nothing to install)

Open PowerShell in this folder, then:

```powershell
$env:Path += ";$PWD"
```

```powershell
ramen run examples/functions.rmn
```

The first line lasts only for that PowerShell window. To keep it, add this
folder to your user `Path`. Without it, type `.\ramen run examples/functions.rmn`.
`python ramen.py run examples/functions.rmn` always works, on any system.

### Install as a Python package (optional)

`pip install .` creates a `ramen` command (use a virtual environment: RAMEN's
files have general names such as `parser`). The installed command can run, check and
build: `tests/test_packaging.py` installs the package into a temporary virtual
environment and tries all three.

### Build a real program (`ramen build`)

```bash
ramen build examples/build_primes.rmn --run
```

This needs BOXoBOX, the RAMEN compiler, which lives [in its own repository](https://github.com/DEVCODER100/BOXoBOX-compiler-for-RAMEN-),
and zig 0.17.1 (found through `RAMEN_ZIG`, then `PATH`). `ramen build` uses the Python package
`boxobox` if RAMEN's Python can import it, and else runs the program `boxobox build` (from your
`PATH`, then `~/.local/bin`). `boxobox --version` shows which RAMEN version that program
compiles. When you work on the code, install the package next to this folder
(`pip install -e ../BOXoBOX --no-deps`). Never `pip install` it into
`~/.local/share/ramen/venv`: it can replace your RAMEN with an older one.
It turns the program into C and compiles it with `zig cc` (on Windows, install zig once:
`winget install -e --id zig.zig`). Programs that use `int`, `float`, `bool`, `str`, `list`,
`Option`, `Result` and `match` can be built; classes, dicts and the rest of the language cannot yet
(`ramen check --native` says which functions can). You get a program for the system you are on: `fib` on Linux,
`fib.exe` on Windows. `-o name` chooses the name, `--emit-c` keeps the C file, and
`--target linux` or `--target windows` builds for the other system.
`examples/build_primes.rmn` and `examples/build_scores.rmn` can be built. f-strings cannot be
built yet: join text with `+` and `str()`, as those two do.
`boxobox build tests/native/fib.rmn --run` does the same (same flags). If BOXoBOX is not installed,
`ramen build` says so and every other command still works.

**Windows with Smart App Control:** Windows may refuse to start a program you just compiled
("an Application Control policy has blocked this file"). Build with `--target linux` and run
it in WSL (`wsl --install -d Ubuntu` once): `--run` does that for you.

### Optional extras

- Native mode: `python -m pip install llvmlite`
- `pyimport` can use any library you install, e.g. `python -m pip install requests numpy`

## Commands

| Command | What it does |
|---|---|
| `ramen` | Open the interactive prompt (REPL): multi-line, `history`, `exit` |
| `ramen run file.rmn [args]` | Run a program (bytecode VM). `ramen file.rmn` works too |
| `ramen run file.rmn --tree` | Run with the old tree-walking interpreter |
| `ramen run file.rmn --dump-bytecode` | Show the bytecode instead of running |
| `ramen run file.rmn --native` | Compile very small programs to machine code (integers, only `+` and `*`; see below) |
| `ramen check file.rmn [--json]` | Find syntax and type errors without running |
| `ramen types file.rmn [--json]` | Show the type found for every expression in annotated functions |
| `ramen check file.rmn --native [--json]` | List every function as compilable or not for the future compiler, with the reasons (never runs the program) |
| `ramen ir file.rmn [--json] [--verify]` | Show the IR (flat, typed form) of every function that can be lowered, and why the others cannot |
| `ramen run --ir file.rmn` | Run `main` through the IR interpreter (the same output and errors as `ramen run`) |
| `ramen build file.rmn [-o out] [--emit-c] [--run] [--target windows\|linux] [--memory-limit MB]` | Compile to a real program with C and `zig cc` (numbers, strings, lists, `Option`, `Result` and `match`). Needs zig |
| `ramen test [folder]` | Run every `test_*.rmn` file |
| `ramen fmt [--check] [files or folders]` | Format code the same way everywhere |
| `ramen install <github-url>` | Download a package into `packages/` |
| `ramen bytecode file.rmn`, `ramen llvm file.rmn` | Show bytecode / LLVM code |
| `ramen --version` | Show the version |

Errors show the file, line, column, the offending line, a stack trace for
functions, and a suggested fix. `--json` gives JSON for tools.

**Using an AI assistant?** Give it [GUIDE.md](GUIDE.md).

## A taste of the language

```
class Task:
    fn init(self, title: str):
        self.title = title
        self.done = False

fn find(tasks: list[Task], title: str) -> Option[int]:
    for i, task in enumerate(tasks):
        if task.title == title:
            return Some(i)
    return None

let mut tasks = [Task("boil water"), Task("add noodles")]
match find(tasks, "add noodles"):
    case Some(i):
        tasks[i].done = True
        print(f"task {i + 1} done")
    case None:
        print("no such task")
```

## Syntax guide

**Variables and types.** `let x = 1` cannot change. `let mut x = 1` can
(`x = 2`, `x += 1`). Types are optional: `let x: int = 1`, `fn f(a: int) -> str`.
Types: `int float str bool list dict Option Result` and class names, with
contents where you want them (`list[int]`, `dict[str, int]`, `Option[int]`). The
checker runs before your program and reports mistakes; where it cannot tell,
the check happens while running.

**Strict mode.** A function with every parameter typed and a `->` return type (`-> None`
if it returns nothing) is checked like Rust: every type known, `bool` conditions,
`dict.get` gives an `Option`, no `pyimport` values. Functions without `->` stay
loose. See `examples/strict.rmn` and the "Strict mode" part of GUIDE.md.

**Numbers.** `int` is 64-bit (overflow is an error). `/` gives a float, `//`
and `%` round down. `1 == 1.0` is `True`.

**Strings.** `"text"` or `'text'`, `f"x = {x * 2}"`, `f"{price:.2f}"`.
Methods: `upper lower strip split join replace find startswith endswith count`.

**Lists and dicts.**

```
let mut nums = [3, 1, 2]
nums.append(4)
nums.sort()
print(nums[-1], nums[1:3], len(nums))
let mut ages = {"ann": 30}
ages["bob"] = 25
print(ages.get("zed", 0), "ann" in ages, ages.keys())
```

A `let` list or dict cannot be changed; use `let mut`.

**Control.** `if / elif / else`, `while`, `for x in list` (also strings and
dicts), `for k, v in d.items()`, `range(n)`, `range(a, b, step)`, `break`,
`continue`, `pass`. Comprehension: `[x * 2 for x in nums if x > 0]`.

**Functions.** `fn add(a: int, b: int) -> int:` ... `return a + b`. Functions
can read the file's top-level values but not change them.

**Classes.** `class Dog(Animal):` with `let` fields, `fn init(self, ...)` as the
constructor, other methods, and `fn to_str(self)` to control how it prints.

**Errors.** `try / except e / finally`, `raise "message"`, bare `raise`,
`assert cond, "message"`. `e.message`, `e.line`.

**Option, Result, match.** `Some(x)`, `None`, `Ok(x)`, `Err(e)`, `.unwrap()`,
`.unwrap_or(d)`, `.is_some()`, `parse_int("42")`. `match` patterns: literals,
names, `_`, `1 | 2`, `[a, b]`, `Some(x)`, `Ok(x)`, `Err(e)`, class names, and a
guard `case n if n > 5:`. Matches on Option/Result must be complete.

**Modules.** `import name` / `from name import f`. RAMEN looks for `name.rmn` in
the file's folder, then `lib/`, then the program's `lib/` and `packages/`,
then RAMEN's built-in library: `io math random time json os sys http`.

**Python.** `pyimport requests`, `pyimport numpy as np`. Numbers, strings,
lists and dicts are converted; other objects can be passed around and used with
`.name` and `.method()`.

## Standard library

| Module | Functions |
|---|---|
| `io` | `read_file write_file append_file exists input` |
| `math` | `sqrt pow floor ceil abs sin cos tan log exp pi e` |
| `random` | `random randint choice seed` |
| `time` | `now sleep format` |
| `json` | `parse stringify` |
| `os`, `sys` | `args env exit` (`os` also `cwd exists listdir remove`) |
| `http` | `get get_json post serve` |

## Packages

```powershell
ramen install https://github.com/someone/their-package
```

This runs `git clone --depth 1` into `packages/their-package` (or downloads
GitHub's zip if git is missing). Then `import` any `.rmn` file inside it.
Only install packages you trust: importing runs their code.

## Real programs

- [programs/todo.rmn](programs/todo.rmn): a command-line todo list saved to JSON.
- [programs/fetch.rmn](programs/fetch.rmn): fetches a web page with `http` and `pyimport requests`.
- [examples/](examples/): small example programs.

## What RAMEN cannot do yet

- No default or keyword arguments (`f(a, timeout=3)`), lambdas, functions as
  values, closures or nested functions.
- No tuples, sets, ternary `a if c else b`, `del`, dict comprehensions.
- Only the first error is reported when running (`check` reports several).
- Calls can be nested at most 100 deep.
- No debugger. VS Code support is highlighting only.
- Native mode (`--native`) supports only integers, `+`, `*`, comparisons, `if`,
  `while`, `for ... in range`, functions and `print` of one value. It has no `-`, `/`, `//`,
  `%`, `and`, `or` or `not`.

## Security

RAMEN is **not a sandbox**. These features can read and write your files, use the network and run
any Python code with your permissions:

- `pyimport` loads any Python library you have installed.
- the `io` module reads and writes any file you can.
- the `os` module (environment, folders, deleting files).
- `http.serve` opens a port that only your own computer can reach (127.0.0.1), and `http`
  makes web requests.
- `ramen install` downloads a package from GitHub, and `import` then runs its code.

Only run RAMEN code, and only install packages, that you trust.

## Development

**On Linux, run anything heavy through the chunked runner**, never as one big process:

```bash
python tools/run_chunked.py tests
python tools/run_chunked.py compare
python tools/run_chunked.py random --seeds 2000 --kind lists
```

It runs one chunk at a time (one test file, or 200 random programs), each in its own process
and its own systemd scope with a hard 4 GB limit and no swap. A chunk that runs out of memory
fails, and only that chunk is stopped. Results are kept in `.chunk_results/`: a restart skips
the chunks already finished for the same code, and `--fresh` starts over.

On Windows, and on GitHub, the suite runs the plain way:

```powershell
python -m unittest
```

**A release:** change the version (`pyproject.toml`, `ramen.py`, the first lines of this file and
of `SPEC.md`), run the tests and the compiler's long random runs, then push a tag such as
`v0.9.1`. GitHub tests, packs `ramen-linux.tar.gz` and makes a draft release; publish it there.
To make and try the same file on your computer:

```bash
PYTHON=.venv/bin/python tools/pack_release.sh
```

```bash
tools/try_release.sh
```

The whole suite also runs on GitHub on every push to `master` (and by hand with "Run workflow"), on
Linux and on Windows (`.github/workflows/tests.yml`). The compiler has its own tests and long random
runs in the BOXoBOX repository; run those against this one before tagging a release.

```powershell
python benchmark.py --quick
```

| File | Job |
|---|---|
| `lexer.py` | Text to tokens |
| `parser.py` | Tokens to syntax tree |
| `checker.py` | Type checks before running |
| `typedtree.py`, `stdtypes.py`, `runtime_types.py` | The types the checker found; library types; checks while running |
| `compiler.py`, `vm.py` | Syntax tree to bytecode, and the stack machine that runs it |
| `interpreter.py` | The tree walker; also the shared rules of the language |
| `values.py`, `methods.py` | Value types; methods of str, list, dict, Option, Result |
| `stdlib.py` | `io math random time json os sys http` |
| `pyffi.py` | `pyimport`: the bridge to Python |
| `native.py` | Machine code with LLVM (integers only) |
| `nativecheck.py` | `ramen check --native`: which functions are in the native subset |
| `ir.py`, `irverify.py`, `irprint.py` | The IR: data, verifier, text/JSON form and parser (design in `IR.md`) |
| `lower.py`, `irinterp.py` | Typed tree to IR (`ramen ir`), and the IR interpreter (`ramen run --ir`) |
| `pymodules.py` | The old `import py` allow list |
| `formatter.py`, `runner.py`, `packages.py` | `ramen fmt`, `ramen test`, `ramen install` |
| `repl.py`, `ramen.py`, `ramen.cmd` | The prompt and the command line |
| `benchmark.py`, `compare.py` | Speed table; interpreter-vs-VM output check |
| `tools/run_chunked.py` | Tests in small chunks under a memory limit (Linux) |
| `benchmark_checker.py` | How long the checker takes |
| `install.sh`, `uninstall.sh`, `tools/pack_release.sh` | Install, remove, make the release file |
| `examples/`, `programs/`, `tests/` | Examples, real programs, tests |

## License

MIT: see [LICENSE](LICENSE).

"""The RAMEN command:

    ramen                       open the interactive prompt (REPL)
    ramen run file.rmn [args]   run a program (bytecode VM; --tree = tree walker)
    ramen check file.rmn        find syntax and type errors without running
    ramen types file.rmn        show the type the checker found for every expression
    ramen check file.rmn --native  list which functions a future compiler could handle
    ramen ir file.rmn [--json] [--verify]  show the IR of the functions that can be lowered
    ramen run --ir file.rmn     run `main` through the IR interpreter (a check of the IR)
    ramen build file.rmn [-o out] [--emit-c] [--run] [--target windows|linux] [--memory-limit MB]
                                compile to a real program with zig (int, float, bool only)
    ramen test [folder]         run every test_*.rmn file
    ramen fmt files-or-folders  make the code look the same everywhere
    ramen install <github-url>  download a package into packages/
    ramen bytecode file.rmn     show the bytecode   (same as run --dump-bytecode)

Flags: --tree  --vm  --native  --dump-bytecode  --json  --ir  --verify
--native compiles to machine code (needs llvmlite; integers only).
"""

import errno
import json
import nativecheck
import os
import re
import signal
import sys

import repl
import vm
from checker import RamenTypeError, check, check_all
from compiler import compile_program, show
from interpreter import RamenError, run
from lexer import MAX_ERRORS, lex, lex_all
from parser import parse, parse_all
from stdlib import ExitProgram
from typedtree import TypedTree

VERSION = "0.7.0"  # keep the same as in pyproject.toml

# `ramen build` flags for speed measurements only (CBACKEND.md section 5g): flag -> C macro
BENCH = {"--bench-no-overflow": ("RAMEN_NO_OVERFLOW_CHECKS", "overflow checks are off"),
         "--bench-no-positions": ("RAMEN_NO_POSITIONS", "errors show no call trail"),
         "--bench-no-frozen": ("RAMEN_NO_FROZEN_CHECKS", "frozen-list checks are off")}
BENCH_FLAGS = tuple(BENCH)

USAGE = ("ramen [run|check|bytecode|llvm] file.rmn [--tree|--native] [--json]  or  "
         "ramen repl|test|fmt|install|types|ir")

# (words found in a message, how to fix it). The first match wins.
FIXES = [
    ("integer overflow", "Use smaller numbers: ints are 64-bit (up to 9223372036854775807)."),
    ("division by zero", "Check the number you divide by before dividing."),
    ("no case matches", "Add a 'case _:' at the end to catch everything else."),
    ("must handle every value", "Add `case _:` as the last case of the match."),
    ("must handle", "Add the missing case, or end the match with 'case _:'."),
    ("assertion failed", "Fix the code, or fix the condition in the assert."),
    ("has no method", "Check the spelling, or look at what methods this type has."),
    ("has no field", "Check the spelling of the field name."),
    ("must start with 'self'", "Write 'self' as the first parameter of the method."),
    ("cannot import the Python module", "Install it with: python -m pip install <name>"),
    ("not in the dict", "Check the key, or use dict.get(key, default)."),
    ("only works inside a loop", "Move 'break' or 'continue' into a for or while loop."),
    ("unknown type", "Use int, float, str, bool, list, dict, Option, Result or a class name."),
    ("native compilation does not support", "Run without --native, or remove that feature."),
    ("too big for native mode", "Use smaller numbers, or run without --native."),
    ("does not exist here", "Create the variable before the 'if' or loop that uses it."),
    ("cannot find or read", "Put that .rmn file in the same folder, and check its name."),
    ("in a circle", "Move the shared code into a third file."),
    ("is not imported", "Add an 'import' line at the top of the file."),
    ("allowed list", "Use only what pymodules.py allows."),
    ("has no value", "Check the spelling of the name in that module."),
    ("read-only", "Copy the value into your own 'let mut' variable."),
    ("cannot be inside a block", "Move this line to the left edge of the file."),
    ("returned something", "Use JSON with only whole numbers, text, true/false and lists."),
    ("wrong type of value", "Check the types you pass to this function."),
    (" failed: ", "Check the value you pass to this function."),
    ("no matching 'if'", "Line up 'else' with its 'if'."),
    ("result is too big", "Build a smaller string or list."),
    ("unknown character", "Remove the character. RAMEN does not support it yet."),
    ("missing its closing", 'Add a " at the end of the string.'),
    ("unknown escape", 'Use only \\n, \\" or \\\\ after a backslash.'),
    ("with spaces, not tabs", "Replace the tabs at the start of the line with spaces."),
    ("does not match any block", "Indent the line by the same number of spaces as its block."),
    ("unexpected indentation", "Remove the extra spaces at the start of the line."),
    ("an indented block", "Indent the next line, for example by 4 spaces."),
    ("expected ':'", "Add ':' at the end of the line."),
    ("expected ')'", "Add the missing ')'."),
    ("expected ']'", "Add the missing ']'."),
    ("expected a new line", "Put each statement on its own line."),
        ("expected", "Check the spelling and punctuation on this line."),
    ("only works inside", "Move 'return' into a function, or remove it."),
    ("same name", "Give each parameter a different name."),
    ("its type is unknown", "Annotated code needs a known type: write it in a typed let, "
                            "for example 'let n: int = f()', or add the missing type."),
    ("does not say what is inside", "Write the full type, for example list[int] or "
                                    "dict[str, int]."),
    ("comes from pyimport", "Use a function without a '->' return type for Python code, "
                            "or use RAMEN's own modules (io, json, math ...)."),
    ("must be a bool", "Write a comparison, such as 'x != 0', 'len(xs) > 0' or 's != \"\"'."),
    ("cannot be used as a value", "Write the call on its own line, or give the function a return type."),
    ("so it cannot return a value", "Write just 'return', or change '-> None' to a real type."),
    ("so return needs a value", "Write 'return' followed by a value of that type, or change "
                                "the type after '->'."),
    ("is declared", "Change the value, or change the written type."),
    ("cannot be given", "Use a new variable for a value of a different type."),
    ("promises to return", "Add a 'return' at the end of the function."),
    ("must return", "Return a value of that type, or change the type after '->'."),
    ("argument(s)", "Pass the number of arguments the function asks for."),
    ("did not return a value", "Add 'return' to the function, or call it on its own line."),
    ("only a 'let mut' variable", "Write `let mut` where the variable is made. A parameter, a "
                                  "loop variable or a case name cannot change: copy it into "
                                  "a `let mut` first."),
    ("cannot change", "Declare the variable with 'let mut'."),
    ("variable", "Create it first with 'let', and check the spelling."),
    ("already exists", "Rename one of the two functions."),
    ("built-in function", "Choose a different function name."),
    ("does not exist", "Define the function above this call, and check the spelling."),
    ("too many calls", "Make sure the function has a case where it stops calling itself."),
    ("range is too big", "Use a smaller range."),
    ("out of range", "Use an index from 0 to the length minus one."),
    ("cannot index", "Only strings and lists can be indexed."),
    ("index must be", "Use a whole number as the index."),
    ("cannot use", "Use matching types. str(value) turns a value into text."),
    ("must be", "Pass a value of the written type, or change the type."),
    ("'for' needs", "Loop over a list, a string or range(...)."),
    ("needs", "Check how many values you pass, and their types."),
    ("too long", "Use smaller numbers."),
    ("too deeply", "Use fewer brackets or blocks inside each other."),
]


def describe(kind, text, error=None):
    """Turn an error message into a dictionary with the details."""
    match = re.match(r"Line (\d+)(?:, column (\d+))?: (.*)", text, re.DOTALL)
    line = int(match.group(1)) if match else None
    column = int(match.group(2)) if match and match.group(2) else None
    message = match.group(3) if match else text

    message = re.sub(r"^in \S+: ", "", message)  # 'file' says which file
    fix = "Read the message and check the code near that line."
    for words, advice in FIXES:
        if words in message:
            fix = advice
            break

    frames = getattr(error, "frames", [])
    trace = [{"file": path, "line": call_line, "function": caller}
             for path, call_line, caller in reversed(frames)]
    return {"type": kind, "line": line, "column": column, "message": message,
            "fix": fix, "file": getattr(error, "path", None), "trace": trace,
            "function": getattr(error, "innermost", None) or "<program>"}


def source_line(path, line):
    """The text of one line of a file, or None."""
    try:
        with open(path, encoding="utf-8-sig") as file:
            return file.read().split("\n")[line - 1].rstrip().replace("\t", " ")
    except (OSError, UnicodeDecodeError, IndexError, TypeError):
        return None


def short(path):
    """A file name as short as is clear."""
    try:
        relative = os.path.relpath(path)
    except ValueError:
        return path
    return relative if not relative.startswith("..") else path


def pointer(path, problem):
    """The faulty line with a ^ under the exact column."""
    text = source_line(problem.get("file") or path, problem["line"])
    if text is None:
        return ""
    column = problem["column"]
    if not column:
        return f"    {text.strip()}"
    return f"    {text}\n    {' ' * (column - 1)}^"


def run_file(path, command, mode="vm", args=None, dump=False, verify=False):
    """Run or only check a program. Return None, or a description of what went wrong."""
    try:
        with open(path, encoding="utf-8-sig") as file:
            code = file.read()
    except (OSError, UnicodeDecodeError) as error:
        reason = getattr(error, "strerror", None) or "it is not UTF-8 text"
        problem = describe("FileError", f"cannot read {path!r}: {reason}")
        problem["fix"] = "Check the file name and that it is a UTF-8 text file."
        return problem

    try:
        tree = parse(lex(code))
        typed = TypedTree() if mode == "ir" else None  # the IR is made from the typed tree
        check(tree, typed=typed)
        if command == "run" and mode == "ir":
            return run_ir(tree, typed, path, verify)
        if command == "bytecode" or dump:
            show(compile_program(tree))
        elif command == "llvm" or (command == "run" and mode == "native"):
            return run_native(tree, code, command)
        elif command == "run":
            (run if mode in ("interpreter", "tree") else vm.run)(tree, path, args)
    except SyntaxError as caught:
        return fill_file(describe("SyntaxError", str(caught), caught), path)
    except RamenTypeError as caught:
        return fill_file(describe("TypeError", str(caught), caught), path)
    except RamenError as caught:
        return fill_file(describe("RuntimeError", str(caught), caught), path)
    except lower_bug() as caught:
        return describe("InternalError", str(caught))
    except ExitProgram as caught:
        return {"type": "Exit", "code": caught.code, "line": None, "column": None,
                "message": "", "fix": "", "file": None, "trace": []}
    except RecursionError:
        return describe("RuntimeError", "the program is nested too deeply")
    return None


def lower_bug():
    import lower
    return lower.LoweringBug


def run_ir(tree, typed, path, verify=False):
    """`ramen run --ir`: run `main` through the IR interpreter. Returns None or a problem.
    Only `fn main() -> None:` and what it calls are run (top-level statements are not)."""
    import irinterp
    import lower
    reports = nativecheck.analyse(tree, typed)
    lowered = lower.lower_program(tree, typed, reports, verify=verify)
    ok, why = reports.entry
    if ok and "main" in lowered.skipped:
        ok, why = False, "`main` is " + lowered.skipped["main"]
    if not ok:
        problem = describe("IRError", f"cannot run through the IR: {why}")
        problem["fix"] = "Write `fn main() -> None:` using only what `ramen ir` can lower."
        return problem
    # where the top-level `main()` call is (for the call trail of an error, like `ramen run`)
    call = next((s for s in tree[1:] if s[0] == "do call" and s[1][0] == "call main"), None)
    position = call[1][1] if call else None
    irinterp.run_program(lowered.program, os.path.abspath(path), *lower.where(position))
    return None


def check_file(path):
    """Check one file. Return a list of EVERY problem found (empty if none):
    all the bad lines, or else all the syntax errors, or else all the type errors."""
    try:
        with open(path, encoding="utf-8-sig") as file:
            code = file.read()
    except (OSError, UnicodeDecodeError):
        return [run_file(path, "check")]  # run_file words this problem
    kind = "SyntaxError"
    tokens, errors = lex_all(code)
    if not errors:
        tree, errors = parse_all(tokens)
    if not errors:
        kind = "TypeError"
        errors = check_all(tree)
    return [fill_file(describe(kind, str(error), error), path)
            for error in errors[:MAX_ERRORS]]


def native_file(path):
    """Check one file and give back (reports, problems): for every function, whether it is in
    the native subset and why not (nativecheck.py). Nothing is run. With problems in the file
    there is no report: they are the problems 'check' finds."""
    problems = check_file(path)
    if problems:
        return None, problems
    with open(path, encoding="utf-8-sig") as file:
        tree = parse(lex(file.read()))
    typed = TypedTree()
    check(tree, typed=typed)
    return nativecheck.analyse(tree, typed), []


def lowered_file(path, verify=False):
    """Check one file and lower it: give back (lowered, problems). `lowered` has `.program`
    (the IR of every function that could be lowered) and `.skipped` (name -> why not). With
    problems in the file there is nothing to lower: they are the problems 'check' finds."""
    import lower
    problems = check_file(path)
    if problems:
        return None, problems
    with open(path, encoding="utf-8-sig") as file:
        tree = parse(lex(file.read()))
    typed = TypedTree()
    check(tree, typed=typed)
    return lower.lower_program(tree, typed, verify=verify), []


def shown_type(kind):
    """A type for people: ? when the checker could not tell."""
    return "?" if kind is None else kind


def types_file(path):
    """Check one file and give back (report, problems). The report lists every annotated
    function with the type of each of its variables and expressions; it is None when the
    file has problems (the same ones 'check' finds)."""
    problems = check_file(path)
    if problems:
        return None, problems
    with open(path, encoding="utf-8-sig") as file:
        tree = parse(lex(file.read()))
    typed = TypedTree()
    check(tree, typed=typed)
    functions = []
    for function in typed.functions:
        functions.append({
            "function": function.name, "line": function.line,
            "parameters": [{"name": name, "type": kind}
                           for name, kind in function.parameters],
            "return_type": function.return_type,
            "variables": [{"name": name, "line": line, "type": kind, "kind": how}
                          for name, line, kind, how in function.variables],
            "expressions": [{"line": line, "text": text, "type": kind}
                            for line, text, kind, _ in typed.entries(function)]})
    return {"ok": True, "file": path, "functions": functions}, []


def print_types(report):
    """The report as text: each annotated function, then its source lines with the
    types found on each line."""
    try:
        with open(report["file"], encoding="utf-8-sig") as file:
            lines = file.read().splitlines()
    except OSError:
        lines = []
    if not report["functions"]:
        print("no annotated functions (every parameter and the return need a type)")
    for function in report["functions"]:
        parameters = ", ".join(f"{p['name']}: {p['type']}" for p in function["parameters"])
        print(f"fn {function['function']}({parameters}) -> {function['return_type']}"
              f"   (line {function['line']})")
        print("  variables:")
        for variable in function["variables"]:
            print(f"    {variable['name']} : {shown_type(variable['type'])}"
                  f"   ({variable['kind']}, line {variable['line']})")
        previous = None
        for expression in function["expressions"]:
            if expression["line"] != previous:
                previous = expression["line"]
                text = lines[previous - 1].strip() if 0 < previous <= len(lines) else ""
                print(f"  line {previous}:  {text}")
            print(f"    {expression['text']} : {shown_type(expression['type'])}")
        print()


def fill_file(problem, path):
    """Say which file the error is in (the main file if nothing else is known)."""
    if not problem["file"]:
        problem["file"] = os.path.abspath(path)
    return problem


def run_native(tree, code, command):
    """Native mode. llvmlite is only needed if you ask for it."""
    try:
        import native
    except ImportError:
        problem = describe("NativeError", "llvmlite is not installed")
        problem["fix"] = "Type: python -m pip install llvmlite"
        return problem

    try:
        if command == "llvm":
            print(native.to_llvm(tree, code))
        else:
            native.run(tree, code)
    except native.NativeError as error:
        return describe("NativeError", str(error))
    except RamenError as error:
        return describe("RuntimeError", str(error), error)
    return None


def build_problem(kind, message, fix):
    problem = describe(kind, message)
    problem["fix"] = fix
    return problem


def parse_build(arguments):
    """`file.rmn [-o out] [--target windows|linux] [--memory-limit MB]` ->
    (path, output, target, memory limit or None), or a problem.
    Without --target the program is for the system `ramen` runs on."""
    import ctools
    path, output, target, memory_limit = None, None, ctools.HOST_TARGET, None
    rest = list(arguments)
    while rest:
        word = rest.pop(0)
        if word in ("-o", "--target", "--memory-limit"):
            if not rest:
                return build_problem("UsageError", f"{word} needs a value",
                                     f"Type: ramen build file.rmn {word} ...")
            value = rest.pop(0)
            if word == "-o":
                output = value
            elif word == "--memory-limit":
                if not (value.isascii() and value.isdigit() and 0 < int(value) <= 1_000_000):
                    return build_problem("UsageError", f"bad memory limit {value!r}",
                                         "Give it in MB, a whole number from 1 to 1000000: "
                                         "--memory-limit 2048")
                memory_limit = int(value)
            elif value in ("windows", "linux"):
                target = value
            else:
                return build_problem("UsageError", f"unknown target {value!r}",
                                     "Use --target windows or --target linux.")
        elif path is None:
            path = word
        else:
            return build_problem("UsageError", f"too many files: {word!r}",
                                 "Build one file at a time.")
    if path is None:
        return build_problem("UsageError", "which file?", "Type: ramen build file.rmn")
    if output is None:
        stem = os.path.splitext(os.path.basename(path))[0]
        output = stem + (".exe" if target == "windows" else "")
    return path, output, target, memory_limit


def build_file(path, output, target, flags, memory_limit=None):
    """`ramen build`: the .rmn file -> C -> zig cc -> a program at `output`. Returns None or a
    problem. With --emit-c (or when zig refuses our C) the C file is kept next to it."""
    import shutil
    import tempfile

    import cbackend
    import ctools
    try:
        c_text = cbackend.c_from_file(path, target)
    except cbackend.NotBuildable as refusal:
        return fill_file(refusal.problem, path)
    except cbackend.Unsupported as refusal:
        return build_problem("BuildError", str(refusal),
                             "Use only int, float, bool, str and list in `main` and the "
                             "functions it calls (Option and Result come in a later stage).")
    c_kept = os.path.splitext(output)[0] + ".c" if output.endswith(".exe") else output + ".c"
    defines = [f"-DRAMEN_MEMORY_LIMIT_MB={memory_limit}"] if memory_limit else []
    for flag, (macro, words) in BENCH.items():
        if flag in flags:
            defines.append(f"-D{macro}")
            print(f"ramen build: benchmark build: {words}, results may differ from "
                  f"ramen run", file=sys.stderr)
    with tempfile.TemporaryDirectory() as folder:
        c_path = os.path.join(folder, "program.c")
        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(c_text)
        ctools.copy_runtime(folder)
        exe = os.path.join(folder, "program" + (".exe" if target == "windows" else ""))
        try:
            ok, messages = ctools.compile_c(c_path, exe, defines, target)
        except ctools.ZigMissing as missing:
            return build_problem("BuildError", "zig is not installed", str(missing))
        if not ok:
            shutil.copyfile(c_path, c_kept)
            return build_problem(
                "InternalError", "the C compiler refused the C code that ramen made. This is "
                f"a bug in the C backend, not in your program. The C file is kept: {c_kept}\n"
                + messages, "Please report it, with the .rmn file and the C file.")
        if "--emit-c" in flags:
            shutil.copyfile(c_path, c_kept)
        shutil.move(exe, output)
    return None


def run_built(output, target):
    """`ramen build --run`: start the program; its exit code becomes ramen's."""
    import subprocess

    import ctools
    sys.stdout.flush()
    if target == "linux":
        problem = ctools.wsl_problem()
        if problem:
            print(f"ramen build --run: cannot start a Linux program: {problem}", file=sys.stderr)
            return 1
        return subprocess.run(ctools.wsl_command([ctools.wsl_path(output)], os.getcwd()))\
            .returncode
    if os.name != "nt":
        print("ramen build --run: a Windows program cannot start here. Use --target linux.",
              file=sys.stderr)
        return 1
    try:
        return subprocess.run([os.path.abspath(output)]).returncode
    except OSError as error:
        if getattr(error, "winerror", None) == 4551:
            print("ramen build --run: Windows refused to start the program (Smart App "
                  "Control blocks programs that are not signed). Use --target linux to run "
                  "it in WSL instead.", file=sys.stderr)
            return 1
        raise


def print_problem(path, problem):
    """Show an error: the call trail, then where it happened, then a fix."""
    if problem.get("trace"):
        print("Traceback (most recent call last):", file=sys.stderr)
        for frame in problem["trace"]:
            print(f'  File "{short(frame["file"])}", line {frame["line"]}, '
                  f'in {frame["function"]}', file=sys.stderr)
            text = source_line(frame["file"], frame["line"])
            if text:
                print(f"    {text.strip()}", file=sys.stderr)
    print(f"{problem['type']}: {problem['message']}", file=sys.stderr)
    if problem["line"]:
        where = f"line {problem['line']}"
        if problem["column"]:
            where += f", column {problem['column']}"
        file = problem.get("file") or path
        inside = f" (in {problem['function']})" if problem["function"] != "<program>" else ""
        print(f"  --> {short(file)}, {where}{inside}", file=sys.stderr)
        shown = pointer(path, problem)
        if shown:
            print(shown, file=sys.stderr)
    print(f"Fix: {problem['fix']}", file=sys.stderr)


FLAGS = ("--json", "--vm", "--tree", "--native", "--dump-bytecode", "--ir", "--verify",
         "--emit-c", "--run") + BENCH_FLAGS
COMMANDS = ("run", "check", "types", "bytecode", "llvm", "repl", "test", "fmt", "install", "ir",
            "build")


def split_flags(arguments):
    """Take the flags out. After '--', everything belongs to the program."""
    flags, rest = set(), []
    for position, argument in enumerate(arguments):
        if argument == "--":
            rest.extend(arguments[position + 1:])
            break
        if argument in FLAGS:
            flags.add(argument)
        else:
            rest.append(argument)
    return flags, rest


class LastCharTracker:
    """Passes everything on to the real stdout and remembers if a line was left unfinished."""

    def __init__(self, stream):
        self.stream = stream
        self.unfinished_line = False

    def write(self, text):
        if text:
            self.unfinished_line = not text.endswith("\n")
        return self.stream.write(text)

    def __getattr__(self, name):
        return getattr(self.stream, name)


def main(argv=None):
    """The command line. When whoever reads the output stops early (`| head -1`), stop
    quietly, like other Unix tools."""
    try:
        try:
            command_line(argv)
        finally:
            sys.stdout.flush()  # find a closed pipe here, not while Python shuts down
    except OSError as error:
        # Windows reports a closed pipe as "invalid argument"
        if not (isinstance(error, BrokenPipeError)
                or (os.name == "nt" and error.errno == errno.EINVAL)):
            raise
        stop_quietly()


def stop_quietly():
    """End now, with no message: by the signal SIGPIPE where there is one."""
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
        signal.raise_signal(signal.SIGPIPE)
    os._exit(1)  # Windows. A normal exit would try to write what is left, and complain


def command_line(argv=None):
    sys.setrecursionlimit(10000)
    # Print any language, even when output goes to a pipe or a file
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    flags, arguments = split_flags(sys.argv[1:] if argv is None else argv)
    if arguments in (["--version"], ["-V"]):
        print(f"RAMEN {VERSION}")
        return
    if arguments in (["--help"], ["-h"], ["help"]):
        print(__doc__)
        return

    as_json = "--json" in flags
    mode = "vm"
    if "--ir" in flags:
        mode = "ir"
    if "--tree" in flags:
        mode = "tree"
    if "--native" in flags:
        mode = "native"

    if not arguments or arguments == ["repl"]:
        repl.main()
        return
    if arguments[0] == "test":
        import runner
        sys.exit(runner.main(arguments[1:]))
    if arguments[0] == "fmt":
        import formatter
        sys.exit(formatter.main(arguments[1:]))
    if arguments[0] == "install":
        import packages
        sys.exit(packages.main(arguments[1:]))

    command = "run"  # 'ramen file.rmn' is the same as 'ramen run file.rmn'
    if arguments[0] in COMMANDS:
        command = arguments.pop(0)
    program_args = arguments[1:]

    if command == "build":
        parsed = parse_build(arguments)
        if isinstance(parsed, dict):
            print_problem("", parsed)
            sys.exit(1)
        path, output, target, memory_limit = parsed
        problem = build_file(path, output, target, flags, memory_limit)
        if problem:
            print_problem(path, problem)
            sys.exit(1)
        if "--run" in flags:
            sys.exit(run_built(output, target))
        print(f"built {output}")
        sys.exit(0)

    if command == "ir" and len(arguments) == 1:
        import irprint
        import lower
        try:
            lowered, problems = lowered_file(arguments[0], verify="--verify" in flags)
        except lower.LoweringBug as bug:
            print(f"ramen ir: internal error: {bug}", file=sys.stderr)
            sys.exit(2)
        sys.stdout.flush()
        if problems:
            for problem in problems:
                print_problem(arguments[0], problem)
            sys.exit(1)
        notes = [f"# not lowered: {name}: {why}" for name, why in lowered.skipped.items()]
        if as_json:  # the IR on stdout (one JSON document); the notes go to stderr
            print(irprint.as_json(lowered.program))
            for note in notes:
                print(note, file=sys.stderr)
        else:  # a note is a `#` comment line, so the output still reads back with irprint.parse
            print(irprint.show(lowered.program) + "\n".join(notes))
        sys.exit(0)

    if command == "check" and "--native" in flags and len(arguments) == 1:
        reports, problems = native_file(arguments[0])
        sys.stdout.flush()
        if as_json:
            print(json.dumps(nativecheck.as_data(reports) if reports is not None else
                             {"ok": False, "file": arguments[0], "errors": problems}))
        elif problems:
            for problem in problems:
                print_problem(arguments[0], problem)
        else:
            print(nativecheck.as_text(reports))
        sys.exit(1 if problems else 0)

    if command == "check" and len(arguments) == 1:
        problems = check_file(arguments[0])
        sys.stdout.flush()
        if as_json:  # one report, for tools and AI assistants
            print(json.dumps({"ok": not problems, "file": arguments[0],
                              "errors": problems}))
        elif not problems:
            print("OK")
        else:
            for problem in problems:
                print_problem(arguments[0], problem)
            if len(problems) > 1:
                print(f"{len(problems)} problems found", file=sys.stderr)
        sys.exit(1 if problems else 0)

    if command == "types" and len(arguments) == 1:
        report, problems = types_file(arguments[0])
        sys.stdout.flush()
        if as_json:
            print(json.dumps(report if report else
                             {"ok": False, "file": arguments[0], "errors": problems}))
        elif problems:
            for problem in problems:
                print_problem(arguments[0], problem)
        else:
            print_types(report)
        sys.exit(1 if problems else 0)

    tracker = None
    if as_json and command == "run":
        tracker = sys.stdout = LastCharTracker(sys.stdout)
    try:
        if arguments and (command == "run" or len(arguments) == 1):
            problem = run_file(arguments[0], command, mode, program_args,
                               dump="--dump-bytecode" in flags, verify="--verify" in flags)
        else:
            problem = describe("UsageError", "wrong command")
            problem["fix"] = f"Type: {USAGE}"
    except KeyboardInterrupt:
        sys.exit("Stopped.")

    if tracker is not None:
        sys.stdout = tracker.stream
        if tracker.unfinished_line:  # the report must start on its own line
            print()
    if problem and problem["type"] == "Exit":
        sys.stdout.flush()
        if tracker is not None:
            print(json.dumps({"ok": problem["code"] == 0, "file": arguments[0],
                              "errors": []}))
        sys.exit(problem["code"])

    # 'check --json' always prints one report, for tools and AI assistants
    if as_json and command == "check" and len(arguments) == 1:
        report = {"ok": problem is None, "file": arguments[0],
                  "errors": [] if problem is None else [problem]}
        sys.stdout.flush()
        print(json.dumps(report))
        sys.exit(0 if problem is None else 1)

    if problem is None:
        if command == "check":
            print("OK")
        elif tracker is not None:  # 'run --json' ends with the same report as 'check --json'
            print(json.dumps({"ok": True, "file": arguments[0], "errors": []}))
        return

    sys.stdout.flush()  # show the program's output before the error
    if as_json:  # the same report shape as 'check --json'
        print(json.dumps({"ok": False, "file": arguments[0] if arguments else "",
                          "errors": [problem]}))
    else:
        print_problem(arguments[0] if arguments else "", problem)
    sys.exit(1)


if __name__ == "__main__":
    main()

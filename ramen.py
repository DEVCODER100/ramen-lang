"""The RAMEN command:

    ramen                       open the interactive prompt (REPL)
    ramen run file.rmn [args]   run a program (bytecode VM; --tree = tree walker)
    ramen check file.rmn        find syntax and type errors without running
    ramen types file.rmn        show the type the checker found for every expression
    ramen check file.rmn --native  list which functions a future compiler could handle
    ramen ir file.rmn [--json] [--verify]  show the IR of the functions that can be lowered
    ramen run --ir file.rmn     run `main` through the IR interpreter (a check of the IR)
    ramen build file.rmn [-o out] [--emit-c] [--run] [--target windows|linux] [--memory-limit MB]
                                compile to a real program with zig (numbers, strings, lists, Option, Result)
    ramen test [folder]         run every test_*.rmn file
    ramen fmt files-or-folders  make the code look the same everywhere
    ramen install <github-url>  download a package into packages/
    ramen bytecode file.rmn     show the bytecode   (same as run --dump-bytecode)

Flags: --tree  --vm  --native  --dump-bytecode  --json  --ir  --verify
--native compiles to machine code (needs llvmlite; integers only).
"""

import errno
import functools
import json
import nativecheck
import os
import re
import signal
import subprocess
import sys

import repl
import vm
from checker import RamenTypeError, check, check_all
from compiler import compile_program, show
from interpreter import RECURSION_LIMIT, RamenError, run
from lexer import MAX_ERRORS, lex, lex_all
from parser import parse, parse_all
from pyffi import pip_command
from stdlib import ExitProgram
from typedtree import TypedTree

VERSION = "0.9.1"  # keep the same as in pyproject.toml

# the flags `ramen build` (that is BOXoBOX, its boxobox/build.py) understands; split_flags needs
# the names, BOXoBOX's tests (boxtests/test_ramen_build.py) check that they are the ones it has
BUILD_FLAGS = ("--emit-c", "--run", "--bench-no-overflow", "--bench-no-positions",
               "--bench-no-frozen")

USAGE = ("ramen [run|check|bytecode|llvm] file.rmn [--tree|--native] [--json]  or  "
         "ramen repl|test|fmt|install|types|ir|build")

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
    ("cannot import the Python module", f"Install it with: {pip_command('<name>')}"),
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


def too_deep(path):
    """The problem of a file nested deeper than Python can follow (Python's RecursionError)."""
    return fill_file(describe("RuntimeError", "the program is nested too deeply"), path)


def unless_too_deep(function):
    """For a function that gives (result, problems): a file that is too deep is a problem,
    not a traceback."""
    @functools.wraps(function)
    def wrapped(path, *args, **kwargs):
        try:
            return function(path, *args, **kwargs)
        except RecursionError:
            return None, [too_deep(path)]
    return wrapped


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
    try:
        tokens, errors = lex_all(code)
        if not errors:
            tree, errors = parse_all(tokens)
        if not errors:
            kind = "TypeError"
            errors = check_all(tree)
    except RecursionError:
        return [too_deep(path)]
    return [fill_file(describe(kind, str(error), error), path)
            for error in errors[:MAX_ERRORS]]


@unless_too_deep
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


@unless_too_deep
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


@unless_too_deep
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


FLAGS = ("--json", "--vm", "--tree", "--native", "--dump-bytecode", "--ir", "--verify"
         ) + BUILD_FLAGS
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


NO_BOXOBOX = ("ramen build: BOXoBOX is not installed. Install BOXoBOX to build native programs: "
              "get it from https://github.com/DEVCODER100/BOXoBOX-compiler-for-RAMEN- "
              "(on Linux, its release file boxobox-compiler-linux-x86_64.tar.gz has an install.sh).")

# set for a `boxobox` program that `ramen build` started: if that one comes back to
# `ramen build`, stop instead of starting each other for ever
STARTED_BOXOBOX = "RAMEN_BUILD_STARTED_BOXOBOX"


def find_boxobox():
    """The `boxobox` program: on the PATH, then in ~/.local/bin. None if there is none.
    Only full folder names count, so a file in the folder you build in is never run."""
    names = ["boxobox.exe", "boxobox.cmd", "boxobox.bat"] if os.name == "nt" else ["boxobox"]
    folders = os.environ.get("PATH", "").split(os.pathsep)
    folders.append(os.path.join(os.path.expanduser("~"), ".local", "bin"))
    for folder in filter(os.path.isabs, folders):
        for name in names:
            program = os.path.join(folder, name)
            if os.path.isfile(program) and os.access(program, os.X_OK):
                return program
    return None


def run_boxobox(words):
    """`boxobox build <words>`, with its exit code. On Linux it takes the place of this
    process, so Ctrl+C, signals and the exit code are the compiler's own."""
    program = find_boxobox()
    if program is None or os.environ.get(STARTED_BOXOBOX):
        print(NO_BOXOBOX, file=sys.stderr)
        return 1
    command = [program, "build", *words]
    environment = {**os.environ, STARTED_BOXOBOX: "1"}
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        if os.name == "nt":  # Windows cannot replace a process
            return subprocess.run(command, env=environment).returncode
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # Python ignores it; the next one may not
        os.execve(program, command, environment)
    except OSError as error:
        print(f"ramen build: cannot start {program}: {error.strerror}", file=sys.stderr)
        return 1


def build_with_boxobox(arguments, flags, words):
    """`ramen build`: the compiler is BOXoBOX (its own repository); the language does not need
    it for anything else. The package `boxobox` is used if Python can import it, else the
    program `boxobox` is run with `words` (what came after `ramen`, without `build`).
    Returns the exit code."""
    try:
        from boxobox import build
    except ImportError as missing:  # not found, or an empty `boxobox` folder
        if missing.name != "boxobox":
            raise
        return run_boxobox(words)
    try:
        return build.command(arguments, flags)
    except RecursionError:  # a later step of the build went deeper than the check did
        print_problem("", describe("RuntimeError", "the program is nested too deeply"))
        return 1


def command_line(argv=None):
    sys.setrecursionlimit(RECURSION_LIMIT)
    # Print any language, even when output goes to a pipe or a file
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    typed_words = list(sys.argv[1:] if argv is None else argv)
    flags, arguments = split_flags(typed_words)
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
        typed_words.remove("build")  # the first one is the command: flags start with --
        sys.exit(build_with_boxobox(arguments, flags, typed_words))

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

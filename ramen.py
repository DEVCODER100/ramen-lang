"""The RAMEN command:  python ramen.py run|check|bytecode file.rmn [--vm] [--json]
                    python ramen.py repl

--vm compiles to bytecode and uses the virtual machine.
--native compiles to machine code (needs llvmlite; integers only).
'llvm file.rmn' shows the LLVM code.
"""

import json
import re
import sys

import repl
import vm
from checker import RamenTypeError, check
from compiler import compile_program, show
from interpreter import RamenError, run
from lexer import lex
from parser import parse

VERSION = "0.1.0"  # keep the same as in pyproject.toml

USAGE = ("python ramen.py run|check|bytecode|llvm file.rmn [--vm|--native] [--json]"
         "  or  python ramen.py repl")

# (words found in a message, how to fix it). The first match wins.
FIXES = [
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
    ("unknown type", "Use one of: int, str, bool, list."),
    ("expected", "Check the spelling and punctuation on this line."),
    ("only works inside", "Move 'return' into a function, or remove it."),
    ("same name", "Give each parameter a different name."),
    ("is declared", "Change the value, or change the written type."),
    ("cannot be given", "Use a new variable for a value of a different type."),
    ("promises to return", "Add a 'return' at the end of the function."),
    ("must return", "Return a value of that type, or change the type after '->'."),
    ("argument(s)", "Pass the number of arguments the function asks for."),
    ("did not return a value", "Add 'return' to the function, or call it on its own line."),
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


def describe(kind, text):
    """Turn an error message into a dictionary with four parts."""
    match = re.match(r"Line (\d+)(?:, column (\d+))?: (.*)", text, re.DOTALL)
    line = int(match.group(1)) if match else None
    column = int(match.group(2)) if match and match.group(2) else None
    message = match.group(3) if match else text

    fix = "Read the message and check the code near that line."
    for words, advice in FIXES:
        if words in message:
            fix = advice
            break

    return {"type": kind, "line": line, "column": column,
            "message": message, "fix": fix}


def pointer(path, problem):
    """The faulty line with a ^ under the exact column."""
    line, column = problem["line"], problem["column"]
    if not column or problem["message"].startswith("in "):
        return ""  # no column, or the mistake is in an imported file
    try:
        with open(path, encoding="utf-8-sig") as file:
            lines = file.read().split("\n")
        text = lines[line - 1].rstrip().replace("\t", " ")
    except (OSError, UnicodeDecodeError, IndexError):
        return ""
    return f"    {text}\n    {' ' * (column - 1)}^"


def run_file(path, command, mode="interpreter"):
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
        check(tree)
        if command == "bytecode":
            show(compile_program(tree))
        elif command == "llvm" or (command == "run" and mode == "native"):
            return run_native(tree, code, command)
        elif command == "run":
            (vm.run if mode == "vm" else run)(tree, path)
    except SyntaxError as error:
        return describe("SyntaxError", str(error))
    except RamenTypeError as error:
        return describe("TypeError", str(error))
    except RamenError as error:
        return describe("RuntimeError", str(error))
    except RecursionError:
        return describe("RuntimeError", "the program is nested too deeply")
    except ValueError:  # Python refuses to convert numbers with 4300+ digits
        return describe("RuntimeError", "a number is too long")
    return None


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
        return describe("RuntimeError", str(error))
    return None


def main():
    sys.setrecursionlimit(10000)
    # Print any language, even when output goes to a pipe or a file
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    arguments = sys.argv[1:]
    if arguments == ["--version"]:
        print(f"RAMEN {VERSION}")
        return
    as_json = "--json" in arguments
    mode = "interpreter"
    if "--vm" in arguments:
        mode = "vm"
    if "--native" in arguments:
        mode = "native"
    arguments = [a for a in arguments if a not in ("--json", "--vm", "--native")]

    if arguments == ["repl"]:
        repl.main()
        return

    try:
        if len(arguments) == 2 and arguments[0] in ("run", "check", "bytecode", "llvm"):
            problem = run_file(arguments[1], arguments[0], mode)
        else:
            problem = describe("UsageError", "wrong command")
            problem["fix"] = f"Type: {USAGE}"
    except KeyboardInterrupt:
        sys.exit("Stopped.")

    # 'check --json' always prints one report, for tools and AI assistants
    if as_json and arguments[0:1] == ["check"] and len(arguments) == 2:
        report = {"ok": problem is None, "file": arguments[1],
                  "errors": [] if problem is None else [problem]}
        sys.stdout.flush()
        print(json.dumps(report))
        sys.exit(0 if problem is None else 1)

    if problem is None:
        if arguments[0] == "check":
            print("OK")
        return

    sys.stdout.flush()  # show the program's output before the error
    if as_json:
        print(json.dumps(problem), file=sys.stderr)
    else:
        where = f" on line {problem['line']}" if problem["line"] else ""
        if problem["column"]:
            where += f", column {problem['column']}"
        print(f"{problem['type']}{where}: {problem['message']}", file=sys.stderr)
        shown = pointer(arguments[1], problem) if len(arguments) == 2 else ""
        if shown:
            print(shown, file=sys.stderr)
        print(f"Fix: {problem['fix']}", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()

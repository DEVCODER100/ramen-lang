"""The REPL: type RAMEN one piece at a time and see the result.

REPL means Read, Evaluate, Print, Loop.
"""

import os

try:  # gives the arrow-key history and editing on Linux and Mac
    import readline  # noqa: F401
except ImportError:  # Windows: the console has its own up-arrow history
    readline = None

import interpreter as base
from checker import RamenTypeError, check, type_of
from lexer import lex
from parser import Parser, parse
from values import show

ERRORS = (SyntaxError, RamenTypeError, base.RamenError, RecursionError, ValueError)


class Session:
    """Remembers variables, functions and types between inputs."""

    def __init__(self, folder="."):
        base.start(os.path.join(folder, "<repl>"))  # imports look in 'folder'
        self.types = {}  # what the checker knows about variables
        self.signatures = {}  # what the checker knows about functions

    def run(self, source):
        tokens = lex(source)
        expression = as_expression(tokens)
        types, signatures = dict(self.types), dict(self.signatures)

        if expression:  # something like  x + 1  : show its value
            type_of(expression, types, signatures)
            self.show(expression)
        else:
            tree = parse(tokens)
            check(tree, types, signatures)
            base.run_block(tree, base.current["variables"])

        # Only remember the new types if everything worked
        self.types, self.signatures = types, signatures

    def show(self, node):
        variables = base.current["variables"]
        if node[0].startswith("call "):  # a call may give nothing back
            label, line, *arguments = node
            value = base.call_function(label.split()[1], line, arguments, variables)
        else:
            value = base.evaluate(node, variables)
        if value is not None:
            print(show(value, quote=True))


def as_expression(tokens):
    """The tree, if the whole input is one expression. Otherwise None."""
    parser = Parser(tokens)
    try:
        node = parser.expression()
    except SyntaxError:
        return None
    return node if parser.peek()[0] == "END" else None


def needs_more(lines):
    """Is the input unfinished?"""
    if lines[0].rstrip().endswith(":") or lines[0].startswith(("@",)):
        return lines[-1].strip() != ""  # a block ends with an empty line
    try:
        kinds = [token[0] for token in lex("\n".join(lines))]
    except SyntaxError:
        return False  # let run() report the mistake
    opened = sum(kinds.count(k) for k in ("LPAREN", "LBRACKET", "LBRACE"))
    closed = sum(kinds.count(k) for k in ("RPAREN", "RBRACKET", "RBRACE"))
    return opened > closed


def main():
    print("RAMEN REPL. 'exit' leaves, 'history' lists what you typed, "
          "'help' shows tips. End a block with an empty line.")
    session = Session()
    history = []

    while True:
        try:
            lines = [input("ramen> ")]
            if lines[0].strip() == "exit":
                break
            if not lines[0].strip():
                continue
            if lines[0].strip() == "history":
                for number, entry in enumerate(history, start=1):
                    print(f"{number:3}  {entry.splitlines()[0]}")
                continue
            if lines[0].strip() == "help":
                print("Type any RAMEN code. A bare expression shows its value.\n"
                      "Blocks (if, fn, class ...) end with an empty line.")
                continue
            while needs_more(lines):
                lines.append(input("  ...> "))
            history.append("\n".join(lines))
            session.run("\n".join(lines))
        except EOFError:  # Ctrl+Z then Enter on Windows
            print()
            break
        except KeyboardInterrupt:  # Ctrl+C: give up on this input only
            print("\nStopped.")
        except RecursionError:
            print("Error: nested too deeply")
        except ERRORS as error:
            print(f"Error: {error}")


if __name__ == "__main__":
    main()

"""The REPL: type RAMEN one piece at a time and see the result.

REPL means Read, Evaluate, Print, Loop.
"""

import os

import interpreter as base
from checker import RamenTypeError, check, type_of
from lexer import lex
from parser import Parser, parse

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
            print(repr(value) if type(value) is str else value)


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
    if lines[0].rstrip().endswith(":"):
        return lines[-1].strip() != ""  # a block ends with an empty line
    try:
        kinds = [token[0] for token in lex("\n".join(lines))]
    except SyntaxError:
        return False  # let run() report the mistake
    opened = kinds.count("LPAREN") + kinds.count("LBRACKET")
    closed = kinds.count("RPAREN") + kinds.count("RBRACKET")
    return opened > closed


def main():
    print("RAMEN REPL. Type 'exit' to leave. End a block with an empty line.")
    session = Session()

    while True:
        try:
            lines = [input("ramen> ")]
            if lines[0].strip() == "exit":
                break
            if not lines[0].strip():
                continue
            while needs_more(lines):
                lines.append(input("  ...> "))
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

"""ramen fmt: make RAMEN code look the same everywhere.

What it does:
  * indents with 4 spaces per level
  * one space around operators and after commas, none inside brackets
  * two spaces before a trailing # comment
  * no trailing spaces, at most 2 blank lines in a row, one newline at the end

It works line by line (not from the syntax tree) so comments are kept.
Before it changes a file it checks that the new text means exactly the same
(the same tokens). If not, the file is left alone.
"""

import os
import sys

from lexer import lex, read_fstring, read_string
from runner import find_files

TWO_CHAR = ("->", "//", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=")
OPENING, CLOSING = "([{", ")]}"
# Words after which '(' or '-' or '[' start a new value instead of continuing one
KEYWORDS = {"if", "elif", "while", "for", "in", "and", "or", "not", "return", "let",
            "mut", "import", "from", "as", "else", "raise", "assert", "match",
            "case", "except", "try", "finally", "class", "fn", "break", "continue",
            "pass", "pyimport", "True", "False", "None"}
VALUE_WORDS = {"True", "False", "None"}
BINARY = set(TWO_CHAR) | {"+", "-", "*", "/", "%", "=", "<", ">", "|"}


class FormatError(Exception):
    pass


def tokenize(text, number=1):
    """Cut one line into (kind, text) pieces: STR, NUM, WORD, OP or COMMENT."""
    tokens = []
    i = 0
    while i < len(text):
        char = text[i]
        if char.isspace():
            i += 1
        elif char == "#":
            tokens.append(("COMMENT", text[i:].rstrip()))
            break
        elif char in "\"'":
            _, end = read_string(text, i, number, char)
            tokens.append(("STR", text[i:end]))
            i = end
        elif char == "f" and text[i + 1:i + 2] in ("\"", "'") and not (
                i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_")):
            _, end = read_fstring(text, i + 1, number, text[i + 1])
            tokens.append(("STR", text[i:end]))
            i = end
        elif char.isdigit():
            start = i
            while i < len(text) and text[i].isdigit():
                i += 1
            if text[i:i + 1] == "." and text[i + 1:i + 2].isdigit():
                i += 1
                while i < len(text) and text[i].isdigit():
                    i += 1
            tokens.append(("NUM", text[start:i]))
        elif char.isalpha() or char == "_":
            start = i
            while i < len(text) and (text[i].isalnum() or text[i] == "_"):
                i += 1
            tokens.append(("WORD", text[start:i]))
        elif text[i:i + 2] in TWO_CHAR:
            tokens.append(("OP", text[i:i + 2]))
            i += 2
        else:
            tokens.append(("OP", char))
            i += 1
    return tokens


def is_unary(previous):
    """Is a '-' here a sign (as in -5) and not a subtraction?"""
    if previous is None:
        return True
    kind, text = previous
    if kind == "OP":
        return text not in CLOSING
    return kind == "WORD" and text in KEYWORDS and text not in VALUE_WORDS


def join(tokens, brackets):
    """Put the pieces of a line together with the right spaces.
    'brackets' holds the brackets still open from earlier lines; it is updated."""
    out = ""
    previous = None
    unary = False  # was the last token a sign?
    for position, (kind, text) in enumerate(tokens):
        if kind == "COMMENT":
            out += ("  " if out.strip() else "") + text
            break

        space = True
        if previous is None:
            space = False
        elif previous[1] in OPENING and previous[0] == "OP":
            space = False
        elif unary or (previous == ("OP", ".")):
            space = False
        elif kind == "OP" and text in CLOSING + ",.":
            space = False
        elif kind == "OP" and text == ":":
            space = False
        elif kind == "OP" and text in "([":
            # a call or an index sticks to the name before it
            tight = previous[0] in ("STR", "NUM") and text == "[" \
                or (previous[0] == "WORD" and previous[1] not in KEYWORDS) \
                or previous[1] in (")", "]", "}") and previous[0] == "OP"
            space = not tight
        elif previous == ("OP", ":") and brackets and brackets[-1] == "[":
            space = False  # a slice: items[1:3]
        if kind == "OP" and text == "." :
            space = False

        if space:
            out += " "
        out += text

        unary = False
        if kind == "OP":
            if text in OPENING:
                brackets.append(text)
            elif text in CLOSING and brackets:
                brackets.pop()
            elif text == "-" and is_unary(previous):
                unary = True
        previous = (kind, text)
    return out


def format_source(source):
    """The formatted text, or raises FormatError (or SyntaxError)."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    lines = source.split("\n")
    result = []
    stack = [0]  # the original indentation of every open block
    brackets = []  # brackets still open at the end of the previous line
    statement_depth = 0
    blanks = 0

    for number, raw in enumerate(lines, start=1):
        text = raw.rstrip().replace("\t", "    ")
        stripped = text.strip()

        if not stripped:
            if result:
                blanks += 1
            continue

        indent = len(text) - len(text.lstrip(" "))
        continuation = bool(brackets)
        if stripped.startswith("#") and not continuation:
            # a comment on its own line goes with the block it was written in
            depth = len(stack) - 1
            for level, spaces in enumerate(stack):
                if spaces <= indent:
                    depth = level
            line = "    " * depth + stripped
        else:
            if not continuation:
                while indent < stack[-1]:
                    stack.pop()
                if indent > stack[-1]:
                    stack.append(indent)
                elif indent != stack[-1]:
                    raise FormatError(f"line {number}: the indentation does not match")
                statement_depth = len(stack) - 1
            tokens = tokenize(stripped, number)
            closing_first = tokens and tokens[0][1] in CLOSING and tokens[0][0] == "OP"
            extra = 0 if not continuation else (0 if closing_first else 1)
            line = "    " * (statement_depth + extra) + join(tokens, brackets)

        result.extend([""] * min(blanks, 2))
        blanks = 0
        result.append(line)

    return "\n".join(result) + "\n" if result else ""


def same_meaning(old, new):
    """Do both texts give exactly the same tokens?"""
    def tokens(source):
        return [(kind, text) for kind, text, _ in lex(source)]
    return tokens(old) == tokens(new)


def format_file(path, check_only=False):
    """Return 'ok', 'changed' or an error message."""
    try:
        with open(path, encoding="utf-8-sig") as file:
            old = file.read()
        new = format_source(old)
        if not same_meaning(old, new):
            return "error: the formatter would change the meaning (file left alone)"
    except (OSError, UnicodeDecodeError) as error:
        return f"error: cannot read the file ({error})"
    except (SyntaxError, FormatError) as error:
        return f"error: {error}"
    if new == old.replace("\r\n", "\n"):
        return "ok"
    if not check_only:
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(new)
    return "changed"


def main(arguments):
    check_only = "--check" in arguments
    paths = [a for a in arguments if a != "--check"] or ["."]
    files = find_files(paths, ".rmn")
    if not files:
        print("No .rmn files found.")
        return 0
    changed = failed = 0
    for path in files:
        outcome = format_file(path, check_only)
        if outcome == "changed":
            changed += 1
            print(("would format " if check_only else "formatted ") + path)
        elif outcome != "ok":
            failed += 1
            print(f"{path}: {outcome}")
    print(f"{len(files)} file(s): {changed} {'would change' if check_only else 'changed'}, "
          f"{failed} problem(s).")
    return 1 if failed or (check_only and changed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

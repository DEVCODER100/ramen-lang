import re
import sys

MAX_ERRORS = 20  # 'check' stops listing problems after this many

# Single characters that are tokens all by themselves
SYMBOLS = {"=": "EQUALS", "+": "PLUS", "*": "STAR", "(": "LPAREN", ")": "RPAREN",
           ":": "COLON", ",": "COMMA", "[": "LBRACKET", "]": "RBRACKET",
           ".": "DOT", "-": "MINUS", "/": "SLASH", "%": "PERCENT",
           "{": "LBRACE", "}": "RBRACE", "|": "PIPE"}

# Operators that compare two values
COMPARISONS = ("==", "!=", "<=", ">=", "<", ">")

# 'x += 1' and friends
AUGMENTED = ("+=", "-=", "*=", "/=")

# Words that have a special meaning in RAMEN
KEYWORDS = {"let": "LET", "mut": "MUT", "if": "IF", "elif": "ELIF", "else": "ELSE",
            "while": "WHILE", "fn": "FN", "return": "RETURN", "for": "FOR",
            "in": "IN", "import": "IMPORT", "from": "FROM", "as": "AS",
            "class": "CLASS", "try": "TRY", "except": "EXCEPT",
            "finally": "FINALLY", "raise": "RAISE", "break": "BREAK",
            "continue": "CONTINUE", "pass": "PASS", "match": "MATCH",
            "case": "CASE", "assert": "ASSERT", "pyimport": "PYIMPORT",
            "and": "AND", "or": "OR", "not": "NOT", "True": "TRUE",
            "False": "FALSE", "None": "NONE"}

DIGITS = "0123456789"

# What can follow a backslash inside a string
ESCAPES = {"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\"}


class Position(int):
    """A line number that also remembers the column.

    It behaves like an ordinary int, but inside an f-string it reads
    "3, column 7", so every error message gets the column for free.
    """

    def __new__(cls, line, column, end=None):
        position = super().__new__(cls, line)
        position.column = column  # where it starts (1 = first character)
        position.end = end or column + 1  # just after where it ends
        return position

    def __format__(self, spec):
        if spec:
            return int.__format__(self, spec)
        return f"{int(self)}, column {self.column}"


def read_escape(text, i, line):
    """text[i] is a backslash. Return (the character it means, next position)."""
    code = text[i + 1:i + 2]
    if code not in ESCAPES:
        where = Position(line, i + 1)
        raise SyntaxError(f"Line {where}: unknown escape in string "
                          "(use \\n, \\t, \\\", \\' or \\\\)")
    return ESCAPES[code], i + 2


def read_string(text, i, line, quote='"'):
    """Read the string that starts at text[i]. Return (value, next position)."""
    value = ""
    i += 1  # skip the opening quote
    while i < len(text):
        if text[i] == quote:
            return value, i + 1
        if text[i] == "\\":
            char, i = read_escape(text, i, line)
            value += char
        else:
            value += text[i]
            i += 1
    raise SyntaxError(f"Line {line}: string is missing its closing {quote}")


def skip_quoted(text, i, line):
    """text[i] is a quote inside an f-string's { }. Return where it ends."""
    quote = text[i]
    i += 1
    while i < len(text) and text[i] != quote:
        i += 2 if text[i] == "\\" else 1
    if i >= len(text):
        raise SyntaxError(f"Line {line}: string is missing its closing {quote}")
    return i + 1


def read_fstring(text, i, line, quote):
    """Read f"...{expression}...". The pieces are ("text", s) or
    ("expr", source, column). Return (pieces, next position)."""
    pieces = []
    literal = ""
    i += 1  # skip the opening quote
    while i < len(text):
        char = text[i]
        if char == quote:
            if literal:
                pieces.append(("text", literal))
            return pieces, i + 1
        if char == "\\":
            char, i = read_escape(text, i, line)
            literal += char
        elif char == "{" and text[i + 1:i + 2] == "{":
            literal += "{"
            i += 2
        elif char == "}" and text[i + 1:i + 2] == "}":
            literal += "}"
            i += 2
        elif char == "{":
            if literal:
                pieces.append(("text", literal))
                literal = ""
            start = i + 1
            depth = 0
            i = start
            while i < len(text) and not (text[i] == "}" and depth == 0):
                if text[i] in "\"'":
                    i = skip_quoted(text, i, line)
                    continue
                if text[i] in "([{":
                    depth += 1
                elif text[i] in ")]}":
                    depth -= 1
                i += 1
            if i >= len(text):
                raise SyntaxError(f"Line {Position(line, start)}: "
                                  "f-string is missing its closing }")
            pieces.append(("expr", text[start:i], start + 1))
            i += 1
        else:
            literal += char
            i += 1
    raise SyntaxError(f"Line {line}: string is missing its closing {quote}")


def lex(code, line_offset=0, column_offset=0):
    """Turn RAMEN source code into a list of (type, text, line) tokens."""
    tokens = []
    indents = [0]  # indentation of every block we are inside
    open_brackets = 0
    lines = code.split("\n")

    for number, text in enumerate(lines, start=1):
        number += line_offset
        stripped = text.strip()
        if not stripped or stripped.startswith("#"):
            continue  # blank and comment lines don't change the blocks

        # 1. Indentation (ignored while a bracket is still open)
        if open_brackets <= 0:
            spaces = len(text) - len(text.lstrip(" "))
            start_of_text = Position(number, spaces + 1 + column_offset)
            if text[spaces].isspace():
                line = start_of_text
                raise SyntaxError(f"Line {line}: indent with spaces, not tabs")

            if spaces > indents[-1]:
                indents.append(spaces)
                tokens.append(("INDENT", "indent", start_of_text))

            while spaces < indents[-1]:
                indents.pop()
                tokens.append(("DEDENT", "dedent", start_of_text))

            if spaces != indents[-1]:
                line = start_of_text
                raise SyntaxError(f"Line {line}: indentation does not match any block")

        # 2. The rest of the line
        i = 0  # position of the character we are looking at
        while i < len(text):
            char = text[i]
            pair = text[i:i + 2]
            line = Position(number, i + 1 + column_offset)  # where this token starts
            count = len(tokens)

            if char.isspace():
                i += 1
            elif char == "#":
                break  # a comment: ignore the rest of the line
            elif pair == "->":  # before a function's return type
                tokens.append(("ARROW", pair, line))
                i += 2
            elif pair == "//":
                tokens.append(("DSLASH", pair, line))
                i += 2
            elif pair in AUGMENTED:
                tokens.append(("AUGMENT", pair[0], line))
                i += 2
            elif pair in COMPARISONS:  # check two characters first
                tokens.append(("COMPARE", pair, line))
                i += 2
            elif char in COMPARISONS:
                tokens.append(("COMPARE", char, line))
                i += 1
            elif char in "\"'":
                value, i = read_string(text, i, line, char)
                tokens.append(("STRING", value, line))
            elif char in SYMBOLS:
                if char in "([{":
                    open_brackets += 1
                elif char in ")]}":
                    open_brackets -= 1
                tokens.append((SYMBOLS[char], char, line))
                i += 1
            elif char in DIGITS:
                start = i
                while i < len(text) and text[i] in DIGITS:
                    i += 1
                if text[i:i + 1] == "." and text[i + 1:i + 2].isdigit():
                    i += 1
                    while i < len(text) and text[i] in DIGITS:
                        i += 1
                tokens.append(("NUMBER", text[start:i], line))
            elif char.isalpha() or char == "_":
                start = i
                while i < len(text) and (text[i].isalnum() or text[i] == "_"):
                    i += 1
                word = text[start:i]
                if word == "f" and text[i:i + 1] in ("\"", "'"):
                    pieces, i = read_fstring(text, i, line, text[i])
                    tokens.append(("FSTRING", pieces, line))
                else:
                    tokens.append((KEYWORDS.get(word, "NAME"), word, line))
            else:
                raise SyntaxError(f"Line {line}: unknown character {char!r}")

            if len(tokens) > count:
                line.end = i + 1 + column_offset  # just after the token we made

    # Close any blocks still open at the end of the file
    for _ in indents[1:]:
        tokens.append(("DEDENT", "dedent", Position(len(lines) + 1 + line_offset, 1)))

    return tokens


def lex_all(code):
    """Like lex(), but find every bad line. Return (tokens, errors).
    A line with a mistake is blanked out and the rest is read again, so the
    tokens are only complete when there are no errors."""
    lines = code.split("\n")
    errors = []
    while True:
        try:
            return lex("\n".join(lines)), errors
        except SyntaxError as error:
            number = int(re.match(r"Line (\d+)", str(error)).group(1))
            errors.append(error)
            if len(errors) >= MAX_ERRORS or not lines[number - 1].strip():
                return [], errors  # (a blank line cannot be the problem)
            lines[number - 1] = ""


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python lexer.py file.rmn")

    try:
        with open(sys.argv[1], encoding="utf-8-sig") as file:
            code = file.read()
        tokens = lex(code)
    except FileNotFoundError:
        sys.exit(f"Error: file not found: {sys.argv[1]}")
    except SyntaxError as error:
        sys.exit(f"Error: {error}")

    for kind, text, line in tokens:
        print(f"{kind:8} {text}")


if __name__ == "__main__":
    main()

import sys

# Single characters that are tokens all by themselves
SYMBOLS = {"=": "EQUALS", "+": "PLUS", "*": "STAR", "(": "LPAREN", ")": "RPAREN",
           ":": "COLON", ",": "COMMA", "[": "LBRACKET", "]": "RBRACKET",
           ".": "DOT"}

# Operators that compare two values
COMPARISONS = ("==", "!=", "<=", ">=", "<", ">")

# Words that have a special meaning in RAMEN
KEYWORDS = {"let": "LET", "mut": "MUT", "if": "IF", "else": "ELSE", "while": "WHILE",
            "fn": "FN", "return": "RETURN", "for": "FOR", "in": "IN",
            "import": "IMPORT"}

DIGITS = "0123456789"

# What can follow a backslash inside a string
ESCAPES = {"n": "\n", '"': '"', "\\": "\\"}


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


def read_string(text, i, line):
    """Read the string that starts at text[i]. Return (value, next position)."""
    value = ""
    i += 1  # skip the opening quote
    while i < len(text):
        if text[i] == '"':
            return value, i + 1
        if text[i] == "\\":
            code = text[i + 1:i + 2]
            if code not in ESCAPES:
                where = Position(line, i + 1)
                raise SyntaxError(f"Line {where}: unknown escape in string "
                                  "(use \\n, \\\" or \\\\)")
            value += ESCAPES[code]
            i += 2
        else:
            value += text[i]
            i += 1
    raise SyntaxError(f'Line {line}: string is missing its closing "')


def lex(code):
    """Turn RAMEN source code into a list of (type, text, line) tokens."""
    tokens = []
    indents = [0]  # indentation of every block we are inside
    open_brackets = 0
    lines = code.split("\n")

    for number, text in enumerate(lines, start=1):
        if not text.strip():
            continue  # blank lines don't change the blocks

        # 1. Indentation (ignored while a bracket is still open)
        if open_brackets <= 0:
            spaces = len(text) - len(text.lstrip(" "))
            start_of_text = Position(number, spaces + 1)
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
            line = Position(number, i + 1)  # where this token starts
            count = len(tokens)

            if char.isspace():
                i += 1
            elif pair == "->":  # before a function's return type
                tokens.append(("ARROW", pair, line))
                i += 2
            elif pair in COMPARISONS:  # check two characters first
                tokens.append(("COMPARE", pair, line))
                i += 2
            elif char in COMPARISONS:
                tokens.append(("COMPARE", char, line))
                i += 1
            elif char == '"':
                value, i = read_string(text, i, line)
                tokens.append(("STRING", value, line))
            elif char in SYMBOLS:
                if char in "([":
                    open_brackets += 1
                elif char in ")]":
                    open_brackets -= 1
                tokens.append((SYMBOLS[char], char, line))
                i += 1
            elif char in DIGITS:
                start = i
                while i < len(text) and text[i] in DIGITS:
                    i += 1
                tokens.append(("NUMBER", text[start:i], line))
            elif char.isalpha() or char == "_":
                start = i
                while i < len(text) and (text[i].isalnum() or text[i] == "_"):
                    i += 1
                word = text[start:i]
                tokens.append((KEYWORDS.get(word, "NAME"), word, line))
            else:
                raise SyntaxError(f"Line {line}: unknown character {char!r}")

            if len(tokens) > count:
                line.end = i + 1  # just after the token we made

    # Close any blocks still open at the end of the file
    for _ in indents[1:]:
        tokens.append(("DEDENT", "dedent", Position(len(lines) + 1, 1)))

    return tokens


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

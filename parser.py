import sys

from lexer import Position, lex

TYPES = ("int", "str", "bool", "list")

# Grammar (the rules of RAMEN so far):
#   program    -> statement*
#   statement  -> "let" "mut"? NAME (":" TYPE)? "=" expression
#               | NAME "=" expression
#               | "print" "(" expression ")"
#               | "if" expression ":" block ("else" ":" block)?
#               | "while" expression ":" block
#               | "for" NAME "in" expression ":" block
#               | "fn" NAME "(" (param ("," param)*)? ")" ("->" TYPE)? ":" block
#   param      -> NAME (":" TYPE)?
#   TYPE       -> "int" | "str" | "bool" | "list"
#               | "return" expression              (only inside fn)
#               | call
#               | "import" "py"? NAME              (not inside a block)
#   (a NAME that is used, not created, can also be  module.name)
#   call       -> NAME "(" (expression ("," expression)*)? ")"
#   block      -> INDENT statement+ DEDENT
#   expression -> sum (COMPARE sum)?
#   sum        -> term ("+" term)*
#   term       -> factor ("*" factor)*
#   factor     -> primary ("[" expression "]")*
#   primary    -> NUMBER | STRING | NAME | call | "(" expression ")"
#               | "[" (expression ("," expression)*)? "]"


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0  # index of the next token to read
        self.depth = 0  # how many blocks we are inside
        self.in_function = False

    # ----- helpers -----

    def peek(self):
        """Look at the next token without using it up."""
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        # The end of the file is just after the last real token
        real = [t[2] for t in self.tokens if t[0] not in ("INDENT", "DEDENT")]
        last = real[-1] if real else Position(1, 1)
        return ("END", "end of file", Position(last, last.end))

    def advance(self):
        """Use up the next token and return it."""
        token = self.peek()
        self.pos += 1
        return token

    def expect(self, kind, what):
        """Use up the next token, but only if it is the kind we need."""
        if self.peek()[0] != kind:
            self.error(what)
        return self.advance()

    def error(self, what):
        kind, text, line = self.peek()
        # If something is missing at the end of a line, blame that line
        if self.pos > 0:
            previous = self.tokens[self.pos - 1][2]
            if line > previous:  # point just after the last thing on that line
                line, text = Position(previous, previous.end), "end of line"
        raise SyntaxError(f"Line {line}: expected {what}, but found {text!r}")

    def new_name(self, what):
        """A name being created. 'print' is already taken."""
        if self.peek()[1] == "print":
            self.error(what)
        return self.expect("NAME", what)[1]

    def read_type(self):
        kind, text, line = self.peek()
        if kind == "NAME" and text not in TYPES:
            raise SyntaxError(f"Line {line}: unknown type {text!r} "
                              "(use int, str, bool or list)")
        return self.expect("NAME", "a type")[1]

    def optional_type(self, marker="COLON"):
        """Read ': int' (or '-> int') if it is there."""
        if self.peek()[0] != marker:
            return None
        self.advance()
        return self.read_type()

    def parameter(self):
        name = self.new_name("a parameter name")
        return (name, self.optional_type())

    def dotted(self, name):
        """Read 'module.name' if a '.' follows."""
        if self.peek()[0] != "DOT":
            return name
        self.advance()
        return f"{name}.{self.expect('NAME', 'a name after the dot')[1]}"

    # ----- one function per grammar rule -----

    def program(self):
        statements = []
        while self.peek()[0] != "END":
            statements.append(self.statement())
        return ("program", *statements)

    def end_of_line(self):
        """The next statement must start on a new line."""
        kind, text, line = self.peek()
        if kind not in ("END", "DEDENT") and line == self.tokens[self.pos - 1][2]:
            self.error("a new line")

    def block(self, label):
        """The indented lines under an 'if', 'else', 'while' or 'fn'."""
        self.expect("COLON", "':'")
        self.end_of_line()
        self.expect("INDENT", "an indented block")
        statements = []
        self.depth += 1
        while self.peek()[0] not in ("DEDENT", "END"):
            statements.append(self.statement())
        self.depth -= 1
        self.expect("DEDENT", "the end of the block")
        return (label, *statements)

    def statement(self):
        kind, text, line = self.peek()

        if kind == "ELSE":
            raise SyntaxError(f"Line {line}: 'else' has no matching 'if' "
                              "(check its indentation)")

        if kind == "INDENT":
            raise SyntaxError(f"Line {line}: unexpected indentation")

        if kind == "IF":
            self.advance()
            condition = self.expression()
            then_block = self.block("then")
            if self.peek()[0] != "ELSE":
                return ("if", condition, then_block)
            self.advance()
            return ("if", condition, then_block, self.block("else"))

        if kind == "IMPORT":
            if self.depth > 0:
                raise SyntaxError(f"Line {line}: 'import' cannot be inside a block")
            self.advance()
            label = "use"
            name = self.new_name("a module name")
            # 'import py math' means: math from Python
            if name == "py" and self.peek()[0] == "NAME" and self.peek()[2] == line:
                label, name = "usepy", self.advance()[1]
            self.end_of_line()
            return (f"{label} {name}", line)

        if kind == "FN":
            return self.function()

        if kind == "RETURN":
            if not self.in_function:
                raise SyntaxError(f"Line {line}: 'return' only works inside a function")
            self.advance()
            value = self.expression()
            self.end_of_line()
            return ("return", value, line)

        if kind == "WHILE":
            self.advance()
            condition = self.expression()
            return ("while", condition, self.block("do"))

        if kind == "LET":
            self.advance()
            keyword = "let"
            if self.peek()[0] == "MUT":
                self.advance()
                keyword = "letmut"
            name = self.new_name("a variable name")
            declared = self.optional_type()
            self.expect("EQUALS", "'='")
            value = self.expression()
            self.end_of_line()
            return (f"{keyword} {name}", value, line, declared)

        if kind == "FOR":
            self.advance()
            name = self.new_name("a variable name")
            self.expect("IN", "'in'")
            items = self.expression()
            return (f"for {name}", items, self.block("do"), line)

        if kind == "NAME" and text == "print":
            self.advance()
            self.expect("LPAREN", "'('")
            value = self.expression()
            self.expect("RPAREN", "')'")
            self.end_of_line()
            return ("print", value)

        if kind == "NAME":  # x = ...   or   greet(...)
            self.advance()
            text = self.dotted(text)
            if self.peek()[0] == "LPAREN":
                call = self.call(text, line)
                self.end_of_line()
                return ("do call", call)
            self.expect("EQUALS", "'=' or '('")
            if "." in text:
                raise SyntaxError(f"Line {line}: imported values are read-only")
            value = self.expression()
            self.end_of_line()
            return (f"set {text}", value, line)

        self.error("a statement")

    def function(self):
        line = self.advance()[2]  # use up 'fn'
        if self.depth > 0:
            raise SyntaxError(f"Line {line}: functions cannot be inside a block")
        name = self.new_name("a function name")
        self.expect("LPAREN", "'('")
        parameters = self.comma_list(self.parameter)
        if len({p[0] for p in parameters}) != len(parameters):
            raise SyntaxError(f"Line {line}: two parameters have the same name")
        return_type = self.optional_type("ARROW")
        self.in_function = True
        body = self.block("body")
        self.in_function = False
        params = ("params", *parameters)  # each one is (name, type)
        return (f"fn {name}", params, body, line, return_type)

    def comma_list(self, read_item, end="RPAREN", symbol="')'"):
        """Read 'item, item, ...' up to and including the closing bracket."""
        items = []
        if self.peek()[0] != end:
            items.append(read_item())
            while self.peek()[0] == "COMMA":
                self.advance()
                items.append(read_item())
        self.expect(end, symbol)
        return items

    def call(self, name, line):
        self.expect("LPAREN", "'('")
        arguments = self.comma_list(self.expression)
        return (f"call {name}", line, *arguments)

    def expression(self):
        left = self.sum()
        if self.peek()[0] == "COMPARE":
            _, operator, line = self.advance()
            left = (operator, left, self.sum(), line)
        return left

    def sum(self):
        left = self.term()
        while self.peek()[0] == "PLUS":
            line = self.advance()[2]
            left = ("+", left, self.term(), line)
        return left

    def term(self):
        left = self.factor()
        while self.peek()[0] == "STAR":
            line = self.advance()[2]
            left = ("*", left, self.factor(), line)
        return left

    def factor(self):
        value = self.primary()
        # Indexing: items[0]. The '[' must be on the same line.
        while (self.peek()[0] == "LBRACKET"
               and self.peek()[2] == self.tokens[self.pos - 1][2]):
            line = self.advance()[2]
            index = self.expression()
            self.expect("RBRACKET", "']'")
            value = ("index", value, index, line)
        return value

    def primary(self):
        kind, text, line = self.peek()

        if kind == "NUMBER":
            self.advance()
            return (f"number {text}",)

        if kind == "STRING":
            self.advance()
            return (f"string {text!r}", text)

        if kind == "LBRACKET":
            self.advance()
            items = self.comma_list(self.expression, "RBRACKET", "']'")
            return ("list", *items)

        if kind == "NAME" and text != "print":
            self.advance()
            text = self.dotted(text)
            if self.peek()[0] == "LPAREN":
                return self.call(text, line)
            return (f"name {text}", line)  # keep the line for errors

        if kind == "LPAREN":
            self.advance()
            value = self.expression()
            self.expect("RPAREN", "')'")
            return value

        self.error("a value")


def parse(tokens):
    return Parser(tokens).program()


def print_tree(node, depth=0):
    """A node is a tuple: (label, child, child, ...).
    Some nodes also hold a line number, which is not printed."""
    label, *children = node
    print("  " * depth + label)
    for child in children:
        if isinstance(child, tuple):  # skip line numbers
            print_tree(child, depth + 1)


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python parser.py file.rmn")

    try:
        with open(sys.argv[1], encoding="utf-8-sig") as file:
            code = file.read()
        tree = parse(lex(code))
    except FileNotFoundError:
        sys.exit(f"Error: file not found: {sys.argv[1]}")
    except SyntaxError as error:
        sys.exit(f"Error: {error}")

    print_tree(tree)


if __name__ == "__main__":
    main()

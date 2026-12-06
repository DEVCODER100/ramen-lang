import re
import sys

from lexer import MAX_ERRORS, Position, lex
from values import INT_MAX, INT_MIN, NONE

# The types that take type arguments, and how many.
GENERIC = {"list": 1, "dict": 2, "Option": 1, "Result": 2}
EXAMPLE = {"list": "list[int]", "dict": "dict[str, int]", "Option": "Option[int]",
           "Result": "Result[int, str]"}

# Grammar (the rules of RAMEN). A "block" is an indented list of statements.
#   statement  -> "let" "mut"? NAME (":" TYPE)? "=" expression
#               | target ("=" | "+=" | "-=" | "*=" | "/=") expression
#               | "print" "(" (expression ("," expression)*)? ")"
#               | "if" expression ":" block ("elif" expression ":" block)* ("else" ":" block)?
#               | "while" expression ":" block
#               | "for" NAME ("," NAME)? "in" expression ":" block
#               | "fn" NAME "(" params ")" ("->" TYPE)? ":" block
#               | "class" NAME ("(" NAME ")")? ":" (fn | let)+
#               | "try" ":" block ("except" NAME? ":" block)? ("finally" ":" block)?
#               | "raise" expression? | "assert" expression ("," expression)?
#               | "match" expression ":" ("case" pattern ("if" expression)? ":" block)+
#               | "return" expression? | "break" | "continue" | "pass"
#               | "import" NAME | "import" "py" NAME | "from" NAME "import" NAME ("," NAME)*
#               | "pyimport" NAME ("as" NAME)?
#               | call
#   target     -> NAME | target "[" expression "]" | target "." NAME
#   TYPE       -> NAME ("[" TYPE ("," TYPE)* "]")?   (only list, dict, Option, Result)
#   expression -> or
#   or         -> and ("or" and)*
#   and        -> not ("and" not)*
#   not        -> "not" not | comparison
#   comparison -> sum ((== != < > <= >= in | not in) sum)?
#   sum        -> term (("+" | "-") term)*
#   term       -> unary (("*" | "/" | "//" | "%") unary)*
#   unary      -> "-" unary | postfix
#   postfix    -> primary ("[" index "]" | "." NAME ("(" args ")")?)*
#   primary    -> NUMBER | STRING | FSTRING | True | False | None | NAME | call
#               | "(" expression ")" | "[" (expression ("," expression)*)? "]"
#               | "[" expression "for" NAME "in" or ("if" or)? "]"
#               | "{" (expression ":" expression ("," ...)*)? "}"

def leaf(label):
    """A node with no children. Python shares a tuple written as a constant, such as
    ("list",), between every use; the typed tree is keyed by the node object, so each use
    needs its own tuple (a tuple built from a variable is always a new object)."""
    return (label,)


def copy_node(node):
    """A copy of a tree in which no tuple is shared with the original."""
    if isinstance(node, tuple):
        return tuple(copy_node(child) for child in node)
    return node


def number_node(text, line):
    """A whole number. One that does not fit in 64 bits becomes a 'bignum',
    which is an 'integer overflow' error when its line runs."""
    digits = text.lstrip("-")
    if len(digits) > 20 or not INT_MIN <= int(text) <= INT_MAX:
        return (f"bignum {text}", line)
    return (f"number {text}",)


class Parser:
    def __init__(self, tokens, module_names=None):
        self.tokens = tokens
        self.pos = 0  # index of the next token to read
        self.depth = 0  # how many blocks we are inside
        self.in_function = False
        self.in_class_body = False
        self.loop_depth = 0
        self.errors = None  # a list means: note a syntax error and carry on
        # Names that were imported. 'math.sqrt' is a module member only for these.
        self.module_names = set() if module_names is None else module_names
        self.find_imports()

    # ----- helpers -----

    def find_imports(self):
        """Look through all tokens for 'import x' and 'pyimport x as y'."""
        tokens = self.tokens
        for i, (kind, text, line) in enumerate(tokens):
            ahead = tokens[i + 1:i + 4]
            if kind == "IMPORT" and ahead:
                if ahead[0][1] == "py" and len(ahead) > 1 and ahead[1][0] == "NAME" \
                        and ahead[1][2] == line:
                    self.module_names.add(ahead[1][1])
                elif ahead[0][0] == "NAME":
                    self.module_names.add(ahead[0][1])
            elif kind == "PYIMPORT" and ahead and ahead[0][0] == "NAME":
                if len(ahead) > 2 and ahead[1][0] == "AS":
                    self.module_names.add(ahead[2][1])
                else:
                    self.module_names.add(ahead[0][1])

    def peek(self):
        """Look at the next token without using it up."""
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        # The end of the file is just after the last real token
        real = [t[2] for t in self.tokens if t[0] not in ("INDENT", "DEDENT")]
        last = real[-1] if real else Position(1, 1)
        return ("END", "end of file", Position(last, last.end))

    def peek_kind(self, offset=1):
        if self.pos + offset < len(self.tokens):
            return self.tokens[self.pos + offset][0]
        return "END"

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
        if kind == "FSTRING":
            text = "f-string"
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
        """A type such as int, list[int] or dict[str, list[Point]], as text.

        Only list, dict, Option and Result take type arguments (GENERIC says how many).
        A module name in front (shapes.Point) is dropped."""
        name = self.expect("NAME", "a type")[1]
        if self.peek()[0] == "DOT":  # a type from a module: shapes.Point
            self.advance()
            name = self.expect("NAME", "a type name after the dot")[1]
        if self.peek()[0] != "LBRACKET":
            return name
        where = self.advance()[2]
        if name not in GENERIC:
            raise SyntaxError(f"Line {where}: {name!r} does not take type arguments "
                              "(only list, dict, Option and Result do)")
        if self.peek()[0] == "RBRACKET":
            raise SyntaxError(f"Line {where}: {name}[] is empty; write the type inside, "
                              f"for example {EXAMPLE[name]}")
        arguments = [self.read_type()]
        while self.peek()[0] == "COMMA":
            self.advance()
            arguments.append(self.read_type())
        if len(arguments) != GENERIC[name]:
            raise SyntaxError(f"Line {where}: {name} needs {GENERIC[name]} type "
                              f"argument(s), but got {len(arguments)}; "
                              f"for example {EXAMPLE[name]}")
        self.expect("RBRACKET", "']'")
        return f"{name}[{', '.join(arguments)}]"

    def optional_type(self, marker="COLON"):
        """Read ': int' (or '-> int') if it is there."""
        if self.peek()[0] != marker:
            return None
        self.advance()
        return self.read_type()

    def return_type(self):
        """'-> int', or '-> None' for a function that gives back nothing."""
        if self.peek()[0] == "ARROW" and self.peek_kind() == "NONE":
            self.advance()
            self.advance()
            return "None"
        return self.optional_type("ARROW")

    def parameter(self):
        name = self.new_name("a parameter name")
        return (name, self.optional_type())

    # ----- one function per grammar rule -----

    def program(self):
        statements = []
        while self.peek()[0] != "END":
            self.read_statement(statements)
        return ("program", *statements)

    def read_statement(self, statements):
        """Read one statement. If self.errors is a list, a mistake is noted
        there and the broken lines are skipped, so later mistakes are found too."""
        if self.errors is None:
            statements.append(self.statement())
            return
        start = self.pos
        saved = (self.depth, self.in_function, self.in_class_body, self.loop_depth)
        try:
            statements.append(self.statement())
        except SyntaxError as error:
            self.depth, self.in_function, self.in_class_body, self.loop_depth = saved
            line = int(re.match(r"Line (\d+)", str(error)).group(1))
            if not self.errors or self.errors[-1][0] != line:  # one error per line
                self.errors.append((line, error))
            if len(self.errors) >= MAX_ERRORS:
                self.pos = len(self.tokens)  # enough: stop reading
            else:
                self.skip_broken(start, line)

    def skip_broken(self, start, line):
        """Go to the next statement: past the broken line, and past the
        indented block under it (if any)."""
        self.pos = start
        line = max(line, int(self.tokens[start][2]))
        while self.peek()[0] not in ("END", "INDENT", "DEDENT") \
                and int(self.peek()[2]) <= line:
            self.pos += 1
        if self.peek()[0] == "INDENT":
            depth = 0
            while self.peek()[0] != "END":
                kind = self.advance()[0]
                depth += (kind == "INDENT") - (kind == "DEDENT")
                if depth == 0:
                    break
        if self.pos == start:
            self.pos += 1  # always move forward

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
            self.read_statement(statements)
        self.depth -= 1
        self.expect("DEDENT", "the end of the block")
        return (label, *statements)

    def loop_block(self, label):
        self.loop_depth += 1
        try:
            return self.block(label)
        finally:
            self.loop_depth -= 1

    def if_statement(self):
        """'if' or 'elif', its block, and whatever follows."""
        self.advance()
        condition = self.expression()
        then_block = self.block("then")
        kind = self.peek()[0]
        if kind == "ELIF":  # elif is an 'else' that holds another 'if'
            return ("if", condition, then_block, ("else", self.if_statement()))
        if kind != "ELSE":
            return ("if", condition, then_block)
        self.advance()
        return ("if", condition, then_block, self.block("else"))

    def statement(self):
        kind, text, line = self.peek()

        if kind in ("ELSE", "ELIF"):
            raise SyntaxError(f"Line {line}: {text!r} has no matching 'if' "
                              "(check its indentation)")

        if kind in ("EXCEPT", "FINALLY"):
            raise SyntaxError(f"Line {line}: {text!r} has no matching 'try' "
                              "(check its indentation)")

        if kind == "INDENT":
            raise SyntaxError(f"Line {line}: unexpected indentation")

        if kind == "IF":
            return self.if_statement()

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

        if kind == "FROM":
            if self.depth > 0:
                raise SyntaxError(f"Line {line}: 'from' cannot be inside a block")
            self.advance()
            name = self.new_name("a module name")
            self.expect("IMPORT", "'import'")
            names = [self.new_name("a name to import")]
            while self.peek()[0] == "COMMA":
                self.advance()
                names.append(self.new_name("a name to import"))
            self.end_of_line()
            return (f"from {name}", line, tuple(names))

        if kind == "PYIMPORT":
            self.advance()
            name = self.new_name("a Python module name")
            alias = None
            if self.peek()[0] == "AS":
                self.advance()
                alias = self.new_name("a name")
            self.end_of_line()
            return (f"pyimport {name}", line, alias)

        if kind == "FN":
            return self.function()

        if kind == "CLASS":
            return self.class_definition()

        if kind == "RETURN":
            if not self.in_function:
                raise SyntaxError(f"Line {line}: 'return' only works inside a function")
            self.advance()
            next_kind, _, next_line = self.peek()
            if next_kind in ("END", "DEDENT") or next_line != line:
                return ("return", leaf("noval"), line)  # a bare 'return'
            value = self.expression()
            self.end_of_line()
            return ("return", value, line)

        if kind in ("BREAK", "CONTINUE"):
            if self.loop_depth == 0:
                raise SyntaxError(f"Line {line}: '{text}' only works inside a loop")
            self.advance()
            self.end_of_line()
            return (text, line)

        if kind == "PASS":
            self.advance()
            self.end_of_line()
            return leaf("pass")

        if kind == "WHILE":
            self.advance()
            condition = self.expression()
            return ("while", condition, self.loop_block("do"))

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
            names = [self.new_name("a variable name")]
            while self.peek()[0] == "COMMA":
                self.advance()
                names.append(self.new_name("a variable name"))
            self.expect("IN", "'in'")
            items = self.expression()
            return (f"for {','.join(names)}", items, self.loop_block("do"), line)

        if kind == "TRY":
            return self.try_statement()

        if kind == "RAISE":
            self.advance()
            next_kind, _, next_line = self.peek()
            if next_kind in ("END", "DEDENT") or next_line != line:
                return ("raise", None, line)  # re-raise the error being handled
            value = self.expression()
            self.end_of_line()
            return ("raise", value, line)

        if kind == "ASSERT":
            self.advance()
            condition = self.expression()
            message = None
            if self.peek()[0] == "COMMA":
                self.advance()
                message = self.expression()
            self.end_of_line()
            return ("assert", condition, message, line)

        if kind == "MATCH":
            return self.match_statement()

        if kind == "NAME" and text == "print":
            self.advance()
            self.expect("LPAREN", "'('")
            values = self.comma_list(self.expression)
            self.end_of_line()
            if len(values) == 1:
                return ("print", values[0])
            return ("printn", line, *values)

        # An assignment or a call:  x = ...   items[0] = ...   p.x = ...   greet(...)
        target = self.expression()
        label = target[0]
        kind2, text2, line2 = self.peek()
        if kind2 in ("EQUALS", "AUGMENT"):
            self.advance()
            value = self.expression()
            self.end_of_line()
            if kind2 == "AUGMENT":
                value = (text2, copy_node(target), value, line2)  # own copy of the target
            return self.assignment(target, value, line2, line)
        if label.startswith("call "):
            self.end_of_line()
            return ("do call", target)
        if label == "mcall":
            self.end_of_line()
            return ("do expr", target)
        self.error("'=' or '('")

    def assignment(self, target, value, line, start):
        label = target[0]
        if label.startswith("name "):
            name = label.split()[1]
            if "." in name:
                raise SyntaxError(f"Line {start}: imported values are read-only")
            return (f"set {name}", value, target[1])
        if label == "index":
            return ("set_item", target[1], target[2], value, target[3])
        if label == "attr":
            return ("set_attr", target[1], target[2], value, target[3])
        raise SyntaxError(f"Line {start}: you can only assign to a name, "
                          "an item or a field")

    def function(self):
        line = self.advance()[2]  # use up 'fn'
        if self.depth > 0 and not self.in_class_body:
            raise SyntaxError(f"Line {line}: functions cannot be inside a block")
        name = self.new_name("a function name")
        self.expect("LPAREN", "'('")
        parameters = self.comma_list(self.parameter)
        if len({p[0] for p in parameters}) != len(parameters):
            raise SyntaxError(f"Line {line}: two parameters have the same name")
        return_type = self.return_type()
        if name == "init" and self.in_class_body and return_type is None:
            return_type = "None"  # a constructor gives nothing back: '-> None' is understood
        saved = (self.in_function, self.in_class_body, self.loop_depth)
        self.in_function, self.in_class_body, self.loop_depth = True, False, 0
        try:
            body = self.block("body")
        finally:
            self.in_function, self.in_class_body, self.loop_depth = saved
        params = ("params", *parameters)  # each one is (name, type)
        return (f"fn {name}", params, body, line, return_type)

    def class_definition(self):
        line = self.advance()[2]  # use up 'class'
        if self.depth > 0:
            raise SyntaxError(f"Line {line}: classes cannot be inside a block")
        name = self.new_name("a class name")
        base = None
        if self.peek()[0] == "LPAREN":
            self.advance()
            base = self.expect("NAME", "the name of the parent class")[1]
            if self.peek()[0] == "DOT":
                self.advance()
                base += "." + self.expect("NAME", "a name after the dot")[1]
            self.expect("RPAREN", "')'")
        self.expect("COLON", "':'")
        self.end_of_line()
        self.expect("INDENT", "an indented block")
        members = []
        self.depth += 1
        self.in_class_body = True
        while self.peek()[0] not in ("DEDENT", "END"):
            kind, text, member_line = self.peek()
            if kind == "FN":
                members.append(self.function())
            elif kind == "LET":  # a field with a starting value
                self.advance()
                field = self.new_name("a field name")
                declared = self.optional_type()
                self.expect("EQUALS", "'='")
                value = self.expression()
                self.end_of_line()
                members.append((f"field {field}", value, member_line, declared))
            elif kind == "PASS":
                self.advance()
            else:
                self.error("'fn' or 'let' inside a class")
        self.in_class_body = False
        self.depth -= 1
        self.expect("DEDENT", "the end of the class")
        return (f"class {name}", base, line, ("members", *members))

    def try_statement(self):
        line = self.advance()[2]  # use up 'try'
        body = self.block("try")
        handler = None
        final = None
        if self.peek()[0] == "EXCEPT":
            self.advance()
            name = None
            if self.peek()[0] == "NAME":
                name = self.advance()[1]
            handler = (name, self.block("except"))
        if self.peek()[0] == "FINALLY":
            self.advance()
            final = self.block("finally")
        if handler is None and final is None:
            self.error("'except' or 'finally'")
        return ("try", body, handler, final, line)

    # ----- match and patterns -----

    def match_statement(self):
        line = self.advance()[2]  # use up 'match'
        subject = self.expression()
        self.expect("COLON", "':'")
        self.end_of_line()
        self.expect("INDENT", "an indented block")
        cases = []
        self.depth += 1
        while self.peek()[0] not in ("DEDENT", "END"):
            if self.peek()[0] != "CASE":
                self.error("'case'")
            self.advance()
            pattern = self.pattern()
            guard = None
            if self.peek()[0] == "IF":
                self.advance()
                guard = self.expression()
            cases.append(("case", pattern, guard, self.block("then")))
        self.depth -= 1
        self.expect("DEDENT", "the end of the match")
        if not cases:
            raise SyntaxError(f"Line {line}: 'match' needs at least one 'case'")
        return ("match", subject, ("cases", *cases), line)

    def pattern(self):
        first = self.simple_pattern()
        if self.peek()[0] != "PIPE":
            return first
        options = [first]
        while self.peek()[0] == "PIPE":
            self.advance()
            options.append(self.simple_pattern())
        return ("p_or", *options)

    def simple_pattern(self):
        kind, text, line = self.peek()
        if kind == "NUMBER" or kind == "MINUS":
            sign = 1
            if kind == "MINUS":
                self.advance()
                sign = -1
                text = self.expect("NUMBER", "a number")[1]
            else:
                self.advance()
            return ("p_lit", sign * (float(text) if "." in text else int(text)), line)
        if kind == "STRING":
            self.advance()
            return ("p_lit", text, line)
        if kind in ("TRUE", "FALSE"):
            self.advance()
            return ("p_lit", kind == "TRUE", line)
        if kind == "NONE":
            self.advance()
            return ("p_lit", NONE, line)
        if kind == "LBRACKET":
            self.advance()
            items = self.comma_list(self.pattern, "RBRACKET", "']'")
            return ("p_list", *items)
        if kind == "NAME":
            self.advance()
            if self.peek()[0] == "LPAREN" and self.peek()[2] == line:
                self.advance()
                items = self.comma_list(self.pattern)
                return ("p_ctor", text, line, *items)
            if text == "_":
                return leaf("p_wild")
            return ("p_name", text)
        self.error("a pattern")

    def comma_list(self, read_item, end="RPAREN", symbol="')'"):
        """Read 'item, item, ...' up to and including the closing bracket.
        A comma after the last item is allowed."""
        items = []
        while self.peek()[0] != end:
            items.append(read_item())
            if self.peek()[0] != "COMMA":
                break
            self.advance()
        self.expect(end, symbol)
        return items

    def call(self, name, line):
        self.expect("LPAREN", "'('")
        arguments = self.comma_list(self.expression)
        return (f"call {name}", line, *arguments)

    # ----- expressions, from the loosest operator to the tightest -----

    def expression(self):
        return self.or_expression()

    def or_expression(self):
        left = self.and_expression()
        while self.peek()[0] == "OR":
            line = self.advance()[2]
            left = ("or", left, self.and_expression(), line)
        return left

    def and_expression(self):
        left = self.not_expression()
        while self.peek()[0] == "AND":
            line = self.advance()[2]
            left = ("and", left, self.not_expression(), line)
        return left

    def not_expression(self):
        if self.peek()[0] == "NOT":
            line = self.advance()[2]
            return ("not", self.not_expression(), line)
        return self.comparison()

    def comparison(self):
        left = self.sum()
        kind = self.peek()[0]
        if kind == "COMPARE":
            _, operator, line = self.advance()
            return (operator, left, self.sum(), line)
        if kind == "IN":
            line = self.advance()[2]
            return ("in", left, self.sum(), line)
        if kind == "NOT" and self.peek_kind() == "IN":
            line = self.advance()[2]
            self.advance()
            return ("not in", left, self.sum(), line)
        return left

    def sum(self):
        left = self.term()
        while self.peek()[0] in ("PLUS", "MINUS"):
            _, operator, line = self.advance()
            left = (operator, left, self.term(), line)
        return left

    def term(self):
        left = self.unary()
        while self.peek()[0] in ("STAR", "SLASH", "DSLASH", "PERCENT"):
            _, operator, line = self.advance()
            left = (operator, left, self.unary(), line)
        return left

    def unary(self):
        if self.peek()[0] == "MINUS":
            line = self.advance()[2]
            operand = self.unary()
            kind, *rest = operand[0].split()
            if kind in ("number", "bignum", "float") and rest:  # -5 is just a number
                value = rest[0][1:] if rest[0].startswith("-") else "-" + rest[0]
                return (f"float {value}",) if kind == "float" else number_node(value, line)
            return ("neg", operand, line)
        return self.postfix()

    def postfix(self):
        value = self.primary()
        while True:
            kind, text, line = self.peek()
            same_line = line == self.tokens[self.pos - 1][2]
            if kind == "LBRACKET" and same_line:  # items[0] or items[1:3]
                self.advance()
                value = self.index_or_slice(value, line)
            elif kind == "DOT":
                self.advance()
                name = self.expect("NAME", "a name after the dot")[1]
                if self.peek()[0] == "LPAREN" and self.peek()[2] == self.tokens[self.pos - 1][2]:
                    self.advance()
                    arguments = self.comma_list(self.expression)
                    value = ("mcall", value, name, line, *arguments)
                else:
                    value = ("attr", value, name, line)
            else:
                return value

    def index_or_slice(self, target, line):
        start = None
        if self.peek()[0] != "COLON":
            start = self.expression()
        if self.peek()[0] != "COLON":
            self.expect("RBRACKET", "']'")
            return ("index", target, start, line)
        self.advance()  # the first ':'
        stop = step = None
        if self.peek()[0] not in ("COLON", "RBRACKET"):
            stop = self.expression()
        if self.peek()[0] == "COLON":
            self.advance()
            if self.peek()[0] != "RBRACKET":
                step = self.expression()
        self.expect("RBRACKET", "']'")
        return ("slice", target, start, stop, step, line)

    def primary(self):
        kind, text, line = self.peek()

        if kind == "NUMBER":
            self.advance()
            return (f"float {text}",) if "." in text else number_node(text, line)

        if kind == "STRING":
            self.advance()
            return (f"string {text!r}", text)

        if kind == "FSTRING":
            self.advance()
            return self.fstring(text, line)

        if kind in ("TRUE", "FALSE"):
            self.advance()
            return ("const", kind == "TRUE")

        if kind == "NONE":
            self.advance()
            return ("const", NONE)

        if kind == "LBRACKET":
            self.advance()
            return self.list_literal(line)

        if kind == "LBRACE":
            self.advance()
            pairs = self.comma_list(self.dict_pair, "RBRACE", "'}'")
            return ("dict", line, *pairs)

        if kind == "NAME" and text != "print":
            self.advance()
            if text in self.module_names and self.peek()[0] == "DOT" \
                    and self.peek_kind() == "NAME":
                self.advance()  # math.sqrt: a member of an imported module
                text = f"{text}.{self.advance()[1]}"
            if self.peek()[0] == "LPAREN":
                return self.call(text, line)
            return (f"name {text}", line)  # keep the line for errors

        if kind == "LPAREN":
            self.advance()
            value = self.expression()
            self.expect("RPAREN", "')'")
            return value

        self.error("a value")

    def dict_pair(self):
        key = self.expression()
        self.expect("COLON", "':'")
        return ("pair", key, self.expression())

    def list_literal(self, line):
        if self.peek()[0] == "RBRACKET":
            self.advance()
            return leaf("list")
        first = self.expression()
        if self.peek()[0] == "FOR":  # [x * 2 for x in numbers if x > 0]
            self.advance()
            name = self.new_name("a variable name")
            self.expect("IN", "'in'")
            items = self.or_expression()
            condition = None
            if self.peek()[0] == "IF":
                self.advance()
                condition = self.or_expression()
            self.expect("RBRACKET", "']'")
            return ("listcomp", first, name, items, condition, line)
        items = [first]
        while self.peek()[0] == "COMMA":
            self.advance()
            if self.peek()[0] == "RBRACKET":
                break
            items.append(self.expression())
        self.expect("RBRACKET", "']'")
        return ("list", *items)

    def fstring(self, pieces, line):
        """f"Hello {name}" becomes ("fstr", line, part, part, ...)."""
        parts = []
        for piece in pieces:
            if piece[0] == "text":
                parts.append((f"string {piece[1]!r}", piece[1]))
                continue
            source, column = piece[1], piece[2]
            spec = None
            split = find_format_spec(source)
            if split is not None:
                source, spec = source[:split], piece[1][split + 1:]
            if not source.strip():
                raise SyntaxError(f"Line {Position(line, column)}: "
                                  "empty {} in an f-string")
            tokens = lex(source, line_offset=int(line) - 1, column_offset=column - 1)
            inner = Parser(tokens, self.module_names)
            value = inner.expression()
            if inner.peek()[0] != "END":
                inner.error("the end of the f-string part")
            parts.append(("fmt", value, spec, line) if spec is not None else value)
        return ("fstr", line, *parts)


def find_format_spec(source):
    """Where does ':spec' start in 'value:.2f'? None if there is none."""
    depth = 0
    quote = None
    for i, char in enumerate(source):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == ":" and depth == 0:
            return i
    return None


def parse(tokens):
    return Parser(tokens).program()


def parse_all(tokens):
    """Like parse(), but find every syntax error. Return (tree, errors)."""
    parser = Parser(tokens)
    parser.errors = []
    tree = parser.program()
    return tree, [error for _, error in parser.errors]


def print_tree(node, depth=0):
    """A node is a tuple: (label, child, child, ...).
    Some nodes also hold a line number, which is not printed."""
    label, *children = node
    print("  " * depth + str(label))
    for child in children:
        if isinstance(child, tuple) and child and isinstance(child[0], str):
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

"""The IR as text and as JSON, and a parser for the text (IR.md, section 7).

Text form (one instruction per line; `#` starts a comment line):

    fn fib(n: i64) -> i64
      local t0: bool
    entry:
      t0 = lt.i n, 2
      branch t0, base, rec
    base:
      ret n
    rec:
      t1 = sub.i n, 1 @ line 4 col 12
      list.push xs, t1 name="xs" @ line 5
      t2 = call fib(t1) @ line 4

`parse(show(program)) == program` for every program (and `show(parse(text)) == text` when the
text is already in this layout).
"""

import json
import math
import re

from ir import (SIMPLE_TYPES, TYPE_ARITY, UNIT_VALUE, Block, Branch, Const, Function, Instr,
                Jump, Local, Program, Ret, Trap, Type)


# ----- text: printing -----

def show_type(kind):
    return str(kind)


def show_operand(operand):
    if isinstance(operand, Local):
        return operand.name
    value = operand.value
    if value is UNIT_VALUE:
        return "unit"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isnan(value):
            return "+nan"
        if math.isinf(value):
            return "+inf" if value > 0 else "-inf"
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def show_position(line, column):
    if line is None:
        return ""
    return f" @ line {line}" + (f" col {column}" if column is not None else "")


def show_instr(instr):
    head = f"{instr.dst} = " if instr.dst is not None else ""
    operands = ", ".join(show_operand(a) for a in instr.args)
    if instr.op == "call":
        text = f"{head}call {instr.callee}({operands})"
    else:
        text = f"{head}{instr.op}" + (f" {operands}" if operands else "")
    if instr.name is not None:
        text += f" name={json.dumps(instr.name, ensure_ascii=False)}"
    return text + show_position(instr.line, instr.column)


def show_terminator(term):
    if isinstance(term, Jump):
        return f"jump {term.target}"
    if isinstance(term, Branch):
        return f"branch {show_operand(term.cond)}, {term.then}, {term.otherwise}"
    if isinstance(term, Ret):
        return "ret" if term.value is None else f"ret {show_operand(term.value)}"
    operands = ", ".join(show_operand(a) for a in term.args)
    return (f"trap {term.kind}" + (f" {operands}" if operands else "")
            + show_position(term.line, term.column))


def show_function(function):
    params = ", ".join(f"{name}: {kind}" for name, kind in function.params)
    lines = [f"fn {function.name}({params}) -> {function.returns}"]
    lines += [f"  local {name}: {kind}" for name, kind in function.locals]
    for block in function.blocks:
        lines.append(f"{block.label}:")
        lines += [f"  {show_instr(i)}" for i in block.instrs]
        if block.terminator is not None:
            lines.append(f"  {show_terminator(block.terminator)}")
    return "\n".join(lines)


def show(program):
    """The text form of a whole program (functions separated by a blank line)."""
    return "\n\n".join(show_function(f) for f in program.functions) + "\n"


# ----- JSON -----

def operand_data(operand):
    if isinstance(operand, Local):
        return {"local": operand.name}
    value = operand.value
    if value is UNIT_VALUE:
        return {"const": None, "type": "unit"}
    if isinstance(value, float) and not math.isfinite(value):
        value = show_operand(operand)  # "+inf", "-inf", "+nan": JSON has no such numbers
    return {"const": value, "type": str(operand.type)}


def position_data(item, data):
    if item.line is not None:
        data["line"] = item.line
    if item.column is not None:
        data["column"] = item.column
    return data


def instr_data(instr):
    data = {"op": instr.op}
    if instr.dst is not None:
        data["dst"] = instr.dst
    if instr.callee is not None:
        data["callee"] = instr.callee
    data["args"] = [operand_data(a) for a in instr.args]
    if instr.name is not None:
        data["name"] = instr.name
    return position_data(instr, data)


def terminator_data(term):
    if term is None:
        return None
    if isinstance(term, Jump):
        return {"op": "jump", "target": term.target}
    if isinstance(term, Branch):
        return {"op": "branch", "cond": operand_data(term.cond), "then": term.then,
                "else": term.otherwise}
    if isinstance(term, Ret):
        return {"op": "ret"} if term.value is None else {"op": "ret",
                                                         "value": operand_data(term.value)}
    return position_data(term, {"op": "trap", "kind": term.kind,
                                "args": [operand_data(a) for a in term.args]})


def as_data(program):
    """The JSON shape: {functions: [{name, params, returns, locals, blocks}]}."""
    def slots(pairs):
        return [{"name": name, "type": str(kind)} for name, kind in pairs]
    return {"functions": [
        {"name": f.name, "params": slots(f.params), "returns": str(f.returns),
         "locals": slots(f.locals),
         "blocks": [{"label": b.label, "instrs": [instr_data(i) for i in b.instrs],
                     "terminator": terminator_data(b.terminator)} for b in f.blocks]}
        for f in program.functions]}


def as_json(program):
    return json.dumps(as_data(program), ensure_ascii=False)


# ----- text: parsing -----

class ParseError(Exception):
    def __init__(self, line, message):
        self.line, self.message = line, message
        super().__init__(f"line {line}: {message}")


TOKEN = re.compile(r'''\s*(?:
    (?P<str>"(?:[^"\\]|\\.)*") |
    (?P<float>[+-](?:inf|nan)\b | -?\d+\.\d+(?:e[+-]?\d+)? | -?\d+e[+-]?\d+) |
    (?P<int>-?\d+) |
    (?P<word>[A-Za-z_][A-Za-z0-9_.]*) |
    (?P<punct>[=,()@]))''', re.VERBOSE)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")
TERMINATOR_WORDS = ("jump", "branch", "ret", "trap")


def tokenize(text, number):
    tokens, position = [], 0
    text = text.rstrip()
    while position < len(text):
        found = TOKEN.match(text, position)
        if not found:
            raise ParseError(number, f"unexpected text {text[position:].strip()[:20]!r}")
        position = found.end()
        tokens.append((found.lastgroup, found.group(found.lastgroup)))
    return tokens


class Tokens:
    def __init__(self, tokens, number):
        self.tokens, self.at, self.number = tokens, 0, number

    def peek(self, ahead=0):
        found = self.at + ahead
        return self.tokens[found] if found < len(self.tokens) else (None, None)

    def done(self):
        return self.at >= len(self.tokens)

    def take(self):
        token = self.peek()
        if token[0] is None:
            raise ParseError(self.number, "the line ends too early")
        self.at += 1
        return token

    def expect(self, kind, text=None):
        token = self.take()
        if token[0] != kind or (text is not None and token[1] != text):
            raise ParseError(self.number, f"expected {text or kind}, found {token[1]!r}")
        return token[1]

    def name(self, what="a name"):
        word = self.expect("word")
        if not NAME.match(word):
            raise ParseError(self.number, f"{word!r} is not valid as {what}")
        return word

    def operand(self):
        kind, text = self.take()
        if kind == "str":
            return Const(json.loads(text))
        if kind == "int":
            return Const(int(text))
        if kind == "float":
            return Const(float(text.replace("+", "") if text[1:] in ("inf", "nan") else text))
        if kind == "word":
            if text in ("true", "false"):
                return Const(text == "true")
            if text == "unit":
                return Const(UNIT_VALUE)
            if not NAME.match(text):
                raise ParseError(self.number, f"{text!r} is not a slot name")
            return Local(text)
        raise ParseError(self.number, f"expected an operand, found {text!r}")

    def at_end_of_operands(self):
        kind, text = self.peek()
        if kind is None or (kind == "punct" and text == "@"):
            return True
        return kind == "word" and text == "name" and self.peek(1) == ("punct", "=")

    def operands(self):
        found = []
        while not self.at_end_of_operands():
            found.append(self.operand())
            if self.peek() == ("punct", ","):
                self.at += 1
                if self.at_end_of_operands():
                    raise ParseError(self.number, "the line ends too early (an operand "
                                                  "must follow ',')")
            elif not self.at_end_of_operands():
                raise ParseError(self.number, f"expected ',' , found {self.peek()[1]!r}")
        return found

    def position(self):
        if self.peek() != ("punct", "@"):
            return None, None
        self.at += 1
        self.expect("word", "line")
        line = int(self.expect("int"))
        column = None
        if self.peek() == ("word", "col"):
            self.at += 1
            column = int(self.expect("int"))
        return line, column


def parse_type(text, number=0):
    """`i64`, `list<i64>`, `result<i64, str>` ..."""
    at = 0

    def one():
        nonlocal at
        found = re.compile(r"\s*([a-z0-9]+)").match(text, at)
        if not found:
            raise ParseError(number, f"expected a type in {text!r}")
        at = found.end()
        name, args = found.group(1), []
        if name in SIMPLE_TYPES:
            return SIMPLE_TYPES[name]
        if name not in TYPE_ARITY:
            raise ParseError(number, f"unknown type {name!r}")
        if not re.compile(r"\s*<").match(text, at):
            raise ParseError(number, f"{name} needs type arguments, like {name}<i64>")
        at = re.compile(r"\s*<").match(text, at).end()
        while True:
            args.append(one())
            separator = re.compile(r"\s*([,>])").match(text, at)
            if not separator:
                raise ParseError(number, f"expected ',' or '>' in {text!r}")
            at = separator.end()
            if separator.group(1) == ">":
                return Type(name, tuple(args))

    kind = one()
    if text[at:].strip():
        raise ParseError(number, f"unexpected {text[at:].strip()!r} after the type")
    return kind


def parse_instruction(tokens):
    """One line inside a block: an instruction or a terminator."""
    dst = None
    if tokens.peek(1) == ("punct", "=") and tokens.peek()[0] == "word":
        dst = tokens.name("a slot name")
        tokens.at += 1
    op = tokens.expect("word")
    if op in TERMINATOR_WORDS:
        if dst is not None:
            raise ParseError(tokens.number, f"{op} gives no result")
        if op == "jump":
            result = Jump(tokens.name("a block label"))
        elif op == "branch":
            condition = tokens.operand()
            tokens.expect("punct", ",")
            then = tokens.name("a block label")
            tokens.expect("punct", ",")
            result = Branch(condition, then, tokens.name("a block label"))
        elif op == "ret":
            result = Ret(None if tokens.done() else tokens.operand())
        else:
            kind = tokens.name("a trap kind")
            args = tokens.operands()
            line, column = tokens.position()
            result = Trap(kind, tuple(args), line, column)
        if not tokens.done():
            raise ParseError(tokens.number, f"unexpected {tokens.peek()[1]!r} after {op}")
        return result
    callee = None
    if op == "call":
        callee = tokens.name("a function name")
        tokens.expect("punct", "(")
        args = []
        while tokens.peek() != ("punct", ")"):
            args.append(tokens.operand())
            if tokens.peek() == ("punct", ","):
                tokens.at += 1
                if tokens.peek() == ("punct", ")"):
                    raise ParseError(tokens.number, "an operand must follow ','")
            elif tokens.peek() != ("punct", ")"):
                raise ParseError(tokens.number, "expected ',' or ')' in the call")
        tokens.at += 1
    else:
        args = tokens.operands()
    name = None
    if tokens.peek() == ("word", "name") and tokens.peek(1) == ("punct", "="):
        tokens.at += 2
        name = json.loads(tokens.expect("str"))
    line, column = tokens.position()
    if not tokens.done():
        raise ParseError(tokens.number, f"unexpected {tokens.peek()[1]!r}")
    return Instr(op, dst, tuple(args), callee, name, line, column)


HEADER = re.compile(r"fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*->\s*(.+)$")
LABEL = re.compile(r"([A-Za-z_][A-Za-z0-9_]*):$")
LOCAL = re.compile(r"local\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+)$")


def split_top(text):
    """Split `a: i64, b: list<i64>` at the commas that are not inside <...>."""
    parts, depth, current = [], 0, ""
    for char in text:
        depth += (char == "<") - (char == ">")
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return parts + [current] if current.strip() else parts


def parse_slot(text, number):
    name, _, kind = text.partition(":")
    if not NAME.match(name.strip()):
        raise ParseError(number, f"{name.strip()!r} is not a valid slot name")
    return name.strip(), parse_type(kind, number)


def parse(text):
    """Read the text form. Raises ParseError (with the line number) for text it cannot read.
    Does not verify: a block with no terminator parses (irverify reports it)."""
    program, function, block = Program(), None, None
    for number, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        header = HEADER.match(line)
        if header and not raw[0].isspace():
            params = [parse_slot(p, number) for p in split_top(header.group(2))]
            function = Function(header.group(1), params, parse_type(header.group(3), number))
            program.functions.append(function)
            block = None
            continue
        if function is None:
            raise ParseError(number, "expected `fn name(params) -> type`")
        local = LOCAL.match(line)
        if local:
            if block is not None:
                raise ParseError(number, "`local` lines come before the first block")
            function.locals.append((local.group(1), parse_type(local.group(2), number)))
            continue
        label = LABEL.match(line)
        if label and not raw[0].isspace():
            block = Block(label.group(1))
            function.blocks.append(block)
            continue
        if block is None:
            raise ParseError(number, "an instruction must be inside a block (`label:`)")
        if block.terminator is not None:
            raise ParseError(number, "nothing may follow the terminator of a block")
        parsed = parse_instruction(Tokens(tokenize(line, number), number))
        if isinstance(parsed, Instr):
            block.instrs.append(parsed)
        else:
            block.terminator = parsed
    return program

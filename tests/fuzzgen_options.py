"""Random programs with Option and Result (Stage 7), for the C backend.

`program(seed)` makes one program from one integer seed, so a failing program is rebuilt from
its seed alone. What the programs do:

  * Option[int], Option[str], Option[list[int]], Option[Option[int]], Result[int, str],
    Result[str, str], Result[str, int], list[Option[str]] and list[Result[str, str]], made by
    `Some`, `None`, `Ok`, `Err`, by helper functions that return them, and by functions that
    take them apart with `match`;
  * `match` on them in every shape: `Some(v)` and `None`, a literal inside (`Some(3)`,
    `Some("ab")`, `Ok(0)`), `_` for the rest, a loop over a list of them with a `match` inside;
  * `==` and `!=`, `str(...)` and `print` of them (strings inside are quoted), lists of them
    that are appended to, changed with `x[i] = v`, popped and looped over;
  * lists inside them: `let` freezes through `Some` and `Ok` (a deep copy), `let mut` shares,
    and a list taken out of a `let mut` Option is changed;
  * strings with quotes, accented and wide characters.

About a third of the programs are `risky`: they also change a frozen list that came out of an
Option, pop an empty list, read past the end of a list, divide by zero and overflow. Such a
program stops with an error, which the compiled program must print exactly like the interpreter.

Every loop and recursion is bounded, so no program needs much memory.
"""

import random

WORDS = ["a", "ab", "abc", "", "é", "ñandú", "日本", "🍜", "it's", 'say "x"', "back\\slash",
         "tab\there", "line\nbreak", "Zed", "0"]
WRITTEN = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\t": "\\t"}

TYPES = {"int": "int", "str": "str", "li": "list[int]", "ls": "list[str]",
         "oi": "Option[int]", "os": "Option[str]", "ol": "Option[list[int]]",
         "ooi": "Option[Option[int]]", "ri": "Result[int, str]", "rs": "Result[str, str]",
         "sw": "Result[str, int]", "los": "list[Option[str]]", "lrs": "list[Result[str, str]]"}

CONSTRUCTED = ("oi", "os", "ol", "ooi", "ri", "rs", "sw")  # the kinds `Some(1)` and `None` can be
IDENTITIES = "".join(f"fn id_{kind}(x: {TYPES[kind]}) -> {TYPES[kind]}:\n    return x\n\n"
                     for kind in CONSTRUCTED)

HELPERS = IDENTITIES + '''fn find(xs: list[int], wanted: int) -> Option[int]:
    for i in range(len(xs)):
        if xs[i] == wanted:
            return Some(i)
    return None

fn half(n: int) -> Option[int]:
    if n % 2 == 0:
        return Some(n // 2)
    return None

fn word_at(ws: list[str], i: int) -> Option[str]:
    if i >= 0 and i < len(ws):
        return Some(ws[i])
    return None

fn first_big(xs: list[int]) -> Option[list[int]]:
    if len(xs) > 2:
        return Some(xs)
    return None

fn wrap(xs: list[int]) -> Option[list[int]]:
    return Some(xs)

fn parse(s: str) -> Result[int, str]:
    if len(s) > 3:
        return Err("long " + s)
    return Ok(len(s))

fn safe_div(a: int, b: int) -> Result[int, str]:
    if b == 0:
        return Err("div " + str(a))
    return Ok(a // b)

fn check(s: str) -> Result[str, str]:
    if len(s) < 2:
        return Err(s + "?")
    return Ok(s + "!")

fn swap(r: Result[int, str]) -> Result[str, int]:
    match r:
        case Ok(v):
            return Err(v)
        case Err(e):
            return Ok(e)

fn or_zero(o: Option[int]) -> int:
    match o:
        case Some(v):
            return v
        case None:
            return 0

fn name_of(o: Option[str]) -> str:
    match o:
        case Some("ab"):
            return "AB"
        case Some(s):
            return s
        case None:
            return "-"

fn total(r: Result[int, str]) -> int:
    match r:
        case Ok(0):
            return -1
        case Ok(v):
            return v
        case Err(e):
            return len(e)

fn size(o: Option[list[int]]) -> int:
    match o:
        case Some(xs):
            return len(xs)
        case _:
            return -1

fn inner(o: Option[Option[int]]) -> Option[int]:
    match o:
        case Some(i):
            return i
        case None:
            return None

fn opts(ws: list[str]) -> list[Option[str]]:
    let mut out: list[Option[str]] = []
    for w in ws:
        if len(w) == 0:
            out.append(None)
        else:
            out.append(Some(w))
    return out

fn checks(ws: list[str]) -> list[Result[str, str]]:
    let mut out: list[Result[str, str]] = []
    for w in ws:
        out.append(check(w))
    return out

fn somes(os: list[Option[str]]) -> list[str]:
    let mut out: list[str] = []
    for o in os:
        match o:
            case Some(s):
                out.append(s)
            case None:
                pass
    return out

fn chain(n: int) -> Option[list[int]]:
    if n <= 0:
        return None
    match chain(n - 1):
        case Some(xs):
            let mut ys: list[int] = []
            for x in xs:
                ys.append(x)
            ys.append(n)
            return Some(ys)
        case None:
            return Some([n])'''


class Maker:
    def __init__(self, seed):
        self.random = random.Random(seed)
        self.risky = self.random.random() < 0.34
        self.vars = {kind: [] for kind in TYPES}  # type -> [(name, changeable)]
        self.count = 0
        self.lines = []
        self.depth = 1  # indentation level of the next line

    # ----- small helpers -----

    def pick(self, items):
        return self.random.choice(items)

    def chance(self, p):
        return self.random.random() < p

    def name(self, kind):
        self.count += 1
        return f"{kind}{self.count}"

    def line(self, text):
        self.lines.append("    " * self.depth + text)

    def text(self):
        word = self.pick(WORDS)
        return '"' + "".join(WRITTEN.get(c, c) for c in word) + '"'

    # ----- expressions: each gives code of the type `kind` -----

    def expr(self, kind, depth=2, scope=None, typed=False):
        """Code of type `kind`. `typed`: a bare `Some(1)`, `None`, `Ok(1)` or `Err("x")` has no
        type of its own where nothing says what it is (in `print`, `str`, `==`), so it is
        passed through an identity function, which does."""
        scope = scope or {}
        known = self.vars[kind] + scope.get(kind, [])
        if known and self.chance(0.4):
            return self.pick(known)[0]
        code = getattr(self, "e_" + kind)(depth, scope)
        if typed and kind in CONSTRUCTED and code.startswith(("Some(", "None", "Ok(", "Err(")):
            code = f"id_{kind}({code})"
        return code

    def e_int(self, depth, scope):
        options = [lambda: str(self.random.randint(-3, 12)),
                   lambda: str(self.random.randint(0, 5))]
        if depth > 0:
            options += [lambda: f"({self.expr('int', depth - 1, scope)} + "
                                f"{self.expr('int', depth - 1, scope)})",
                        lambda: f"len({self.expr('str', depth - 1, scope)})",
                        lambda: f"len({self.expr('li', depth - 1, scope)})",
                        lambda: f"or_zero({self.expr('oi', depth - 1, scope)})",
                        lambda: f"total({self.expr('ri', depth - 1, scope)})",
                        lambda: f"size({self.expr('ol', depth - 1, scope)})",
                        lambda: f"({self.expr('int', depth - 1, scope)} * 3)"]
        return self.pick(options)()

    def e_str(self, depth, scope):
        options = [self.text, self.text]
        if depth > 0:
            sub = depth - 1
            options += [lambda: f"({self.expr('str', sub, scope)} + {self.expr('str', sub, scope)})",
                        lambda: f"str({self.expr('int', sub, scope)})",
                        lambda: f"name_of({self.expr('os', sub, scope)})",
                        lambda: f"str({self.expr(self.pick(['oi', 'os', 'ol', 'ri', 'rs', 'sw', 'ooi']), sub, scope, True)})",
                        lambda: f"str({self.expr(self.pick(['los', 'lrs']), sub, scope)})"]
        return self.pick(options)()

    def e_li(self, depth, scope):
        items = ", ".join(str(self.random.randint(-2, 9))
                          for _ in range(self.random.randint(1, 4)))
        return f"[{items}]"

    def e_ls(self, depth, scope):
        return "[" + ", ".join(self.text() for _ in range(self.random.randint(1, 4))) + "]"

    def e_oi(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Some({self.expr('int', sub, scope)})", lambda: "None",
                          lambda: f"find({self.expr('li', sub, scope)}, {self.expr('int', sub, scope)})",
                          lambda: f"half({self.expr('int', sub, scope)})",
                          lambda: f"inner({self.expr('ooi', sub, scope)})"])()

    def e_os(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Some({self.expr('str', sub, scope)})", lambda: "None",
                          lambda: f"word_at({self.expr('ls', sub, scope)}, {self.expr('int', sub, scope)})"])()

    def e_ol(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Some({self.expr('li', sub, scope)})", lambda: "None",
                          lambda: f"first_big({self.expr('li', sub, scope)})",
                          lambda: f"wrap({self.expr('li', sub, scope)})",
                          lambda: f"chain({self.random.randint(0, 5)})"])()

    def e_ooi(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Some({self.expr('oi', sub, scope)})", lambda: "None"])()

    def e_ri(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Ok({self.expr('int', sub, scope)})",
                          lambda: f"Err({self.expr('str', sub, scope)})",
                          lambda: f"parse({self.expr('str', sub, scope)})",
                          lambda: f"safe_div({self.expr('int', sub, scope)}, {self.expr('int', sub, scope)})"])()

    def e_rs(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Ok({self.expr('str', sub, scope)})",
                          lambda: f"Err({self.expr('str', sub, scope)})",
                          lambda: f"check({self.expr('str', sub, scope)})"])()

    def e_sw(self, depth, scope):
        sub = max(depth - 1, 0)
        return self.pick([lambda: f"Ok({self.expr('str', sub, scope)})",
                          lambda: f"Err({self.expr('int', sub, scope)})",
                          lambda: f"swap({self.expr('ri', sub, scope)})"])()

    def e_los(self, depth, scope):
        return f"opts({self.expr('ls', 0, scope)})"

    def e_lrs(self, depth, scope):
        return f"checks({self.expr('ls', max(depth - 1, 0), scope)})"

    def list_literal(self, kind):
        """`[Some("a"), None]`, only where it is written in a typed let."""
        items = ", ".join(self.expr(kind, 1) for _ in range(self.random.randint(0, 4)))
        return f"[{items}]"

    # ----- statements -----

    def declare(self, kind, changeable=None):
        """`let [mut] name: type = expression`; the name becomes available."""
        changeable = self.chance(0.5) if changeable is None else changeable
        name = self.name(kind)
        if kind in ("los",):
            value = self.list_literal("os")
        elif kind == "lrs":
            value = f"checks({self.expr('ls', 1)})"
        elif kind in ("li", "ls") and changeable:  # `let mut` refuses a frozen list
            value = getattr(self, "e_" + kind)(0, {})
        else:
            value = self.expr(kind)
        self.line(f"let {'mut ' if changeable else ''}{name}: {TYPES[kind]} = {value}")
        self.vars[kind].append((name, changeable))

    def show(self):
        kinds = [self.pick(list(TYPES)) for _ in range(self.random.randint(1, 3))]
        self.line("print(" + ", ".join(self.expr(kind, 1, None, True) for kind in kinds) + ")")

    def compare(self):
        kind = self.pick(["oi", "os", "ol", "ri", "rs", "ooi", "sw", "los", "lrs"])
        sign = self.pick(["==", "!="])
        e = lambda: self.expr(kind, 1, None, True)
        self.line(f"print({e()} {sign} {e()}, {e()} {sign} {e()})")

    def assign(self):
        kind = self.pick(["oi", "os", "ol", "ri", "rs", "ooi", "sw", "int", "str"])
        mutable = [v for v in self.vars[kind] if v[1]]
        if not mutable:
            return self.declare(kind, True)
        name = self.pick(mutable)[0]
        if kind in ("oi", "os", "ol", "ri", "rs", "ooi", "sw") and self.chance(0.4):
            self.line(f"{name} = {self.expr(kind, 1)}")  # also x = x or another variable
        else:
            self.line(f"{name} = {self.expr(kind, 2)}")

    def body_statement(self, scope, depth_left):
        """One line inside a `case`: print something, or add to an accumulator."""
        what = self.random.randint(0, 3)
        if what == 0:
            kinds = [self.pick(["int", "str", "oi", "os", "rs"]) for _ in range(2)]
            self.line("print(" + ", ".join(self.expr(k, 1, scope, True) for k in kinds) + ")")
        elif what == 1:
            self.line(f"total_int = total_int + {self.expr('int', 1, scope)}")
        elif what == 2:
            self.line(f"total_text = total_text + {self.expr('str', 1, scope)}")
        else:
            self.line(f"print({self.expr('oi', 1, scope, True)} == {self.expr('oi', 1, scope, True)})")

    def match_statement(self, depth_left=1):
        kind = self.pick(["oi", "os", "ol", "ri", "rs", "ooi", "sw"])
        subject = self.expr(kind, 1, None, True)
        if subject.startswith("id_"):  # a bare constructor: no
            self.declare(kind, False)
            subject = self.vars[kind][-1][0]
        inside = {"oi": "int", "os": "str", "ol": "li", "ooi": "oi", "ri": "int", "rs": "str",
                  "sw": "str"}[kind]
        error = {"ri": "str", "rs": "str", "sw": "int"}.get(kind)
        good, bad = ("Some", "None") if kind[0] == "o" else ("Ok", "Err")
        self.line(f"match {subject}:")
        self.depth += 1
        literal = None
        if inside == "int" and self.chance(0.5):
            literal = str(self.random.randint(0, 4))
        elif inside == "str" and self.chance(0.5):
            literal = self.text()
        if literal is not None:
            self.line(f"case {good}({literal}):")
            self.depth += 1
            self.body_statement({}, 0)
            self.depth -= 1
        name = self.name("w")
        self.line(f"case {good}({name}):")
        self.depth += 1
        self.body_statement({inside: [(name, False)]}, 0)
        if inside == "li" and self.risky and self.chance(0.5):  # a frozen list: this stops
            self.line(f"{name}.append(1)")
        self.depth -= 1
        if self.chance(0.25) and error is None:
            self.line("case _:")
        elif error is None:
            self.line("case None:")
        else:
            problem = self.name("e")
            self.line(f"case {bad}({problem}):")
            self.depth += 1
            self.body_statement({error: [(problem, False)]}, 0)
            self.depth -= 1
            self.depth -= 1
            return
        self.depth += 1
        self.body_statement({}, 0)
        self.depth -= 2

    def list_work(self):
        """A list of Options or Results that is appended to, set, popped and looped over."""
        kind = self.pick(["los", "lrs"])
        mutable = [v for v in self.vars[kind] if v[1]]
        if not mutable:
            return self.declare(kind, True)
        name = self.pick(mutable)[0]
        item = "os" if kind == "los" else "rs"
        what = self.random.randint(0, 4)
        if what == 0:
            self.line(f"{name}.append({self.expr(item, 1)})")
        elif what == 1:
            self.line(f"if len({name}) > 0:")
            self.line(f"    {name}[0] = {self.expr(item, 1)}")
        elif what == 2:
            self.line(f"if len({name}) > 0:")
            self.line(f"    print({name}.pop())")
        elif what == 3:
            loop = self.name("o")
            self.line(f"for {loop} in {name}:")
            self.depth += 1
            good = "Some" if kind == "los" else "Ok"
            bad = "None" if kind == "los" else "Err"
            self.line(f"match {loop}:")
            self.line(f"    case {good}(s):")
            self.line("        total_text = total_text + s")
            if kind == "los":
                self.line("    case None:")
            else:
                self.line("    case Err(s):")
            self.line("        total_int = total_int + 1")
            self.depth -= 1
        else:
            self.line(f"print({name}, len({name}), somes({name}))" if kind == "los"
                      else f"print({name}, len({name}))")

    def share_lists(self):
        """A list in an Option: `let` freezes a copy, `let mut` shares the list."""
        name = self.name("sh")
        self.line(f"let mut {name}: list[int] = {self.e_li(0, {})}")
        shared = self.name("ol")
        frozen = self.name("ol")
        self.line(f"let mut {shared}: Option[list[int]] = Some({name})")
        self.line(f"let {frozen}: Option[list[int]] = Some({name})")
        self.line(f"{name}.append({self.random.randint(0, 9)})")
        self.line(f"print({shared}, {frozen}, {name}, {shared} == {frozen})")
        self.vars["ol"] += [(shared, True), (frozen, False)]

    def trap(self):
        what = self.random.randint(0, 3)
        if what == 0:
            self.line(f"print({self.expr('li', 0)}[{self.random.randint(5, 9)}])")
        elif what == 1:
            self.line("let mut empty: list[Option[str]] = []")
            self.line("print(empty.pop())")
        elif what == 2:
            self.line(f"print({self.expr('int', 1)} // (len({self.expr('str', 0)}) - len({self.expr('str', 0)})))")
        else:
            self.line(f"print({self.expr('int', 1)} * 4611686018427387904 * 4)")

    def program(self):
        self.line("let mut total_int: int = 0")
        self.line("let mut total_text: str = \"\"")
        for _ in range(self.random.randint(3, 6)):
            self.declare(self.pick(list(TYPES)))
        for _ in range(self.random.randint(5, 14)):
            what = self.random.randint(0, 9)
            if what <= 1:
                self.declare(self.pick(list(TYPES)))
            elif what == 2:
                self.show()
            elif what == 3:
                self.compare()
            elif what == 4:
                self.assign()
            elif what <= 6:
                self.match_statement()
            elif what == 7:
                self.list_work()
            elif what == 8:
                self.share_lists()
            elif self.risky:
                self.trap()
            else:
                self.show()
        self.line("print(total_int, total_text)")
        return HELPERS + "\n\nfn main() -> None:\n" + "\n".join(self.lines) + "\n\nmain()\n"


def program(seed):
    return Maker(seed).program()

"""Random programs with strings and lists (Stage 5), for the C backend.

`program(seed)` makes one program from one integer seed, so a failing program is rebuilt from
its seed alone. What the programs do:

  * strings of ASCII and other characters (1 to 4 bytes in UTF-8, quotes, backslashes, control
    characters), some long enough to need the position table; `+`, `len`, `s[i]` from both
    ends, every comparison, `min` and `max`, `str(...)` of every type;
  * lists of int, float, bool, str and lists of lists; literals, `range(...)` as a value,
    `append`, `x[i] = v`, `x[i] += v`, `pop`, `len`, `==`, `for` over a list that the loop
    changes, printing (which quotes the strings inside, as Python does);
  * sharing: two names for one list, one list inside another twice, lists changed through a
    parameter;
  * frozen lists (`let`), read in every program.

About a third of the programs are `risky`: they may also use an index that is out of range, pop
an empty list, change a frozen list, give one to a `let mut` name, or call 150 deep. Such a
program stops with an error, which the compiled program must print exactly like the interpreter.

Every loop and recursion is bounded, and only SHORT strings are stored in a list or passed to
a function (`short_only`), so no program needs much memory. Without that, `b[-1] = str(b)` in a
loop doubles a string every time (H20: it used 14 GB).
"""

import random

CHARS = ["a", "b", "c", "z", "Z", "0", " ", "_", "é", "ñ", "ß", "日", "本", "🍜", "'", '"', "\\",
         "\n", "\t", " ", "​", "\x07", "\U000e0001"]
WRITTEN = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\t": "\\t"}
COMPARE = ["<", "<=", ">", ">=", "==", "!="]
HUGE = "1" + "0" * 400 + ".0"  # too big for a float: it is inf
FLOATS = ["0.5", "-0.0", "0.0", "1.5", "0.1", "100.0", "123456789.125",
          "10000000000000000.0", "0.00001", HUGE, f"(-{HUGE})", f"({HUGE} - {HUGE})"]
RETURNS = ["int", "str", "list[int]", "list[str]", "None"]

HELPERS = """fn pick(items: list[int], i: int) -> int:
    if len(items) == 0:
        return 0
    return items[i % len(items) - len(items) * (i % 2)]

fn word(items: list[str], i: int) -> str:
    if len(items) == 0:
        return "-"
    return items[i % len(items) - len(items) * (i % 2)]

fn real(items: list[float], i: int) -> float:
    if len(items) == 0:
        return 2.5
    return items[i % len(items)]

fn letter(text: str, i: int) -> str:
    if len(text) == 0:
        return "_"
    return text[i % len(text) - len(text) * (i % 2)]

fn keep(items: list[int]) -> list[int]:
    let kept = items
    return kept

fn keep_rows(items: list[list[int]]) -> list[list[int]]:
    let kept = items
    return kept

fn keep_words(items: list[str]) -> list[str]:
    let kept = items
    return kept

fn grow(items: list[int]) -> None:
    items.append(7)

fn biggest(items: list[str]) -> str:
    if len(items) == 0:
        return ""
    return max(items)

fn smallest(items: list[int]) -> int:
    if len(items) == 0:
        return 0
    return min(items)"""


class Maker:
    def __init__(self, rng):
        self.rng = rng
        self.risky = rng.random() < 0.35
        self.count = rng.randint(2, 4)
        self.returns = [rng.choice(RETURNS) for _ in range(self.count)]

    def risk(self, chance):
        """True now and then, in a risky program only."""
        return self.risky and self.rng.random() < chance

    # ----- strings -----

    def text(self):
        """A string literal."""
        rng = self.rng
        plain = rng.random() < 0.4
        pool = CHARS[:8] if plain else CHARS
        value = "".join(rng.choice(pool) for _ in range(rng.randint(0, 5)))
        if rng.random() < 0.04:
            value = (value or "é") * rng.randint(30, 70)
        return '"' + "".join(WRITTEN.get(c, c) for c in value) + '"'

    def string(self, depth, ctx):
        rng = self.rng
        if depth == 0 or rng.random() < 0.3:
            return rng.choice(ctx["strs"]) if rng.random() < 0.6 else self.text()
        kind = rng.randrange(8)
        if kind == 0:
            return f"({self.string(depth - 1, ctx)} + {self.string(depth - 1, ctx)})"
        if kind == 1:
            return f"letter({self.string(depth - 1, ctx)}, {self.number(1, ctx)})"
        if kind == 2:
            return f"word({self.word_list(ctx)}, {self.number(1, ctx)})"
        if kind == 3:
            return f"str({self.anything(depth - 1, ctx)})"
        if kind == 4:
            return (f"{rng.choice(['min', 'max'])}({self.string(depth - 1, ctx)}, "
                    f"{self.string(depth - 1, ctx)})")
        if kind == 5:
            return f"biggest({self.word_list(ctx)})"
        if kind == 6 and self.risk(0.15):
            return f"{rng.choice(ctx['strs'])}[{rng.randint(-5, 4)}]"
        return f"({rng.choice(ctx['strs'])} + {self.text()})"

    def short_only(self, value):
        """The condition under which the string expression `value` may be stored, or "". A plain
        literal or name is always short; anything built (it has a bracket in it) is checked."""
        return f"len({value}) < 90" if "(" in value else ""

    # ----- numbers and truth -----

    def number(self, depth, ctx):
        rng = self.rng
        if depth == 0 or rng.random() < 0.35:
            if rng.random() < 0.55:
                return rng.choice(ctx["ints"])
            return str(rng.choice([-3, -2, -1, 0, 1, 2, 3, 5, 8, 63, 64, 65]))
        kind = rng.randrange(7)
        if kind == 0:
            return f"len({self.string(depth - 1, ctx)})"
        if kind == 1:
            return f"len({rng.choice([self.int_list, self.word_list])(ctx)})"
        if kind == 2:
            return f"pick({self.int_list(ctx)}, {self.number(depth - 1, ctx)})"
        if kind == 3:
            return f"smallest({self.int_list(ctx)})"
        if kind == 4 and self.risk(0.12):
            return f"{self.int_list(ctx)}[{rng.randint(-4, 4)}]"
        if kind == 5 and self.risk(0.06):
            return f"{rng.choice(['min', 'max'])}({self.int_list(ctx)})"
        op = rng.choice(["+", "-", "*"])
        return f"(({self.number(depth - 1, ctx)} {op} {self.number(depth - 1, ctx)}) % 1009)"

    def real(self, ctx):
        rng = self.rng
        if rng.random() < 0.5:
            return rng.choice(FLOATS)
        if rng.random() < 0.6:
            return f"real(fs, {self.number(1, ctx)})"
        return f"({self.real(ctx)} {rng.choice(['+', '-', '*'])} {rng.choice(FLOATS)})"

    def truth(self, ctx):
        rng = self.rng
        kind = rng.randrange(7)
        if kind == 0:
            return f"{self.number(1, ctx)} {rng.choice(COMPARE)} {self.number(1, ctx)}"
        if kind in (1, 2):
            return f"{self.string(1, ctx)} {rng.choice(COMPARE)} {self.string(1, ctx)}"
        equal = rng.choice(["==", "!="])
        if kind == 3:
            return f"{self.int_list(ctx)} {equal} {self.int_list(ctx)}"
        if kind == 4:
            return f"{self.word_list(ctx)} {equal} {self.word_list(ctx)}"
        if kind == 5:
            return rng.choice([f"fs {equal} fs", f"g {equal} kg", f"g {equal} keep_rows(g)",
                               f"bs {equal} [True, False]", f"{self.real(ctx)} {equal} real(fs, n)"])
        return f"not ({self.number(1, ctx)} {rng.choice(COMPARE)} {self.number(1, ctx)})"

    # ----- lists -----

    def int_list(self, ctx):
        """A list[int] to read (it may be frozen)."""
        rng = self.rng
        if rng.random() < 0.75:
            return rng.choice(ctx["lists"] + ["kx"])
        if rng.random() < 0.5:
            return f"keep({rng.choice(ctx['lists'])})"
        return self.new_int_list(ctx)

    def new_int_list(self, ctx):
        """A list[int] literal or range."""
        rng = self.rng
        kind = rng.random()
        if kind < 0.6:
            items = ", ".join(self.number(1, ctx) for _ in range(rng.randint(1, 4)))
            return f"[{items}]"
        if kind < 0.8:
            return f"range({rng.randint(0, 6)})"
        step = 0 if self.risk(0.03) else rng.choice([1, 2, 3, -1, -2])
        return f"range({rng.randint(-5, 5)}, {rng.randint(-5, 9)}, {step})"

    def word_list(self, ctx):
        rng = self.rng
        if rng.random() < 0.75:
            return rng.choice(["ws", "b", "kw"])
        if rng.random() < 0.4:
            return "keep_words(ws)"
        return self.new_word_list(ctx)

    def new_word_list(self, ctx):
        return "[" + ", ".join(self.string(1, ctx) for _ in range(self.rng.randint(1, 3))) + "]"

    def anything(self, depth, ctx):
        """A value of any type, for print and str()."""
        rng = self.rng
        return rng.choice([
            lambda: self.number(depth, ctx), lambda: self.string(depth, ctx),
            lambda: self.int_list(ctx), lambda: self.word_list(ctx),
            lambda: self.real(ctx), lambda: self.truth(ctx),
            lambda: rng.choice(["g", "fs", "bs", "kg", "ws", "[g, kg]", "[ws, kw]"]),
        ])()

    # ----- statements -----

    def block(self, ctx, depth, indent, count):
        rng, lines, pad = self.rng, [], "    " * indent
        for _ in range(count):
            kind = rng.random()
            if kind < 0.18:
                values = ", ".join(self.anything(2, ctx) for _ in range(rng.randint(1, 3)))
                lines.append(f"{pad}print({values})")
            elif kind < 0.27:
                name = rng.choice(["s", "t"])
                op = rng.choice(["=", "+="])
                lines += [f"{pad}{name} {op} {self.string(2, ctx)}",
                          f"{pad}if len({name}) > 90:",
                          f"{pad}    {name} = letter({name}, n)"]
            elif kind < 0.30:
                lines.append(f"{pad}n = {self.number(2, ctx)}")
            elif kind < 0.40:
                lines += self.append(ctx, pad)
            elif kind < 0.48:
                lines += self.set_item(ctx, pad)
            elif kind < 0.53:
                lines += self.pop(ctx, pad)
            elif kind < 0.60:
                lines += self.assign_list(ctx, pad)
            elif kind < 0.68 and depth > 0:
                lines.append(f"{pad}if {self.truth(ctx)}:")
                lines += self.block(ctx, depth - 1, indent + 1, rng.randint(1, 3))
                if rng.random() < 0.4:
                    lines.append(f"{pad}else:")
                    lines += self.block(ctx, depth - 1, indent + 1, rng.randint(1, 2))
            elif kind < 0.82 and depth > 0 and ctx["loops"] < 2:
                lines += self.loop(ctx, depth, indent)
            elif kind < 0.92 and ctx["calls"] > 0:
                ctx["calls"] -= 1
                lines += self.call(ctx, pad)
            elif kind < 0.94 and ctx["returns"] != "None":
                lines += [f"{pad}if {self.truth(ctx)}:",
                          f"{pad}    return {self.result(ctx['returns'])}"]
            elif self.risk(0.5):
                lines.append(pad + self.rng.choice([
                    "keep(xs).append(1)", "grow(kx)", "ys = keep(xs)", "xs = kx",
                    "keep_rows(g).append(xs)", "grow(keep(a))", "keep_words(ws).append(s)",
                    "ws = kw"]))
            else:
                lines.append(f"{pad}print({self.string(2, ctx)})")
        return lines or [f"{pad}n = n"]

    def append(self, ctx, pad):
        rng = self.rng
        kind = rng.randrange(6)
        if kind == 0:
            name = rng.choice(ctx["lists"])
            return [f"{pad}if len({name}) < 40:", f"{pad}    {name}.append({self.number(2, ctx)})"]
        if kind == 1:
            name = rng.choice(["ws", "b"])
            value = self.string(1, ctx)
            short = " and " + self.short_only(value) if self.short_only(value) else ""
            return [f"{pad}if len({name}) < 20{short}:", f"{pad}    {name}.append({value})"]
        if kind == 2:
            value = rng.choice(ctx["lists"] + [self.new_int_list(ctx)])
            return [f"{pad}if len(g) < 8:", f"{pad}    g.append({value})"]
        if kind == 3:
            return [f"{pad}if len(g) > 0 and len(g[-1]) < 40:",
                    f"{pad}    g[-1].append({self.number(1, ctx)})"]
        if kind == 4:
            return [f"{pad}if len(fs) < 12:", f"{pad}    fs.append({self.real(ctx)})"]
        return [f"{pad}if len(bs) < 12:", f"{pad}    bs.append({self.truth(ctx)})"]

    def set_item(self, ctx, pad):
        rng = self.rng
        name, value = rng.choice([
            (rng.choice(ctx["lists"]), self.number(2, ctx)),
            (rng.choice(["ws", "b"]), self.string(1, ctx)),
            ("g", rng.choice(ctx["lists"])),
            ("fs", self.real(ctx)),
            ("bs", self.truth(ctx)),
        ])
        op = "=" if name in ("g", "bs") or rng.random() < 0.6 else "+="
        short = self.short_only(value) if name in ("ws", "b") else ""
        if self.risk(0.1):
            line = f"{name}[{rng.randint(-4, 4)}] {op} {value}"
            return [f"{pad}if {short}:", f"{pad}    {line}"] if short else [pad + line]
        index = rng.choice([f"n % len({name})", "0", "-1"])
        small = f" and len({name}[{index}]) < 60" if op == "+=" and name in ("ws", "b") else ""
        small += " and " + short if short else ""
        return [f"{pad}if len({name}) > 0{small}:", f"{pad}    {name}[{index}] {op} {value}"]

    def pop(self, ctx, pad):
        rng = self.rng
        name = rng.choice(ctx["lists"] + ["ws", "b", "g", "fs", "bs"])
        if self.risk(0.1):
            return [f"{pad}print({name}.pop({rng.choice(['', '0', '-3', '2'])}))"]
        index = rng.choice(["", "", "0", "-1", f"n % len({name})", f"-len({name})"])
        call = f"{name}.pop({index})"
        return [f"{pad}if len({name}) > 0:",
                f"{pad}    print({call})" if rng.random() < 0.6 else f"{pad}    {call}"]

    def assign_list(self, ctx, pad):
        rng = self.rng
        kind = rng.randrange(6)
        if kind == 0:
            return [f"{pad}{rng.choice(['xs', 'ys'])} = {rng.choice(ctx['lists'])}"]
        if kind == 1:
            return [f"{pad}{rng.choice(['xs', 'ys'])} = {self.new_int_list(ctx)}"]
        if kind == 2:
            words = self.new_word_list(ctx)
            if "(" in words:  # the same rule as short_only, for all the words together
                return [f"{pad}if len(str({words})) < 300:", f"{pad}    ws = {words}"]
            return [f"{pad}ws = {words}"]
        if kind == 3:
            return [f"{pad}g = [{rng.choice(ctx['lists'])}, {rng.choice(ctx['lists'])}]"]
        if kind == 4:
            return [f"{pad}ws = b"]
        return [f"{pad}if len(g) > 0:", f"{pad}    ys = g[n % len(g)]"]

    def loop(self, ctx, depth, indent):
        rng, pad = self.rng, "    " * indent
        level = ctx["loops"]
        inner = dict(ctx, loops=level + 1)
        kind = rng.randrange(6)
        before = []
        if kind == 0:
            head = f"for i{level} in range({rng.randint(0, 4)}):"
            inner["ints"] = ctx["ints"] + [f"i{level}"]
        elif kind == 1:
            head = f"for v{level} in {self.int_list(ctx)}:"
            inner["ints"] = ctx["ints"] + [f"v{level}"]
        elif kind == 2:
            head = f"for w{level} in {self.word_list(ctx)}:"
            inner["strs"] = ctx["strs"] + [f"w{level}"]
        elif kind == 3:
            head = f"for r{level} in g:"
            inner["lists"] = ctx["lists"] + [f"r{level}"]
        elif kind == 4:  # every character of a string
            source = rng.choice(["s", "t", "p"])
            before = [f"{pad}u{level} = {source}"]
            head = f"for k{level} in range(len(u{level})):"
            inner["strs"] = ctx["strs"] + [f"u{level}[k{level}]"]
        else:
            before = [f"{pad}c{level} = 0"]
            head = f"while c{level} < {rng.randint(1, 4)}:"
        lines = before + [pad + head]
        if kind == 5:
            lines.append(f"{pad}    c{level} += 1")
        elif kind == 4:
            lines.append(f"{pad}    if k{level} > 70:")
            lines.append(f"{pad}        break")
        lines += self.block(inner, depth - 1, indent + 1, rng.randint(1, 3))
        ctx["calls"] = inner["calls"]
        return lines

    def call(self, ctx, pad):
        """`if d > 0:` then a call with d - 1, so the program always stops."""
        rng = self.rng
        target = rng.randrange(self.count)
        numbers = rng.choice(ctx["lists"])
        if self.risk(0.15):
            numbers = rng.choice(["kx", f"keep({numbers})"])
        words = rng.choice(["ws", "b"])
        text = self.string(1, ctx)
        call = f"f{target}({text}, {numbers}, {words}, d - 1)"
        returns = self.returns[target]
        if returns == "None":
            line = call
        elif returns == "int":
            line = f"n = {call}"
        elif returns == "str":
            line = f"t = {call}"
        elif returns == "list[int]":
            line = f"{rng.choice(['xs', 'ys'])} = {call}"
        else:
            line = f"ws = {call}"
        short = " and " + self.short_only(text) if self.short_only(text) else ""
        return [f"{pad}if d > 0{short}:", f"{pad}    {line}"]

    # ----- functions and the program -----

    def result(self, returns):
        rng = self.rng
        if returns == "int":
            return "n % 1009"
        if returns == "str":
            return rng.choice(["s", "t", "p", "s + t"])
        if returns == "list[int]":
            if self.risk(0.15):
                return "kx"
            return rng.choice(["xs", "ys", "a"])
        return rng.choice(["ws", "b"])

    def small_list(self):
        return "[" + ", ".join(str(self.rng.randint(-9, 20))
                               for _ in range(self.rng.randint(1, 4))) + "]"

    def function(self, index):
        rng = self.rng
        returns = self.returns[index]
        ctx = {"ints": ["n", "d"], "strs": ["s", "t", "p"], "lists": ["xs", "ys", "a"],
               "loops": 0, "calls": rng.randint(0, 2), "returns": returns}
        words = ", ".join(self.text() for _ in range(rng.randint(1, 3)))
        floats = ", ".join(rng.choice(FLOATS) for _ in range(rng.randint(1, 3)))
        lines = [f"fn f{index}(p: str, a: list[int], b: list[str], d: int) -> {returns}:",
                 "    let mut n = len(p)",
                 "    let mut s = p",
                 f"    let mut t = {self.text()}",
                 f"    let mut xs = {self.small_list()}",
                 f"    let mut ys = {rng.choice(['xs', self.small_list()])}",
                 f"    let mut ws = {rng.choice(['b', f'[{words}]'])}",
                 f"    let mut g = [xs, {rng.choice(['xs', 'ys', self.small_list()])}]",
                 f"    let mut fs = [{floats}]",
                 "    let mut bs = [True, False]",
                 f"    let kx = {self.small_list()}",
                 f"    let kg = [{self.small_list()}, {self.small_list()}]",
                 f"    let kw = [{words}]",
                 "    let mut u0 = p",
                 "    let mut u1 = p",
                 "    let mut c0 = 0",
                 "    let mut c1 = 0"]
        lines += self.block(ctx, rng.randint(1, 3), 1, rng.randint(3, 9))
        lines.append("    print(n, s, t, xs, ys, ws, g)")
        if returns != "None":
            lines.append(f"    return {self.result(returns)}")
        return "\n".join(lines)

    def program(self):
        rng = self.rng
        parts = [HELPERS] + [self.function(i) for i in range(self.count)]
        depth = 150 if self.risk(0.05) else rng.randint(0, 2)
        main = ["fn main() -> None:",
                f"    let mut a = {self.small_list()}",
                f"    let mut b = [{self.text()}, {self.text()}]",
                f"    let frozen = {self.small_list()}"]
        for _ in range(rng.randint(1, 3)):
            target = rng.randrange(self.count)
            numbers = "frozen" if self.risk(0.15) else "a"
            call = f"f{target}({self.text()}, {numbers}, b, {depth})"
            main.append(f"    print({call})" if self.returns[target] != "None" else f"    {call}")
            main.append("    print(a, b, frozen)")
        parts.append("\n".join(main))
        return "\n\n".join(parts) + "\n\nmain()\n"


def program(seed):
    """The program for this seed (always the same text)."""
    return Maker(random.Random(seed)).program()

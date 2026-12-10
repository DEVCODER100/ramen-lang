"""Bigger random numeric programs (Part 4b item 5), for the C backend.

`program(seed)` makes one program from one integer seed, so a failing program is rebuilt from
its seed alone. Shapes the older generators (test_ir_fuzz, test_c_fuzz) never made:

  * several functions that call each other, in any direction (mutual recursion, self recursion);
  * every call is guarded by `if d > 0:` and passes `d - 1`, so the program always stops
    (an unguarded start depth of 150 sometimes tests the 100-deep call limit on purpose);
  * `-> None` functions (called as statements, some with an early bare `return`);
  * `while` loops with their own counter, `break` and `continue`, `for` loops over `range`,
    nested (up to two deep each), nested `if / elif / else`, early `return` from an `if`;
  * integer maths with `+ - * // %`, `abs min max`, and comparisons joined by and / or / not.

Whether a program runs to the end or stops with a runtime error (overflow, division by zero,
range step 0, range too big, too many calls) is up to chance; the IR interpreter and the
compiled program must agree on all of it. Everything is `int` and `bool`; every variable is made
at the top of its function (RAMEN has one scope per function).
"""

import random

SMALL = [-3, -2, -1, 0, 1, 2, 3, 4, 5, 7, 9]
BIG = [4611686018427387904, 9223372036854775807, -9223372036854775807, 3037000499, 1000000007]
COMPARE = ["<", "<=", ">", ">=", "==", "!="]


class Maker:
    def __init__(self, rng):
        self.rng = rng
        self.wild = rng.random() < 0.2          # no `% 1009` wrapping: overflow becomes common
        self.count = rng.randint(2, 5)          # functions f0, f1... (int) and p0, p1... (None)
        self.kinds = [rng.random() < 0.7 for _ in range(self.count)]  # True: returns an int
        self.names = [("f" if k else "p") + str(i) for i, k in enumerate(self.kinds)]

    # ----- expressions -----

    def leaf(self, names):
        rng = self.rng
        if names and rng.random() < 0.65:
            return rng.choice(names)
        if self.wild and rng.random() < 0.25:
            return str(rng.choice(BIG))
        return str(rng.choice(SMALL))

    def expr(self, depth, names):
        rng = self.rng
        if depth == 0 or rng.random() < 0.25:
            return self.leaf(names)
        kind = rng.random()
        a = self.expr(depth - 1, names)
        if kind < 0.45:
            return f"({a} {rng.choice(['+', '-', '*'])} {self.expr(depth - 1, names)})"
        if kind < 0.7:
            pick = rng.random()
            if pick < 0.5:
                divisor = f"(abs({self.expr(depth - 1, names)}) + 1)"   # never 0
            elif pick < 0.85:
                divisor = str(rng.choice([1, 2, 3, 5, -2, -7]))
            else:
                divisor = self.expr(depth - 1, names)                    # may be 0: a trap
            return f"({a} {rng.choice(['//', '%'])} {divisor})"
        if kind < 0.8:
            return f"(-{a})"
        if kind < 0.9:
            return f"abs({a})"
        return f"{rng.choice(['min', 'max'])}({a}, {self.expr(depth - 1, names)})"

    def condition(self, names):
        rng = self.rng
        parts = [f"{self.expr(1, names)} {rng.choice(COMPARE)} {self.expr(1, names)}"
                 for _ in range(rng.randint(1, 2))]
        text = parts[0]
        if len(parts) == 2:
            text = f"{parts[0]} {rng.choice(['and', 'or'])} {'not ' if rng.random() < 0.3 else ''}({parts[1]})"
        return text

    def stored(self, names):
        """The value put into x, y or z: wrapped so that overflow stays rare (unless wild)."""
        value = self.expr(2, names)
        if not self.wild and self.rng.random() < 0.7:
            return f"({value}) % 1009"
        return value

    # ----- statements -----

    def block(self, ctx, depth, indent, count):
        """`count` statements; ctx: names, loops (what break/continue may do), while/for depth."""
        rng, lines, pad = self.rng, [], "    " * indent
        for _ in range(count):
            names = ctx["names"]
            kind = rng.random()
            if kind < 0.22:
                lines.append(f"{pad}{rng.choice('xyz')} = {self.stored(names)}")
            elif kind < 0.32:
                lines.append(f"{pad}print({self.expr(2, names)})")
            elif kind < 0.37:
                lines.append(f"{pad}print({self.condition(names)})")
            elif kind < 0.55 and depth > 0:
                lines += self.if_chain(ctx, depth, indent)
            elif kind < 0.67 and depth > 0 and ctx["whiles"] < 2:
                lines += self.while_loop(ctx, depth, indent)
            elif kind < 0.77 and depth > 0 and ctx["fors"] < 2:
                lines += self.for_loop(ctx, depth, indent)
            elif kind < 0.9 and ctx["calls"] > 0:
                ctx["calls"] -= 1
                lines += self.call(ctx, indent)
            elif kind < 0.94 and ctx["loop"]:
                lines += [f"{pad}if {self.condition(names)}:",
                          f"{pad}    {rng.choice(['break', 'continue'])}"]
            elif kind < 0.97:
                lines += self.early_return(ctx, indent)
            else:
                lines.append(f"{pad}{rng.choice('xyz')} = {self.stored(names)}")
        return lines or [f"{pad}x = x"]

    def if_chain(self, ctx, depth, indent):
        rng, pad = self.rng, "    " * indent
        lines = [f"{pad}if {self.condition(ctx['names'])}:"]
        lines += self.block(ctx, depth - 1, indent + 1, rng.randint(1, 3))
        for _ in range(rng.randint(0, 2)):
            lines.append(f"{pad}elif {self.condition(ctx['names'])}:")
            lines += self.block(ctx, depth - 1, indent + 1, rng.randint(1, 2))
        if rng.random() < 0.5:
            lines.append(f"{pad}else:")
            lines += self.block(ctx, depth - 1, indent + 1, rng.randint(1, 2))
        return lines

    def while_loop(self, ctx, depth, indent):
        rng, pad = self.rng, "    " * indent
        counter = f"c{ctx['whiles']}"
        inner = dict(ctx, whiles=ctx["whiles"] + 1, loop=True)
        lines = [f"{pad}{counter} = 0", f"{pad}while {counter} < {rng.randint(1, 5)}:",
                 f"{pad}    {counter} = {counter} + 1"]   # first, so `continue` cannot skip it
        lines += self.block(inner, depth - 1, indent + 1, rng.randint(1, 3))
        ctx["calls"] = inner["calls"]
        return lines

    def for_loop(self, ctx, depth, indent):
        rng, pad = self.rng, "    " * indent
        var = f"i{ctx['fors']}"
        pick = rng.random()
        if pick < 0.5:
            head = f"range({rng.randint(0, 5)})"
        elif pick < 0.8:
            head = f"range({rng.randint(-3, 3)}, {rng.randint(0, 6)}, {rng.choice([1, 2, 3, -1, -2])})"
        elif pick < 0.9:
            head = f"range(0, abs({self.expr(1, ctx['names'])}) % 5)"
        elif pick < 0.97:
            head = f"range(0, 4, {self.expr(1, ctx['names'])})"        # step may be 0: a trap
        else:
            head = "range(0, 2000000)"                                   # too big: a trap
        inner = dict(ctx, fors=ctx["fors"] + 1, loop=True, names=ctx["names"] + [var])
        lines = [f"{pad}for {var} in {head}:"]
        lines += self.block(inner, depth - 1, indent + 1, rng.randint(1, 3))
        ctx["calls"] = inner["calls"]
        return lines

    def call(self, ctx, indent):
        """A guarded call of any function: `if d > 0:` then f(e, e, d - 1). Passing d - 1 along
        every edge of the call graph means the program stops, however the functions call."""
        rng, pad = self.rng, "    " * indent
        target = rng.randrange(self.count)
        args = f"{self.expr(1, ctx['names'])}, {self.expr(1, ctx['names'])}, d - 1"
        lines = [f"{pad}if d > 0:"]
        if self.kinds[target]:
            lines.append(f"{pad}    {rng.choice('xyz')} = {self.names[target]}({args})")
        else:
            lines.append(f"{pad}    {self.names[target]}({args})")
        return lines

    def early_return(self, ctx, indent):
        pad = "    " * indent
        if ctx["returns_int"]:
            return [f"{pad}if {self.condition(ctx['names'])}:",
                    f"{pad}    return {self.stored(ctx['names'])}"]
        return [f"{pad}if {self.condition(ctx['names'])}:", f"{pad}    return"]

    # ----- functions and the program -----

    def function(self, index):
        rng = self.rng
        returns_int = self.kinds[index]
        head = f"fn {self.names[index]}(a: int, b: int, d: int) -> {'int' if returns_int else 'None'}:"
        lines = [head, f"    let mut x = {self.leaf(['a', 'b'])}", f"    let mut y = {self.leaf(['a', 'b'])}",
                 f"    let mut z = {self.leaf(['a', 'b'])}", "    let mut c0 = 0", "    let mut c1 = 0"]
        ctx = {"names": ["a", "b", "x", "y", "z", "c0", "c1"], "loop": False, "whiles": 0,
               "fors": 0, "calls": rng.randint(0, 3), "returns_int": returns_int}
        lines += self.block(ctx, rng.randint(1, 3), 1, rng.randint(2, 6))
        if returns_int:
            lines.append(f"    return {self.stored(['a', 'b', 'x', 'y', 'z'])}")
        return "\n".join(lines)

    def program(self):
        rng = self.rng
        parts = [self.function(i) for i in range(self.count)]
        depth = 150 if rng.random() < 0.05 else rng.randint(0, 3)   # 150: the call limit traps
        main = ["fn main() -> None:"]
        for _ in range(rng.randint(1, 3)):
            target = rng.randrange(self.count)
            call = f"{self.names[target]}({rng.choice(SMALL)}, {rng.choice(SMALL)}, {depth})"
            main.append(f"    print({call})" if self.kinds[target] else f"    {call}")
        parts.append("\n".join(main))
        return "\n\n".join(parts) + "\n\nmain()\n"


def program(seed):
    """The program for this seed (always the same text)."""
    return Maker(random.Random(seed)).program()

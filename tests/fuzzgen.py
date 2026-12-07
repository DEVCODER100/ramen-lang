"""Random RAMEN programs for part 3c: strings, lists, Option and Result (and match).

Every function takes a `random.Random` made from a FIXED seed (the seeds are in
tests/test_ir_fuzz.py), so the same programs are made every time. Each program is annotated
(strict) and well typed, so it passes `check` and `check --native`; whether it runs to the end
or stops with a runtime error (index, pop, frozen, empty, range, overflow...) is up to chance.
The three engines must agree on every one.
"""

STRINGS = ["", "a", "Z", "ab", "ramen", "it's", "héllo", "  ", "0", "b\\\"c"]
SMALL = [-5, -3, -2, -1, 0, 1, 2, 3, 4, 5]


def literal(text):
    """A RAMEN string literal for one of STRINGS (they are already escaped)."""
    return '"' + text + '"'


# ----- strings -----

def string_expr(rng, depth, names):
    if depth == 0 or rng.random() < 0.3:
        return rng.choice(names) if rng.random() < 0.6 else literal(rng.choice(STRINGS))
    kind = rng.random()
    a = string_expr(rng, depth - 1, names)
    if kind < 0.35:
        return f"({a} + {string_expr(rng, depth - 1, names)})"
    if kind < 0.55:
        return f"{a}[{index_expr(rng, names)}]"
    if kind < 0.75:
        inner = rng.choice([str(rng.choice(SMALL)), rng.choice(["0.5", "-0.0", "2.0", "0.1"]),
                            rng.choice(["True", "False"]), f"len({a})"])
        return f"str({inner})"
    return f"{rng.choice(['min', 'max'])}({a}, {string_expr(rng, depth - 1, names)})"


def index_expr(rng, names):
    choice = rng.random()
    if choice < 0.5:
        return str(rng.choice(SMALL))
    if choice < 0.7:
        return "n"
    return f"len({rng.choice(names)}) - {rng.choice([1, 2, 0])}"


def string_program(rng):
    names = ["a", "b", "s"]
    lines = [f"    let a = {literal(rng.choice(STRINGS))}",
             f"    let b = {literal(rng.choice(STRINGS))}",
             f"    let mut s = {literal(rng.choice(STRINGS))}",
             f"    let n = {rng.choice(SMALL)}"]
    for _ in range(rng.randint(2, 6)):
        kind = rng.random()
        if kind < 0.3:
            lines.append(f"    print({string_expr(rng, 2, names)})")
        elif kind < 0.45:
            lines.append(f"    s {rng.choice(['=', '+='])} {string_expr(rng, 2, names)}")
        elif kind < 0.6:
            op = rng.choice(["==", "!=", "<", "<=", ">", ">="])
            lines.append(f"    print({string_expr(rng, 1, names)} {op} "
                         f"{string_expr(rng, 1, names)}, len({string_expr(rng, 1, names)}))")
        elif kind < 0.75:
            lines += ["    for i in range(len(a)):",
                      f"        s += a[{rng.choice(['i', '-1 - i', 'len(a) - 1 - i'])}]",
                      "    print(s, len(s))"]
        elif kind < 0.85:
            lines.append(f"    print(str(len(s)) + {string_expr(rng, 1, names)} + str(s == b))")
        else:
            lines += [f"    match {string_expr(rng, 1, names)}:",
                      f"        case {literal(rng.choice(STRINGS))}:",
                      "            print(\"matched\")",
                      "        case other:",
                      "            print(\"other\", other)"]
    return "fn main() -> None:\n" + "\n".join(lines) + "\n\nmain()\n"


# ----- lists -----

LIST_HELPERS = """\
fn grow(xs: list[int], v: int) -> None:
    xs.append(v)

fn total(xs: list[int]) -> int:
    let mut t = 0
    for x in xs:
        t += x
    return t

fn copy_mut(xs: list[int]) -> list[int]:
    let mut ys = xs
    return ys

fn first_or(xs: list[int], d: int) -> int:
    if len(xs) == 0:
        return d
    return xs[0]

"""


def int_list(rng, size=None):
    size = rng.randint(0, 4) if size is None else size
    return "[" + ", ".join(str(rng.choice(SMALL)) for _ in range(size)) + "]"


def list_program(rng):
    lines = [f"    let mut a: list[int] = {int_list(rng, rng.randint(1, 5))}",
             f"    let f: list[int] = {int_list(rng)}",
             f"    let mut g: list[list[int]] = [{int_list(rng)}, {int_list(rng)}]",
             f"    let n = {rng.choice(SMALL)}"]
    lets = 0
    for _ in range(rng.randint(3, 8)):
        kind = rng.random()
        # mostly indexes that are often in range, sometimes any small number (a trap)
        if rng.random() < 0.75:
            idx = rng.choice(["0", "0", "-1", "1"])
        else:
            idx = str(rng.choice(SMALL)) if rng.random() < 0.7 else "n"
        value = str(rng.choice(SMALL))
        target = "a" if rng.random() < 0.93 else "f"  # f is frozen: a change traps
        if kind < 0.12:
            lines.append(f"    {target}.append({value})")
        elif kind < 0.22:
            lines.append(f"    print({target}.pop({'' if rng.random() < 0.5 else idx}))")
        elif kind < 0.32:
            lines.append(f"    {target}[{idx}] {rng.choice(['=', '+='])} {value}")
        elif kind < 0.42:
            lines.append(f"    print({rng.choice(['a', 'f'])}[{idx}], len(a), f.len())")
        elif kind < 0.5:
            lines.append(f"    grow({target}, {value})")
            lines.append(f"    print(total(a), total(f), first_or({target}, {value}))")
        elif kind < 0.55:
            lines.append(f"    print(copy_mut({target}))")
        elif kind < 0.6:
            lines.append(f"    a = {rng.choice([int_list(rng), 'f', 'copy_mut(a)'])}")
        elif kind < 0.68:
            lines.append(f"    print(a == f, a != {int_list(rng)}, a, f, str(g))")
        elif kind < 0.74:
            lines += ["    for x in a:",
                      f"        if x > {rng.choice(SMALL)}:",
                      "            a.append(x)",
                      "    print(a)"]
        elif kind < 0.8:
            row = rng.choice(["0", "1", "-1", "2"])
            lines.append(f"    g[{row}].append({value})")
            lines.append(f"    print(g, g[{row}][{idx}])")
        elif kind < 0.86:
            lines.append(f"    print({rng.choice(['min', 'max'])}({rng.choice(['a', 'f'])}))")
        elif kind < 0.92:
            start, stop = rng.choice(SMALL), rng.choice(SMALL)
            step = rng.choice([1, 1, 2, -1, -2, 3, 0])
            lines.append(f"    print(range({start}, {stop}, {step}))")
        else:
            lets += 1
            lines += [f"    let h{lets} = a", f"    a.append({value})",
                      f"    print(h{lets}, a, h{lets} == a)"]
    return LIST_HELPERS + "fn main() -> None:\n" + "\n".join(lines) + "\n\nmain()\n"


# ----- Option, Result and match -----

OPTION_HELPERS = """\
fn find(xs: list[int], v: int) -> Option[int]:
    for i in range(len(xs)):
        if xs[i] == v:
            return Some(i)
    return None

fn safe_div(a: int, b: int) -> Result[int, str]:
    if b == 0:
        return Err("division by zero")
    return Ok(a // b)

fn or_default(o: Option[int], d: int) -> int:
    match o:
        case Some(x):
            return x
        case None:
            return d

"""


def option_value(rng):
    return rng.choice([f"Some({rng.choice(SMALL)})", "None",
                       f"find(xs, {rng.choice(SMALL)})"])


def result_value(rng):
    return rng.choice([f"Ok({rng.choice(SMALL)})", f"Err({literal(rng.choice(STRINGS))})",
                       f"safe_div({rng.choice(SMALL)}, {rng.choice(SMALL)})"])


def option_match(rng, subject):
    lines = [f"    match {subject}:"]
    if rng.random() < 0.5:
        lines += [f"        case Some({rng.choice(SMALL)}):", "            print(\"exact\")"]
    if rng.random() < 0.3:
        lines += ["        case _:", "            print(\"anything\")"]
    else:
        cases = [["        case Some(v):", "            print(\"some\", v)"],
                 ["        case None:", "            print(\"none\")"]]
        rng.shuffle(cases)
        lines += cases[0] + cases[1]
    return lines


def result_match(rng, subject):
    lines = [f"    match {subject}:"]
    if rng.random() < 0.4:
        lines += [f"        case Ok({rng.choice(SMALL)}):", "            print(\"exact ok\")"]
    if rng.random() < 0.3:
        lines += [f"        case Err({literal(rng.choice(STRINGS))}):",
                  "            print(\"exact err\")"]
    cases = [["        case Ok(v):", "            print(\"ok\", v)"],
             ["        case Err(e):", "            print(\"err\", e)"]]
    rng.shuffle(cases)
    return lines + cases[0] + cases[1]


def option_program(rng):
    lines = [f"    let xs: list[int] = {int_list(rng, rng.randint(1, 5))}", "    let mut m = [1]"]
    count = 0
    for _ in range(rng.randint(2, 6)):
        kind = rng.random()
        count += 1
        if kind < 0.25:
            lines.append(f"    let o{count}: Option[int] = {option_value(rng)}")
            lines.append(f"    print(o{count}, str(o{count}), o{count} == {option_value(rng)}, "
                         f"or_default(o{count}, {rng.choice(SMALL)}))")
            lines += option_match(rng, f"o{count}")
        elif kind < 0.5:
            lines.append(f"    let r{count}: Result[int, str] = {result_value(rng)}")
            lines.append(f"    print(r{count}, r{count} != {result_value(rng)})")
            lines += result_match(rng, f"r{count}")
        elif kind < 0.62:
            lines += [f"    let mut l{count}: list[Option[int]] = [{option_value(rng)}]",
                      f"    l{count}.append({option_value(rng)})",
                      f"    print(l{count}, l{count}[{rng.choice([0, 1, -1, 2])}])"]
        elif kind < 0.74:
            # let freezes THROUGH Some: a later change of m does not show; changing the
            # list inside the Option traps ('ys' is frozen)
            lines += [f"    let k{count} = Some(m)", "    m.append(2)", f"    print(k{count}, m)"]
            if rng.random() < 0.4:
                lines += [f"    match k{count}:", "        case Some(ys):",
                          "            ys.append(3)", "        case None:",
                          "            print(0)"]
        elif kind < 0.86:
            number = rng.choice(SMALL)
            lines += [f"    match {number} * {rng.choice(SMALL)}:"]
            for lit in rng.sample(SMALL, 3):
                lines += [f"        case {lit}:", f"            print(\"is\", {lit})"]
            lines += ["        case other:", "            print(\"other\", other)"]
        else:
            lines += [f"    let q{count}: Result[list[int], str] = Ok(m)",
                      f"    print(q{count}, q{count} == Ok([1]))"]
    return OPTION_HELPERS + "fn main() -> None:\n" + "\n".join(lines) + "\n\nmain()\n"

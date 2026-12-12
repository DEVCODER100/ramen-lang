"""The helpers of runtime/ramen_rt.h against Python (CBACKEND.md sections 3 and 4).

`runtime/test_rt.c` is built once by zig (with the undefined-behaviour checker on) and fed
many operations, one per line; Python computes what each answer must be, with the rules of the
IR interpreter. The Linux build runs in WSL (Smart App Control blocks our Windows .exe files on
the author's PC: CBACKEND.md section 5h). The Windows build must compile with no warnings, and
runs too where Windows allows it.
"""

import math
import os
import random
import struct
import tempfile
import unittest

from boxobox import cbackend
from boxobox import ctools
from interpreter import MAX_RANGE
from values import INT_MAX, INT_MIN

SOURCE = os.path.join(ctools.ROOT, "runtime", "test_rt.c")

INT_EDGES = [0, 1, -1, 2, -2, 3, -3, 7, -7, 10, -10, 2**31, -2**31, 2**32, 2**53 - 1, 2**53,
             2**53 + 1, -2**53 - 1, 3037000499, 3037000500, -3037000500, 4611686018427387904,
             INT_MAX, INT_MAX - 1, INT_MIN, INT_MIN + 1, INT_MAX // 2, INT_MIN // 2]


def bits(x):
    return format(struct.unpack("<Q", struct.pack("<d", x))[0], "016x")


def from_bits(text):
    return struct.unpack("<d", struct.pack("<Q", int(text, 16)))[0]


def fit(value):
    return str(value) if INT_MIN <= value <= INT_MAX else "trap overflow"


def float_answer(x):
    return "nan" if math.isnan(x) else bits(x)


def expected(line):
    """What test_rt must print for one operation (the IR interpreter's rules)."""
    op, *args = line.split()
    if op in ("add", "sub", "mul", "neg", "floordiv", "mod", "truediv", "rangelen", "i2f"):
        a = [int(x) for x in args]
        if op == "add":
            return fit(a[0] + a[1])
        if op == "sub":
            return fit(a[0] - a[1])
        if op == "mul":
            return fit(a[0] * a[1])
        if op == "neg":
            return fit(-a[0])
        if op == "i2f":
            return float_answer(float(a[0]))
        if op == "rangelen":
            start, stop, step = a
            if step == 0:
                return "trap range_step"
            length = max(0, (stop - start + step - (1 if step > 0 else -1)) // step)
            return "trap range_big" if length > MAX_RANGE else str(length)
        if a[1] == 0:
            return "trap div_zero"
        if op == "floordiv":
            return fit(a[0] // a[1])
        if op == "mod":
            return str(a[0] % a[1])
        return float_answer(a[0] / a[1])
    x = [from_bits(v) for v in args]
    if op == "repr":
        return repr(x[0])
    if op in ("f2i", "round"):
        try:
            return fit(int(x[0]) if op == "f2i" else round(x[0]))
        except (ValueError, OverflowError):
            return f"trap {'convert' if op == 'f2i' else 'round'} {x[0]!r}"
    if x[1] == 0.0:
        return "trap div_zero"
    if op == "divf":
        return float_answer(x[0] / x[1])
    if op == "floordivf":
        return float_answer(x[0] // x[1])
    return float_answer(x[0] % x[1])


def int_pairs(rng, count):
    pairs = [(a, b) for a in INT_EDGES for b in INT_EDGES]
    for _ in range(count):
        size_a, size_b = rng.choice((4, 20, 40, 63)), rng.choice((2, 4, 20, 40, 63))
        pairs.append((rng.randrange(-2**size_a, 2**size_a),
                      rng.randrange(-2**size_b, 2**size_b)))
    return [(max(INT_MIN, min(INT_MAX, a)), max(INT_MIN, min(INT_MAX, b))) for a, b in pairs]


FLOAT_EDGES = [0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 1.5, 2.5, -2.5, 3.5, 0.1, -0.1, 7.0, -7.0,
               1e16, 1e300, -1e300, 5e-324, -5e-324, 2.2250738585072014e-308,
               1.7976931348623157e308, -1.7976931348623157e308, math.inf, -math.inf, math.nan,
               9223372036854775807.0, -9223372036854775808.0, 9223372036854774784.0,
               -9223372036854775808.0 - 4096.0, 4503599627370496.5, 4503599627370497.0,
               0.49999999999999994, -0.49999999999999994, 1e-310]


def float_values(rng, count):
    values = list(FLOAT_EDGES)
    for _ in range(count):
        kind = rng.random()
        if kind < 0.4:
            values.append(from_bits(format(rng.getrandbits(64), "016x")))
        elif kind < 0.7:
            values.append(rng.uniform(-1e6, 1e6))
        else:
            values.append(round(rng.uniform(-1000, 1000), rng.randrange(0, 4)))
    return values


def repr_values(rng, count):
    """The fixed list of CBACKEND.md section 3, then random bit patterns and "nice" numbers."""
    values = [0.1, 0.2, 0.3, 1 / 3, 1e16, 1e15, 9999999999999998.0, 1e-4, 1e-5, 1e22, 1e23,
              math.inf, -math.inf, math.nan, -0.0, 0.0, 5e-324, 2.2250738585072014e-308,
              1.7976931348623157e308, float(2**53), float(2**53 + 2), 123456789012345680.0,
              0.0001, 0.00001, 1e-7, 12.5, 100.0, 1.5, -2.75, 0.30000000000000004]
    values += [math.ldexp(1.0, e) for e in range(-1074, 1024)]
    values += [math.ldexp(1.0, e) * (1 + 2**-52) for e in range(-1022, 1023)]
    values += [float(f"1e{e}") for e in range(-323, 309)]
    for _ in range(count):
        values.append(from_bits(format(rng.getrandbits(64), "016x")))
    for _ in range(count // 10):
        values.append(round(rng.uniform(-1e5, 1e5), rng.randrange(0, 6)))
    return values


# characters for random strings: plain, quotes and backslashes, controls, accents, other
# alphabets, emoji, and characters repr() escapes (no-break space, zero width, private use,
# not assigned, the last code point)
CHARACTERS = ["a", "b", "z", "A", "0", " ", "'", '"', "\\", "\n", "\t", "\r", "\x00", "\x01",
              "\x1f", "\x7f", "\x80", "\x9f", "\xa0", "\xad", "\xe9", "\xff", "\u0100",
              "\u0301", "\u03a9", "\u0416", "\u2028", "\u2029", "\u200b", "\u3000", "\u4e2d",
              "\ud7ff", "\ue000", "\ufeff", "\uffff", "\U0001f35c", "\U000e0001", "\U0010ffff",
              "\u0378", "?"]


def random_text(rng):
    length = rng.choice((0, 1, 2, 3, 5, 8, 20, 63, 64, 65, 127, 128, 129, 200, 700))
    kind = rng.random()
    if kind < 0.3:  # ASCII only: no position table
        return "".join(rng.choice("abc xyz'\"\\") for _ in range(length))
    if kind < 0.6:  # mostly ASCII
        return "".join(rng.choice(CHARACTERS) if rng.random() < 0.1 else "a" for _ in range(length))
    return "".join(rng.choice(CHARACTERS) for _ in range(length))


def hexed(text):
    return text.encode().hex() or "-"


def list_script(rng, strings):
    """A line of list operations and the answer a Python list gives."""
    words, answers = [], []
    start = items = []
    frozen = False
    for _ in range(rng.randrange(1, 25)):
        value = rng.choice(("", "a", "it's", "\xe9", "\n")) if strings else rng.randrange(-50, 50)
        written = hexed(value) if strings else str(value)
        index = rng.randrange(-len(items) - 2, len(items) + 2)
        op = rng.choice("+++++gsocfq")
        read = hexed if strings else str
        if op == "+":
            words.append("+" + written)
        elif op in "cfq":
            words.append(op)
        else:
            words.append(f"s{index}:{written}" if op == "s" else f"{op}{index}")
        trap = None  # the answers so far are printed before it
        if op in "+so" and frozen:
            trap = "trap at_site"
        elif op == "o" and not items:
            trap = "trap pop_empty"
        elif op in "gso" and not -len(items) <= index < len(items):
            kind = "pop_index" if op == "o" else "index"
            trap = f"trap {kind} {index}|{len(items)}"
        if trap:
            return words, " ".join(answers + [trap])
        if op == "+":
            items.append(value)
            answers.append("-")
        elif op == "g":
            answers.append(read(items[index]))
        elif op == "s":
            items[index] = value
            answers.append("-")
        elif op == "o":
            answers.append(read(items.pop(index)))
        elif op == "c":
            items, frozen = list(items), False
            answers.append("-")
        elif op == "f":
            if not frozen:
                items, frozen = list(items), True
            answers.append("-")
        else:
            answers.append(str(items == start))
    return words, " ".join(answers + [hexed(repr(items))])


def append_script(rng):
    """A line of `+=` operations on one string and the answer Python gives (test_rt.c
    `sappend`). `kept` is a second holder of the string, which must never change."""
    s = random_text(rng)[:70]
    words, answers = [hexed(s)], []
    kept = s
    for _ in range(rng.randrange(1, 30)):
        op = rng.choice("++++++2kdii")
        if op == "+":
            more = random_text(rng)[:rng.choice((1, 3, 20, 200))]
            words.append("+" + hexed(more))
            s += more
        elif op == "2" and len(s) < 2000:
            words.append("2")
            s += s
        elif op == "k":
            words.append("k")
            kept = s
        elif op == "d":
            words.append("d")
            kept = ""
        elif op == "i" and s:
            index = rng.choice((0, len(s) - 1, -1, -len(s), rng.randrange(len(s))))
            words.append(f"i{index}")
            answers.append(hexed(s[index]))
    return words, " ".join(answers + [hexed(s), hexed(kept), str(len(s))])


class CRuntimeTests(unittest.TestCase):
    """runtime/ramen_rt.h, through runtime/test_rt.c."""

    @classmethod
    def setUpClass(cls):
        if ctools.find_zig() is None:
            raise unittest.SkipTest("zig is not installed (winget install -e --id zig.zig)")
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder.name
        cls.programs = {}
        for target, name in (("linux", "test_rt"), ("windows", "test_rt.exe")):
            ok, messages = ctools.compile_c(SOURCE, os.path.join(cls.folder, name),
                                            ctools.SANITIZE, target)
            cls.programs[target] = (ok, messages, os.path.join(cls.folder, name))

    def test_builds_without_warnings(self):
        for target, (ok, messages, _) in self.programs.items():
            with self.subTest(target=target):
                self.assertTrue(ok, messages)
                self.assertEqual(messages, "")

    def ask(self, lines):
        """Run every line through each build that can run here; give back {target: answers}."""
        text = ("\n".join(lines) + "\n").encode()
        answers = {}
        problem = ctools.wsl_problem()
        if problem is None:
            out, err, code = ctools.run_in_wsl(["./test_rt"], self.folder, text, timeout=600)
            self.assertEqual((err, code), (b"", 0))
            answers["linux"] = out.decode().split("\n")[:-1]
        exe = self.programs["windows"][2]
        if ctools.windows_can_run(exe):
            import subprocess
            done = subprocess.run([exe], input=text, capture_output=True, timeout=600)
            answers["windows"] = done.stdout.decode().replace("\r\n", "\n").split("\n")[:-1]
        if not answers:
            self.skipTest(f"no build can run here: {problem}; Windows blocks our .exe files")
        return answers

    def check(self, lines):
        wanted = [expected(line) for line in lines]
        for target, got in self.ask(lines).items():
            self.assertEqual(len(got), len(wanted), target)
            wrong = [(line, w, g) for line, w, g in zip(lines, wanted, got) if w != g]
            self.assertEqual(wrong[:10], [], f"{target}: {len(wrong)} of {len(lines)} differ")

    def test_checked_integers(self):
        rng = random.Random(4001)
        lines = []
        for a, b in int_pairs(rng, 5000):
            lines += [f"add {a} {b}", f"sub {a} {b}", f"mul {a} {b}", f"neg {a}",
                      f"floordiv {a} {b}", f"mod {a} {b}", f"i2f {a}"]
        self.check(lines)

    def test_true_division_of_ints(self):
        rng = random.Random(4002)
        lines = [f"truediv {a} {b}" for a, b in int_pairs(rng, 20000)]
        for _ in range(200000):
            a = rng.randrange(-2**63, 2**63)
            b = rng.choice((rng.randrange(1, 2**20), rng.randrange(1, 2**63)))
            lines.append(f"truediv {a} {b * rng.choice((1, -1))}")
        self.check(lines)

    def test_range_length(self):
        rng = random.Random(4003)
        lines = []
        for start in INT_EDGES[:12] + [INT_MIN, INT_MAX]:
            for stop in INT_EDGES[:12] + [INT_MIN, INT_MAX, 1000000, -1000000, 1000001, 2000000]:
                for step in (1, -1, 2, -2, 0, 3, INT_MAX, INT_MIN, 1000000):
                    lines.append(f"rangelen {start} {stop} {step}")
        for _ in range(5000):
            lines.append(f"rangelen {rng.randrange(-3000000, 3000000)} "
                         f"{rng.randrange(-3000000, 3000000)} {rng.randrange(-5, 6)}")
        self.check(lines)

    def test_float_division_floor_and_remainder(self):
        rng = random.Random(4004)
        values = float_values(rng, 300)
        lines = []
        for x in values:
            for y in values:
                lines += [f"divf {bits(x)} {bits(y)}", f"floordivf {bits(x)} {bits(y)}",
                          f"modf {bits(x)} {bits(y)}"]
        self.check(lines)

    def test_int_and_round_of_floats(self):
        rng = random.Random(4005)
        values = float_values(rng, 20000)
        values += [x + d for x in (0.5, 1.5, 2.5, -0.5, -1.5, -2.5) for d in (0.0, 1e-16)]
        lines = []
        for x in values:
            lines += [f"f2i {bits(x)}", f"round {bits(x)}"]
        self.check(lines)

    def compare(self, pairs, setup=()):
        """`pairs`: (line, the answer wanted). `setup`: lines with no answer, sent first."""
        lines = [line for line, _ in pairs]
        for target, got in self.ask([*setup, *lines]).items():
            self.assertEqual(len(got), len(pairs), target)
            wrong = [(line[:200], w[:200], g[:200]) for (line, w), g in zip(pairs, got) if w != g]
            self.assertEqual(wrong[:5], [], f"{target}: {len(wrong)} of {len(pairs)} differ")

    def unprintable(self):
        return [f"unprintable {first} {last}" for first, last in cbackend.unprintable_ranges()]

    def test_string_length_join_and_compare(self):
        rng = random.Random(5001)
        pairs = []
        texts = [random_text(rng) for _ in range(1500)]
        for a in texts:
            b = rng.choice((a, a + "a", a[:-1], rng.choice(texts)))
            pairs.append((f"slen {hexed(a)}", str(len(a))))
            pairs.append((f"scat {hexed(a)} {hexed(b)}", hexed(a + b)))
            sign = (a > b) - (a < b)
            pairs.append((f"scmp {hexed(a)} {hexed(b)}", f"{sign} {int(a == b)}"))
        self.compare(pairs)

    def test_string_indexing_counts_characters(self):
        rng = random.Random(5002)
        pairs = []
        for _ in range(600):
            s = random_text(rng)
            pairs.append((f"swalk {hexed(s)}", f"{hexed(s)} {hexed(s[::-1])}"))
            n = len(s)
            for i in (0, n - 1, n, -n, -n - 1, rng.randrange(-n - 3, n + 3), 64, -65):
                want = hexed(s[i]) if -n <= i < n else f"trap index {i}|{n}"
                pairs.append((f"sget {hexed(s)} {i}", want))
        long = "".join(rng.choice(CHARACTERS) for _ in range(20000))
        pairs.append((f"swalk {hexed(long)}", f"{hexed(long)} {hexed(long[::-1])}"))
        self.compare(pairs)

    def test_quoted_strings_are_python_repr(self):
        rng = random.Random(5003)
        pairs = []
        for _ in range(3000):
            s = random_text(rng)
            pairs.append((f"srepr {hexed(s)}", hexed(repr(s))))
        for s in ("'", '"', "'\"", "a'b", 'a"b', "\\'", ""):
            pairs.append((f"srepr {hexed(s)}", hexed(repr(s))))
        self.compare(pairs, self.unprintable())

    def test_repr_of_every_code_point(self):
        pairs = [(f"cprepr {n}", hexed(repr(chr(n)))) for n in range(0x110000)
                 if not 0xD800 <= n <= 0xDFFF]  # surrogates cannot be in a UTF-8 file
        self.compare(pairs, self.unprintable())

    def test_str_of_numbers(self):
        rng = random.Random(5004)
        pairs = [(f"tostr_i {a}", hexed(str(a))) for a in INT_EDGES]
        pairs += [(f"tostr_f {bits(x)}", hexed(repr(x))) for x in float_values(rng, 2000)]
        self.compare(pairs)

    def test_lists_of_ints_and_strings(self):
        rng = random.Random(5005)
        pairs = []
        for number in range(6000):
            words, want = list_script(rng, strings=number % 2 == 1)
            pairs.append((" ".join([("slist" if number % 2 else "ilist"), *words]), want))
        self.compare(pairs, self.unprintable())

    def test_appending_to_a_string(self):
        """`s += x` changes the string in place when nothing else holds it. A second holder
        must still see the old text, and every block must be freed at the end of each line."""
        rng = random.Random(6001)
        pairs = []
        for _ in range(3000):
            words, want = append_script(rng)
            pairs.append((" ".join(["sappend", *words]), want))
        self.compare(pairs)

    def test_float_printing_is_python_repr(self):
        values = repr_values(random.Random(4006), 1_000_000)
        self.check([f"repr {bits(x)}" for x in values])


if __name__ == "__main__":
    unittest.main()

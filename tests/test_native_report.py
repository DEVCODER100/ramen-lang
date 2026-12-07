"""Part 2e: `ramen check --native` (nativecheck.py, SPEC.md "Native subset v1").
One test for each rule: a function that is compilable and one that is not."""

import json
import os
import subprocess
import sys

from ramen import native_file
from tests.helpers import ROOT, ProgramHelpers


class NativeHelpers(ProgramHelpers):
    def analyse(self, source):
        reports, problems = native_file(self.write("main.rmn", source))
        self.assertEqual(problems, [], "the program has an error")
        return {report.name: report for report in reports}

    def ok(self, source, name="f"):
        report = self.analyse(source)[name]
        self.assertTrue(report.compilable, [r.message for r in report.reasons])

    def blocked(self, source, words, name="f", rule=None):
        report = self.analyse(source)[name]
        self.assertFalse(report.compilable, f"{name} should not be compilable")
        messages = [reason.message for reason in report.reasons]
        self.assertTrue(any(words in message for message in messages), messages)
        if rule:
            self.assertIn(rule, [reason.rule for reason in report.reasons])
        return report


class TypeTests(NativeHelpers):
    def test_simple_types(self):
        for kind in ("int", "float", "bool", "str", "list[int]", "list[list[str]]",
                     "Option[int]", "Result[int, str]", "Option[list[float]]",
                     "Result[list[int], str]"):
            self.ok(f"fn f(x: {kind}) -> {kind}:\n    return x\n")

    def test_none_return(self):
        self.ok("fn f() -> None:\n    print(1)\n")

    def test_dict_is_not_in_the_subset(self):
        self.blocked("fn f(d: dict[str, int]) -> int:\n    return len(d)\n", "dicts are not "
                     "supported", rule="dict")
        self.blocked("fn f() -> int:\n    let d: dict[str, int] = {}\n    return 1\n",
                     "dicts are not supported")
        self.blocked("fn f(x: list[dict[str, int]]) -> int:\n    return 1\n", "dicts")
        self.blocked("fn f() -> Option[dict[str, int]]:\n    return None\n", "dicts")

    def test_classes_and_objects_are_not_in_the_subset(self):
        cls = "class P:\n    let x = 1\n"
        self.blocked(cls + "fn f(p: P) -> int:\n    return 1\n", "classes and objects",
                     rule="object")
        self.blocked(cls + "fn f() -> P:\n    return P()\n", "classes and objects")
        self.blocked(cls + "fn f(p: P) -> int:\n    return p.x\n", "field `x`")
        self.blocked(cls + "fn f(p: P) -> None:\n    p.x = 2\n", "assigning to a field")

    def test_every_method_is_listed_and_not_compilable(self):
        reports = self.analyse("class P:\n    fn init(self, a: int):\n        self.a = a\n"
                               "    fn get(self) -> int:\n        return self.a\n")
        self.assertEqual(list(reports), ["P.init", "P.get"])
        for report in reports.values():
            self.assertFalse(report.compilable)
            self.assertIn("classes and objects", report.reasons[0].message)

    def test_a_function_that_is_not_annotated(self):
        self.blocked("fn f(x):\n    return 1\n", "parameter `x` has no type", rule="not-annotated")
        self.blocked("fn f(x: int):\n    return 1\n", "no `->` return type")
        self.ok("fn f() -> None:\n    pass\n")

    def test_not_annotated_still_reports_the_other_blockers(self):
        report = self.blocked('fn f(x):\n    return f"{x}"\n', "not annotated")
        self.assertIn("f-strings", " ".join(r.message for r in report.reasons))


class StatementTests(NativeHelpers):
    def test_the_statements_of_the_subset(self):
        self.ok("""fn f(xs: list[int], n: int) -> int:
    let mut total = 0
    let step: int = 2
    for x in xs:
        if x > 1 and n < 3:
            total += x
        elif x == 0:
            continue
        else:
            break
    for i in range(0, n):
        total = total + i * step
    let mut k = 0
    while k < 3:
        k += 1
        pass
    let mut ys: list[int] = [1, 2]
    ys.append(3)
    ys[0] = ys.pop()
    return total + ys[0] + len(ys)
""")

    def test_match_on_option_result_and_literals(self):
        self.ok("""fn f(o: Option[int], r: Result[int, str], n: int) -> int:
    let mut t = 0
    match o:
        case Some(v):
            t += v
        case None:
            t += 1
    match r:
        case Ok(v):
            t += v
        case Err(e):
            print(e)
    match n:
        case 1:
            t += 1
        case 2:
            t += 2
        case _:
            t += 3
    return t
""")

    def test_try_raise_assert(self):
        self.blocked("fn f() -> None:\n    try:\n        print(1)\n    except e:\n"
                     "        print(2)\n", "try/except/finally", rule="try")
        self.blocked('fn f() -> None:\n    raise "x"\n', "raise is not supported", rule="raise")
        self.blocked("fn f(n: int) -> None:\n    assert n > 0\n", "assert is not supported",
                     rule="assert")

    def test_for_over_other_things(self):
        self.blocked('fn f(s: str) -> None:\n    for c in s:\n        print(c)\n',
                     "`for` over a str", rule="for-over")
        self.blocked("fn f(xs: list[int]) -> None:\n    for i, x in enumerate(xs):\n"
                     "        print(i)\n", "two names", rule="for-pairs")

    def test_match_extras(self):
        self.blocked("fn f(n: int) -> None:\n    match n:\n        case 1 if n > 0:\n"
                     "            print(1)\n        case _:\n            print(2)\n",
                     "`match` case with `if`", rule="match-guard")
        self.blocked("fn f(n: int) -> None:\n    match n:\n        case 1 | 2:\n"
                     "            print(1)\n        case _:\n            print(2)\n",
                     "`|`", rule="match-pattern")
        self.blocked("class P:\n    let x = 1\nfn f(o: Option[int]) -> None:\n"
                     "    match o:\n        case P():\n            print(1)\n        case _:\n"
                     "            print(2)\n", "pattern `P(...)`")


class ExpressionTests(NativeHelpers):
    def test_the_expressions_of_the_subset(self):
        self.ok("""fn f(a: int, b: float, s: str, xs: list[int]) -> float:
    let c = a + 1 - 2 * 3 // 2 % 5
    let d = b / 2.0 + -b
    let e: bool = not (a < 3 or a >= 5) and s == "x"
    let t = s + "y"
    let ys: list[int] = [1, 2, 3]
    let z: list[int] = []
    return d + float(c) + float(xs[0]) + float(len(t)) + float(ys[1])
""")

    def test_mixed_int_float_comparison(self):
        """Python compares an int and a float exactly; the subset asks for float(...) first."""
        words = "mixed int/float comparison; convert with float(...) first"
        for op in ("<", "<=", ">", ">=", "==", "!="):
            self.blocked(f"fn f(a: int, b: float) -> bool:\n    return a {op} b\n", words,
                         rule="mixed-compare")
        self.blocked("fn f(x: list[int], y: list[float]) -> bool:\n    return x == y\n", words)
        self.blocked("fn f(x: Option[float]) -> bool:\n    return x == Some(1)\n", words)
        self.blocked("fn f(x: float) -> int:\n    match x:\n        case 1:\n            return 1\n"
                     "        case _:\n            return 0\n", words)
        self.blocked("fn f(x: Result[int, str]) -> int:\n    match x:\n        case Ok(2.0):\n"
                     "            return 1\n        case _:\n            return 0\n", words)
        self.ok("fn f(a: int, b: float) -> bool:\n    return float(a) < b and a + 1 == 2\n")
        self.ok("fn f(x: float) -> int:\n    match x:\n        case 1.0:\n            return 1\n"
                "        case _:\n            return 0\n")

    def test_round_with_digits_is_not_in_the_subset(self):
        self.blocked("fn f(x: float) -> float:\n    return round(x, 2)\n",
                     "round with digits is not supported yet", rule="round-digits")
        self.ok("fn f(x: float) -> int:\n    return round(x)\n")

    def test_the_builtins_of_the_subset(self):
        self.ok("""fn f(xs: list[int], x: float) -> None:
    print(abs(-3), min(1, 2), max(1, 2), round(x), str(3), int(x), float(3))
    print(len("abc"), xs.len())
    let o: Option[int] = Some(1)
    let r: Result[int, str] = Ok(1)
    let e: Result[int, str] = Err("bad")
""")

    def test_sum_is_not_in_the_subset(self):
        """Step 3c: the interpreter's sum is exact and checks for overflow only at the end."""
        self.blocked("fn f(xs: list[int]) -> int:\n    return sum(xs)\n",
                     "sum is not supported yet", rule="sum")

    def test_int_and_float_of_a_str_are_not_in_the_subset(self):
        """Step 3c: str2i / str2f are reserved for a later stage (parse_int comes later)."""
        self.blocked("fn f(s: str) -> int:\n    return int(s)\n",
                     "int() of a str is not supported yet", rule="str-convert")
        self.blocked("fn f(s: str) -> float:\n    return float(s)\n",
                     "float() of a str is not supported yet", rule="str-convert")
        self.ok("fn f(n: int, b: bool) -> float:\n    return float(n) + float(int(b))\n")

    def test_comprehension_fstring_slice_in(self):
        self.blocked("fn f(xs: list[int]) -> list[int]:\n    return [x for x in xs]\n",
                     "comprehensions", rule="comprehension")
        self.blocked('fn f(n: int) -> str:\n    return f"a{n}"\n', "f-strings",
                     rule="fstring")
        self.blocked("fn f(xs: list[int]) -> list[int]:\n    return xs[1:2]\n", "slices",
                     rule="slice")
        self.blocked("fn f(xs: list[int]) -> bool:\n    return 1 in xs\n", "`in`", rule="in")

    def test_list_and_string_operators(self):
        self.blocked("fn f(a: list[int]) -> list[int]:\n    return a + a\n", "on lists",
                     rule="list-operator")
        self.blocked('fn f(s: str) -> str:\n    return s * 2\n', "on a string",
                     rule="str-operator")

    def test_methods(self):
        self.blocked("fn f(xs: list[int]) -> None:\n    xs.sort()\n", "list method `sort`",
                     rule="list-method")
        self.blocked("fn f(s: str) -> str:\n    return s.upper()\n", "str method `upper`",
                     rule="str-method")
        self.blocked("fn f(o: Option[int]) -> int:\n    return o.unwrap_or(0)\n",
                     "Option method `unwrap_or`", rule="option-method")

    def test_other_builtins(self):
        self.blocked("fn f(xs: list[int]) -> list[int]:\n    return sorted(xs)\n", "`sorted`",
                     rule="builtin")
        self.blocked("fn f(s: str) -> Result[int, str]:\n    return parse_int(s)\n",
                     "`parse_int`")
        self.blocked("fn f() -> str:\n    return input()\n", "`input`")

    def test_file_level_variables(self):
        self.blocked("let LIMIT = 5\nfn f() -> int:\n    return LIMIT\n",
                     "file-level variable `LIMIT`", rule="global")


class ImportTests(NativeHelpers):
    def test_math_is_a_candidate_for_later(self):
        report = self.blocked("import math\nfn f(x: float) -> float:\n    return math.sqrt(x)\n",
                              "standard library, not yet supported", rule="stdlib-math")
        self.assertIn("good candidate", report.reasons[0].message)
        self.blocked("import math\nfn f() -> float:\n    return math.pi\n",
                     "standard library, not yet supported")
        self.blocked("from math import sqrt\nfn f(x: float) -> float:\n    return sqrt(x)\n",
                     "standard library, not yet supported")
        # a bare name from a from-import is the library, not a file-level variable
        # (annotated code cannot even use the bare name: the checker says its type is unknown)
        report = self.blocked("from math import pi\nfn f():\n    return pi\n",
                              "standard library, not yet supported: `math.pi`")
        self.assertNotIn("global", [reason.rule for reason in report.reasons])

    def test_other_standard_library_modules(self):
        self.blocked("import os\nfn f() -> None:\n    os.sleep(1)\n", "standard library "
                     "module `os`", rule="stdlib")
        self.blocked('import io\nfn f() -> None:\n    io.write_file("a", "b")\n',
                     "standard library module `io`")

    def test_python_imports(self):
        # annotated code cannot use Python values at all (a check error), so this is loose code
        self.blocked("pyimport statistics as st\nfn f():\n    print(st.mean([1, 2]))\n",
                     "Python", rule="python")
        self.blocked("import py math\nfn f():\n    print(math.factorial(3))\n", "Python")
        # a pyimport written inside the function
        report = self.blocked("fn f():\n    pyimport statistics as st\n    print(st.mean([1]))\n",
                              "Python imports")
        self.assertEqual({reason.rule for reason in report.reasons}, {"not-annotated", "python"})

    def test_a_function_from_another_file(self):
        self.write("other.rmn", "fn helper(n: int) -> int:\n    return n\n")
        self.blocked("import other\nfn f() -> int:\n    let n: int = other.helper(1)\n"
                     "    return n\n", "in another file", rule="other-file")


class CallTests(NativeHelpers):
    def test_calling_a_compilable_function(self):
        reports = self.analyse("fn a(n: int) -> int:\n    return n + 1\n"
                               "fn b(n: int) -> int:\n    return a(n) * 2\n")
        self.assertTrue(reports["a"].compilable and reports["b"].compilable)

    def test_calling_a_function_that_is_not_compilable(self):
        source = ("fn a(d: dict[str, int]) -> int:\n    return 1\n"
                  "fn b() -> int:\n    return a({})\n")
        report = self.blocked(source, "calls `a`, which is not compilable", name="b",
                              rule="calls")
        self.assertEqual(report.reasons[0].line, 4)

    def test_calling_a_function_that_is_not_annotated(self):
        self.blocked("fn a(n):\n    return n\nfn f() -> None:\n    a(1)\n",
                     "calls `a`, which is not compilable")

    def test_a_chain_of_calls(self):
        source = ("fn c(n: int) -> int:\n    return n\n"
                  "fn b(n: int) -> int:\n    return c(n)\n"
                  "fn a(n: int) -> int:\n    return b(n)\n")
        reports = self.analyse(source)
        self.assertTrue(all(report.compilable for report in reports.values()))
        bad = source.replace("fn c(n: int) -> int:\n    return n\n",
                             "fn c(n: int) -> int:\n    try:\n        return n\n"
                             "    except e:\n        return 0\n")
        reports = self.analyse(bad)
        self.assertFalse(reports["c"].compilable)
        self.assertEqual([r.message for r in reports["b"].reasons],
                         ["calls `c`, which is not compilable"])
        self.assertEqual([r.message for r in reports["a"].reasons],
                         ["calls `b`, which is not compilable"])

    def test_recursion_is_fine(self):
        self.ok("fn f(n: int) -> int:\n    if n < 2:\n        return n\n"
                "    return f(n - 1) + f(n - 2)\n")

    def test_a_recursive_function_with_a_blocker_is_not_compilable(self):
        report = self.blocked("fn f(n: int) -> int:\n    if n < 2:\n        return n\n"
                              '    print(f"{n}")\n    return f(n - 1)\n', "f-strings")
        self.assertNotIn("calls `f`", " ".join(r.message for r in report.reasons))

    def test_mutual_recursion_is_fine(self):
        reports = self.analyse(
            "fn even(n: int) -> bool:\n    if n == 0:\n        return True\n"
            "    return odd(n - 1)\n"
            "fn odd(n: int) -> bool:\n    if n == 0:\n        return False\n"
            "    return even(n - 1)\n")
        self.assertTrue(reports["even"].compilable and reports["odd"].compilable)

    def test_mutual_recursion_with_one_blocker_spoils_both(self):
        reports = self.analyse(
            "fn even(n: int) -> bool:\n    if n == 0:\n        return True\n"
            "    return odd(n - 1)\n"
            "fn odd(n: int) -> bool:\n    if n == 0:\n        return False\n"
            '    print(f"{n}")\n    return even(n - 1)\n'
            "fn user() -> bool:\n    return even(4)\n")
        self.assertFalse(reports["odd"].compilable)
        self.assertEqual([r.message for r in reports["even"].reasons],
                         ["calls `odd`, which is not compilable"])
        self.assertEqual([r.message for r in reports["user"].reasons],
                         ["calls `even`, which is not compilable"])

    def test_creating_an_object(self):
        self.blocked("class P:\n    let x = 1\nfn f() -> None:\n    let p = P()\n",
                     "creating an object", rule="object")


class OutputTests(NativeHelpers):
    SOURCE = ("fn good(n: int) -> int:\n    return n\n"
              "fn bad(n: int) -> str:\n    return f\"{n}\"\n"
              'print("this must not run")\n')

    def run_command(self, *arguments):
        path = self.write("main.rmn", self.SOURCE)
        return subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), *arguments, path],
                              capture_output=True, text=True, encoding="utf-8")

    def test_text_has_one_line_per_function(self):
        result = self.run_command("check", "--native")
        self.assertEqual(result.returncode, 0)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "\u2713 good")
        self.assertTrue(lines[1].startswith("\u2717 bad: f-strings are not supported yet"))
        self.assertIn("(line 4)", lines[1])
        self.assertEqual(lines[2], "1 of 2 functions can be compiled")

    def test_the_program_is_never_run(self):
        result = self.run_command("check", "--native")
        self.assertNotIn("this must not run", result.stdout + result.stderr)

    def test_json_shape(self):
        result = self.run_command("check", "--native", "--json")
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertEqual(data[0], {"function": "good", "compilable": True, "reasons": []})
        self.assertEqual(data[1]["function"], "bad")
        self.assertFalse(data[1]["compilable"])
        reason = data[1]["reasons"][0]
        self.assertEqual(sorted(reason), ["column", "line", "message"])
        self.assertEqual((reason["line"], reason["column"]), (4, 12))

    def test_a_file_with_a_type_error_has_no_report(self):
        path = self.write("main.rmn", 'let x: int = "a"\n')
        result = subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), "check",
                                 "--native", path], capture_output=True, text=True,
                                encoding="utf-8")
        self.assertEqual(result.returncode, 1)
        self.assertIn("TypeError", result.stderr)
        result = subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), "check",
                                 "--native", path, "--json"], capture_output=True, text=True,
                                encoding="utf-8")
        self.assertFalse(json.loads(result.stdout)["ok"])

    def test_plain_check_still_prints_ok(self):
        result = self.run_command("check")
        self.assertEqual(result.stdout.strip(), "OK")

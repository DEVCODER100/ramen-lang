"""Tests for lessons 16 to 25. Every program runs on the tree walker AND the VM."""

import contextlib
import http.server
import importlib.util
import io
import os
import socket
import threading
import time
import unittest
import urllib.request
from unittest import mock

from ramen import run_file

from tests.helpers import ROOT, ProgramHelpers


class LessonTests(ProgramHelpers):
    """Helpers: prints(), fails(), run_both(), write() (see helpers.py)."""

    def test_expected_outputs(self):
        """Each tests/expected/NAME.txt is the exact output of examples/NAME.rmn."""
        folder = os.path.join(ROOT, "tests", "expected")
        for name in sorted(os.listdir(folder)):
            with self.subTest(name):
                with open(os.path.join(folder, name), encoding="utf-8") as file:
                    expected = file.read().split("\n")[:-1]
                path = os.path.join(ROOT, "examples", name[:-4] + ".rmn")
                output, problem = self.run_both(path)
                self.assertIsNone(problem)
                self.assertEqual(output, expected)

    # ----- Lesson 16: lists, dicts, strings -----

    def test_negative_index_and_slices(self):
        self.prints('let a = [1, 2, 3, 4]\nprint(a[-1])\nprint(a[1:])\nprint(a[:-1])'
                    '\nprint("hello"[1:3])', "4", "[2, 3, 4]", "[1, 2, 3]", "el")

    def test_index_errors(self):
        self.fails("let a = [1]\nprint(a[-2])", "RuntimeError", 2, "out of range")
        self.fails('let d = {"a": 1}\nprint(d["b"])', "RuntimeError", 2, "not in the dict")

    def test_let_list_cannot_change_but_let_mut_can(self):
        self.fails("let a = [1]\na.append(2)", "RuntimeError", 2, "cannot change")
        self.fails('let d = {"a": 1}\nd["b"] = 2', "RuntimeError", 2, "cannot change")
        self.prints("let mut a = [1]\na.append(2)\na[0] = 5\nprint(a)", "[5, 2]")

    def test_numbers(self):
        self.prints("print(7 / 2)\nprint(7 // 2)\nprint(-7 % 3)\nprint(2 * 0.5)"
                    "\nprint(1 == 1.0)\nprint(3 - 5)", "3.5", "3", "2", "1.0", "True", "-2")

    def test_divide_by_zero(self):
        self.fails("print(1 / 0)", "RuntimeError", 1, "division by zero")

    def test_string_methods(self):
        self.prints('print("a,b".split(","))\nprint(" x ".strip())\nprint("abc".find("c"))'
                    '\nprint("Hi".upper() + "Hi".lower())',
                    "['a', 'b']", "x", "2", "HIhi")

    def test_fstring_expressions_and_braces(self):
        self.prints('let x = 3\nprint(f"{x}{{literal}}{x * 2}")\nprint(f"{[1, 2][0]}")',
                    "3{literal}6", "1")

    def test_wrong_method_is_a_type_error(self):
        self.fails('print("a".nope())', "TypeError", 1, "no method")

    def test_comments(self):
        self.prints("# nothing\nprint(1) # one\nprint('#')", "1", "#")

    # ----- Lesson 17: loops -----

    def test_range_step_and_negative_step(self):
        self.prints("print(range(0, 10, 4))\nprint(range(5, 0, -2))\nprint(range(3))",
                    "[0, 4, 8]", "[5, 3, 1]", "[0, 1, 2]")
        self.fails("print(range(1, 5, 0))", "RuntimeError", 1, "step cannot be 0")

    def test_break_and_continue_in_both_loops(self):
        self.prints("""let mut found = 0
for i in range(10):
    for j in range(10):
        if j > i:
            break
        if j % 2 == 1:
            continue
        found += 1
print(found)
let mut k = 0
while k < 100:
    k += 1
    if k == 3:
        break
print(k)""", "30", "3")

    def test_break_outside_loop_is_refused(self):
        self.fails("break", "SyntaxError", 1, "only works inside a loop")
        self.fails("fn f():\n    break", "SyntaxError", 2, "only works inside a loop")

    def test_comprehension_does_not_leak_its_variable(self):
        self.fails("print([x for x in [1]])\nprint(x)", "RuntimeError", 2, "does not exist")

    def test_dict_unpacking_loop(self):
        self.prints('for k, v in {"a": 1}.items():\n    print(k, v)', "a 1")

    # ----- Lesson 18: classes -----

    def test_class_basics(self):
        self.prints("""class P:
    fn init(self, x):
        self.x = x
    fn double(self):
        return self.x * 2
let mut p = P(4)
p.x = 5
print(p.double())""", "10")

    def test_class_errors(self):
        self.fails("class P:\n    fn init(self, x):\n        self.x = x\nlet p = P(1, 2)",
                   "TypeError", 4, "needs 1 argument")
        self.fails("class P:\n    fn init(self, x):\n        self.x = x\n"
                   "let p = P(1)\np.x = 2", "RuntimeError", 5, "cannot change")
        self.fails("class P:\n    fn go(self):\n        pass\nlet p = P()\np.nope()",
                   "TypeError", 5, "no method")
        self.fails("class P:\n    fn go(x):\n        pass", "TypeError", 2, "'self'")
        self.fails('class P:\n    let n: int = 0\nlet mut p = P()\np.n = "a"',
                   "TypeError", 4, "field 'n'")

    def test_inheritance_and_class_annotations(self):
        self.prints("""class A:
    fn who(self) -> str:
        return "A"
    fn hello(self) -> str:
        return "hello from " + self.who()
class B(A):
    fn who(self) -> str:
        return "B"
fn greet(a: A) -> str:
    return a.hello()
print(greet(B()))
print(greet(A()))""", "hello from B", "hello from A")

    # ----- Lesson 19: modules -----

    def test_from_import_and_module_cache(self):
        self.write("m.rmn", 'print("loading")\nfn f():\n    return 1\nlet v = 7')
        self.prints("import m\nimport m\nfrom m import f, v\nprint(f() + v + m.v)",
                    "loading", "15")

    def test_lib_folder_is_searched(self):
        os.mkdir(os.path.join(self.folder, "lib"))
        self.write(os.path.join("lib", "tool.rmn"), "fn t():\n    return 5")
        self.prints("import tool\nprint(tool.t())", "5")

    def test_current_folder_wins_over_lib(self):
        os.mkdir(os.path.join(self.folder, "lib"))
        self.write(os.path.join("lib", "tool.rmn"), "let w = 'lib'")
        self.write("tool.rmn", "let w = 'here'")
        self.prints("import tool\nprint(tool.w)", "here")

    def test_circular_import_is_found(self):
        self.write("a.rmn", "import b\nlet x = 1")
        self.write("b.rmn", "import a\nlet y = 2")
        self.fails("import a", "RuntimeError", 1, "in a circle")

    def test_missing_module(self):
        self.fails("import nothing_here", "RuntimeError", 1, "cannot find or read")
        self.write("m.rmn", "let a = 1")
        self.fails("from m import b", "RuntimeError", 1, "has no value")

    # ----- Lesson 20: errors -----

    def test_try_except_finally(self):
        self.prints("""try:
    raise "boom"
except e:
    print(e.message, e.line)
finally:
    print("done")""", "boom 2", "done")

    def test_uncaught_error_reports_a_stack_trace(self):
        self.write("helper.rmn", "fn boom(x):\n    return [1][x]")
        path = self.write("main.rmn", "import helper\nfn a(x):\n    return helper.boom(x)\n"
                          "print(a(4))")
        _, problem = self.run_both(path)
        self.assertEqual(problem["line"], 2)
        self.assertEqual(problem["function"], "boom")
        self.assertTrue(problem["file"].endswith("helper.rmn"))
        self.assertEqual([(f["line"], f["function"]) for f in problem["trace"]],
                         [(4, "<program>"), (3, "a")])

    def test_raise_value_and_error_class(self):
        self.prints('try:\n    raise 42\nexcept e:\n    print(e.message)\n'
                    'let e2 = Error("custom")\nprint(e2.message)', "42", "custom")

    def test_finally_runs_when_error_is_not_caught(self):
        path = self.write("main.rmn", 'try:\n    raise "x"\nfinally:\n    print("cleanup")')
        output, problem = self.run_both(path)
        self.assertEqual(output, ["cleanup"])
        self.assertIn("x", problem["message"])

    # ----- Lesson 21: standard library -----

    def test_math_and_errors(self):
        self.prints("import math\nprint(math.sqrt(9))\nprint(math.floor(2.5))", "3.0", "2")
        self.fails("import math\nprint(math.sqrt(-1))", "RuntimeError", 2, "domain error")
        self.fails('import math\nprint(math.sqrt("a"))', "RuntimeError", 2, "must be a number")

    def test_files(self):
        path = os.path.join(self.folder, "data.txt").replace("\\", "/")
        self.prints(f'import io\nio.write_file("{path}", "hi")\nio.append_file("{path}", "!")'
                    f'\nprint(io.read_file("{path}"))', "hi!")
        self.fails(f'import io\nprint(io.read_file("{path}x"))', "RuntimeError", 2, "failed")

    def test_io_failure_can_be_caught(self):
        self.prints('import io\ntry:\n    io.read_file("/no/such/file")\nexcept e:\n'
                    '    print("caught")', "caught")

    def test_json_round_trip(self):
        self.prints('import json\nlet v = json.parse("{\\"a\\": [1, null, 2.5]}")\nprint(v)\n'
                    'print(json.stringify([1, "x", None, True]))', "{'a': [1, None, 2.5]}",
                    '[1, "x", null, true]')
        self.fails('import json\nprint(json.parse("{bad"))', "RuntimeError", 2, "invalid JSON")

    def test_random_is_repeatable_with_a_seed(self):
        self.prints("import random\nrandom.seed(3)\nlet a = random.randint(1, 1000)\n"
                    "random.seed(3)\nprint(a == random.randint(1, 1000))", "True")

    def test_args_and_exit(self):
        path = self.write("main.rmn", 'import os\nprint(os.args())\nos.exit(3)\nprint("no")')
        for mode in ("tree", "vm"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                problem = run_file(path, "run", mode, ["a", "b"])
            self.assertEqual(out.getvalue(), "['a', 'b']\n")
            self.assertEqual((problem["type"], problem["code"]), ("Exit", 3))

    def test_input(self):
        path = self.write("main.rmn", 'let name = input("name? ")\nprint(f"hi {name}")')
        for mode in ("tree", "vm"):
            out = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO("Ann\n")), \
                    contextlib.redirect_stdout(out):
                self.assertIsNone(run_file(path, "run", mode))
            self.assertEqual(out.getvalue(), "name? hi Ann\n")

    def test_http_get(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"ok": true}' if self.path == "/data" else b"nope"
                self.send_response(200 if self.path == "/data" else 404)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        self.prints(f'import http\nlet r = http.get("{base}/data")\n'
                    f'print(r["status"], r["text"])\nprint(http.get("{base}/x")["status"])\n'
                    f'print(http.get_json("{base}/data")["ok"])',
                    '200 {"ok": true}', "404", "True")
        self.fails('import http\nhttp.get("http://127.0.0.1:1/")', "RuntimeError", 2,
                   "could not reach")

    def test_http_server(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        path = self.write("server.rmn",
                          f'import http\nhttp.serve({port}, {{"/": "hello"}}, 1)')
        thread = threading.Thread(target=run_file, args=(path, "run", "vm"), daemon=True)
        thread.start()
        text = None
        for _ in range(50):
            try:
                text = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read()
                break
            except OSError:
                time.sleep(0.1)
        thread.join(5)
        self.assertEqual(text, b"hello")

    # ----- Lesson 22: Python FFI -----

    def test_pyimport_converts_values(self):
        self.prints('pyimport json\nlet text = json.dumps({"a": [1, 2.5, None, True]})\n'
                    'print(text)\nprint(json.loads(text)["a"])',
                    '{"a": [1, 2.5, null, true]}', "[1, 2.5, None, True]")

    def test_pyimport_missing_module_is_a_normal_error(self):
        self.fails("pyimport no_such_module_xyz", "RuntimeError", 1, "not installed")
        self.prints('try:\n    pyimport no_such_module_xyz\nexcept e:\n    print("caught")',
                    "caught")

    def test_python_errors_become_ramen_errors(self):
        self.prints('pyimport math\ntry:\n    math.sqrt(-1)\nexcept e:\n'
                    '    print("caught", e.message[:20])', "caught Python error in sqrt")
        self.fails("pyimport math\nmath.nothing(1)", "RuntimeError", 2, "no function")

    def test_pyobject_methods_and_attributes(self):
        self.prints("pyimport fractions\nlet f = fractions.Fraction(3, 4)\n"
                    "print(f.numerator, f.denominator)\nprint(f.limit_denominator(2))",
                    "3 4", "1")

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is not installed")
    def test_numpy(self):
        self.prints("pyimport numpy as np\nlet a = np.array([1, 2, 3])\n"
                    "print(np.mean(a))\nprint(a.tolist())\nprint(len(a))", "2.0", "[1, 2, 3]", "3")

    @unittest.skipUnless(importlib.util.find_spec("requests"), "requests is not installed")
    def test_requests_against_a_local_server(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"answer": 42}')

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        self.prints(f'pyimport requests\nlet r = requests.get("{url}")\n'
                    'print(r.status_code)\nprint(r.json()["answer"])', "200", "42")

    # ----- Lesson 23: types, Option, Result, match -----

    def test_type_errors_are_found_before_running(self):
        for source, line, words in [
            ('print("start")\nlet x: int = "a"', 2, "declared int"),
            ("fn f(a: int) -> int:\n    return a\nprint(f(2.5))", 3, "needs 'a' to be int"),
            ("fn f() -> str:\n    return 1", 2, "must return str"),
            ("let mut n = 1\nn = 2.5", 2, "cannot be given float"),
            ("let x: Nope = 1", 1, "unknown type"),
            ('print(1 + "a")', 1, "cannot use '+'"),
            ('print("a" - "b")', 1, "cannot use '-'"),
            ("let d = {}\nprint(d + 1)", 2, "cannot use '+'"),
            ("fn f() -> int:\n    print(1)", 1, "can end without 'return'"),
            ("let x: float = 5", 1, "declared float"),
        ]:
            with self.subTest(source):
                path = self.write("main.rmn", source)
                _, problem = self.run_both(path)
                self.assertEqual((problem["type"], problem["line"]), ("TypeError", line))
                self.assertIn(words, problem["message"])
                output, _ = self.run_both(path)
                self.assertEqual(output, [])  # nothing ran

    def test_let_is_fixed_and_let_mut_changes(self):
        self.fails("let x = 1\nx = 2", "RuntimeError", 2, "cannot change")
        self.fails("fn f(a):\n    a = 1\nf(2)", "RuntimeError", 2, "cannot change")
        self.fails("for i in [1]:\n    i = 2", "RuntimeError", 2, "cannot change")
        self.prints("let mut x = 1\nx = 2\nx += 3\nprint(x)", "5")

    def test_runtime_type_checks_when_types_are_unknown(self):
        self.fails("fn f(a: int):\n    return a\nlet v = [1, \"a\"][0]\nprint(f(v + 0.5))",
                   "RuntimeError", 4, "must be int")

    def test_option_and_result_values(self):
        self.prints("print(Some(1))\nprint(None)\nprint(Ok(2))\nprint(Err('e'))\n"
                    "print(Some(1) == Some(1), Some(1) == Some(2), None == None)",
                    "Some(1)", "None", "Ok(2)", "Err('e')", "True False True")
        self.prints("print(Some(3).unwrap())\nprint(None.unwrap_or(9))\nprint(Ok(1).is_ok())",
                    "3", "9", "True")
        self.fails("print(None.unwrap())", "RuntimeError", 1, "unwrap on None")

    def test_match_must_cover_option_and_result(self):
        self.fails("match Some(1):\n    case Some(x):\n        print(x)", "TypeError", 1,
                   "must handle Some and None")
        self.fails("match Ok(1):\n    case Ok(x):\n        print(x)", "TypeError", 1,
                   "must handle Ok and Err")
        self.fails("match Some(1):\n    case Ok(x):\n        print(x)\n    case _:\n        pass",
                   "TypeError", 2, "cannot match")

    def test_match_with_no_matching_case_is_an_error(self):
        self.fails("match 5:\n    case 1:\n        print(1)", "RuntimeError", 1,
                   "no case matches")

    def test_function_that_returns_in_every_case_needs_no_final_return(self):
        self.prints("fn f(o: Option[int]) -> int:\n    match o:\n        case Some(x):\n"
                    "            return x\n        case None:\n            return 0\n"
                    "print(f(Some(4)), f(None))", "4 0")

    def test_match_binds_and_guards(self):
        self.prints('''fn kind(v):
    match v:
        case [first, _]:
            return f"two items starting with {first}"
        case n if n < 0:
            return "negative"
        case 0 | 1:
            return "bit"
        case _:
            return "other"
print(kind([5, 6]))
print(kind(-3))
print(kind(1))
print(kind(7))''', "two items starting with 5", "negative", "bit", "other")

    def test_class_values_in_match(self):
        self.prints('''class Circle:
    fn init(self, r):
        self.r = r
class Square:
    fn init(self, s):
        self.s = s
for shape in [Circle(2), Square(3)]:
    match shape:
        case Circle(r):
            print("circle", r)
        case Square(s):
            print("square", s)''', "circle 2", "square 3")


if __name__ == "__main__":
    unittest.main()

"""Typed containers: list[int], dict[str, int], Option[int], Result[int, str].

Part 2b of Step 2. Programs run on BOTH engines (they must agree)."""

from lexer import lex
from parser import parse
from tests.helpers import ProgramHelpers


def let_types(source):
    """The written type of every 'let' in the program."""
    return [s[3] for s in parse(lex(source))[1:] if s[0].startswith("let")]


class ParsingTypes(ProgramHelpers):
    def test_type_arguments_are_kept(self):
        self.assertEqual(let_types(
            "let a: list[int] = []\nlet b: dict[str, int] = {}\nlet c: Option[int] = None\n"
            "let d: Result[int, str] = Ok(1)\nlet e: list = []"),
            ["list[int]", "dict[str, int]", "Option[int]", "Result[int, str]", "list"])

    def test_types_can_be_nested(self):
        self.assertEqual(let_types(
            "let a: list[list[int]] = []\nlet b: dict[str, list[Option[int]]] = {}"),
            ["list[list[int]]", "dict[str, list[Option[int]]]"])

    def test_class_names_inside_types(self):
        self.assertEqual(let_types("let a: list[Point] = []"), ["list[Point]"])
        self.assertEqual(let_types("let a: list[shapes.Point] = []"), ["list[Point]"])

    def test_parameters_and_return_types(self):
        tree = parse(lex("fn f(a: list[int], b: dict[str, int]) -> Option[list[int]]:\n"
                         "    return None"))
        self.assertEqual(tree[1][4], "Option[list[int]]")
        self.assertEqual([p[1] for p in tree[1][1][1:]], ["list[int]", "dict[str, int]"])

    def test_syntax_errors(self):
        for source, words in [
            ("let a: list[] = []", "list[] is empty"),
            ("let a: dict[int] = {}", "dict needs 2 type argument(s), but got 1"),
            ("let a: list[int, str] = []", "list needs 1 type argument(s), but got 2"),
            ("let a: Option[] = None", "Option[] is empty"),
            ("let a: Result[int] = None", "Result needs 2 type argument(s)"),
            ("let a: int[str] = 1", "'int' does not take type arguments"),
            ("let a: Point[int] = 1", "'Point' does not take type arguments"),
            ("let a: list[int = []", "expected ']'"),
        ]:
            self.fails(source, "SyntaxError", 1, words)

    def test_run_time_still_checks_only_the_first_word(self):
        self.prints("let a: list[int] = [1, 2]\nprint(a)\n"
                    "fn f(x: dict[str, int]) -> list[int]:\n    return [len(x)]\n"
                    "print(f({'a': 1}))", "[1, 2]", "[1]")
        self.fails("let a: list[int] = 5", "TypeError", 1, "is declared")


class TypeArgumentsAreUnderstood(ProgramHelpers):
    """The checker keeps every old rule for a typed container (the first word)
    and also reads what is inside."""

    def test_old_rules_still_work_on_typed_containers(self):
        for source, line, words in [
            ("let x: list[int] = \"abc\"", 1, "declared list[int], but the value is str"),
            ("fn f(xs: list[int]):\n    xs.foo()", 2, "has no method 'foo'"),
            ("fn f(xs: list[int]):\n    xs.append(1, 2)", 2, "needs 1 argument"),
            ("fn f(xs: list[int]):\n    let y = xs.append(1)", 2, "'append' is a statement"),
            ("fn f(xs: list[int]):\n    return xs.x", 2, "has no field"),
            ("fn f(xs: list[int]):\n    return xs + 1", 2, "cannot use '+' between list[int]"),
            ("fn f(xs: list[int]):\n    return xs[\"a\"]", 2, "index must be an int"),
            ("fn f(n: Option[int]):\n    match n:\n        case Some(x):\n            print(x)",
             2, "must handle Some and None"),
            ("fn f(r: Result[int, str]):\n    match r:\n        case Ok(x):\n            print(x)",
             2, "must handle Ok and Err"),
            ("fn f(n: Option[int]):\n    match n:\n        case Ok(x):\n            print(x)\n"
             "        case _:\n            pass", 3, "cannot match an Option"),
        ]:
            self.fails(source, "TypeError", line, words)

    def test_unknown_names_inside_a_type(self):
        self.fails("let a: list[Nope] = []", "TypeError", 1, "unknown type 'Nope'")
        self.fails("fn f(a: dict[str, Nope]):\n    pass", "TypeError", 1, "unknown type 'Nope'")
        self.fails("fn f() -> Option[list[Nope]]:\n    return None", "TypeError", 1,
                   "unknown type 'Nope'")

    def test_class_names_inside_a_type(self):
        self.prints("class P:\n    let x = 1\nlet a: list[P] = []\nprint(len(a))", "0")

    def test_a_dict_key_must_be_a_key_type(self):
        self.fails("let a: dict[list, int] = {}", "TypeError", 1, "a dict key must be")
        self.fails("fn f(a: dict[Option[int], int]):\n    pass", "TypeError", 1, "a dict key")
        self.prints("let a: dict[int, list[int]] = {}\nprint(a)", "{}")

    def test_compatible_means_the_same_contents_or_unknown_contents(self):
        # plain list fits list[int] both ways
        self.prints("fn f(xs: list[int]) -> list[int]:\n    return xs\nlet a: list = [1]\n"
                    "let b: list = f(a)\nprint(b)", "[1]")
        # Option fits Option[int]; None has no contents
        self.prints("let a: Option[int] = None\nprint(a)", "None")
        self.fails("fn f(xs: list[int]):\n    pass\nlet a: list[str] = []\nf(a)",
                   "TypeError", 4, "needs 'xs' to be list[int], but got list[str]")
        self.fails("fn f(a: Option[int]) -> Option[str]:\n    return a", "TypeError", 2,
                   "must return Option[str], not Option[int]")

    def test_a_list_of_dogs_is_not_a_list_of_animals(self):
        classes = "class A:\n    let n = 1\nclass D(A):\n    let m = 2\n"
        self.fails(classes + "fn f(xs: list[A]):\n    pass\nlet d: list[D] = []\nf(d)",
                   "TypeError", 8, "needs 'xs' to be list[A], but got list[D]")
        # read-only wrappers are fine
        self.prints(classes + "fn f(x: Option[A]):\n    print(1)\nlet d: Option[D] = None\nf(d)",
                    "1")


class ElementTypes(ProgramHelpers):
    """The checker knows what is inside a list or dict."""

    def wrong(self, setup, expression, wanted, got, line=None):
        """'let _: wanted = expression' must be refused: the expression is 'got'."""
        source = f"{setup}\nlet z: {wanted} = {expression}"
        line = line or len(source.split("\n"))
        self.fails(source, "TypeError", line, f"but the value is {got}")

    def test_indexing_and_looping_give_the_element_type(self):
        self.wrong("let xs: list[int] = [1, 2]", "xs[0]", "str", "int")
        self.wrong("let xs: list[list[str]] = [[\"a\"]]", "xs[0]", "int", "list[str]")
        self.wrong("let xs: list[list[str]] = [[\"a\"]]", "xs[0][0]", "int", "str")
        self.wrong("let d: dict[str, float] = {\"a\": 1.5}", "d[\"a\"]", "int", "float")
        self.fails("fn f(xs: list[int]):\n    for x in xs:\n        let s: str = x",
                   "TypeError", 3, "declared str, but the value is int")
        self.fails("fn f(d: dict[str, int]):\n    for k in d:\n        let s: int = k",
                   "TypeError", 3, "declared int, but the value is str")
        self.fails("fn f(xs: list[int]):\n    let s: str = xs[1:][0]", "TypeError", 2,
                   "but the value is int")

    def test_literals_get_their_type(self):
        self.wrong("", "{\"a\": [1.5]}", "int", "dict[str, list[float]]")
        self.wrong("let a = [1, 2]", "a", "list[str]", "list[int]")
        self.wrong("let a = [[1], [2]]", "a", "list[int]", "list[list[int]]")
        self.wrong("let a = {\"a\": 1}", "a", "dict[str, str]", "dict[str, int]")
        self.wrong("let a = {\"a\": 1, \"b\": \"x\"}", "a", "int", "dict[str, any]")
        self.wrong("let a = {1: 1, \"b\": 2}", "a", "int", "dict[any, int]")
        self.wrong("", "[x * 2 for x in range(3)]", "list[str]", "list[int]")
        self.wrong("", "range(3)", "list[str]", "list[int]")

    def test_mixed_and_empty_lists_have_unknown_contents(self):
        self.prints("let a: list[int] = []\nlet b: list = [1, \"a\", 2.5]\n"
                    "let c = [1, \"a\"]\nlet d: list[str] = []\nprint(a, b, c, d)",
                    "[] [1, 'a', 2.5] [1, 'a'] []")
        # unknown contents pass the checker, but a typed let looks inside at run time (Part 2d)
        self.fails("let b = [1, \"a\"]\nlet c: list[int] = b\nprint(c)", "RuntimeError", 2,
                   "item 1 is str")

    def test_wrong_items_in_a_declared_literal(self):
        self.fails("let xs: list[int] = [\"a\"]", "TypeError", 1,
                   "'xs' is declared list[int], but item 1 is str")
        self.fails("let xs: list[int] = [1, \"a\"]", "TypeError", 1,
                   "'xs' is declared list[int], but item 2 is str")
        self.fails("let xs: list[str] = [1, 2]", "TypeError", 1, "but item 1 is int")
        self.fails("let xs: list[list[int]] = [[1], [\"a\"]]", "TypeError", 1,
                   "item 1 is str")
        self.fails("let d: dict[str, int] = {\"a\": 1, \"b\": \"x\"}", "TypeError", 1,
                   "the value of pair 2 is str")
        self.fails("let d: dict[str, int] = {1: 1}", "TypeError", 1, "the key of pair 1 is int")
        self.prints("let xs: list[list[int]] = [[1], []]\nlet d: dict[str, list[int]] = "
                    "{\"a\": []}\nprint(xs, d)", "[[1], []] {'a': []}")

    def test_a_literal_may_hold_subclasses(self):
        self.prints("class A:\n    let n = 1\nclass D(A):\n    let m = 2\n"
                    "let xs: list[A] = [D(), A()]\nprint(len(xs))", "2")

    def test_assigning_and_returning_wrong_contents(self):
        self.fails("fn f() -> list[int]:\n    let a: list[str] = []\n    return a",
                   "TypeError", 3, "must return list[int], not list[str]")
        self.fails("fn f() -> list[int]:\n    return [\"a\"]", "TypeError", 2,
                   "must return list[int]")
        self.fails("let mut a: list[int] = []\nlet b: list[str] = []\na = b", "TypeError", 3,
                   "'a' is list[int], so it cannot be given list[str]")
        self.fails("fn f(xs: list[int]):\n    xs[0] = \"a\"", "TypeError", 2,
                   "holds int")
        self.fails("fn f(d: dict[str, int]):\n    d[\"a\"] = \"b\"", "TypeError", 2,
                   "holds int values")
        self.fails("fn f(d: dict[str, int]):\n    d[1] = 2", "TypeError", 2, "needs str keys")
        self.prints("fn f(d: dict[str, int]):\n    return d.get(1)\nprint(f({\"a\": 1}))", "None")

    def test_option_and_result_contents(self):
        self.fails("fn f() -> Option[int]:\n    return Some(\"a\")", "TypeError", 2,
                   "must return Option[int], not Option[str]")
        self.fails("fn f() -> Result[int, str]:\n    return Err(5)", "TypeError", 2,
                   "not Result[any, int]")
        self.prints("fn f(x: int) -> Result[int, str]:\n    if x > 0:\n        return Ok(x)\n"
                    "    return Err(\"no\")\nprint(f(1), f(0))", "Ok(1) Err('no')")
        self.wrong("", "parse_int(\"1\")", "Result[int, int]", "Result[int, str]")
        self.wrong("", "parse_float(\"1\")", "Result[int, str]", "Result[float, str]")
        self.wrong("", "Some(1)", "Option[str]", "Option[int]")

    def test_match_gives_the_inside_type(self):
        self.fails("fn f(o: Option[int]):\n    match o:\n        case Some(x):\n"
                   "            let s: str = x\n        case None:\n            pass",
                   "TypeError", 4, "declared str, but the value is int")
        self.fails("fn f(r: Result[int, str]):\n    match r:\n        case Ok(x):\n"
                   "            pass\n        case Err(e):\n            let n: int = e",
                   "TypeError", 6, "but the value is str")

    def test_adding_lists(self):
        self.prints("let a: list[int] = [1]\nlet b: list[int] = [2]\nlet c: list[int] = a + b\n"
                    "print(c)", "[1, 2]")
        # different contents, or unknown contents: it runs, so it is not an error
        self.prints("print([1] + [\"a\"])\nlet a = [1]\nlet b = [\"x\"]\nlet c: list = a + b\n"
                    "print(c)", "[1, 'a']", "[1, 'x']")
        self.wrong("let a: list[int] = [1]", "a + a", "list[str]", "list[int]")
        self.wrong("let a: list[int] = [1]", "a * 2", "list[str]", "list[int]")

    def test_mutable_lists_without_a_type_stay_loose(self):
        # a changeable list that was not annotated may hold anything later
        self.prints("let mut a = [1, 2]\na.append(\"x\")\na = [\"y\"]\nlet mut o = Some(1)\n"
                    "o = Some(\"s\")\nlet mut d = {\"a\": 1}\nd[\"b\"] = \"z\"\n"
                    "print(a, o, d)", "['y'] Some('s') {'a': 1, 'b': 'z'}")
        # an annotated one is exact
        self.fails("let mut a: list[int] = [1]\na = [\"y\"]", "TypeError", 2,
                   "'a' is list[int], but item 1 is str")

    def test_a_frozen_let_keeps_its_inferred_type(self):
        self.fails("let a = [1, 2]\nfn f(xs: list[str]):\n    pass\nf(a)", "TypeError", 4,
                   "needs 'xs' to be list[str], but got list[int]")

    def test_loose_code_is_not_affected(self):
        self.prints("fn f(xs):\n    return xs[0]\nprint(f([1]), f([\"a\"]))\n"
                    "let ys = [[1], [\"a\"]]\nprint(ys[1][0])", "1 a", "a")


class TypedMethods(ProgramHelpers):
    """Methods use what the container holds."""

    def gives(self, setup, expression, got):
        """The expression has type 'got' (it is refused as a str, or as an int)."""
        wanted = "bool" if got == "str" else "str"
        self.fails(f"{setup}\nlet z: {wanted} = {expression}", "TypeError",
                   len(setup.split("\n")) + 1, f"but the value is {got}")

    def test_what_methods_give_back(self):
        xs = "fn f(xs: list[int], d: dict[str, float], o: Option[int], r: Result[int, str]):\n"
        for expression, got in [
            ("xs.pop()", "int"), ("xs.pop(0)", "int"), ("xs.try_get(0)", "Option[int]"),
            ("xs.copy()", "list[int]"), ("xs.len()", "int"), ("xs.index(1)", "int"),
            ("d.get(\"a\", 1.5)", "float"),
            ("d.try_get(\"a\")", "Option[float]"), ("d.keys()", "list[str]"),
            ("d.values()", "list[float]"), ("d.pop(\"a\")", "float"),
            ("d.copy()", "dict[str, float]"),
            ("o.unwrap()", "int"), ("o.unwrap_or(0)", "int"),
            ("r.unwrap()", "int"), ("r.unwrap_or(0)", "int"), ("r.unwrap_err()", "str"),
            ("\"a b\".split()", "list[str]"),
        ]:
            kind = "bool" if got == "str" else "str"
            self.fails(f"{xs}    let z: {kind} = {expression}", "TypeError", 2,
                       f"but the value is {got}")

    def test_pop_in_a_loop_body_and_in_an_expression(self):
        self.prints("fn last(xs: list[int]) -> int:\n    return xs.pop()\n"
                    "let mut a: list[int] = [1, 2]\nprint(last(a), a)", "2 [1]")

    def test_arguments_must_fit_the_contents(self):
        head = "fn f(xs: list[int], d: dict[str, int], o: Option[int]):\n"
        for body, words in [
            ("xs.append(\"a\")", "list[int].append needs int for argument 1, but got str"),
            ("xs.insert(0, \"a\")", "needs int for argument 2, but got str"),
            ("xs.insert(\"a\", 1)", "needs int for argument 1, but got str"),
            ("xs.extend([\"a\"])", "needs list[int] for argument 1, but got list[str]"),
            ("d.update({1: 1})", "needs dict[str, int] for argument 1"),
        ]:
            self.fails(head + "    " + body, "TypeError", 2, words)

    def test_questions_are_never_errors(self):
        # a question with a "wrong" type has a fine answer, so it must still run
        self.prints("let xs = [1, 2]\nlet d = {\"a\": 1}\nlet o = Some(1)\n"
                    "print(xs.count(\"a\"), xs.index(1.0), d.get(5), d.try_get(5), d.get(5, 0))\n"
                    "print(o.unwrap_or(\"z\"), 3 in xs, \"a\" in xs)",
                    "0 0 None None 0", "1 False False")
        # d.get(k) may be None, so `case None` must stay possible
        self.prints("let d = {\"a\": 1}\nmatch d.get(\"b\"):\n    case None:\n"
                    "        print(\"missing\")\n    case v:\n        print(v)", "missing")
        self.prints("let d: dict[str, int] = {\"a\": 1}\nlet n: int = d.get(\"a\", 0)\nprint(n)", "1")

    def test_good_calls_still_work(self):
        self.prints("fn f(xs: list[int], d: dict[str, int]):\n    xs.append(1)\n"
                    "    xs.insert(0, 5)\n    xs.extend([7])\n    d.update({\"b\": 2})\n"
                    "    print(xs, d.get(\"b\"), d.get(\"zz\", 0))\n"
                    "let mut a: list[int] = []\nlet mut b: dict[str, int] = {}\nf(a, b)",
                    "[5, 1, 7] 2 0")

    def test_typed_methods_run_exactly_as_before(self):
        self.prints("let mut xs: list[int] = [3, 1, 2]\nxs.sort()\nlet top = xs.pop()\nprint(top, xs)\n"
                    "let o: Option[int] = Some(4)\nprint(o.unwrap() + 1)\n"
                    "let d: dict[str, list[int]] = {\"a\": [1]}\nprint(d[\"a\"][0] + 1)",
                    "3 [1, 2]", "5", "2")

    def test_unknown_contents_are_not_checked(self):
        self.prints("fn f(xs: list, d: dict, o: Option):\n    xs.append(\"a\")\n"
                    "    xs.append(1)\n    print(xs, d.get(1), o.unwrap_or(\"z\"))\n"
                    "let mut a = [1]\nlet mut b = {}\nf(a, b, None)",
                    "[1, 'a', 1] None z")

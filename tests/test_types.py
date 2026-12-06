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
        self.prints("fn f(xs: list[int]) -> list:\n    return xs\nlet a: list = [1]\n"
                    "print(f(a))", "[1]")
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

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

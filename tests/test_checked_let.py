"""Part 2d: a typed `let` of a value the checker cannot vouch for is checked inside the
container at run time, on both engines."""

from tests.helpers import ProgramHelpers

MIXED = 'fn mixed():\n    return [1, "a"]\n'
GOOD = "fn good():\n    return [1, 2]\n"


class CheckedLetTests(ProgramHelpers):
    def test_a_wrong_item_is_caught_at_file_level(self):
        self.fails(MIXED + "let xs: list[int] = mixed()", "RuntimeError", 3, "item 1 is str")

    def test_a_right_value_passes(self):
        self.prints(GOOD + "let xs: list[int] = good()\nprint(xs)", "[1, 2]")

    def test_inside_an_annotated_function(self):
        self.fails(MIXED + "fn f() -> None:\n    let xs: list[int] = mixed()\n    print(xs)\nf()",
                   "RuntimeError", 4, "'xs' must be list[int], but item 1 is str")

    def test_a_loose_function_keeps_the_old_shallow_check(self):
        self.prints(MIXED + "fn f():\n    let xs: list[int] = mixed()\n    print(xs)\nf()",
                    "[1, 'a']")

    def test_dicts_look_at_keys_and_values(self):
        self.fails("fn m():\n    return {\"a\": 1, \"b\": \"x\"}\nlet d: dict[str, int] = m()",
                   "RuntimeError", 3, "the value of 'b' is str")
        self.fails("fn m():\n    return {1: 1}\nlet d: dict[str, int] = m()",
                   "RuntimeError", 3, "key 1 is int")

    def test_nested_containers(self):
        self.fails("fn m():\n    return [[1], [2, \"x\"]]\nlet d: list[list[int]] = m()",
                   "RuntimeError", 3, "item 1: item 1 is str")

    def test_option_and_result(self):
        self.fails("fn m():\n    return Some(\"x\")\nlet o: Option[int] = m()",
                   "RuntimeError", 3, "the value inside Some is str")
        self.fails("fn m():\n    return Err(5)\nlet r: Result[int, str] = m()",
                   "RuntimeError", 3, "the value inside Err is int")
        self.prints("fn m():\n    return Ok(5)\nlet r: Result[int, str] = m()\nprint(r)", "Ok(5)")

    def test_class_items(self):
        self.prints("class A:\n    let n = 1\nclass B(A):\n    let m = 2\n"
                    "fn m():\n    return [B(), A()]\nlet xs: list[A] = m()\nprint(len(xs))", "2")
        self.fails("class A:\n    let n = 1\nclass B:\n    let m = 2\n"
                   "fn m():\n    return [A(), B()]\nlet xs: list[A] = m()",
                   "RuntimeError", 7, "item 1 is B")

    def test_the_top_level_type_is_still_checked_first(self):
        self.fails("fn m():\n    return 5\nlet xs: list[int] = m()", "RuntimeError", 3,
                   "must be list")

    def test_a_value_the_checker_knows_is_not_looked_at_again(self):
        self.prints("let xs: list[int] = [1, 2]\nlet ys: list[int] = xs\nprint(ys)", "[1, 2]")

    def test_bool_is_not_an_int_and_int_is_not_a_float(self):
        self.fails("fn m():\n    return [1, True]\nlet xs: list[int] = m()", "RuntimeError", 3,
                   "item 1 is bool")
        self.fails("fn m():\n    return [1.5, 2]\nlet xs: list[float] = m()", "RuntimeError", 3,
                   "item 1 is int")
        self.prints("fn m():\n    return {\"a\": 1.5}\nlet d: dict[str, float] = m()\nprint(d)",
                    "{'a': 1.5}")


if __name__ == "__main__":
    import unittest
    unittest.main()

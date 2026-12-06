"""Part 2d: types the checker now knows for builtins and the standard library."""

import unittest
from unittest import mock

import checker

from checker import RamenTypeError
from tests.test_typed_tree import found, record


def types_in(body, params="", imports=""):
    source = f"{imports}fn probe({params}) -> None:\n" + "".join(
        f"    {line}\n" for line in body.split("\n"))
    return found(record(source), "probe")


class InferenceOnly(unittest.TestCase):
    """These tests look at the types the checker finds, so the strict errors for unknown
    types (tests/test_strict_rules.py) are switched off."""

    def setUp(self):
        patcher = mock.patch.object(checker, "ENFORCE", False)
        patcher.start()
        self.addCleanup(patcher.stop)


class BuiltinTypeTests(InferenceOnly):
    def test_abs_and_round(self):
        seen = types_in("let a = abs(n)\nlet b = abs(x)\nlet c = round(x)\nlet d = round(x, 2)",
                        "n: int, x: float")
        self.assertEqual((seen["abs(n)"], seen["abs(x)"], seen["round(x)"],
                          seen["round(x, 2)"]), ("int", "float", "int", "float"))

    def test_sum_of_ints_is_int_but_floats_stay_unknown(self):
        seen = types_in("let a = sum(xs)\nlet b = sum(fs)", "xs: list[int], fs: list[float]")
        self.assertEqual((seen["sum(xs)"], seen["sum(fs)"]), ("int", None))

    def test_min_and_max(self):
        seen = types_in('let a = min(xs)\nlet b = max(1, 2)\nlet c = max("a", "b")\n'
                        "let d = max(1, 2.5)", "xs: list[float]")
        self.assertEqual((seen["min(xs)"], seen["max(1, 2)"], seen['max("a", "b")'],
                          seen["max(1, 2.5)"]), ("float", "int", "str", None))

    def test_unknown_arguments_stay_unknown(self):
        seen = types_in("let a = abs(untyped())\nlet b = max(xs)", "xs: list",
                        "fn untyped():\n    return 1\n")
        self.assertEqual((seen["abs(untyped())"], seen["max(xs)"]), (None, None))


class StandardLibraryTypeTests(InferenceOnly):
    def test_math(self):
        seen = types_in("let a = math.sqrt(x)\nlet b = math.floor(x)\nlet c = math.pi\n"
                        "let d = math.abs(n)", "x: float, n: int", "import math\n")
        self.assertEqual((seen["math.sqrt(x)"], seen["math.floor(x)"], seen["math.pi"],
                          seen["math.abs(n)"]), ("float", "int", "float", "int"))

    def test_io_os_time_random(self):
        seen = types_in('let a = io.read_file("f")\nlet b = io.exists("f")\n'
                        "let c = os.args()\nlet d = os.cwd()\nlet e = time.now()\n"
                        "let f = random.randint(1, 6)\nlet g = random.choice(xs)\n"
                        'let h = os.env("A", "b")\nlet i = os.env("A")', "xs: list[int]",
                        "import io\nimport os\nimport time\nimport random\n")
        self.assertEqual(
            (seen['io.read_file("f")'], seen['io.exists("f")'], seen["os.args()"],
             seen["os.cwd()"], seen["time.now()"], seen["random.randint(1, 6)"],
             seen["random.choice(xs)"], seen['os.env("A", "b")'], seen['os.env("A")']),
            ("str", "bool", "list[str]", "str", "float", "int", "int", "str", None))

    def test_json_and_http_stay_unknown(self):
        seen = types_in('let a = json.parse("1")', "", "import json\n")
        self.assertIsNone(seen['json.parse("1")'])

    def test_from_import(self):
        seen = types_in("let a = sqrt(x)", "x: float", "from math import sqrt\n")
        self.assertEqual(seen["sqrt(x)"], "float")

    def test_a_module_that_was_not_imported_is_unknown(self):
        seen = types_in("let a = math.sqrt(x)", "x: float")
        self.assertIsNone(seen["math.sqrt(x)"])

    def test_a_function_of_your_own_wins(self):
        seen = types_in("let a = sqrt(x)", "x: float",
                        "from math import sqrt\nfn sqrt(x: float) -> str:\n    return \"\"\n")
        self.assertEqual(seen["sqrt(x)"], "str")


CLASSES = """\
class Animal:
    let legs = 4
    let name: str = ""

    fn init(self, name: str, tricks: list[str]):
        self.name = name
        self.tricks = tricks
        self.mood = "calm"

class Dog(Animal):
    fn init(self, name: str):
        Animal.init(self, name, [])
        self.age = 1
        self.nick = name
        self.nick = 5

    fn loose(self):
        self.late = 1
"""


class FieldTypeTests(InferenceOnly):
    def fields(self, body):
        source = CLASSES + "fn probe(a: Animal, d: Dog) -> None:\n" + "".join(
            f"    {line}\n" for line in body.split("\n"))
        return found(record(source), "probe")

    def test_fields_come_from_init_and_defaults(self):
        seen = self.fields("let x = a.tricks\nlet y = a.mood\nlet z = a.legs")
        self.assertEqual((seen["a.tricks"], seen["a.mood"], seen["a.legs"]),
                         ("list[str]", "str", "int"))

    def test_a_written_field_type_wins(self):
        self.assertEqual(self.fields("let x = a.name")["a.name"], "str")

    def test_fields_of_a_subclass_and_its_parents(self):
        seen = self.fields("let x = d.age\nlet y = d.mood\nlet z = d.tricks")
        self.assertEqual((seen["d.age"], seen["d.mood"], seen["d.tricks"]),
                         ("int", "str", "list[str]"))

    def test_two_different_types_make_a_field_unknown(self):
        self.assertIsNone(self.fields("let x = d.nick")["d.nick"])

    def test_a_field_set_only_outside_init_is_unknown(self):
        self.assertIsNone(self.fields("let x = d.late")["d.late"])

    def test_loose_code_does_not_see_inferred_fields(self):
        # in an unannotated function the field stays unknown, so this is not an error
        record(CLASSES + 'fn probe2():\n    let a = Animal("x", [])\n    return a.mood + 1\n')

    def test_a_method_cannot_give_a_field_another_type(self):
        with self.assertRaises(RamenTypeError):
            record(CLASSES + "fn probe(a: Animal) -> None:\n    a.mood = 5\n")


if __name__ == "__main__":
    unittest.main()

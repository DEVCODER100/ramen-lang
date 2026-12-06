"""Part 2e, fixes 1 and 2: `init` is understood as '-> None', and the return rules of
annotated functions. Every program runs on both engines (they must agree)."""

from tests.test_strict_rules import StrictHelpers


class ConstructorTests(StrictHelpers):
    def test_init_with_typed_parameters_is_checked_at_the_border(self):
        self.fails("class A:\n    fn init(self, xs: list[int]):\n        self.xs = xs\n"
                   "fn mk(v):\n    return v\nlet a = A(mk([\"q\"]))", "RuntimeError", 6,
                   "item 0 is str")

    def test_init_with_a_right_value_runs(self):
        self.prints("class A:\n    fn init(self, xs: list[int]):\n        self.xs = xs\n"
                    "    fn total(self) -> int:\n        let mut t = 0\n"
                    "        for x in self.xs:\n            t += x\n        return t\n"
                    "print(A([1, 2, 3]).total())", "6")

    def test_writing_none_on_init_stays_allowed(self):
        self.prints("class A:\n    fn init(self, n: int) -> None:\n        self.n = n\n"
                    "print(A(4).n)", "4")

    def test_init_with_untyped_parameters_stays_loose(self):
        self.prints("class A:\n    fn init(self, xs):\n        self.xs = xs\n"
                    "print(A([1, \"a\"]).xs)", "[1, 'a']")

    def test_init_is_strict_inside_when_every_parameter_is_typed(self):
        self.strict_error("class A:\n    fn init(self, n: int):\n        let x = n.nothing\n"
                          "        self.n = n", "has no field", 3)
        self.strict_error("class A:\n    fn init(self, xs: list):\n        self.xs = xs",
                          "does not say what is inside", 2)

    def test_a_value_cannot_be_returned_from_init(self):
        self.strict_error("class A:\n    fn init(self, n: int):\n        return n\nA(1)",
                          "cannot return a value", 3)
        self.strict_error("class A:\n    fn init(self, n):\n        return n\nA(1)",
                          "cannot return a value", 3)

    def test_a_bare_return_in_init_is_fine(self):
        self.prints("class A:\n    fn init(self, n: int):\n        if n > 0:\n"
                    "            self.n = n\n            return\n        self.n = 0\n"
                    "print(A(3).n)\nprint(A(-3).n)", "3", "0")

    def test_only_init_in_a_class_gets_the_rule(self):
        self.prints("fn init(a):\n    return a\nprint(init(5))", "5")

    def test_a_typed_init_can_call_the_parent_init(self):
        base = ("class Animal:\n    fn init(self, name: str):\n        self.name = name\n"
                "class Dog(Animal):\n    fn init(self, name: str, n: int):\n"
                "        Animal.init(self, %s)\n        self.n = n\n")
        self.prints(base % "name" + "let d = Dog(\"Rex\", 2)\nprint(d.name)", "Rex")
        self.strict_error(base % "n" + "Dog(\"Rex\", 2)", "needs 'name' to be str", 6)

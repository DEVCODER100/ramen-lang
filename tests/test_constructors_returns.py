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


class ReturnRuleTests(StrictHelpers):
    def test_a_bare_return_needs_a_value_in_annotated_code(self):
        problem = self.strict_error("fn f(n: int) -> int:\n    if n > 0:\n        return\n"
                                    "    return 1\nf(1)", "return needs a value", 3)
        self.assertIn("followed by a value", problem["fix"])
        self.strict_error("class A:\n    fn m(self, n: int) -> int:\n        return\n"
                          "A().m(1)", "return needs a value", 3)

    def test_a_bare_return_is_fine_when_the_function_gives_nothing(self):
        self.prints("fn f(n: int) -> None:\n    if n > 0:\n        return\n    print(\"no\")\n"
                    "f(1)\nf(0)", "no")

    def test_a_bare_return_in_loose_code_is_not_a_check_error(self):
        # not annotated (no type on n): the checker leaves it alone, as before
        self.fails("fn f(n) -> int:\n    return\nprint(f(1))", "RuntimeError", 2, "must be int")

    def test_every_path_must_return(self):
        problem = self.strict_error("fn f(n: int) -> int:\n    if n > 0:\n        return 1\n"
                                    "f(1)", "can end without 'return'", 1)
        self.assertIn("Add a 'return'", problem["fix"])
        self.strict_error("class A:\n    fn m(self, n: int) -> int:\n        if n > 0:\n"
                          "            return 1\nA().m(1)", "can end without 'return'", 2)

    def test_every_path_returning_is_accepted(self):
        self.prints("fn f(n: int) -> int:\n    if n > 0:\n        return 1\n    else:\n"
                    "        return 2\nprint(f(1))\nprint(f(-1))", "1", "2")
        self.prints("fn f(o: Option[int]) -> int:\n    match o:\n        case Some(x):\n"
                    "            return x\n        case None:\n            return 0\n"
                    "print(f(Some(3)))\nprint(f(None))", "3", "0")

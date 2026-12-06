"""GUIDE.md and SPEC.md must not drift from the real language.

Every ```ramen block that is followed by an `Output:` block is run on the tree walker AND the
VM, and must print exactly that output. The lists of methods and built-ins in GUIDE.md must
match the real tables in the code."""

import os
import re
import unittest

from interpreter import BUILTINS
from methods import DICT, LIST, STR
from tests.helpers import ROOT, ProgramHelpers

EXAMPLE = re.compile(r"```ramen\n(.*?)```\s*Output:\s*```text\n(.*?)```", re.DOTALL)


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as file:
        return file.read()


class DocExamples(ProgramHelpers):
    def run_examples(self, name, at_least):
        examples = EXAMPLE.findall(read(name))
        self.assertGreaterEqual(len(examples), at_least, f"{name} lost some examples")
        for number, (code, expected) in enumerate(examples, 1):
            with self.subTest(file=name, example=number):
                output, problem = self.run_both(self.write("doc.rmn", code))
                self.assertIsNone(problem, code)
                self.assertEqual("\n".join(output) + "\n", expected, code)

    def test_guide_examples_give_the_stated_output(self):
        self.run_examples("GUIDE.md", 2)

    def test_spec_examples_give_the_stated_output(self):
        self.run_examples("SPEC.md", 7)


class GuideMatchesCode(unittest.TestCase):
    def listed(self, label):
        """The names in backticks after '<label>:' in the GUIDE's Methods and Built-ins lines."""
        text = read("GUIDE.md")
        found = re.search(label + r": `([^`]*)`", text, re.DOTALL)
        self.assertIsNotNone(found, label)
        return set(found.group(1).split())

    def test_method_lists(self):
        for label, table in (("str", STR), ("list", LIST), ("dict", DICT)):
            with self.subTest(label):
                self.assertEqual(self.listed(label), set(table))

    def test_builtin_list(self):
        listed = self.listed("Built-ins")
        # Some Ok Err Error are shown in the same list; the rest must match exactly.
        self.assertEqual(listed, set(BUILTINS))

    def test_guide_does_not_deny_what_exists(self):
        guide = read("GUIDE.md")
        for feature in ("f-strings", "dicts", "classes"):
            self.assertNotRegex(guide, rf"(?i)does not exist.*{feature}")

    def test_integer_rule_is_stated_with_real_limits(self):
        for name in ("GUIDE.md", "SPEC.md"):
            text = read(name)
            self.assertIn("9223372036854775807", text, name)
            self.assertIn("-9223372036854775808", text, name)
            self.assertIn("integer overflow", text, name)


class RemovedHandlerStaysCovered(ProgramHelpers):
    """ramen.py has no catch-all ValueError handler; a huge number must still be a clean error."""

    def test_huge_numbers_are_integer_overflow(self):
        big = "9" * 5000
        for source in (f"print({big})", f'print(int("{big}"))'):
            _, problem = self.run_both(self.write("big.rmn", source))
            self.assertEqual(problem["type"], "RuntimeError")
            self.assertIn("integer overflow", problem["message"])


if __name__ == "__main__":
    unittest.main()

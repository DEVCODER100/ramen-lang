"""A program must never make RAMEN print a Python traceback (SPEC.md section 9): a number in
JSON with thousands of digits (RESEARCH_LOG H21) and JSON nested too deeply are RAMEN errors
that `try` can catch."""

import unittest

from tests.helpers import ProgramHelpers

OVERFLOW = "json.parse failed: integer overflow: the JSON number does not fit in 64 bits"
DEEP = "nested too deeply"


class JsonParse(ProgramHelpers):
    def test_a_number_with_thousands_of_digits_is_integer_overflow(self):
        self.prints('import json\n'
                    'try:\n'
                    '    print(json.parse("[" + "1" * 5000 + "]"))\n'
                    'except e:\n'
                    '    print(e.message)', OVERFLOW)

    def test_json_nested_too_deeply_can_be_caught(self):
        self.prints('import json\n'
                    'try:\n'
                    '    json.parse("[" * 100000 + "]" * 100000)\n'
                    'except e:\n'
                    '    print(e.message)', "json.parse failed: the JSON is " + DEEP)


if __name__ == "__main__":
    unittest.main()

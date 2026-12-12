"""A program must never make RAMEN print a Python traceback (SPEC.md section 9): a number in
JSON with thousands of digits (RESEARCH_LOG H21) and files or JSON nested deeper than Python
can follow (H22) are RAMEN errors."""

import json
import os
import subprocess
import sys
import unittest

from tests.helpers import ROOT, ProgramHelpers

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


class DeepFiles(ProgramHelpers):
    SOURCES = ("let x = " + "[" * 5000 + "]" * 5000,
               "let x = " + "(" * 5000 + "1" + ")" * 5000,
               "let x = " + "+".join(["1"] * 20000))

    def ramen(self, *arguments):
        done = subprocess.run([sys.executable, os.path.join(ROOT, "ramen.py"), *arguments],
                              cwd=self.folder, capture_output=True, text=True,
                              encoding="utf-8")
        self.assertNotIn('.py", line', done.stdout + done.stderr)
        return done

    def test_every_command_that_reads_a_file_says_it_is_too_deep(self):
        for source in self.SOURCES:
            self.write("deep.rmn", source + "\n")
            for command in (["run"], ["check"], ["check", "--native"], ["types"], ["ir"]):
                with self.subTest(source=source[:20], command=command):
                    done = self.ramen(command[0], "deep.rmn", *command[1:])
                    self.assertEqual(done.returncode, 1)
                    self.assertIn(DEEP, done.stderr)

    def test_the_json_report_is_still_printed(self):
        self.write("deep.rmn", self.SOURCES[0] + "\n")
        for command in (["check"], ["check", "--native"], ["types"]):
            with self.subTest(command=command):
                done = self.ramen(command[0], "deep.rmn", *command[1:], "--json")
                self.assertEqual(done.returncode, 1)
                report = json.loads(done.stdout)
                self.assertFalse(report["ok"])
                self.assertIn(DEEP, report["errors"][0]["message"])


if __name__ == "__main__":
    unittest.main()

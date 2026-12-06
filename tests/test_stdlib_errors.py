"""Standard-library calls have no catch-all: every way they can fail is a
precise RAMEN error, and nothing but OSError and StdlibError is caught."""

import os
import unittest

from tests.helpers import ROOT, ProgramHelpers


class StdlibErrorTests(ProgramHelpers):
    def message(self, call, imports="import math\nimport random\nimport time\nimport os\nimport io\nimport json\nimport http\n"):
        source = imports + f"try:\n    print({call})\nexcept e:\n    print(e.message)"
        output, problem = self.run_both(self.write("main.rmn", source))
        self.assertIsNone(problem)
        return output[0]

    def test_wrong_number_of_arguments(self):
        self.assertIn("takes 1 argument, not 2", self.message("math.sqrt(1, 2)"))
        self.assertIn("takes 2 arguments, not 1", self.message("math.pow(2)"))
        self.assertIn("not 0", self.message("random.randint()"))
        self.assertIn("takes 0 arguments, not 1", self.message("time.now(1)"))
        self.assertIn("takes 0 arguments, not 1", self.message("random.random(5)"))
        self.assertIn("takes 0 arguments, not 1", self.message("os.cwd(5)"))

    def test_optional_arguments_still_work(self):
        self.prints("import math\nprint(math.log(8, 2))\nprint(math.log(1))", "3.0", "0.0")

    def test_bad_values_are_stdlib_errors(self):
        self.assertIn("seed must be", self.message("random.seed([1])"))
        self.assertIn("too large", self.message("time.sleep(math.pow(10, 300))"))
        self.assertIn("cannot be formatted", self.message("time.format(math.pow(10, 300))"))
        self.assertIn("port must be", self.message('http.serve(99999, {"/": "x"})'))
        self.assertIn("null character", self.message('io.read_file("a\0b")'))

    def test_a_file_that_is_not_utf8(self):
        path = os.path.join(self.folder, "bytes.bin")
        with open(path, "wb") as file:
            file.write(b"\xff\xfe\x00\x80")
        shown = path.replace("\\", "/")
        self.assertIn("not valid UTF-8", self.message(f'io.read_file("{shown}")'))

    def test_missing_file_is_still_an_os_error_message(self):
        self.assertIn("failed", self.message('io.read_file("no/such/file.txt")'))

    def test_bad_url(self):
        self.assertIn("not a valid address", self.message('http.get("http://[bad")'))

    def test_native_call_has_no_catch_all(self):
        with open(os.path.join(ROOT, "interpreter.py"), encoding="utf-8") as file:
            body = file.read().split("def call_native")[1].split("def call_named")[0]
        self.assertNotIn("TypeError", body)
        self.assertNotIn("ValueError", body)
        self.assertNotIn("OverflowError", body)


if __name__ == "__main__":
    unittest.main()

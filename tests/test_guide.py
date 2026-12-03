"""The examples in GUIDE.md must really work, or an AI would learn mistakes."""

import contextlib
import io
import os
import re
import tempfile
import unittest

from ramen import run_file

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class GuideTests(unittest.TestCase):
    def test_example_gives_the_stated_output(self):
        with open(os.path.join(ROOT, "GUIDE.md"), encoding="utf-8") as file:
            guide = file.read()
        code = re.search(r"```ramen\n(.*?)```", guide, re.DOTALL).group(1)
        expected = re.search(r"Output:\n\n```text\n(.*?)```", guide, re.DOTALL).group(1)

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "guide.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write(code)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                problem = run_file(path, "run")

        self.assertIsNone(problem)
        self.assertEqual(out.getvalue(), expected)

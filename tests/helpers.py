"""Shared helpers for tests that run RAMEN programs."""

import contextlib
import io
import os
import sys
import tempfile
import unittest

from ramen import run_file

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(10000)


def without_boxobox_program(folder, *path):
    """An environment in which `ramen build` finds a `boxobox` program only in `path` or in
    `folder`/.local/bin, whatever is installed on this computer."""
    environment = {**os.environ, "HOME": folder, "USERPROFILE": folder,
                   "PATH": os.pathsep.join(path or (folder,))}
    environment.pop("RAMEN_BUILD_STARTED_BOXOBOX", None)
    return environment


class ProgramHelpers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def write(self, name, source):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as file:
            file.write(source)
        return path

    def run_both(self, path):
        """Run with the interpreter and the VM; they must agree."""
        results = []
        for mode in ("interpreter", "vm"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                problem = run_file(path, "run", mode)
            results.append((out.getvalue().split("\n")[:-1], problem))
        self.assertEqual(results[0], results[1])
        return results[0]

    def prints(self, source, *expected):
        output, problem = self.run_both(self.write("main.rmn", source))
        self.assertIsNone(problem)
        self.assertEqual(output, list(expected))

    def fails(self, source, kind, line, words):
        _, problem = self.run_both(self.write("main.rmn", source))
        self.assertIsNotNone(problem, "expected an error")
        self.assertEqual((problem["type"], problem["line"]), (kind, line))
        self.assertIn(words, problem["message"])

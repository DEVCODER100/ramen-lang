"""Run one program on the tree walker, the VM and the IR interpreter, and compare.

`run_all(path)` gives {engine: (stdout, problem)}; `problem` is the dictionary `ramen.run_file`
makes (type, message, line, column, function, fix and the call trail), or None. Two engines
agree when stdout and the whole problem are equal, so the error text, the line, the column,
the function and the call trail are all checked. (The exit code is 1 exactly when there is a
problem; `exit_codes` runs the real command line to check that too.)
"""

import contextlib
import io
import subprocess
import sys

from ramen import run_file
from tests.helpers import ROOT

ENGINES = {"tree": "tree", "vm": "vm", "ir": "ir"}


def run_engine(path, engine):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        problem = run_file(path, "run", ENGINES[engine])
    return out.getvalue(), problem


def run_all(path):
    return {engine: run_engine(path, engine) for engine in ENGINES}


def command_line(path, engine):
    """What `ramen run` really prints and returns: (stdout, stderr, exit code)."""
    flag = {"tree": "--tree", "vm": "--vm", "ir": "--ir"}[engine]
    done = subprocess.run([sys.executable, "ramen.py", "run", flag, path], capture_output=True,
                          text=True, cwd=ROOT, encoding="utf-8")
    return done.stdout, done.stderr, done.returncode

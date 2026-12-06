"""Tests for the typed tree (Part 2c): shared nodes, recorded types, `ramen types`."""

import glob
import os
import unittest

from lexer import lex
from parser import parse
from tests.helpers import ROOT


def shared_nodes(tree):
    """Every tuple object that appears more than once in the tree."""
    seen, shared = set(), []

    def walk(node):
        if isinstance(node, (tuple, list)):
            if isinstance(node, tuple) and node:
                if id(node) in seen:
                    shared.append(node)
                    return
                seen.add(id(node))
            for child in node:
                walk(child)

    walk(tree)
    return shared


TRICKY = """\
let mut x = 1
x += 1
let mut xs = [1]
xs[0] += 2
let e = []
class C:
    let n = 0
    fn bump(self):
        self.n += 1
        return
fn f():
    return
match x:
    case 1:
        pass
    case _:
        pass
"""


class SharedNodes(unittest.TestCase):
    """The side table is keyed by id(node), so no tuple may be used in two places."""

    def test_no_tuple_appears_twice_in_any_program(self):
        patterns = ["examples/**/*.rmn", "programs/**/*.rmn", "lessons/**/*.rmn",
                    "tests/rmn/**/*.rmn"]
        files = sorted(f for pattern in patterns
                       for f in glob.glob(os.path.join(ROOT, pattern), recursive=True))
        self.assertTrue(files)
        for path in files:
            with open(path, encoding="utf-8-sig") as file:
                code = file.read()
            try:
                tree = parse(lex(code))
            except SyntaxError:
                continue  # examples/broken is made to fail
            with self.subTest(path=path):
                self.assertEqual(shared_nodes(tree), [])

    def test_tricky_syntax_is_not_shared(self):
        self.assertEqual(shared_nodes(parse(lex(TRICKY))), [])

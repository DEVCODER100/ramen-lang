"""The C backend (cbackend.py): IR -> C for the numeric core (CBACKEND.md).

Here: every program of tests/native is either translated to C that zig compiles with no
warnings (for Windows and for Linux), or refused with a clear "does not support ... yet"
message. The differential tests (same output as `ramen run --ir`) are further below.
"""

import glob
import os
import tempfile
import unittest

import cbackend
import ctools
from tests.helpers import ROOT

NATIVE = sorted(glob.glob(os.path.join(ROOT, "tests", "native", "*.rmn")))


def translate(path, target="linux"):
    """(C text, None) or (None, the Unsupported message)."""
    try:
        return cbackend.c_from_file(path, target), None
    except cbackend.Unsupported as refusal:
        return None, str(refusal)


def core_programs():
    return [path for path in NATIVE if translate(path)[0] is not None]


class TranslationTests(unittest.TestCase):
    def test_every_native_program_is_translated_or_refused(self):
        translated = 0
        for path in NATIVE:
            with self.subTest(program=os.path.basename(path)):
                text, refusal = translate(path)
                if text is None:
                    self.assertRegex(refusal, r"^the C backend does not support .+ yet "
                                              r"\(in \w+, near line \d+\)$")
                else:
                    translated += 1
                    self.assertIn("int main(void)", text)
        self.assertGreaterEqual(translated, 18)  # the numeric core programs of 4a

    def test_refusal_names_the_type_and_the_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "greet.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write('fn shout(n: int) -> int:\n    return n * 2\n\n'
                           'fn greet(n: int) -> None:\n    let x = shout(n)\n'
                           '    print("hello", x)\n\nfn main() -> None:\n    greet(3)\n\nmain()\n')
            text, refusal = translate(path)
        self.assertIsNone(text)
        self.assertEqual(refusal, "the C backend does not support strings yet "
                                  "(in greet, near line 5)")

    def test_functions_main_does_not_call_are_left_out(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "extra.rmn")
            with open(path, "w", encoding="utf-8") as file:
                file.write('fn unused(s: str) -> str:\n    return s + "!"\n\n'
                           'fn main() -> None:\n    print(1)\n\nmain()\n')
            text, refusal = translate(path)
        self.assertIsNone(refusal)
        self.assertNotIn("unused", text)

    def test_c_names_cannot_clash_with_c(self):
        self.assertEqual(cbackend.c_name("r_", "main"), "r_main")
        self.assertEqual(cbackend.c_name("v_", "int"), "v_int")
        self.assertEqual(cbackend.c_name("v_", "é"), "v__xe9")

    def test_constants(self):
        from ir import Const
        self.assertEqual(cbackend.c_const(Const(-2**63)), "INT64_MIN")
        self.assertEqual(cbackend.c_const(Const(5)), "INT64_C(5)")
        self.assertEqual(cbackend.c_const(Const(float("nan"))), "NAN")
        self.assertEqual(cbackend.c_const(Const(float("-inf"))), "(-INFINITY)")
        self.assertEqual(cbackend.c_const(Const(-0.0)), "-0x0.0p+0 /* -0.0 */")
        self.assertEqual(cbackend.c_const(Const(0.1)), "0x1.999999999999ap-4 /* 0.1 */")
        self.assertEqual(cbackend.c_string('a"\\?\n'), '"a\\"\\\\\\077\\n"')


class CompileTests(unittest.TestCase):
    """The C of every core program compiles with zig, with no warnings, for both targets."""

    def test_core_programs_compile_without_warnings(self):
        if ctools.find_zig() is None:
            self.skipTest("zig is not installed (winget install -e --id zig.zig)")
        with tempfile.TemporaryDirectory() as folder:
            ctools.copy_runtime(folder)
            for path in core_programs():
                name = os.path.splitext(os.path.basename(path))[0]
                for target in ("linux", "windows"):
                    with self.subTest(program=name, target=target):
                        c_path = os.path.join(folder, f"{name}_{target}.c")
                        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
                            file.write(cbackend.c_from_file(path, target))
                        ok, messages = ctools.compile_c(c_path, c_path[:-2] + ".out",
                                                        target=target)
                        self.assertTrue(ok, messages)
                        self.assertEqual(messages, "")


if __name__ == "__main__":
    unittest.main()

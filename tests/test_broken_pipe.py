"""Output into a pipe that closes early (`ramen run file.rmn | head -1`).

Like other Unix tools, RAMEN then stops without a word: on Linux and Mac it ends by the signal
SIGPIPE (a shell shows exit code 141). Windows has no such signal; there it only has to stay
quiet. The same on all three engines and in the compiled program.
"""

import os
import signal
import subprocess
import sys
import tempfile
import unittest

try:
    from boxobox import ctools
except ModuleNotFoundError:  # the language works without BOXoBOX
    ctools = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAMEN = os.path.join(ROOT, "ramen.py")
ENGINES = ("--tree", "--vm", "--ir")


def program(lines):
    return (f"fn main() -> None:\n    for i in range({lines}):\n        print(i)\n\n"
            "main()\n")


FAILS = "fn main() -> None:\n    let zero = 0\n    print(1)\n    print(1 // zero)\n\nmain()\n"


class ClosedPipeCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
        return path

    def read_one_line_then_close(self, command):
        """Like `command | head -1`: (first line, stderr, exit code)."""
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        first = process.stdout.readline()
        process.stdout.close()
        errors = process.stderr.read()
        process.stderr.close()
        return first.strip(), errors, process.wait(timeout=120)

    def run_into_closed_pipe(self, command, errors_too=False, **options):
        """Nobody reads from the start, so even one short line cannot be written."""
        read_end, write_end = os.pipe()
        os.close(read_end)
        try:
            done = subprocess.run(command, stdout=write_end,
                                  stderr=write_end if errors_too else subprocess.PIPE,
                                  timeout=120, **options)
        finally:
            os.close(write_end)
        return done.stderr or b"", done.returncode

    def assert_stopped_like_a_unix_tool(self, code):
        if os.name != "nt":
            self.assertEqual(code, -signal.SIGPIPE)


class EngineTests(ClosedPipeCase):
    def commands(self, path):
        for engine in ENGINES:
            yield engine, [sys.executable, RAMEN, "run", engine, path]

    def test_the_reader_stops_after_one_line(self):
        for engine, command in self.commands(self.write("many.rmn", program(100000))):
            with self.subTest(engine):
                first, errors, code = self.read_one_line_then_close(command)
                self.assertEqual((first, errors), (b"0", b""))
                self.assert_stopped_like_a_unix_tool(code)

    def test_short_output_that_is_only_written_at_the_end(self):
        for engine, command in self.commands(self.write("few.rmn", program(3))):
            with self.subTest(engine):
                errors, code = self.run_into_closed_pipe(command)
                self.assertEqual(errors, b"")
                self.assert_stopped_like_a_unix_tool(code)

    def test_the_error_message_goes_into_the_closed_pipe_too(self):
        for engine, command in self.commands(self.write("fails.rmn", FAILS)):
            with self.subTest(engine):
                _, code = self.run_into_closed_pipe(command, errors_too=True)
                self.assert_stopped_like_a_unix_tool(code)

    def test_other_commands(self):
        path = self.write("few.rmn", program(3))
        for words in (["ir", path], ["check", path], ["--version"]):
            with self.subTest(words[0]):
                errors, code = self.run_into_closed_pipe([sys.executable, RAMEN, *words])
                self.assertEqual(errors, b"")
                self.assert_stopped_like_a_unix_tool(code)


class CompiledTests(ClosedPipeCase):
    def build(self, lines):
        if ctools is None or ctools.find_zig() is None:
            self.skipTest("zig is not installed")
        path = self.write("p.rmn", program(lines))
        output = os.path.join(self.folder, "p.exe" if os.name == "nt" else "p")
        done = subprocess.run([sys.executable, RAMEN, "build", path, "-o", output],
                              capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return output

    def test_the_reader_stops_after_one_line(self):
        first, errors, code = self.read_one_line_then_close([self.build(100000)])
        self.assertEqual((first, errors), (b"0", b""))
        self.assert_stopped_like_a_unix_tool(code)

    def test_short_output_that_is_only_written_at_the_end(self):
        errors, code = self.run_into_closed_pipe([self.build(3)])
        self.assertEqual(errors, b"")
        self.assert_stopped_like_a_unix_tool(code)

    @unittest.skipIf(os.name == "nt", "Windows has no SIGPIPE")
    def test_even_when_the_parent_ignores_the_signal(self):
        # Python ignores SIGPIPE; restore_signals=False hands that on to the program
        previous = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGPIPE, previous)
        errors, code = self.run_into_closed_pipe([self.build(100000)], restore_signals=False)
        self.assertEqual(errors, b"")
        self.assert_stopped_like_a_unix_tool(code)


if __name__ == "__main__":
    unittest.main()

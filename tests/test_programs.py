"""The two real programs in programs/ must work (no internet needed)."""

import contextlib
import http.server
import io
import os
import threading
import unittest
from unittest import mock

from ramen import run_file
from tests.helpers import ROOT, ProgramHelpers

TODO = os.path.join(ROOT, "programs", "todo.rmn")
FETCH = os.path.join(ROOT, "programs", "fetch.rmn")


class ProgramsTests(ProgramHelpers):
    def run_program(self, path, mode, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            problem = run_file(path, "run", mode, list(args))
        self.assertIsNone(problem)
        return out.getvalue().splitlines()

    def test_todo_list_saves_to_json(self):
        for mode in ("tree", "vm"):
            data = os.path.join(self.folder, f"todo_{mode}.json")
            with mock.patch.dict(os.environ, {"RAMEN_TODO_FILE": data}):
                self.assertEqual(self.run_program(TODO, mode, "list"), ["Nothing to do!"])
                self.run_program(TODO, mode, "add", "buy", "noodles")
                self.run_program(TODO, mode, "add", "boil egg")
                self.assertEqual(self.run_program(TODO, mode, "done", "1"),
                                 ["Done: [x] buy noodles"])
                self.assertEqual(self.run_program(TODO, mode, "done", "9"),
                                 ["Error: there is no task number 9"])
                self.assertEqual(self.run_program(TODO, mode, "remove", "2"),
                                 ["Removed: [ ] boil egg"])
                self.assertEqual(self.run_program(TODO, mode, "list"),
                                 ["1. [x] buy noodles"])
            with open(data, encoding="utf-8") as file:
                self.assertIn('"done": true', file.read())

    def test_fetch_program(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"<html><title> Hello RAMEN </title></html>")

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        lines = self.run_program(FETCH, "vm", url)
        self.assertEqual(lines[0], f"{url} -> status 200, 41 characters")
        self.assertEqual(lines[1], "title: Hello RAMEN")


if __name__ == "__main__":
    unittest.main()

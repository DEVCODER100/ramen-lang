"""ramen test: find files named test_*.rmn and run each one.

A test file passes if it runs to the end without an error. Use 'assert' to
check things:

    assert add(2, 3) == 5, "add should add"
"""

import contextlib
import io
import os
import sys
import time

# Folders that never hold your tests or code
SKIP_FOLDERS = {".git", "__pycache__", "packages", "craftinginterpreters",
                "py-myopl-code", "node_modules", ".venv", "venv", "build", "dist"}


def find_files(paths, ending, prefix=""):
    """Every file under 'paths' (files or folders) that starts with 'prefix'
    and ends with 'ending'."""
    found = []
    for path in paths:
        if os.path.isfile(path):
            found.append(path)
            continue
        for folder, subfolders, names in os.walk(path):
            subfolders[:] = sorted(d for d in subfolders if d not in SKIP_FOLDERS)
            for name in sorted(names):
                if name.startswith(prefix) and name.endswith(ending):
                    found.append(os.path.join(folder, name))
    return found


def main(arguments):
    import ramen  # here, to avoid a circle: ramen.py imports this file

    paths = [a for a in arguments if not a.startswith("-")] or ["."]
    files = find_files(paths, ".rmn", prefix="test_")
    if not files:
        print("No test files found (they are named test_*.rmn).")
        return 0

    failed = 0
    start = time.perf_counter()
    for path in files:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            problem = ramen.run_file(path, "run")
        if problem is None or (problem["type"] == "Exit" and problem["code"] == 0):
            print(f"PASS  {ramen.short(path)}")
            continue
        failed += 1
        print(f"FAIL  {ramen.short(path)}")
        if problem["type"] == "Exit":
            print(f"      the test exited with code {problem['code']}")
        else:
            where = f" (line {problem['line']})" if problem["line"] else ""
            print(f"      {problem['type']}: {problem['message']}{where}")
        shown = output.getvalue().rstrip()
        if shown:
            print("      output:", shown.replace("\n", "\n              "))
    seconds = time.perf_counter() - start
    print(f"\n{len(files) - failed} passed, {failed} failed in {seconds:.2f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

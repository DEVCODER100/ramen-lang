"""Building the generated C with gcc and its memory checkers (STAGE6_DESIGN.md section 9).

AddressSanitizer watches every memory access: using memory after it was freed, freeing it twice,
or reaching past its end stops the program with a report. LeakSanitizer lists at the end every
block nobody freed. UndefinedBehaviorSanitizer stops at undefined C. `zig cc`, which `ramen
build` uses, has no AddressSanitizer, so these builds use the system's gcc; where there is none
(Windows) the tests are skipped.
"""

import functools
import os
import shutil
import subprocess
import sys
import tempfile

from boxobox import ctools

# the flags of `ramen build` (warnings too), but for gcc, easier to debug, and with the checkers
FLAGS = [f for f in ctools.FLAGS if f not in ("-O2", "-mcpu=baseline")] + [
    "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]


def environment(leaks):
    """What to put before the program's name so that it runs with or without the leak check.
    (A program that stops with a runtime error frees nothing, so there is nothing to check.)"""
    return ["env", f"ASAN_OPTIONS=detect_leaks={int(leaks)}"]


def compile_c(c_path, exe_path):
    """(ok, compiler messages), like ctools.compile_c."""
    done = subprocess.run(["gcc", *FLAGS, c_path, "-o", exe_path, "-lm"], capture_output=True,
                          text=True, cwd=os.path.dirname(os.path.abspath(c_path)))
    return done.returncode == 0, (done.stdout + done.stderr).strip()


@functools.lru_cache(maxsize=None)
def problem():
    """None when gcc here can build a program that notices its own leak, else why not."""
    if sys.platform != "linux":
        return "AddressSanitizer is only used on Linux"
    if shutil.which("gcc") is None:
        return "gcc is not installed"
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "leak.c")
        with open(source, "w", encoding="utf-8") as file:
            file.write("#include <stdlib.h>\n"
                       "int main(void) {\n"
                       "    void *volatile block = malloc(10);\n"
                       "    block = 0;\n"
                       "    return block != 0;\n"
                       "}\n")
        ok, messages = compile_c(source, source[:-2])
        if not ok:
            return f"gcc cannot build with AddressSanitizer: {messages[:200]}"
        done = subprocess.run([*environment(True), source[:-2]], capture_output=True)
        if done.returncode == 0 or b"LeakSanitizer" not in done.stderr:
            return f"the leak checker does not work here: {done.stderr[:200]!r}"
    return None

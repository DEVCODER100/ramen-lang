"""`boxobox build` and `ramen build`: a .rmn file -> C -> zig cc -> a program.

This is the build command logic that used to be in ramen.py. It uses ramen's own printing of
problems (`ramen.print_problem`, `describe`, `fill_file`): BOXoBOX imports the language, the
language only calls `command` below, through `ramen.build_with_boxobox`.
"""

import os
import sys

from ramen import describe, fill_file, print_problem

# flags for speed measurements only (CBACKEND.md section 5g): flag -> C macro
# `ramen build` flags for speed measurements only (CBACKEND.md section 5g): flag -> C macro
BENCH = {"--bench-no-overflow": ("RAMEN_NO_OVERFLOW_CHECKS", "overflow checks are off"),
         "--bench-no-positions": ("RAMEN_NO_POSITIONS", "errors show no call trail"),
         "--bench-no-frozen": ("RAMEN_NO_FROZEN_CHECKS", "frozen-list checks are off")}
BENCH_FLAGS = tuple(BENCH)


def build_problem(kind, message, fix):
    problem = describe(kind, message)
    problem["fix"] = fix
    return problem


def parse_build(arguments):
    """`file.rmn [-o out] [--target windows|linux] [--memory-limit MB]` ->
    (path, output, target, memory limit or None), or a problem.
    Without --target the program is for the system `ramen` runs on."""
    from boxobox import ctools
    path, output, target, memory_limit = None, None, ctools.HOST_TARGET, None
    rest = list(arguments)
    while rest:
        word = rest.pop(0)
        if word in ("-o", "--target", "--memory-limit"):
            if not rest:
                return build_problem("UsageError", f"{word} needs a value",
                                     f"Type: ramen build file.rmn {word} ...")
            value = rest.pop(0)
            if word == "-o":
                output = value
            elif word == "--memory-limit":
                if not (value.isascii() and value.isdigit() and 0 < int(value) <= 1_000_000):
                    return build_problem("UsageError", f"bad memory limit {value!r}",
                                         "Give it in MB, a whole number from 1 to 1000000: "
                                         "--memory-limit 2048")
                memory_limit = int(value)
            elif value in ("windows", "linux"):
                target = value
            else:
                return build_problem("UsageError", f"unknown target {value!r}",
                                     "Use --target windows or --target linux.")
        elif path is None:
            path = word
        else:
            return build_problem("UsageError", f"too many files: {word!r}",
                                 "Build one file at a time.")
    if path is None:
        return build_problem("UsageError", "which file?", "Type: ramen build file.rmn")
    if output is None:
        stem = os.path.splitext(os.path.basename(path))[0]
        output = stem + (".exe" if target == "windows" else "")
    return path, output, target, memory_limit


def build_file(path, output, target, flags, memory_limit=None):
    """`ramen build`: the .rmn file -> C -> zig cc -> a program at `output`. Returns None or a
    problem. With --emit-c (or when zig refuses our C) the C file is kept next to it."""
    import shutil
    import tempfile

    from boxobox import cbackend, ctools
    try:
        c_text = cbackend.c_from_file(path, target)
    except cbackend.NotBuildable as refusal:
        return fill_file(refusal.problem, path)
    except cbackend.Unsupported as refusal:
        return build_problem("BuildError", str(refusal),
                             "Use only int, float, bool, str, list, Option and Result in `main` "
                             "and the functions it calls.")
    c_kept = os.path.splitext(output)[0] + ".c" if output.endswith(".exe") else output + ".c"
    defines = [f"-DRAMEN_MEMORY_LIMIT_MB={memory_limit}"] if memory_limit else []
    for flag, (macro, words) in BENCH.items():
        if flag in flags:
            defines.append(f"-D{macro}")
            print(f"ramen build: benchmark build: {words}, results may differ from "
                  f"ramen run", file=sys.stderr)
    with tempfile.TemporaryDirectory() as folder:
        c_path = os.path.join(folder, "program.c")
        with open(c_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(c_text)
        ctools.copy_runtime(folder)
        exe = os.path.join(folder, "program" + (".exe" if target == "windows" else ""))
        try:
            ok, messages = ctools.compile_c(c_path, exe, defines, target)
        except ctools.ZigMissing as missing:
            return build_problem("BuildError", "zig is not installed", str(missing))
        if not ok:
            shutil.copyfile(c_path, c_kept)
            return build_problem(
                "InternalError", "the C compiler refused the C code that ramen made. This is "
                f"a bug in the C backend, not in your program. The C file is kept: {c_kept}\n"
                + messages, "Please report it, with the .rmn file and the C file.")
        if "--emit-c" in flags:
            shutil.copyfile(c_path, c_kept)
        shutil.move(exe, output)
    return None


def run_built(output, target):
    """`ramen build --run`: start the program; its exit code becomes ramen's."""
    import subprocess

    from boxobox import ctools
    sys.stdout.flush()
    if target == "linux":
        problem = ctools.wsl_problem()
        if problem:
            print(f"ramen build --run: cannot start a Linux program: {problem}", file=sys.stderr)
            return 1
        return subprocess.run(ctools.wsl_command([ctools.wsl_path(output)], os.getcwd()))\
            .returncode
    if os.name != "nt":
        print("ramen build --run: a Windows program cannot start here. Use --target linux.",
              file=sys.stderr)
        return 1
    try:
        return subprocess.run([os.path.abspath(output)]).returncode
    except OSError as error:
        if getattr(error, "winerror", None) == 4551:
            print("ramen build --run: Windows refused to start the program (Smart App "
                  "Control blocks programs that are not signed). Use --target linux to run "
                  "it in WSL instead.", file=sys.stderr)
            return 1
        raise


def command(arguments, flags):
    """The whole of `build file.rmn [-o out] [--target ...] [flags]`; the exit code."""
    parsed = parse_build(arguments)
    if isinstance(parsed, dict):
        print_problem("", parsed)
        return 1
    path, output, target, memory_limit = parsed
    problem = build_file(path, output, target, flags, memory_limit)
    if problem:
        print_problem(path, problem)
        return 1
    if "--run" in flags:
        return run_built(output, target)
    print(f"built {output}")
    return 0

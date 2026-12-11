"""Finding zig and running `zig cc` (CBACKEND.md section 5).

Every command is an argument list, never one string through a shell: the project folder has
spaces and brackets in its name. The runtime header `runtime/ramen_rt.h` is copied next to
the C file, so no `-I` path with spaces is needed either.
"""

import glob
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(ROOT, "runtime", "ramen_rt.h")

if os.name == "nt":
    INSTALL_HINT = ("Install zig: type `winget install -e --id zig.zig` in a terminal (or download "
                    "the zip from ziglang.org/download and put its folder on your PATH), then open "
                    "a new terminal. Or set RAMEN_ZIG to the full path of zig.exe.")
else:
    INSTALL_HINT = ("Install zig: download the archive for your system from ziglang.org/download, "
                    "unpack it and put its folder on your PATH, then open a new terminal. Or set "
                    "RAMEN_ZIG to the full path of the zig program.")

# CBACKEND.md section 5b. No fast-math and no contraction: a fused a*b+c or reordered float
# maths would change the last bit, and the output would differ from Python.
FLAGS = ["-std=c11", "-O2", "-mcpu=baseline", "-ffp-contract=off", "-fno-fast-math",
         "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Wconversion",
         "-Werror=implicit-function-declaration",
         "-Wno-unused-label", "-Wno-unused-variable", "-Wno-unused-but-set-variable",
         # `b != b` in a RAMEN program is legal (and a nan test for floats): C must not warn
         "-Wno-tautological-compare"]

# For the tests: any undefined behaviour stops the program at once (no runtime library needed).
SANITIZE = ["-fsanitize=undefined", "-fsanitize-trap=undefined"]
# For the tests: a program that ends while it still holds memory stops with exit code 70, and
# freed memory is overwritten, so that a late use of it is noticed (STAGE6_DESIGN.md section 9).
CHECK_MEMORY = ["-DRAMEN_CHECK_MEMORY"]


class ZigMissing(Exception):
    """zig was not found (RAMEN_ZIG, PATH, or the winget package folder)."""


def find_zig():
    """The full path of zig.exe, or None. Order: RAMEN_ZIG, then PATH, then the folder winget
    installs into (winget does not always put zig on the PATH)."""
    chosen = os.environ.get("RAMEN_ZIG")
    if chosen:
        return chosen if os.path.isfile(chosen) else None
    found = shutil.which("zig")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        pattern = os.path.join(local, "Microsoft", "WinGet", "Packages", "zig.zig_*", "*",
                               "zig.exe")
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[-1]
    return None


# What `ramen build` makes without --target: a program for the system it runs on.
HOST_TARGET = "windows" if os.name == "nt" else "linux"

# On Windows a Windows build is zig's own default; elsewhere zig must be told to cross-compile,
# or it would quietly make a program for this system.
TARGETS = {"windows": [] if os.name == "nt" else ["-target", "x86_64-windows-gnu"],
           "linux": ["-target", "x86_64-linux-musl"]}


# zig on Windows sometimes cannot open one of its own library files for a moment, and the build
# fails although nothing is wrong with the program (RESEARCH_LOG H12). The same command works
# when run again, so this one message, and no other, is tried again.
ZIG_PASSING_ERROR = "checking cache failed: file_open Unexpected"
ZIG_ATTEMPTS = 3


def compile_c(c_path, exe_path, extra=(), target="windows"):
    """Run `zig cc` on one C file. Returns (ok, compiler messages). Raises ZigMissing."""
    zig = find_zig()
    if zig is None:
        raise ZigMissing(INSTALL_HINT)
    c_path, exe_path = os.path.abspath(c_path), os.path.abspath(exe_path)
    command = [zig, "cc", *TARGETS[target], *FLAGS, *extra, c_path, "-o", exe_path]
    for _ in range(ZIG_ATTEMPTS):
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=os.path.dirname(c_path))
        messages = (done.stdout + done.stderr).strip()
        if done.returncode == 0 or ZIG_PASSING_ERROR not in messages:
            break
    return done.returncode == 0, messages


def copy_runtime(folder):
    """Put ramen_rt.h into `folder` (next to the generated C file)."""
    shutil.copyfile(RUNTIME, os.path.join(folder, "ramen_rt.h"))


# ----- WSL: where the Linux programs run (CBACKEND.md section 5h) -----
# On Windows the Linux programs run in WSL. On Linux (for example a CI runner) there is no WSL:
# the same functions run the program directly, so the same tests work on both.

ON_WINDOWS = os.name == "nt"


def wsl_path(path):
    """The WSL form of a Windows path: D:\\a b\\c.rmn -> /mnt/d/a b/c.rmn."""
    path = os.path.abspath(path)
    if not ON_WINDOWS:  # Linux: the path is already right
        return path
    drive, rest = os.path.splitdrive(path)
    if len(drive) != 2 or drive[1] != ":":
        return path.replace("\\", "/")
    return f"/mnt/{drive[0].lower()}" + rest.replace("\\", "/")


def wsl_command(arguments, cwd):
    """The argument list that runs a Linux program in WSL, in the folder `cwd` (a Windows
    path), with no shell in between. On Linux: the arguments themselves (the folder is the
    current folder of the caller, or `cwd` of subprocess.run)."""
    if not ON_WINDOWS:
        return list(arguments)
    return ["wsl.exe", "--cd", os.path.abspath(cwd), "--exec", *arguments]


def run_in_wsl(arguments, cwd, input_bytes=None, timeout=None):
    """Run a Linux program in WSL (on Linux: directly, with `python3` meaning the Python that
    runs this); returns (stdout bytes, stderr bytes, exit code)."""
    if ON_WINDOWS:
        command, folder = wsl_command(arguments, cwd), None
    else:
        command = [sys.executable if a == "python3" and k == 0 else a
                   for k, a in enumerate(arguments)]
        folder = cwd
    done = subprocess.run(command, input=input_bytes, capture_output=True, timeout=timeout,
                          cwd=folder)
    return done.stdout, done.stderr, done.returncode


_WSL_PROBLEM = []


def wsl_problem():
    """None when WSL can run Linux programs and python3 (3.10 or newer); else why not. On
    Linux: None (programs run directly)."""
    if not ON_WINDOWS:
        return None
    if not _WSL_PROBLEM:
        _WSL_PROBLEM.append(_find_wsl_problem())
    return _WSL_PROBLEM[0]


def _find_wsl_problem():
    if shutil.which("wsl.exe") is None:
        return "WSL is not installed (type: wsl --install -d Ubuntu)"
    try:
        out, err, code = run_in_wsl(["python3", "-c", "import sys; print(sys.version_info >= "
                                     "(3, 10))"], ROOT, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"WSL did not start: {error}"
    if code != 0 or out.strip() != b"True":
        return ("WSL has no Linux with python3 3.10 or newer (type: wsl --install -d Ubuntu): "
                + (out + err).decode("utf-8", "replace").replace("\0", "").strip()
                .split("\n")[0][:120])
    return None


def windows_can_run(exe_path):
    """False when Windows refuses to start a program we built (Smart App Control: WinError
    4551), or when this is not Windows. The program is started with no input; it must end at
    once."""
    if not ON_WINDOWS:
        return False
    try:
        subprocess.run([exe_path], capture_output=True, timeout=60, input=b"")
    except OSError as error:
        if getattr(error, "winerror", None) == 4551:
            return False
        raise
    return True

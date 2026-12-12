"""Runs many programs inside WSL in one go, for the random differential tests of the C backend.

Reads JSON from stdin: a list of jobs {"ir": path or null, "exe": [program, args...] or null}.
A job may also have "sanitized": true: the program was built with AddressSanitizer, and it is
checked for leaks only if `ramen run --ir` ended well (tests/asan.py says why).
For each job it runs
  * `ramen run --ir path`: ramen.main in a forked child whose stdout and stderr are files, so
    the bytes and the exit code are exactly what the command line gives, without starting
    Python again for every program (that would take minutes in WSL);
  * the compiled program, as a normal process.
Writes JSON to stdout: a list of {"ir": [stdout, stderr, code], "exe": [...]}, with the bytes as
latin-1 text. Run it from the project folder: python3 tests/wsl_driver.py < jobs.json

Every program has limits (H20): the interpreter 1 GB of memory, a compiled program 2 GB (none
when built with AddressSanitizer, which reserves far more than it uses), both 64 MB of output
and a time limit. A program that reaches one is reported as a disagreement, so its seed is seen,
and it cannot use up the computer's memory.
"""

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.getcwd())


IR_MEMORY = 1 << 30
EXE_MEMORY = 2 << 30
OUTPUT = 64 << 20
SECONDS = 120
RAN_AWAY = 97  # the exit code of the child when the interpreter ran out of its memory


def limit(memory):
    import resource  # Linux only; a test on Windows imports this file
    if memory:
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT, OUTPUT))
    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))


def read(path):
    with open(path, "rb") as file:
        return file.read(OUTPUT).decode("latin-1")


def run_ir(path, folder):
    """[stdout, stderr, exit code], or None when the program reached a limit."""
    import ramen
    out_path, err_path = os.path.join(folder, "out"), os.path.join(folder, "err")
    sys.stdout.flush()  # or the child would write what is still buffered a second time
    sys.stderr.flush()
    pid = os.fork()
    if pid == 0:  # the child: be `ramen run --ir path`
        code = 0
        try:
            out = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            err = os.open(err_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            os.dup2(out, 1)
            os.dup2(err, 2)
            limit(IR_MEMORY)
            try:
                ramen.main(["run", "--ir", path])
            except MemoryError:
                os._exit(RAN_AWAY)
            except SystemExit as leaving:
                code = leaving.code if isinstance(leaving.code, int) else (
                    0 if leaving.code is None else 1)
        except BaseException:  # a crash of the engine itself: show it like Python would
            import traceback
            traceback.print_exc()
            code = 1
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    if code < 0 or code == RAN_AWAY or max(os.path.getsize(out_path),
                                           os.path.getsize(err_path)) >= OUTPUT:
        return None
    return [read(out_path), read(err_path), code]


def run_exe(arguments, folder, environment=None, memory=EXE_MEMORY):
    out_path, err_path = os.path.join(folder, "exe-out"), os.path.join(folder, "exe-err")
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        try:
            done = subprocess.run(arguments, stdout=out, stderr=err, env=environment,
                                  preexec_fn=lambda: limit(memory), timeout=2 * SECONDS)
            code = done.returncode
        except subprocess.TimeoutExpired:
            return ["", "the compiled program did not stop in time", 98]
    return [read(out_path), read(err_path), code]


def main():
    jobs = json.load(sys.stdin)
    import ramen  # import once, before the first fork
    results = []
    with tempfile.TemporaryDirectory() as folder:
        for job in jobs:
            ir = run_ir(job["ir"], folder) if job.get("ir") else None
            if job.get("ir") and ir is None:  # it ran away: do not run the compiled one
                results.append({"ir": ["", "the program reached a memory or output limit", 97],
                                "exe": ["", "not run", -1]})
                continue
            environment = None
            if job.get("sanitized"):
                leaks = int(ir is not None and ir[2] == 0)
                environment = dict(os.environ, ASAN_OPTIONS=f"detect_leaks={leaks}")
            memory = None if job.get("sanitized") else EXE_MEMORY
            results.append({"ir": ir, "exe": run_exe(job["exe"], folder, environment, memory)
                            if job.get("exe") else None})
    json.dump(results, sys.stdout)


if __name__ == "__main__":
    main()

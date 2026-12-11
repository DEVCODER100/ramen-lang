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
"""

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.getcwd())


def run_ir(path, folder):
    import ramen
    out_path, err_path = os.path.join(folder, "out"), os.path.join(folder, "err")
    pid = os.fork()
    if pid == 0:  # the child: be `ramen run --ir path`
        code = 0
        try:
            out = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            err = os.open(err_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            os.dup2(out, 1)
            os.dup2(err, 2)
            try:
                ramen.main(["run", "--ir", path])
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
    with open(out_path, "rb") as file:
        out = file.read()
    with open(err_path, "rb") as file:
        err = file.read()
    return [out.decode("latin-1"), err.decode("latin-1"), os.waitstatus_to_exitcode(status)]


def run_exe(arguments, environment=None):
    done = subprocess.run(arguments, capture_output=True, env=environment)
    return [done.stdout.decode("latin-1"), done.stderr.decode("latin-1"), done.returncode]


def main():
    jobs = json.load(sys.stdin)
    import ramen  # import once, before the first fork
    results = []
    with tempfile.TemporaryDirectory() as folder:
        for job in jobs:
            ir = run_ir(job["ir"], folder) if job.get("ir") else None
            environment = None
            if job.get("sanitized"):
                leaks = int(ir is not None and ir[2] == 0)
                environment = dict(os.environ, ASAN_OPTIONS=f"detect_leaks={leaks}")
            results.append({"ir": ir, "exe": run_exe(job["exe"], environment)
                            if job.get("exe") else None})
    json.dump(results, sys.stdout)


if __name__ == "__main__":
    main()

"""The `boxobox` command: `boxobox build file.rmn [-o out] [--target windows|linux]
[--memory-limit MB] [--emit-c] [--run]`, the same as `ramen build`."""

import sys

USAGE = ("boxobox build file.rmn [-o out] [--emit-c] [--run] [--target windows|linux] "
         "[--memory-limit MB]\n"
         "          compile a RAMEN program to a native program with zig\n"
         "boxobox --version")


def main(argv=None):
    import ramen
    from boxobox import VERSION, build
    arguments = list(sys.argv[1:] if argv is None else argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    if arguments in (["--version"], ["-V"]):
        print(f"BOXoBOX (compiles RAMEN {VERSION})")
        return
    if not arguments or arguments in (["--help"], ["-h"], ["help"]) or arguments[0] != "build":
        print(USAGE, file=sys.stdout if arguments and arguments[0] in ("--help", "-h", "help")
              else sys.stderr)
        sys.exit(0 if arguments and arguments[0] in ("--help", "-h", "help") else 2)
    flags, rest = ramen.split_flags(arguments[1:])
    sys.exit(build.command(rest, flags))

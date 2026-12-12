# Compiler bug reproducers

## h13_ipsccp.c (RESEARCH_LOG H13, LLVM issue 219503)

2,210 lines: the C that RAMEN's backend made for three random programs (the smallest set out of a
batch of 100 that still fails), with the runtime header pasted in, unused labels removed, and file
paths shortened. It is valid C that LLVM 22 compiles wrongly (and LLVM 23.1.7 compiles correctly).
It is the output of the backend **before** the workaround (the functions are `static`).

    clang-22 -std=c11 -O2 -w h13_ipsccp.c -o repro -lm && ./repro 52

| Compiler | First line printed |
|---|---|
| clang 22.1.2 `-O2`, `-O3`; zig 0.17.1 `cc -O2` | `:` (wrong) |
| clang 22.1.2 `-O1` | `0` (wrong) |
| clang 22.1.2 `-O0`; clang 23.1.7 `-O1` to `-O3`; gcc 15.2 `-O1` to `-O3`; zig 0.16.0 `cc -O2` | `10` (right) |

`h13_interesting.sh` says what makes a version of the file a real reproducer (it needs clang-22 and
gcc; it reads `repro.c`): clang `-O2` prints `:`; gcc `-O2 -Wall -Werror` compiles it and prints
`10`; the address and undefined-behaviour sanitizers of both gcc and clang are silent; and clang's
MemorySanitizer finds no uninitialised read.

**A shorter version was tried and thrown away.** cvise shrank the file to 573 lines, but clang's
AddressSanitizer then found an out-of-bounds read that gcc's had missed, and the file also had
uninitialised variables and calls with the wrong number of arguments. That is invalid C, so it
proves nothing. The clang sanitizer check was added to the script afterwards. To try again, add
strict warnings (`-Werror=uninitialized -Werror=strict-prototypes`) to the script first.

The test that guards RAMEN itself is `tests/test_c_h13.py`.

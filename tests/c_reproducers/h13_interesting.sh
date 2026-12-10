#!/bin/sh
# cvise interestingness test for RAMEN H13. Run by cvise in a fresh folder holding repro.c.
# Interesting only when: clang -O2 prints the WRONG first line (":"), and the same file is
# a clean program: gcc -O2 -Wall -Werror compiles it and prints "10", gcc ASan+UBSan are
# silent, and clang MemorySanitizer (-O0) finds no uninitialised read.
F=repro.c
clang-22 -std=c11 -O2 -w $F -o c2 -lm 2>/dev/null || exit 1
[ "$(timeout 5 ./c2 52 2>/dev/null | head -n 1)" = ":" ] || exit 1
gcc -std=c11 -O2 -Wall -Werror $F -o g2 -lm 2>/dev/null || exit 1
[ "$(timeout 5 ./g2 52 2>/dev/null | head -n 1)" = "10" ] || exit 1
gcc -std=c11 -O1 -w -fsanitize=address,undefined -fno-sanitize-recover=all $F -o gs -lm 2>/dev/null || exit 1
timeout 20 ./gs 52 >gs.out 2>gs.err
[ "$(head -n 1 gs.out)" = "10" ] || exit 1
grep -q "runtime error\|AddressSanitizer\|LeakSanitizer" gs.err && exit 1
clang-22 -std=c11 -O0 -w -fsanitize=memory $F -o ms -lm 2>/dev/null || exit 1
timeout 20 ./ms 52 >ms.out 2>ms.err
[ "$(head -n 1 ms.out)" = "10" ] || exit 1
grep -q "MemorySanitizer" ms.err && exit 1
# gcc's sanitizers once missed an out-of-bounds read that cvise made: check with clang's too
clang-22 -std=c11 -O0 -w -fsanitize=address,undefined -fno-sanitize-recover=all $F -o cs -lm 2>/dev/null || exit 1
timeout 20 ./cs 52 >cs.out 2>cs.err
[ "$(head -n 1 cs.out)" = "10" ] || exit 1
grep -q "runtime error\|AddressSanitizer" cs.err && exit 1
exit 0

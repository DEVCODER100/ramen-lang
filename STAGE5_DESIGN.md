# Stage 5 design: strings and lists in native code (version 0.6.0)

Status: **approved by Dev** (2026-12-11), with both recommendations and three conditions
(section 10). Written 2026-12-11.

## 1. The goal

Today `ramen build` handles only numbers and bools. After Stage 5 it also handles `str` and
`list[T]`, and a compiled program prints **exactly** what `ramen run --ir` prints: the same
output, the same errors, the same exit code.

| `tests/native/` programs (50) | count |
|---|---|
| build today | 25 |
| new in Stage 5 (use only strings and lists) | 21 |
| also use `Option` / `Result`, so wait for Stage 7 | 4 (`brackets`, `option_find`, `result_parser`, `to_text`) |

## 2. The big new idea: the heap

A number lives in a C variable. A string or a list has no fixed size, so it lives in memory the
program asks for while it runs (the **heap**), and the C variable holds only a **pointer** to it.

For lists that pointer is also what makes aliasing work. After `let mut b = a`, both variables
point at the same list, so `b.append(1)` shows in `a`, as in the interpreter.

## 3. How a string is stored

RAMEN counts **characters** (Unicode code points), not bytes: `len("héllo")` is 5 and
`"héllo"[1]` is `é`. In UTF-8, `é` takes 2 bytes, so "character number 3" is not "byte number 3".

### The options, measured

Reading `s[0]`, `s[1]`, ... to the end, in **nanoseconds per character** (i5-13420H, zig 0.17.1,
`-O2 -mcpu=baseline`, a small C benchmark written for this note):

| String | A: UTF-8, count from the start | B: 4 bytes per character | C: 1, 2 or 4 bytes per character | D: UTF-8 + position table |
|---|---|---|---|---|
| ASCII, any length | 0.7 | 0.6 | 0.8 | 0.7 |
| 1,000 chars, 5% accented | 164 | 0.6 | 0.8 | 8.8 |
| 10,000 chars, 5% accented | 1,512 | 0.6 | 0.8 | 8.9 |
| 100,000 chars, 5% accented | **13,831** | 0.6 | 0.8 | 8.9 |
| 100,000 chars, all emoji | **33,206** | 0.6 | 0.8 | 44 |
| memory for 100,000 ASCII chars | 100 KB | **400 KB** | 100 KB | 100 KB |

Two other measurements: writing a 1,000-character string 100,000 times takes 4 ms when it is
already UTF-8 and 43 ms when it must be converted from B. Building a string with `s = s + c`
20,000 times takes 2 ms at 1 byte per character and 20 ms at 4.

- **A** is what `MEMORY.md` question 4 suggested (with an "all ASCII" shortcut). The shortcut
  works, but one accented letter makes a loop over the string **quadratic**: one pass over
  100,000 characters would take over a second. The interpreter does not have this problem.
- **B** is simple and always fast to index, but uses 4x the memory (and Stage 5 frees nothing).
- **C** is what Python does. Fast and small, but every operation needs three versions, and
  printing must convert.
- **D** is A plus a small table: the byte position of characters 0, 64, 128, ... To find
  character 200, jump to the entry for 192 and walk 8 characters. At most 63 steps, whatever
  the length.

**Choice: D.** ASCII strings are as fast as possible and need no table. Output is written as it
is stored. `==` is a byte comparison, and `<` can be too (in UTF-8, byte order and code point
order are the same). Joining is two memory copies.

### The layout

```c
typedef struct {
    int64_t chars;           /* length in characters: what len() gives */
    int64_t bytes;           /* length in UTF-8 bytes */
    const char *data;        /* the UTF-8 bytes (may contain a 0 byte) */
    uint32_t *table;         /* byte position of characters 0, 64, 128, ...; NULL until needed */
} rt_str;
```

- A RAMEN `str` is an `rt_str *`. Its text never changes, so sharing one is always safe.
- A new string is **one** memory block (header and bytes).
- The table is built **only when a non-ASCII string is first indexed** (Dev's condition), as a
  second block that is kept for the next time. Most strings never need one. An ASCII string
  (`bytes == chars`) never does.
- A literal in the source (`"hello"`) is a fixed value inside the program. It allocates nothing
  (unless it is not ASCII and gets indexed: then its table, once).
- `s[i]` that gives an ASCII character returns one of 128 ready-made strings, so a loop over
  ASCII text allocates nothing.

### String operations

| IR | In C |
|---|---|
| `str.len` | read `chars` |
| `str.get` | check `-len <= i < len` (same `index` error), then find the character |
| `str.concat` | more than 10,000,000 **characters** is the `too_big` error; else copy both |
| `eq ne lt.s le.s gt.s ge.s` | compare the bytes |
| `tostr`, `print` | the interpreter's `show` rules (below) |

### Printing a string inside a list

`print("a")` writes `a`, but `print(["a"])` writes `['a']`: inside a list, a string is shown the
way Python's `repr` shows it. The C code must copy those rules exactly:

- use `'...'`, or `"..."` when the string has a `'` and no `"`;
- write `\\`, `\n`, `\t`, `\r`, and the quote with a backslash;
- write a character that cannot be printed as `\x00`, `​` or `\U000e0001`.

Which characters "cannot be printed" comes from the Unicode tables, and these differ between
Python versions. So `cbackend.py` asks the Python that is doing the build (`str.isprintable`)
and puts that table into the program. The compiled program then always matches the interpreter
on the same computer.

**Windows:** output is UTF-8, so the program sets the console to UTF-8 while it runs and puts the
old setting back at the end. Output sent to a file or pipe needs nothing.

## 4. How a list is stored

```c
typedef struct {
    int64_t length;
    int64_t capacity;        /* room for this many before it must grow */
    bool frozen;
    int64_t *items;          /* the type of the items: here list[int] */
} list_i64;
```

A RAMEN list is a pointer to this header. The items are in a second block, so the list can grow
(capacity doubles) while every alias keeps pointing at the same header.

### One C type for each list type

`list[int]` holds `int64_t`, `list[str]` holds `const rt_str *`, `list[list[int]]` holds
`list_i64 *`. The code is written **once**, as a C macro in the runtime, and the backend writes
one line for each list type the program uses, inner types first:

```c
RT_LIST(list_i64,      int64_t,    rt_i64_eq,   rt_i64_show,   rt_i64_freeze)
RT_LIST(list_list_i64, list_i64 *, list_i64_eq, list_i64_show, list_i64_freeze)
```

Each line makes `new`, `push`, `get`, `set`, `pop`, `copy`, `eq`, `show` and `freeze` for that
type. If the backend mixes two types up, the C compiler refuses the program. The alternative
(one list type holding "any value") is slower and finds such mistakes only while running.

These functions are not `static` (the H13 workaround). The generated RAMEN functions stay as
they are.

### Frozen

- `list.push`, `list.set` and `list.pop` check the flag **first**, then the index, in the same
  order as the IR interpreter, so the same error appears. `--bench-no-frozen` now really turns
  this check off.
- `freeze` makes a deep copy with every list inside marked frozen. A list that is **already**
  frozen is not copied again: it can never change, so no program can tell. `SPEC.md` section 6
  says the interpreter shares it too.
- `list.is_frozen` reads the flag; the `let_mut_frozen` and `give_frozen` errors work as in the IR.

### Errors

`index` and `pop_index` need two numbers filled in while running. `frozen`, `let_mut_frozen`,
`give_frozen` and `empty` need a name that is known at build time, so their full text goes in the
table of error sites. Traceback, `-->` line, `^` and `Fix:` stay byte for byte the same.

### Deeply nested lists

`==`, printing and `freeze` call themselves once for each level of nesting. A segfault is not
possible in practice, because the depth of a list is fixed by its **type**, which is written (or
inferred) in the source. I tested a program that builds one level per line: it works at 1,500
levels, and at 2,000 the front end already stops with `the program is nested too deeply`, before
anything is built or run. 2,000 levels of C calls are far inside the C stack. So no new limit is
needed, and the question of one fixed limit for all engines stays open, unchanged.

## 5. Memory: never free, but count

As `MEMORY.md` recommends, and as your prompt expects:

- All heap memory comes from one function, which counts **blocks made, blocks freed** (0 in
  Stage 5) **and bytes in use**. With the environment variable `RAMEN_MEMORY_REPORT=1`, the
  program writes these numbers to stderr when it ends. Stage 6 must bring "made minus freed" to 0.
- The one thing given back: when a list grows, its old item block (nothing else points to it).
- There is a **cap**, 1 GB by default, changed with `ramen build --memory-limit MB`. Past it the
  program stops with a normal RAMEN runtime error: stdout is flushed first, then the traceback,
  a message that gives the cap and says that compiled programs are limited until Stage 6 adds
  freeing, a `Fix:` line that says how to raise the cap, and exit code 1. `SPEC.md` lists it in
  Known gaps as "until Stage 6". The tests check that no test program and no random program comes
  near the cap.

## 6. IR change: one new instruction, `list.copy`

`for x in xs` loops over a copy of the list. Today the IR builds that copy with a loop of
`list.get` and `list.push`. The new instruction does it in one step:

```
dst = list.copy xs        list<T> -> list<T>    a new, changeable list with the same items
```

It cannot trap. In C it is one `memcpy`. It goes in as its own first commit with `irverify.py`,
`irinterp.py`, `irprint.py`, `IR.md`, `lower.py` and tests, and every program must print the same
as before. No other IR change is needed: `trap internal` (after a `match` with no way to miss)
is translated to a C "this cannot happen" stop.

## 7. The 10 questions of MEMORY.md

| # | Question | Answer |
|---|---|---|
| 1 | Too much memory? | A C-only `out of memory` error, exit code 1 (approved, section 10) |
| 2 | The cap? | 1 GB, changeable at build time (approved) |
| 3 | How do values look in C? | One C type per RAMEN type (section 4) |
| 4 | How are strings stored? | UTF-8. **Changed:** a position table instead of only an "all ASCII" flag, because the flag alone makes non-ASCII loops quadratic (section 3) |
| 5 | May `freeze` skip a copy nobody can see? | Yes. Stage 5 skips it only for an already frozen list. The fresh-literal case can wait until a measurement says it matters |
| 6 | Add `list.copy`? | Yes (section 6) |
| 7 | `s += x` in a loop is quadratic | Accept in Stage 5, measure, decide in Stage 6 |
| 8 | The memory check for Stage 6? | Counter ends at 0, plus a mode that overwrites freed blocks. The counter is built now |
| 9 | Order of work | strings, `list[int]`, `list[float]`, `list[str]`, nested lists. `Option`/`Result` in Stage 7 (section 10) |
| 10 | Compiled programs use more memory than the interpreter, until Stage 6? | Yes, written in `SPEC.md` |

These are recorded in `RESEARCH_LOG.md` as D46 to D56.

## 8. How it will be tested

1. **Runtime against Python.** `runtime/test_rt.c` does string and list operations on many
   random values and Python says what the answers must be. `repr` is checked on **every**
   Unicode code point.
2. **Differential.** All 46 buildable `tests/native/` programs, byte for byte against
   `ramen run --ir`. The 4 others must still be refused with a clear message.
3. **Random programs.** `tests/fuzzgen.py` extended to strings and lists in compiled code
   (including non-ASCII text, aliasing, frozen lists and error cases): at least 2,000 programs,
   0 disagreements.
4. **Limits.** The `out of memory` stop (with a small cap, so the test is quick), the 10,000,000
   limit of `+`, the 1,000,000 limit of `range`.
5. All C builds in the tests stay warning-free, and the runtime tests keep the
   undefined-behaviour sanitizer. Every bug found gets a regression test and a log entry.

## 9. Order of work

Each step ends with the full tests and a commit, on branch `stage5-strings-lists`.

1. `list.copy` in the IR.
2. Runtime: memory counter and strings, with tests.
3. Runtime: lists, with tests.
4. Backend: strings, then lists, then nested lists.
5. Differential and random tests.
6. Speed table, `STAGE5_REPORT.md`, `SPEC.md` and `CBACKEND.md`, merge, tag `v0.6.0`, CI green.

## 10. Dev's answers (2026-12-11)

1. **A compiled program may stop with "out of memory"**: yes, 1 GB cap, `--memory-limit` to
   raise it. Conditions: the error is a clean RAMEN runtime error that says compiled programs are
   limited until Stage 6 adds freeing, gives the cap, and says how to raise it at build time; exit
   code 1; stdout flushed first; a test; an entry in `SPEC.md` Known gaps "until Stage 6"; no
   normal test or random program may hit the cap.
2. **`Option` and `Result` stay in Stage 7.**
3. **The position table is built only when a non-ASCII string is first indexed**, not for every
   string (section 3 was changed for this).

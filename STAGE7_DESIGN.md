# Stage 7 design: Option and Result in compiled programs (version 0.8.0)

Written 2026-12-12, before any code. Stage 7 is the last stage of the long run.

## 1. The goal

After Stage 5 and 6 the C backend translates numbers, strings and lists, and refuses what is
left of Native subset v1: `Option[T]`, `Result[T, E]`, and the `match` that takes them apart.
Four programs in `tests/native/` (`brackets`, `option_find`, `result_parser`, `to_text`) are
refused for this reason (`NOT_YET` in `tests/test_c_backend.py`).

After Stage 7:

- **Everything `ramen check --native` marks compilable also builds**, and runs with the same
  bytes as `ramen run --ir` (output, error text, exit code). A coverage test says so:
  *compilable but not buildable* must be 0.
- `Some`, `None`, `Ok`, `Err`, `match` on them and on literals, `==`, `str(x)` and `print` work
  and print exactly like the interpreter (`Some('a')`, `Err(Ok(1))`, ...).
- Memory is managed as in Stage 6: every compiled program ends with 0 live allocations,
  including lists inside Options and Results and the other way round. Sanitizers stay clean.

## 2. What is already there

The IR already has the instructions (IR.md, "Option and Result"): `some`, `none`, `ok`, `err`,
`is_some`, `is_ok`, `unwrap`, `unwrap_err`. The lowering turns `match` into `is_some` / `is_ok`
/ `eq` tests and `unwrap` / `copy` bindings; the IR interpreter runs them. The verifier knows
the types. **So Stage 7 needs no change to the IR**: only the C backend (`cbackend.py`) and the
runtime (`runtime/ramen_rt.h`). If a bug shows that the IR needs a change, it goes in a commit
that also changes `irverify.py`, `irinterp.py`, `irprint.py`, `IR.md` and the tests.

## 3. The representation: a small struct, passed by value

Dev's words: "tagged structs per type used". For each Option or Result type the program uses,
the backend writes one C struct:

```c
typedef struct { bool some; T value; }            opt_T;        /* Option[T]    */
typedef struct { bool ok;   T value; E error; }   res_T_E;      /* Result[T, E] */
```

Only the field of the active side means anything; the other one is all zero bits. A struct is
copied by value, like an `int64_t`. There is **no allocation** for an Option or a Result
itself: `Some(3)` costs nothing. Names are built from the types, inner types first:
`opt_i64`, `opt_str`, `list_opt_i64` (a list of `Option[int]`), `opt_list_i64` (an
`Option[list[int]]`), `res_i64_str`, `res_opt_i64_str`.

Why not a heap block with a count, like a list? An Option has no identity: nobody can change it
in place, so sharing buys nothing, and a block would cost an allocation for every `Some`. By
value is also the shape `match` wants (`o.some`, `o.value`).

Why not a `union` for `Result`? Both sides in one struct is one line less to get wrong, and the
size does not matter at this scale. `-Wall -Wextra -Wpedantic` stay on.

## 4. Memory: a struct owns what is inside it

**A slot that holds a struct owns one count on the counted thing inside its active side.** That
is the Stage 6 rule ("every slot holds one count on its value"), one level down. So:

| Type | Counted? |
|---|---|
| `Option[T]` | if `T` is counted (a string, a list, or an Option / Result with one inside) |
| `Result[T, E]` | if `T` or `E` is counted |
| `Option[int]`, `Result[int, float]` and so on | **no**: they are plain values, nothing to count |

So `Option[int]` pays nothing for memory management, as `int` does not. For a counted type the
backend uses the same `store` and `leave` as for strings and lists, with these helpers (made
once per type, by two macros in the runtime, like `RT_LIST`):

| Helper | What it does |
|---|---|
| `O_retain(o)` | retain the thing inside the active side; give `o` back |
| `O_release(o)` | release it |
| `O_move(old, new)` | release `old`, give `new` |
| `O_eq(a, b)` | same side, and the insides equal (a `None` equals a `None`); like `values.equal` |
| `O_show(buf, o)` | `None`, `Some(` inside `)`, `Ok(...)`, `Err(...)`. The inside is shown the way it is inside a list (a string has quotes) |
| `O_freeze(o, site)` | the same side with the inside frozen (a deep copy where there is a list); gives a counted result |
| `O_some(x)`, `O_none()`, `R_ok(x)`, `R_err(e)` | make a struct. `x` must already be counted for the new struct |

`Some(x)`: if `x` is counted and is some slot's value, the new struct needs its own count, so
the backend writes `O_some(retain(x))`. `unwrap` gives the struct's own inside, so the slot that
receives it retains it (`new=False` in `FunctionWriter.store`, as for `list.get`). A function
that gets an Option as a parameter does not count it, as for lists (it is borrowed; it is
counted only if the function writes to that parameter).

A list of Options (`list_opt_str`) is made by the same `RT_LIST` line as any list, with the
Option's helpers as `EQ SHOW FREEZE RETAIN RELEASE`. This is why the helpers have the same
shape as the string and list ones.

The slot starts as `{0}` instead of `0` when its type is a struct (a zero struct is a `None` or
an `Err` with nothing inside; releasing it does nothing).

## 5. Cycles

The Stage 6 claim: nothing can contain itself. For Option and Result it holds for the same
reason (the inside always has a smaller type), and now also by construction: a struct is a
value, so even if it held a pointer to a list, only a *list* can be pointed to twice. The
existing `tests/test_no_cycles.py` already has the Option / Result programs and the verifier
check; they must stay as they are (its "through Some" program stays refused). I will add one
test that the verifier still refuses `list.push xs, Some(xs)` after this stage.

## 6. How each instruction becomes C

| IR | C |
|---|---|
| `d = some a` | `d = O_move(d, O_some(retain(a)))` (no retain and no move for an uncounted type: `d = O_some(a)`) |
| `d = none` | `d = O_move(d, O_none())` |
| `d = ok a`, `d = err a` | likewise with `R_ok` / `R_err` |
| `d = is_some a`, `is_ok a` | `d = a.some`, `d = a.ok` |
| `d = unwrap a` | `d = move(d, retain(a.value))`, for a Result the `ok` side |
| `d = unwrap_err a` | the same with `a.error` |
| `d = eq a, b` / `ne` | `O_eq(a, b)` (negated for `ne`) |
| `d = tostr a`, `print a` | the same text buffer as for lists: `O_show(&rt_text, a)` |
| `d = freeze a` | `d = move(d, O_freeze(a, site))` |
| `copy`, `call`, `ret`, `list.*` | unchanged: they already work through `counted()` and the helpers |

`unwrap` is only emitted after the test, so it has no check in C (the IR interpreter traps with
`internal` if the lowering is ever wrong; a C program would read a zero). No new trap kinds.

## 7. How it will be tested

1. The four refused programs build and match `ramen run --ir` byte for byte, and are removed
   from `NOT_YET` (which becomes empty: the test that says what is refused changes to say that
   nothing in `tests/native/` is).
2. **Coverage test** (`tests/test_c_coverage.py`): for every `.rmn` file in `examples/` and
   `tests/native/`, and every function `nativecheck` marks compilable, the lowered function
   must be translated by `cbackend` and the C compiled without a warning (`compilable but not
   buildable` = 0). This needs a way to translate functions that `main` does not call
   (a keyword `everything=True` of `cbackend.generate`).
3. **Corner programs** in `tests/test_c_memory.py` (so they also run under AddressSanitizer):
   an Option of a list, a list of Options of strings, `Result[str, str]` through a function,
   `x = Some(x.unwrap)`-like moves, `match` binding a string and then rebinding, an Option in an
   Option, a returned Option from inside a loop, `Err` of a list, a list of Results that is
   popped and set.
4. **Random programs**: a new generator `tests/fuzzgen_options.py` (strings, lists, Options and
   Results, `match` on them, shared and frozen lists inside), run by `fuzz_long.py --kind
   options`, 300 seeds in the normal test run, thousands in the long run, and 200 under
   AddressSanitizer. Every program is also run by the leak check build.
5. The existing differential, string-and-list and number fuzz tests stay as they are and must
   still pass.

## 8. Small fixes in this stage

- `ramen build` says in its help text "(int, float, bool only)", which has been wrong since
  Stage 5. It will say what is true, with a test (`tests/test_usage_text.py`) that the text
  does not say "only" about the types.
- `HANDOFF.md` lists the 1,000-level nesting limit (D66) as the first thing after Stage 7. It is
  **not** done in this stage.

## 9. Order of work

1. This note, committed.
2. Runtime: `RT_OPTION` and `RT_RESULT`, tested by `runtime/test_rt.c` with scripts against
   Python (like the list ones).
3. Backend: types, instructions, helpers; the four programs build.
4. Corner programs, coverage test, AddressSanitizer.
5. The generator and its random runs.
6. Speed table against Stage 6, long random run, documents, report, `FINAL_SUMMARY.md`,
   `MORNING_NOTES.md`, merge into local `master`, local tag `v0.8.0`. **Nothing is pushed**
   (Dev's instruction for this night), so CI is not checked: the report says so.

## 10. Decisions

| # | Decision | Why |
|---|---|---|
| D68 | `Option` and `Result` are structs passed by value, with a tag; no heap block | No identity to share, no allocation for `Some(3)`; the uncounted ones cost nothing for memory |
| D69 | No IR change | The instructions, the verifier rules and the interpreter are already there since 3c |
| D70 | A struct owns one count on the counted thing inside; the Stage 6 rules are unchanged | One rule for strings, lists and structs; the same `store` and `leave` |
| D71 | `Result` keeps both sides in the struct (no union) | Simpler and obviously right; size does not matter here |
| D72 | The coverage test translates every compilable function, not only those reachable from `main` | "Compilable but not buildable is 0" is about functions, not programs |

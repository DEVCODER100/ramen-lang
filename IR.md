# RAMEN IR: design (Step 3, part 3a)

Status: **ACCEPTED** (the author accepted every recommendation in section 9). Implemented in part
3a: `ir.py` (data), `irverify.py` (verifier), `irprint.py` (text, JSON, parser). Lowering from the
typed tree (`lower.py`) and the IR interpreter (`irinterp.py`) came in 3b (the core) and 3c (str,
lists, Option, Result, `match`): since v0.4.0 every compilable function is lowered.

## 0. What is an IR, and why have one?

Today RAMEN has three ways to run a program: the tree walker, the bytecode VM, and the old
integer-only LLVM backend. Each one reads the **typed tree** (a tree that looks like the source:
`if` inside `while` inside `fn`, with expressions nested inside expressions) and has to
understand all of RAMEN's rules again: overflow, floor division, `and`/`or`, `match`, frozen
lists...

An **IR** (intermediate representation) is a second, much simpler form of the same program,
sitting between the typed tree and the machine:

```
RAMEN source -> typed tree -> IR -> C (Step 4)  / LLVM (maybe later)
                              |
                              +-> IR interpreter (part 3b): the "reference executor"
```

The IR has **no nested expressions, no `while`, no `match`, no `and`/`or`**. A program is a
list of tiny steps and jumps. Every rule of RAMEN (what overflows, what traps, what the error
text is) is written out as a visible instruction, so a backend only has to translate small
steps and never has to know RAMEN's source rules. The IR is also fully typed: every slot and
every operand has one of a few known types.

The IR covers exactly **Native subset v1** (SPEC.md section 12), the thing `ramen check
--native` calls compilable.

## 1. The form: basic blocks, three-address code, named slots

A **function** is a list of **basic blocks**. A basic block is a straight line of instructions
that you can only enter at the top and can only leave at the bottom. The last instruction of a
block, the **terminator**, says where to go next. There are exactly four terminators:

| Terminator | Meaning |
|---|---|
| `jump L` | go to block `L` |
| `branch c, L1, L2` | if the bool `c` is true go to `L1`, else to `L2` |
| `ret v` / `ret` | leave the function (with a value, or with nothing for `-> None`) |
| `trap kind ...` | stop the program with a runtime error |

Every other instruction does **one** thing and has at most one result ("three-address code":
`dst = op a, b`). Example, `fn fib(n: int) -> int` (text form, see section 7):

```
fn fib(n: i64) -> i64
  local t0: bool
  local t1: i64
  local t2: i64
  local t3: i64
  local t4: i64
  local t5: i64
entry:
  t0 = lt.i n, 2
  branch t0, base, rec
base:
  ret n
rec:
  t1 = sub.i n, 1 @ line 4
  t2 = call fib(t1) @ line 4
  t3 = sub.i n, 2 @ line 4
  t4 = call fib(t3) @ line 4
  t5 = add.i t2, t4 @ line 4
  ret t5
```

**Named, typed local slots (not SSA).** Each function declares its slots: its parameters, every
source variable (`let`, `let mut`, loop variables), and temporaries (`t0`, `t1`...). A slot
has one type for the whole function and can be assigned many times. That is how a `while`
loop counter works: `i = add.i i, 1`.

### SSA versus this (in simple words)

**SSA** ("static single assignment") is a rule: every slot is assigned **exactly once**. A
loop counter then cannot be updated, so you make a *new* name each time around and write
`i2 = phi(i0, i3)` at the top of the loop ("`i2` is `i0` if we came from outside, `i3` if we
came around"). SSA makes many optimisations (removing dead code, constant folding, finding
repeated computations) much easier, because each name means exactly one value.

| | Slots, assigned many times (proposed) | SSA |
|---|---|---|
| Lowering from the tree | Easy: `x = x + 1` is one instruction | Harder: needs `phi` and a pass to place them |
| Writing IR by hand in tests | Easy to read and write | `phi` is confusing for beginners |
| Verifier | "defined before use on every path" (a small dataflow pass) | "each name assigned once, and defined where used" |
| Optimising | Weaker (but C compilers and LLVM do their own SSA anyway) | Stronger |
| Backends | C: one C variable per slot, trivially. LLVM: needs `alloca` + `mem2reg`, a known standard trick | LLVM: direct. C: needs `phi` elimination |

**Trade-off:** slots make lowering, tests and the C backend simplest, and nothing in the plan
(C via `zig cc`) benefits from SSA, because the C compiler optimises anyway. SSA can be added
**later as a pass** (IR -> SSA IR, with the same instructions plus `phi`); nothing here
prevents that. **Recommendation: slots, no SSA.**

## 2. Types in the IR

| IR type | RAMEN type | Notes |
|---|---|---|
| `i64` | `int` | signed 64-bit |
| `f64` | `float` | IEEE 754 double |
| `bool` | `bool` | |
| `str` | `str` | immutable text, indexed and measured in **characters** (Unicode code points), like the interpreter |
| `list<T>` | `list[T]` | growable, bounds-checked, **by reference** (see section 5, frozen) |
| `option<T>` | `Option[T]` | `some v` or `none` |
| `result<T,E>` | `Result[T, E]` | `ok v` or `err e` |
| `unit` | the result of `-> None` | one value, has no operations; only for call results and `ret` |

`T` and `E` are themselves IR types, nested as deep as needed. There are no classes, dicts,
functions-as-values or unknown types (those are not in the subset). Every operand is either a
**slot** or a **constant** (`5`, `2.5`, `true`, `"hi"`); a constant's type is fixed by where it
is used, and the verifier checks it. So there is no separate `const` instruction.

## 3. Semantics made explicit (nothing hidden inside an instruction's name)

The rules are the interpreter's, and SPEC.md is the source of truth.

- **Checked integer arithmetic.** `add.i sub.i mul.i neg.i` compute in exact arithmetic and
  **trap `overflow`** if the result is outside -2^63 .. 2^63-1. Nothing wraps.
- **Floor division and remainder.** `floordiv.i` and `mod.i` round **down** (like Python): `-7 // 2
  = -4`, `-7 % 3 = 2`, and always `a == (a // b) * b + a % b`. They **trap `div_zero`** when the
  divisor is 0, and `floordiv.i` traps `overflow` for `MIN // -1`. (A C backend must *not* use C's
  `/` and `%` directly: C truncates toward zero.)
- **`/`** always gives a float: `truediv.i a, b` takes two ints and gives an `f64`, with the *exact*
  result Python gives for ints (not `float(a) / float(b)`, which can differ for numbers above
  2^53). `div.f` takes two floats. Both trap `div_zero` when the divisor is zero (also `0.0`).
- **Floats.** `add.f sub.f mul.f neg.f div.f floordiv.f mod.f`: plain IEEE arithmetic; no
  overflow trap (a too-big result is `inf`); NaN is not equal to itself. Mixed int/float
  expressions get an explicit `i2f` first.
- **Bounds-checked indexing.** `list.get`, `list.set`, `str.get` take the index as written
  (negative counts from the end, as the interpreter defines it) and **trap `index`** when it is
  outside `-len .. len-1`. The check is part of the instruction, not left to the backend.
- **Traps.** A trap has a **kind**, the source **line** and **column**, and (for some kinds) the
  numbers it needs for its message. Every instruction that can trap carries its source position
  (`@ line 4`). Section 4 lists the kinds.

## 4. Runtime errors in compiled programs: same error?

Today a failing RAMEN program prints (SPEC.md and `ramen.py`):

```
Traceback (most recent call last):          <- the chain of calls, one pair of lines per call
  File "t2.rmn", line 4, in <program>
    main()
RuntimeError: index 5 is out of range (length is 2)
  --> t2.rmn, line 3, column 13 (in main)   <- file, line, column, function
        print(xs[5])                         <- the source line and a ^ under the column
                ^
Fix: Use an index from 0 to the length minus one.   <- a hint chosen from the message
```

and the exit code is 1. There are three levels of "same":

| Level | What matches | What the compiled program needs | Cost |
|---|---|---|---|
| A | message text, line, exit code 1 | the trap kind, the numbers, the line | tiny: a `trap` carries them |
| B | + column, function name, source line with `^`, the `Fix:` hint | also the column and function name in every trapping instruction, the source text (or file path) available at run time, the table of hints | small to medium: bigger binaries, a hint table to share with `ramen.py` |
| C | + the whole traceback | a "shadow call stack" of call-site lines, pushed and popped on **every call** | real: a slower call, plus extra memory |

**Recommendation: YES, same message, same line, same exit code (level A), and make the IR
carry line AND column on every trapping instruction, so level B is possible later without
changing the IR.** Level C is optional and can be a build flag. The interpreter stays the source
of truth: tests compare the IR interpreter and later the compiled program with it on the first
line of the error (`RuntimeError: ...`), the line number and the exit code.

**A thing this exposes:** the interpreter stops a program whose calls are nested more than **100**
deep (`MAX_DEPTH = 100`): "too many calls inside each other (does 'f' ever stop?)". A compiled
program that has no such limit would run a program that the interpreter rejects (and would
crash with a segfault on infinite recursion instead of a clean error). To be identical, `call`
must count the depth, which costs a counter on every call. See question 7b.

### Trap kinds (all of them, copied from the interpreter; the exact text is checked in 3b/3c)

| Kind | Message | When |
|---|---|---|
| `overflow` | `integer overflow (ints are 64-bit: -9223372036854775808 to 9223372036854775807)` | checked `i64` arithmetic, `f2i`, `round`, a literal too big |
| `div_zero` | `division by zero` | `/`, `//`, `%`, ints and floats |
| `index` | `index {i} is out of range (length is {n})` | `list.get`, `list.set`, `str.get` |
| `pop_empty` | `pop failed: cannot pop from an empty list` | `list.pop` |
| `pop_index` | `pop failed: pop index {i} is out of range (length is {n})` | `list.pop` with an index |
| `frozen` | `cannot change '{name}': the value is frozen` (`cannot change a value: ...` when name is `""`) | `list.set`, `list.push`, `list.pop` on a frozen list (section 5) |
| `let_mut_frozen` | `cannot make '{name}' with 'let mut': the value is frozen` | a `trap` after `list.is_frozen` (3c) |
| `give_frozen` | `cannot give '{name}' a frozen value: it must stay changeable` | a `trap` after `list.is_frozen` (3c) |
| `empty` | `{name} needs at least one value` | a `trap empty "min"` (or `"max"`) after testing `list.len == 0`, for `min(xs)` / `max(xs)` (added in 3c, author's decision) |
| `range_step` | `range step cannot be 0` | `range.len` |
| `range_big` | `range is too big (limit 1000000)` | `range.len` |
| `too_big` | `the result is too big (limit 10000000 items)` | `str.concat` (and later list `+`) |
| `convert` | `cannot turn {x} into a float / an int` | `int(str)`, `float(str)`, and `f2i` of `nan` / `inf` |
| `too_deep` | `too many calls inside each other (does '{f}' ever stop?)` | `call` at depth 100 |

## 5. A rule that is not in the plan: **frozen lists**

SPEC.md section 6: `let xs = [1, 2]` makes a **frozen deep copy**, and *changing* a frozen list
is the runtime error `cannot change 'xs': the value is frozen`. `let mut` lists can be changed
and are never frozen. Strict types do **not** say which a list is: `fn grow(xs: list[int])`
can be called with a frozen list or with a changeable one, and the answer is only known at run
time. So a list value in the IR carries a **frozen flag**, and:

- `let x = <value with a list in it>` lowers to `freeze` (a deep copy in which every list is
  marked frozen; a backend may skip the copy when the source is a fresh literal, which is
  invisible to the program). **Changed in 3c** (author's decision): it was `list.freeze`, typed
  `list<T>` only, but `let` freezes **through** `Some`/`Ok`/`Err` too (`let o = Some(m)`, then
  `m.append(2)` must not show in `o`), so the instruction is now `freeze` and takes any type
  (on a value with no list in it, it is a plain copy; lowering only emits it when there is one).
- `let mut x = <list>` keeps the same list (no copy), but the interpreter **refuses a frozen
  one** (`cannot make 'x' with 'let mut'`), and so does `x = <list>` for a `let mut x`
  (`cannot give 'x' a frozen value`). Whether a list is frozen is only known at run time (a
  parameter can be either), so **3c added** (author's decision) `dst = list.is_frozen xs` (no
  trap) and the trap kinds `let_mut_frozen` and `give_frozen`: lowering emits
  `t = list.is_frozen v; branch t, frozenN_trap, frozenN_ok` and `frozenN_trap: trap
  let_mut_frozen "x" @ line col`. A new list literal is never frozen, so it needs no test.
  Only a value of type `list<T>` is checked: `Some(frozen list)` itself is not frozen.
- `list.set`, `list.push` and `list.pop` check the flag and trap `frozen`, using the *name of
  the variable the change went through* (an operand of the instruction, a string constant):
  the first name of `xs[0][1]`, a parameter name, ... When there is no name
  (`make().append(3)`), the name is `""` and the message says `cannot change a value` (3c,
  author's decision; the verifier accepts `name=""`).

Strings, numbers and `bool` need nothing (they cannot be changed). In `Option[list[int]]` the
inside list follows the same flag.

This is the biggest hidden rule in the subset. I propose to put it in the IR from the start
(question 8), because adding a flag later changes every list instruction.

## 6. The instruction list

`dst = ...` means the instruction has a result stored in the slot `dst`. `@ line N col M` means it carries
a source position because it can trap. Since Part 4b **every** instruction carries at least a
`@ line N` (an instruction with no position of its own gets the line of its statement, with no
column), so a refusal or an error can always name the real line; `name="x"` is the variable a list change went through. Operands: slot or constant.

**Data**

| Instruction | Type rule | Traps |
|---|---|---|
| `dst = copy a` | `a: T` -> `dst: T` (also loads constants) | |
| `dst = i2f a` | `i64` -> `f64` | |
| `dst = f2i a` | `f64` -> `i64`, **truncates toward zero** (`int(x)`) | `convert` (nan, inf), `overflow` |
| `dst = round a` | `f64` -> `i64`, halves to even (`round(x)`) | `convert`, `overflow` |

**Integer, checked** (`.i`): `add.i sub.i mul.i floordiv.i mod.i` : `i64, i64 -> i64`;
`neg.i : i64 -> i64`; `truediv.i : i64, i64 -> f64`. Traps as in section 3.

**Float** (`.f`): `add.f sub.f mul.f div.f floordiv.f mod.f : f64, f64 -> f64`; `neg.f`.
Traps: `div_zero` for `div.f floordiv.f mod.f`.

**Comparison and logic** (all `-> bool`, no traps)

| Instruction | Operand types |
|---|---|
| `lt.i le.i gt.i ge.i` | `i64, i64` |
| `lt.f le.f gt.f ge.f` | `f64, f64` |
| `lt.s le.s gt.s ge.s` | `str, str` (by character code, like the interpreter) |
| `eq a, b` / `ne a, b` | any **same** type `T` (deep, structural; floats: NaN != NaN) |
| `not a` | `bool` |

`and` / `or` are **not** instructions: they are branches (section 8).

**Strings**

| Instruction | Type rule | Traps |
|---|---|---|
| `dst = str.concat a, b` | `str, str -> str` | `too_big` |
| `dst = str.len a` | `str -> i64` (characters) | |
| `dst = str.get a, i` | `str, i64 -> str` (one character) | `index` |
| `dst = tostr a` | any type but unit `-> str` (`str(x)`, same text as `print` gives; strings quoted inside lists, `Some`, `Ok`, `Err`). **Widened in 3c** (author's decision): it took only `i64 / f64 / bool / str` | |

**Lists** (`list<T>`)

| Instruction | Type rule | Traps |
|---|---|---|
| `dst = list.new` | `-> list<T>` (empty, changeable; `T` is the type of `dst`) | |
| `list.push xs, v name="xs"` | `list<T>, T` | `frozen` |
| `dst = list.get xs, i` | `list<T>, i64 -> T` | `index` |
| `list.set xs, i, v name="xs"` | `list<T>, i64, T` | `index`, `frozen` |
| `dst = list.pop xs [, i] name="xs"` | `list<T> [, i64] -> T` | `pop_empty`, `pop_index`, `frozen` |
| `dst = list.len xs` | `list<T> -> i64` | |
| `dst = freeze a` | `T -> T` (deep copy, every list inside marked frozen; was `list.freeze` until 3c) | |
| `dst = list.is_frozen xs` | `list<T> -> bool` (added in 3c) | |
| `dst = list.copy xs` | `list<T> -> list<T>`: a **new, changeable** list with the same items (shallow: inner lists are shared). Added in Stage 5 | |
| `dst = range.len a, b, step` | `i64 x3 -> i64`: how many numbers `range(a, b, step)` makes | `range_step`, `range_big` |

A list literal `[a, b, c]` is `list.new` then three `list.push`. (A bulk instruction can be
added later if C code size matters.)

**Option and Result**

| Instruction | Type rule |
|---|---|
| `dst = some a` / `dst = none` | `T -> option<T>` / `-> option<T>` |
| `dst = ok a` / `dst = err a` | `T -> result<T,E>` / `E -> result<T,E>` |
| `dst = is_some a` / `is_ok a` | `option<T>` / `result<T,E>` -> `bool` |
| `dst = unwrap a` | `option<T> -> T`, or `result<T,E> -> T` (the `ok` side) |
| `dst = unwrap_err a` | `result<T,E> -> E` |

`unwrap` and `unwrap_err` are only emitted after the matching test and are **undefined** when
the test was not made; the verifier cannot prove that, so the IR interpreter traps with an
`internal` error (a compiler bug, never a user error) if one is ever wrong.

**Calls and output**

| Instruction | Meaning |
|---|---|
| `dst = call f(a, b, ...)` / `call f(...)` | direct call of a function of the same program; argument and result types must match the signature; counts depth, traps `too_deep` |
| `print a, b, ...` | prints the operands separated by one space, then a newline, using the interpreter's `show` rules for each type (floats, `True`/`False`, `Some(1)`, strings in lists quoted); `print` with no operand prints an empty line |

**Terminators:** `jump L`, `branch c, L1, L2`, `ret [v]`, `trap kind [operands]` (used by
lowering when it has already decided to fail, e.g. a `match` with no case, which the checker
makes impossible; most traps happen inside the instructions above).

That is **56 instructions + 4 terminators**. Things that are *not* instructions because they
lower to the ones above: `abs`, `min`, `max` (compare + branch), `sum` (a loop), `len` (the
per-type `.len`), `xs.len()`, `x += 1`. (`str(x)` of a list/Option/Result is `tostr`
since 3c.)

**Small gap found while reading the subset:** `int(s)` and `float(s)` on a **string** (they can
fail: `cannot turn 'abc' into an int`) would need two more instructions, `str2i` and `str2f`
(with the `convert` trap). **Decided in 3c:** `str2i` and `str2f` are **reserved for a later
stage** (with `parse_int` and the other string conversions). They are not instructions of the
IR yet (not in `irverify.KNOWN`), and `check --native` refuses `int(s)` / `float(s)` on a string
("int() of a str is not supported yet"). **Also decided in 3c:** `sum` is outside Native subset
v1 (the interpreter adds exactly and checks for overflow only at the end).

## 7. Text and JSON forms (part 3a builds these)

One instruction per line, blocks end with a terminator, `@ line N col M` after an instruction
that can trap, a function is `fn name(params) -> type` then `local name: type` lines then
blocks. `ramen ir --json` prints the same thing as JSON. A parser reads the text form back so
tests can write IR by hand and check `parse(print(x)) == x`.

## 8. How the language features will be lowered (the real work is 3b and 3c)

- **`match`**: evaluate the subject once into a slot; for each case in order, a test block
  (`is_some`, `is_ok`, `eq` against the literal) that branches to the case body or to the next
  test; a name pattern binds with `copy` (or `unwrap`); `_` or a name always matches; all
  bodies jump to one join block. **Corrected in 3c:** this used to say a match with no
  matching case "falls through, exactly like the interpreter". That was wrong: the interpreter
  stops with `no case matches the value 3`. The author's decision: in annotated code a match
  must handle every value (SPEC.md section 14, rule 8: a catch-all for int, str and float;
  True and False for bool; Some and None, Ok and Err as before), so lowering never sees a match
  that can miss, and the IR needs no `no_match` trap. After the last test, lowering ends with
  `trap internal` (never reached).
- **`for i in range(a, b, step)`** (CHANGED in 3b, confirmed by the author in 3c): compute
  `n = range.len a, b, step` once (this is what traps on step 0 and on more than 1,000,000
  numbers, at the line and column of `range`, like the interpreter), then a loop with a hidden
  counter `k` and a hidden **current number** `cur`:
  `cur = a; k = 0; head: if k < n: body (i = cur) ... next: k += 1; if k < n: cur += step; jump body`.
  The first design, `i = a + k*step`, was dropped because `k*step` can overflow on a valid range
  such as `range(MIN, MAX, MAX)`, and a plain `cur += step` after every round overflows after the
  last number; adding the step only when another round follows can never overflow. The loop
  keeps its own copies of `cur` and `step`, so a body that changes `a` or `step` does not disturb
  it. `range(b)` and `range(a, b)` are the step-1 cases. Tests: `tests/test_ir_traps.py` (step 0,
  1,000,001 numbers up, down and by 2, exactly 1,000,000 numbers) and 120 random loops.
- **`for x in xs`** (a list) (**changed in 3c**): the interpreter (and the VM) loop over a
  **copy** of the list made when the loop starts (`interpreter.iterate` returns `list(items)`),
  so a body that appends to `xs`, or changes an item it has not reached yet, does not change the
  loop. The "length read each round" idea was wrong. Lowering makes the copy with `list.copy`
  (the items themselves are shared, as in Python's `list(items)`; **changed in Stage 5**: until
  v0.5.1 it was `list.new` and a loop of `list.get` + `list.push`), then a counter `k` from 0 to
  `n` with `x = list.get copy, k`. A backend may skip the copy when the list is frozen.
- **`and` / `or`**: short-circuit with a `branch`: `a and b` is "`r = copy a`; if `r` then `r = copy b`".
  Strict code only has bools here, so the result is a bool.
- **`break` / `continue`**: `jump` to the loop's exit block / to its "next round" block (the
  counter update for `for`, the condition test for `while`).
- Also: `if/elif/else` is a `branch` chain with a join block; `while` is `header: branch`;
  compound assignment `x += v` is one `add`; a bare `return` or the end of a `-> None`
  function is `ret`.

## 9. Decisions (the author accepted all recommendations)

1. **Form.** Slots + basic blocks, no SSA now, SSA later as a pass. *Recommend yes.*
2. **Types.** `i64 f64 bool str list<T> option<T> result<T,E> unit`. *Recommend yes.*
3. **Explicit semantics** as in section 3, using separate instructions (`truediv.i`, `round`,
   `range.len`, checked `.i` ops). *Recommend yes.*
4. **Runtime errors.** Same message, same line, same exit code as the interpreter (level A), the
   IR carries line **and column** so level B is possible; no traceback (level C) for now.
   *Recommend yes.*
5. **Instruction list.** As in section 6 (55 + 4). Is anything missing or too much?
6. **Lowering of `match`, `for`, `and`/`or`, `break`/`continue`.** As in section 8.
7. **Two extra decisions from what I found in the interpreter:**
   a. `int(str)` and `float(str)`: add `str2i` / `str2f` in 3c (*recommend*), or take them out of
      the native subset?
   b. The interpreter's **100-deep call limit** (`too_deep`): the IR interpreter and `call`
      keep it (*recommend: keep it in the IR semantics; a later C backend may make the exact
      number a build option*).
8. **Frozen lists** (section 5): put the `frozen` flag, `list.freeze` and the `frozen` trap into
   the IR from the start. *Recommend yes.* The alternative is to leave `let`-frozen
   semantics out of the compiled subset (the programs that depend on it would be refused by
   `check --native`), which makes the IR smaller but the subset smaller too.

After your answers I build, one at a time with a commit and a full test run after each:
`ir.py` (data structures), `irverify.py` (verifier), `irprint.py` (text/JSON form and parser),
the tests, the `ramen ir` skeleton, and the SPEC.md pointer.

### Notes from the implementation (3a)

- A constant's type is its Python type (`Const(1)` is `i64`, `Const(1.0)` is `f64`, `Const(True)`
  is `bool`), so there is no separate typed-constant form. In text, floats always have a `.` or
  an exponent; `+inf`, `-inf` and `+nan` are the non-finite floats; strings are JSON strings.
- The verifier requires a source `line` on every instruction that can trap (the list is in
  `irverify.TRAPPING`) and on every `trap` terminator except kind `internal`. `column` is optional
  in the data structures (level B of section 4 needs it, so lowering will fill it in).
- `list.pop`, `list.push`, `list.set` must have `name=`. No other instruction may.
- A `unit` function ends in a bare `ret`; a call to it has no result slot.
- Defined-before-use is checked only in blocks reachable from the entry.

### Notes from the implementation (3b): where lowering or the interpreter differs from the text above

- **`round` of nan / inf** traps `convert` with the text `cannot round nan` (not `cannot turn ... into an
  int`, which is `f2i`'s text). The interpreter's words win; the table in section 4 is only right for `f2i`.
- **Mixed int / float comparison** (`a < b`, `a == b` with `a: int`, `b: float`) is **not lowered**.
  Section 3 said "an explicit `i2f` first", but Python compares an int and a float *exactly*:
  `9007199254740993 == 9007199254740992.0` is `False`, and `i2f` would make it `True`. For `+ - * / // %` the
  `i2f` is right (Python converts the int the same way). Decision needed: an exact mixed-compare
  instruction, or refuse these in `check --native`.
- **`for ... in range(a, b, step)`** is lowered with a hidden counter and a hidden "current number" instead of
  `i = a + k*step` (section 8): `k*step` can overflow on a valid range, and an unconditional `cur += step` would
  overflow after the last number. The step is added only when another round follows:
  `n = range.len a, b, step; cur = a; k = 0; head: if k < n: body (i = cur) ... next: k += 1; if k < n: cur += step`.
- **One scope per function** (SPEC.md section 4). The interpreter has no block scope: `let x` again, also
  inside an `if` or loop, replaces `x` for the rest of the function. Lowering reuses the visible slot when the
  type and `let mut` agree, and does not lower a function that reads a name after the block that made it, or
  that makes a name again with another `let mut`.
- **Assigning to a name that is not `let mut`** (a parameter, a loop variable, a plain `let`) is a run-time error in
  the interpreter (the checker accepts it). The IR has no trap kind for it, so such a function is not lowered.
- **`abs`, `min`, `max`, `int(bool)`, `float(bool)`** are lowered with branches (no instruction). `abs` of a
  float has three cases (`< 0.0` negates; `== 0.0` gives the constant `0.0`, because `abs(-0.0)` is `0.0`; else
  copy). `min` and `max` replace the first value only by a strictly smaller (larger) one, like Python, which
  decides ties, `nan` and `-0.0` the same way.
- **Traps carry the position the interpreter uses**: an operator trap the operator's line and column; `neg`,
  `abs`, `int`, `round`, `range` and a too-deep call the line and column of the call.
- **The IR interpreter** raises `interpreter.RamenError` (so `ramen.py` prints the same text) and keeps the call
  trail; the 100-deep limit counts `main` as the first call, like the top-level `main()` in the interpreter.

### Notes from the implementation (3c)

- The two open decisions above are settled: a **mixed int / float comparison** is outside Native subset v1
  (`check --native` says "mixed int/float comparison; convert with float(...) first"), and **assigning to a name
  that is not `let mut`** is a check-time error in annotated functions (SPEC.md section 14), so lowering never
  sees it.
- **`for x in xs`** loops over a copy of the list made before the first round (`copy`), like the interpreter,
  so `xs.append(...)` inside the loop does not make it longer.
- **`match`** on a literal without `case _:` (or a name case) is a check-time error in annotated functions, so
  every lowered `match` has a last case that always fits: there is no `no_match` trap.
- **A `case` name** is only visible inside its case: reading it after the `match` is "read after the block".
- **`==` and `!=`** compare structurally (lists, Option, Result inside each other), like `values.equal`.
- **Untyped literals** (`[]`, `None`, `Ok(1)` with no other type in sight) take the type the context expects
  (a `let` type, a parameter, a return type); when printed with no context, unknown parts count as `i64`
  (they print the same).

### Notes from the C backend (4a)

- **The IR did not change in 4a.** The C backend (`boxobox/cbackend.py` in the BOXoBOX repository, design in its `CBACKEND.md`)
  translates the numeric core as it is: every slot is a C local, every block a label, every
  terminator a `goto`, `return` or a call of the runtime's trap function.
- **A `call` is a call site.** Its `line` and `column` (already in the IR since 3b) are what the
  call trail and a `too_deep` error show, so the caller records them, not the callee.
- **`truediv.i` really needs to be its own instruction:** the C runtime does a plain double
  division only when both ints fit in 53 bits, and an exact 128-bit long division otherwise
  (`9007199254740993 / 3` is `3002399751580331.0`, while `float(a) / 3.0` gives `...330.5`).
- **`range.len`** must count in unsigned 64-bit arithmetic: `range(MIN, MAX)` has 2^64 - 1
  numbers. (The three Python engines crash on that range today: RESEARCH_LOG entry H1.)
- The trap kinds and texts of section 4 are copied into the C file from `irinterp.MESSAGES`
  at build time, so there is one source of truth for the words.

### Stage 5: `list.copy`

- **Added** `dst = list.copy xs` (STAGE5_DESIGN.md section 6, the Author's approval; MEMORY.md
  question 6). **Why:** `for x in xs` needs a copy of the list, and building it took a loop of
  seven instructions in two blocks. In C it is now one allocation and one `memcpy`, and the
  reference counting of Stage 6 has one place to handle instead of a loop.
- No program prints anything different: the copy was already there.

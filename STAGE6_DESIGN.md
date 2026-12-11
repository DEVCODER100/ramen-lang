# Stage 6 design: compiled programs free their memory (version 0.7.0)

Written 2026-12-11, before any code. The method is the one `MEMORY.md` recommends and Dev's
long-run prompt expects: **reference counting**.

## 1. The goal

Since Stage 5 a compiled program takes memory for every string and list, never gives it back,
and stops at 1 GB. After Stage 6:

- it gives memory back as soon as nobody can use it any more;
- at its normal end it holds **nothing**: every block it took was freed (0 live allocations);
- it prints exactly what it printed before. Memory management must be invisible.

## 2. Reference counting in one picture

Every string and list gets one more field: **how many holders it has**. A holder is a variable
(also a hidden temporary one) or a place in a list.

```text
let mut a = [1, 2]       a ──> [1, 2]  refs 1
let mut b = a            a ──> [1, 2]  refs 2   <── b
b = [3]                  a ──> [1, 2]  refs 1        b ──> [3]  refs 1
(the function ends)      both reach 0 and are freed
```

- A new holder adds 1 (**retain**).
- A holder that goes away takes 1 away (**release**).
- At 0 the value is freed. A list first releases each thing in it.

## 3. The one danger: cycles

If a list could contain itself, its count would never reach 0, even when no variable can reach
it. That is the famous weakness of reference counting.

**In the native subset this cannot happen, because of types.** A `list[int]` holds only ints. A
`list[list[int]]` holds only `list[int]`. What a list holds always has a *smaller* type than the
list, so following the items can never lead back to the start. `Option` and `Result` do not
change this: they also only make types bigger around what they hold.

I will not just believe this. `tests/test_no_cycles.py` checks it in two places:

1. **Source programs** that try to build a cycle (directly, through a second name, through a
   function parameter, through an untyped `[]`) must all be refused by `ramen build`.
2. **The IR verifier**, which every program passes before it reaches the C backend, must refuse
   `list.push x, x` and `list.set x, 0, x` for every list type up to three levels deep, and also
   the indirect form (a value whose type contains the list's own type).

Classes and dicts could build cycles. They are not in the native subset. The day they enter it,
this design must be looked at again, and the test above is the reminder.

## 4. What has a count, and what does not

| Value | Counted? |
|---|---|
| int, float, bool | no: they live in the variable itself |
| a string made while running | yes |
| a string literal (`"hello"` in the source), the 128 one-character ASCII strings, the texts `True` and `False` | **no**: they are part of the program itself and must never be freed |
| a list | yes |

A string that must never be freed has `refs = 0`. Retain and release see the 0 and do nothing.

Two things belong to a value and are freed with it: a list's **item block**, and a non-ASCII
string's **position table**. A literal can have a position table too (made when the literal is
first indexed). The program frees those tables just before it ends.

## 5. The rule in the generated C

**Every variable holds one count on the value in it.** So only two things ever happen:

- *Writing a variable:* make sure the new value is counted for us, release the old one, store.
- *Leaving a function:* release every variable of the function, except the value we give back.

Instructions give their result in one of two ways:

| The result is... | Instructions | The generated code |
|---|---|---|
| **new for us** (already counted) | `list.new`, `list.copy`, `str.concat`, `str.get`, `tostr` of a number or list, `freeze` of a list, `list.pop` (the list hands its count over), `call` | release old, store |
| **someone else's** | `copy`, `list.get`, `tostr` of a str, `freeze` of a str | retain, release old, store |

The order matters in `x = copy x`: retain **first**, so the value cannot reach 0 in between.

`list.push` and `list.set` retain what they put into the list. `list.set` also releases what was
there before. `list.copy` retains every item (both lists hold them now). `freeze` makes a deep
copy, or, for a list that is already frozen, retains it and shares it.

### Example

```c
/* t4 = str.get name_2, 0   then   out = str.concat out, t4 */
v_t4 = rt_str_move(v_t4, rt_str_get(v_name_2, INT64_C(0), 3));
v_out = rt_str_move(v_out, rt_str_concat(v_out, v_t4, 4));
```

`rt_str_move(old, new)` releases `old` and returns `new`. C works out `new` before it calls
`move`, so `out` is still alive while it is being joined.

### Parameters

A function does **not** count its parameters: the caller's variable holds the value for the
whole call, and nothing can change that variable while the caller waits. The exception: if the
function **writes** to a parameter's slot (a `let` with the same name does that), it retains it
on entry and releases it at the end like any other variable. A constant argument is a literal,
which has no count.

### What a variable still holds

Temporary variables keep their last value until they are written again or the function ends. So
a compiled program can hold a few values a little longer than needed. It cannot pile them up:
each variable holds one value, and the number of variables is fixed.

## 6. Runtime errors

When a program stops with an error (`index 5 is out of range`), it does **not** walk back
through its functions to release things. The program is ending, and the operating system takes
all its memory back. So "0 live allocations" is a rule for programs that reach their normal end.

## 7. `s += x` in a loop (the question left open as D52)

`out = str.concat out, x` copies the whole string every time. But when `out` is the **only**
holder of its string (count 1), nobody can see whether we make a new string or make this one
longer. So the backend calls `rt_str_append` for this shape, which then adds the text at the
end, with spare room that doubles when it fills up. A loop of `s += "a"` becomes fast.

If anyone else holds the string (count 2 or more, or a literal), it makes a new one, as before.
This is the only place where the count changes *how* something is done, so it gets its own tests.

## 8. The memory limit goes away

Dev accepted the 1 GB limit "until Stage 6 adds freeing". So by default a compiled program now
has **no limit**, like the interpreter. If the computer really has no memory left, it still stops
with a clean RAMEN error. `ramen build --memory-limit MB` stays, for anyone who wants a limit.

This is the one choice here that a user can notice, so the report lists it for Dev. It is easy to
undo (one number in `ramen_rt.h`).

## 9. How it will be tested

A leak prints the right answer, so comparing output cannot find it. Three extra nets:

1. **A check build** (`-DRAMEN_CHECK_MEMORY`), used by *every* differential and random test:
   - at a normal end, if any block is still held, the program says so and exits with code 70, so
     the test fails;
   - freed memory is overwritten with junk first, and a retain or release of junk stops the
     program: using something after it was freed shows up instead of working by luck.
2. **AddressSanitizer and LeakSanitizer** (`tests/test_c_asan.py`): the same programs built with
   the system's `gcc -fsanitize=address,undefined`, which watches every memory access. It runs
   where `gcc` has them (Linux); `zig cc` does not have them. For programs that end in a runtime
   error, leak detection is off (section 6) and all other checks stay on.
3. **Corner programs** (`tests/test_c_memory.py`) for the cases where counting is easy to get
   wrong: `x = x`, `s += s`, `xs[0] = xs[0]`, two names for one string and then `+=`, a popped
   item, a parameter made again with `let`, `return` from inside loops.

And as before: the output of every program must equal `ramen run --ir` byte for byte.

Some Stage 5 tests say "nothing is freed" in so many words. They change to "everything is
freed". The tests of the memory limit keep testing the limit, with programs that really keep
that much memory (the old ones now fit in it, which one new test shows).

## 10. Speed

Retain and release cost a little. Lists of numbers pay nothing inside a loop (numbers have no
count). Strings and lists of lists pay on every move. I will measure Stage 5 and Stage 6 on the
same computer, one after the other, and report the difference as it is.

## 11. Order of work

1. The cycle test (the claim comes first).
2. Runtime: counts, release, the check mode.
3. Backend: retain and release; the leak check on in every test.
4. `rt_str_append`.
5. AddressSanitizer tests, long random runs.
6. Speed, documents, report, merge, tag `v0.7.0`.

## 12. Decisions

| # | Decision | Why |
|---|---|---|
| D58 | The C backend writes retain and release itself; no new IR instructions | `MEMORY.md` suggested a separate IR pass. With the one rule of section 5 there is nothing to analyse, and new instructions would also need the verifier, the text form and the IR interpreter changed, for one user |
| D59 | Variables own their values; parameters are borrowed unless written | The simplest rule that is easy to check by reading the C |
| D60 | A stopped program (runtime error) frees nothing | The process ends; unwinding would add code to every error path for no gain |
| D61 | `s += x` changes the string in place when nobody else holds it | Invisible to the program, and turns a quadratic loop into a fast one (D52 asked to decide now) |
| D62 | No memory limit by default; `--memory-limit` stays | Dev accepted the limit only until Stage 6. Decided without Dev; easy to undo |
| D63 | One check build does both the leak check and the junk-overwriting (D53) | One switch for the tests to turn on |

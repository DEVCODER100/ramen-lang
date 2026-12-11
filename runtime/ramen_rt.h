/* ramen_rt.h: the runtime of a RAMEN program compiled to C (CBACKEND.md).
 *
 * Every helper is `static inline`, so the C compiler can put it straight into the loop that
 * uses it. The rules are the IR's (IR.md section 3) and the IR interpreter's (irinterp.py):
 * a compiled program must print exactly what `ramen run --ir` prints.
 *
 * No undefined behaviour: signed overflow is never left to C (the __builtin_*_overflow
 * functions), a division is checked before it is done, and a float is range-checked before it
 * is turned into an int.
 *
 * The generated C file defines RAMEN_MAX_DEPTH, RAMEN_MAX_RANGE and RAMEN_MAX_LENGTH (from
 * interpreter.py) before it includes this file, then gives rt_start() its table of error texts.
 *
 * Strings and lists live on the heap and are reference counted (STAGE6_DESIGN.md): each one
 * knows how many variables and lists hold it, and is freed when that reaches 0. Every block is
 * counted; with the environment variable RAMEN_MEMORY_REPORT set, the counts are written to
 * stderr when the program ends. A program built with RAMEN_MEMORY_LIMIT_MB may use that many
 * megabytes at most (`ramen build --memory-limit`); otherwise there is no limit.
 *
 * For the tests: RAMEN_CHECK_MEMORY makes a program that stops with exit code 70 if it ends
 * while it still holds memory, and overwrites freed memory so that a late use of it is noticed.
 *
 * Benchmark-only switches (CBACKEND.md section 5g), all off by default:
 *   RAMEN_NO_OVERFLOW_CHECKS  add/sub/mul/neg of ints wrap around instead of trapping
 *   RAMEN_NO_POSITIONS        a trap prints only the message, line and column: no call trail
 *   RAMEN_NO_FROZEN_CHECKS    a change of a frozen list is not noticed
 */
#ifndef RAMEN_RT_H
#define RAMEN_RT_H

/* must come before the first system header (so include ramen_rt.h first) */
#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L  /* fileno, isatty, getcwd */
#endif

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <io.h>
#include <windows.h>
#else
#include <signal.h>
#include <unistd.h>
#endif

#if !defined(RAMEN_MAX_DEPTH) || !defined(RAMEN_MAX_RANGE) || !defined(RAMEN_MAX_LENGTH)
#error "define RAMEN_MAX_DEPTH, RAMEN_MAX_RANGE and RAMEN_MAX_LENGTH before including ramen_rt.h"
#endif

#ifdef RAMEN_MEMORY_LIMIT_MB
#define RT_MEMORY_LIMIT ((uint64_t)(RAMEN_MEMORY_LIMIT_MB) * 1024 * 1024)
#else
#define RAMEN_MEMORY_LIMIT_MB 0  /* no limit (it is only used in the message of one) */
#define RT_MEMORY_LIMIT UINT64_MAX
#endif

#define RT_NORETURN __attribute__((noreturn, cold, noinline))

/* ----- the kinds of trap, and the program's table of error texts ----- */

enum {
    RT_OVERFLOW, RT_DIV_ZERO, RT_CONVERT, RT_ROUND, RT_RANGE_STEP, RT_RANGE_BIG, RT_TOO_DEEP,
    RT_INDEX, RT_POP_EMPTY, RT_POP_INDEX, RT_TOO_BIG,
    RT_AT_SITE,    /* the whole message is in the site (it has a name in it: frozen, empty...) */
    RT_NO_MEMORY,  /* made at run time (rt_no_memory); it has no entry in the table */
    RT_KINDS
};

/* One trap site or call site (a place in the source that can stop the program). The texts are
 * made by cbackend.py with the same rules as ramen.print_problem; only the file name is put in
 * front of them at run time. */
typedef struct {
    int line;                  /* 0: no line (a call site with no line is left out of a trail) */
    int column;
    const char *frame;         /* trail line after the file name: `", line 8, in main\n    f(x)\n` */
    const char *arrow;         /* after "  --> " and the file name: `, line 3, column 14 (in f)\n...` */
    const char *message;       /* call sites: the too_deep message; RT_AT_SITE: the message */
    const char *fix;           /* its Fix: text */
} rt_site;

typedef struct {
    const char *path;                /* the .rmn file, full path (UTF-8) */
    const rt_site *sites;
    const char *before[RT_KINDS];    /* the message; or the text before its number(s) */
    const char *middle[RT_KINDS];    /* between the two numbers (INDEX, POP_INDEX), else "" */
    const char *after[RT_KINDS];     /* the text after the number(s), else "" */
    const char *fix[RT_KINDS];
    const char *file;                /* the file name alone, for the out-of-memory Fix: */
    const uint32_t *unprintable;     /* pairs first, last: the code points >= 128 that repr() */
    int unprintable_pairs;           /* writes as an escape; 0 pairs if no string is quoted */
} rt_program;

static const rt_program *rt_prog;
static int rt_depth;
static int rt_trail[RAMEN_MAX_DEPTH + 1];
static bool rt_console;  /* stdout is a terminal: flush after every line, like Python */

/* ----- memory: how much has been taken (STAGE5_DESIGN.md section 5) ----- */

static uint64_t rt_blocks_made, rt_blocks_freed, rt_bytes_used, rt_bytes_most;
static bool rt_report_memory;

static void rt_memory_report(void) {
    if (rt_report_memory)
        fprintf(stderr, "ramen memory: %llu blocks made, %llu freed, %llu bytes in use, "
                        "%llu at most\n",
                (unsigned long long)rt_blocks_made, (unsigned long long)rt_blocks_freed,
                (unsigned long long)rt_bytes_used, (unsigned long long)rt_bytes_most);
}

/* A value's count must be at least `lowest` while somebody can still use it. Freed memory is
 * overwritten with 0xDD bytes (rt_free), which reads as a negative count. */
#ifdef RAMEN_CHECK_MEMORY
__attribute__((noreturn, cold, noinline, unused)) static void rt_used_after_free(void) {
    fflush(stdout);
    fputs("InternalError: memory was used after it was freed (a bug in ramen, not in your "
          "program)\n", stderr);
    exit(70);
}
#define RT_CHECK_ALIVE(refs, lowest)                                                          \
    do {                                                                                      \
        if ((refs) < (lowest))                                                                \
            rt_used_after_free();                                                             \
    } while (0)
#else
#define RT_CHECK_ALIVE(refs, lowest) ((void)0)
#endif

/* ----- printing ----- */

static inline void rt_put(const char *text, size_t length) {
    fwrite(text, 1, length, stdout);
}

/* An int as decimal text. Returns the length; `out` needs 21 bytes. */
static inline int rt_int_text(int64_t value, char *out) {
    char digits[24];
    int n = 0;
    uint64_t u = value < 0 ? (uint64_t)0 - (uint64_t)value : (uint64_t)value;
    do {
        digits[n++] = (char)('0' + (int)(u % 10));
        u /= 10;
    } while (u != 0);
    int length = 0;
    if (value < 0)
        out[length++] = '-';
    while (n > 0)
        out[length++] = digits[--n];
    out[length] = '\0';
    return length;
}

/* Is there a p-digit decimal that reads back to exactly x? If so, put its digits and
 * exponent (x is digits * 10^low_exponent) in *digits and *low_exponent. Take the correctly
 * rounded p digits; if they do not read back, one of the two neighbours (last digit +1 or -1)
 * still may (near a power of two the gaps between doubles differ), and at most one can. */
static inline bool rt_digits_of(double x, int p, uint64_t *digits, int *low_exponent) {
    char buffer[40];
    snprintf(buffer, sizeof buffer, "%.*e", p - 1, x);
    uint64_t d = 0;
    const char *c = buffer;
    if (*c == '-')
        c++;
    for (; *c != 'e'; c++)
        if (*c != '.')
            d = d * 10 + (uint64_t)(*c - '0');
    int e = atoi(c + 1) - (p - 1);
    if (strtod(buffer, NULL) == x) {
        *digits = d, *low_exponent = e;
        return true;
    }
    for (int step = -1; step <= 1; step += 2) {
        uint64_t n = step < 0 ? d - 1 : d + 1;
        if (n == 0)
            continue;
        snprintf(buffer, sizeof buffer, "%s%llue%d", x < 0 ? "-" : "", (unsigned long long)n, e);
        if (strtod(buffer, NULL) == x) {
            *digits = n, *low_exponent = e;
            return true;
        }
    }
    return false;
}

/* Python's repr of a float: the shortest text that reads back to the same number, laid out
 * with Python's rules (CBACKEND.md section 3). Returns the length; `out` needs 32 bytes. */
static inline int rt_float_text(double x, char *out) {
    if (isnan(x))
        return (int)strlen(strcpy(out, "nan"));
    if (isinf(x))
        return (int)strlen(strcpy(out, x < 0 ? "-inf" : "inf"));
    if (x == 0.0)
        return (int)strlen(strcpy(out, signbit(x) ? "-0.0" : "0.0"));

    /* Step 1: the shortest digits. "Some p-digit decimal reads back" only goes from false to
     * true as p grows (a working p-digit text with a 0 added still works), and p = 17 always
     * works, so the smallest p is found by halving the range 1..17: about 5 tries, not 17
     * (snprintf and strtod are slow for big exponents). */
    uint64_t digits = 0;
    int low_exponent = 0;  /* the number is digits * 10^low_exponent */
    int low = 1, high = 17;
    rt_digits_of(x, 17, &digits, &low_exponent);
    while (low < high) {
        int middle = (low + high) / 2;
        uint64_t d;
        int e;
        if (rt_digits_of(x, middle, &d, &e)) {
            high = middle;
            digits = d, low_exponent = e;
        } else {
            low = middle + 1;
        }
    }

    /* the digits as text, without trailing zeros */
    char ds[24];
    int n = rt_int_text((int64_t)digits, ds);
    while (n > 1 && ds[n - 1] == '0') {
        ds[--n] = '\0';
        low_exponent++;
    }
    int decpt = low_exponent + n;  /* where the point goes: the number is 0.ds * 10^decpt */

    /* Step 2: Python's layout (float_repr_style 'short', mode 'r'). */
    int length = 0;
    if (x < 0)
        out[length++] = '-';
    if (decpt <= -4 || decpt > 16) {  /* scientific */
        out[length++] = ds[0];
        if (n > 1) {
            out[length++] = '.';
            memcpy(out + length, ds + 1, (size_t)(n - 1));
            length += n - 1;
        }
        int e = decpt - 1;
        length += snprintf(out + length, 8, "e%c%02d", e < 0 ? '-' : '+', e < 0 ? -e : e);
    } else if (decpt <= 0) {  /* 0.000ddd */
        out[length++] = '0';
        out[length++] = '.';
        for (int i = 0; i < -decpt; i++)
            out[length++] = '0';
        memcpy(out + length, ds, (size_t)n);
        length += n;
    } else if (decpt >= n) {  /* ddd000.0 */
        memcpy(out + length, ds, (size_t)n);
        length += n;
        for (int i = 0; i < decpt - n; i++)
            out[length++] = '0';
        out[length++] = '.';
        out[length++] = '0';
    } else {  /* dd.ddd */
        memcpy(out + length, ds, (size_t)decpt);
        length += decpt;
        out[length++] = '.';
        memcpy(out + length, ds + decpt, (size_t)(n - decpt));
        length += n - decpt;
    }
    out[length] = '\0';
    return length;
}

static inline void rt_print_i(int64_t value) {
    char text[24];
    rt_put(text, (size_t)rt_int_text(value, text));
}

static inline void rt_print_f(double value) {
    char text[40];
    rt_put(text, (size_t)rt_float_text(value, text));
}

static inline void rt_print_b(bool value) {
    if (value)
        rt_put("True", 4);
    else
        rt_put("False", 5);
}

static inline void rt_print_sp(void) {
    putc(' ', stdout);
}

static inline void rt_print_nl(void) {
    putc('\n', stdout);
    if (rt_console)
        fflush(stdout);
}

/* ----- traps ----- */

static inline bool rt_same_letters(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++) {
        char x = a[i], y = b[i];
        if (x >= 'A' && x <= 'Z')
            x = (char)(x - 'A' + 'a');
        if (y >= 'A' && y <= 'Z')
            y = (char)(y - 'A' + 'a');
        if (x != y)
            return false;
    }
    return true;
}

/* The file name as ramen.short() shows it: relative to the current folder when the file is
 * inside it, else the full path. */
static const char *rt_short_path(void) {
    const char *path = rt_prog->path;
    static char cwd[3 * 4096];
#ifdef _WIN32
    static wchar_t wide[4096];
    DWORD got = GetCurrentDirectoryW(4096, wide);
    if (got == 0 || got >= 4096)
        return path;
    if (WideCharToMultiByte(CP_UTF8, 0, wide, -1, cwd, (int)sizeof cwd, NULL, NULL) == 0)
        return path;
    const char separator = '\\';
#else
    if (getcwd(cwd, sizeof cwd) == NULL)
        return path;
    const char separator = '/';
#endif
    size_t m = strlen(cwd);
    while (m > 0 && (cwd[m - 1] == '\\' || cwd[m - 1] == '/'))
        m--;
    if (strlen(path) > m + 1 && path[m] == separator && rt_same_letters(path, cwd, m))
        return path + m + 1;
    return path;
}

#ifdef RAMEN_TRAP_HOOK
/* tests only (runtime/test_rt.c): called first by every trap; it does not come back */
static void rt_trap_hook(int site, int kind, const char *number);
#endif

/* Stop the program with a runtime error, exactly as ramen.print_problem shows it. The
 * message is `message`, then `number` (if any), then `after`. */
RT_NORETURN static void rt_stop(int site, const char *message, const char *number,
                                const char *after, const char *fix) {
    fflush(stdout);  /* the program's output comes before the error */
    const rt_program *p = rt_prog;
    const rt_site *here = &p->sites[site];
#ifdef RAMEN_NO_POSITIONS
    fprintf(stderr, "RuntimeError: %s%s%s\n  --> line %d, column %d\n", message,
            number ? number : "", after, here->line, here->column);
    (void)fix;
#else
    const char *file = rt_short_path();
    bool header = false;
    for (int i = 0; i < rt_depth; i++) {
        const rt_site *call = &p->sites[rt_trail[i]];
        if (call->line == 0)
            continue;
        if (!header)
            fputs("Traceback (most recent call last):\n", stderr);
        header = true;
        fprintf(stderr, "  File \"%s%s", file, call->frame);
    }
    fprintf(stderr, "RuntimeError: %s%s%s\n", message, number ? number : "", after);
    fprintf(stderr, "  --> %s%s", file, here->arrow);
    fprintf(stderr, "Fix: %s\n", fix);
#endif
    rt_memory_report();
    fflush(stderr);
    exit(1);
}

/* A trap of one of the kinds in the table. `number` is the text of the value(s) in the
 * message, else NULL. */
RT_NORETURN static void rt_fail(int site, int kind, const char *number) {
#ifdef RAMEN_TRAP_HOOK
    rt_trap_hook(site, kind, number);
#endif
    const rt_program *p = rt_prog;
    if (kind == RT_TOO_DEEP || kind == RT_AT_SITE)
        rt_stop(site, p->sites[site].message, NULL, "", p->sites[site].fix);
    rt_stop(site, p->before[kind], number, p->after[kind], p->fix[kind]);
}

/* A place the compiler knows can never be reached (after a match that cannot miss). */
RT_NORETURN __attribute__((unused)) static void rt_internal(void) {
    fflush(stdout);
    fputs("InternalError: an unreachable place was reached (a bug in ramen, not in your "
          "program)\n", stderr);
    exit(70);
}

/* `index` and `pop_index`: the message has two numbers */
RT_NORETURN static void rt_fail_index(int site, int kind, int64_t index, int64_t length) {
    char a[24], b[24], numbers[128];
    rt_int_text(index, a);
    rt_int_text(length, b);
    snprintf(numbers, sizeof numbers, "%s%s%s", a, rt_prog->middle[kind], b);
    rt_fail(site, kind, numbers);
}

/* The program asked for more memory than it may have (`limit`), or than the computer has. */
RT_NORETURN static void rt_no_memory(int site, bool limit) {
#ifdef RAMEN_TRAP_HOOK
    rt_trap_hook(site, RT_NO_MEMORY, NULL);
#endif
    char message[256], fix[512];
    if (limit) {
        snprintf(message, sizeof message,
                 "out of memory: this compiled program reached its limit of %llu MB",
                 (unsigned long long)(RAMEN_MEMORY_LIMIT_MB));
        snprintf(fix, sizeof fix, "Build it with a higher limit: ramen build %s --memory-limit %llu",
                 rt_prog->file, 2 * (unsigned long long)(RAMEN_MEMORY_LIMIT_MB));
    } else {
        snprintf(message, sizeof message,
                 "out of memory: the computer could not give this compiled program more memory");
        snprintf(fix, sizeof fix, "Close other programs, or make this one create fewer values.");
    }
    rt_stop(site, message, NULL, "", fix);
}

/* Every block of the program's values comes from here, so it is counted and the limit holds. */
static inline void *rt_resize(void *old, size_t old_size, size_t size, int site) {
    if (size > old_size && size - old_size > RT_MEMORY_LIMIT - rt_bytes_used)
        rt_no_memory(site, true);
#ifdef RAMEN_CHECK_MEMORY
    void *block = malloc(size);  /* always a new place, so a pointer to the old one is caught */
    if (block != NULL && old != NULL) {
        memcpy(block, old, old_size < size ? old_size : size);
        memset(old, 0xDD, old_size);
        free(old);
    }
#else
    void *block = realloc(old, size);
#endif
    if (block == NULL)
        rt_no_memory(site, false);
    if (old == NULL)
        rt_blocks_made++;
    rt_bytes_used = rt_bytes_used - old_size + size;
    if (rt_bytes_used > rt_bytes_most)
        rt_bytes_most = rt_bytes_used;
    return block;
}

static inline void *rt_alloc(size_t size, int site) {
    return rt_resize(NULL, 0, size, site);
}

/* Give a block back. `size` is what was asked for it. */
static inline void rt_free(void *block, size_t size) {
#ifdef RAMEN_CHECK_MEMORY
    memset(block, 0xDD, size);
#endif
    free(block);
    rt_blocks_freed++;
    rt_bytes_used -= size;
}

/* ----- calls: the caller records the call site (CBACKEND.md section 1) ----- */

static inline void rt_push(int site) {
    if (rt_depth >= RAMEN_MAX_DEPTH)
        rt_fail(site, RT_TOO_DEEP, NULL);
#ifndef RAMEN_NO_POSITIONS
    rt_trail[rt_depth] = site;
#endif
    rt_depth++;
}

static inline void rt_pop(void) {
    rt_depth--;
}

/* ----- checked integers ----- */

static inline int64_t rt_add_i(int64_t a, int64_t b, int site) {
    int64_t r;
    if (__builtin_add_overflow(a, b, &r)) {
#ifndef RAMEN_NO_OVERFLOW_CHECKS
        rt_fail(site, RT_OVERFLOW, NULL);
#endif
    }
    (void)site;
    return r;
}

static inline int64_t rt_sub_i(int64_t a, int64_t b, int site) {
    int64_t r;
    if (__builtin_sub_overflow(a, b, &r)) {
#ifndef RAMEN_NO_OVERFLOW_CHECKS
        rt_fail(site, RT_OVERFLOW, NULL);
#endif
    }
    (void)site;
    return r;
}

static inline int64_t rt_mul_i(int64_t a, int64_t b, int site) {
    int64_t r;
    if (__builtin_mul_overflow(a, b, &r)) {
#ifndef RAMEN_NO_OVERFLOW_CHECKS
        rt_fail(site, RT_OVERFLOW, NULL);
#endif
    }
    (void)site;
    return r;
}

static inline int64_t rt_neg_i(int64_t a, int site) {
    return rt_sub_i(0, a, site);
}

/* a // b, rounded down (like Python). MIN // -1 traps even in a benchmark build: in C it is
 * undefined, and on x86 the division instruction itself crashes. */
static inline int64_t rt_floordiv_i(int64_t a, int64_t b, int site) {
    if (b == 0)
        rt_fail(site, RT_DIV_ZERO, NULL);
    if (b == -1) {
        if (a == INT64_MIN)
            rt_fail(site, RT_OVERFLOW, NULL);
        return -a;
    }
    int64_t q = a / b, r = a % b;
    if (r != 0 && ((r < 0) != (b < 0)))
        q -= 1;
    return q;
}

/* a % b, with the sign of b (like Python). b == -1 gives 0 without dividing (MIN % -1 is
 * undefined in C). */
static inline int64_t rt_mod_i(int64_t a, int64_t b, int site) {
    if (b == 0)
        rt_fail(site, RT_DIV_ZERO, NULL);
    if (b == -1)
        return 0;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0)))
        r += b;
    return r;
}

/* 128-bit numbers are not in standard C; both compilers we use have them */
__extension__ typedef unsigned __int128 rt_u128;

static inline int rt_bit_length(rt_u128 v) {
    int n = 0;
    while (v != 0) {
        v >>= 1;
        n++;
    }
    return n;
}

/* a / b of two ints: the exactly rounded quotient, like Python. Doubles hold every int up to
 * 2^53 exactly, so then one division is right; above that, an exact long division with
 * 128-bit numbers, rounded half to even to 53 bits. */
static inline double rt_truediv_i(int64_t a, int64_t b, int site) {
    if (b == 0)
        rt_fail(site, RT_DIV_ZERO, NULL);
    const uint64_t limit = (uint64_t)1 << 53;
    uint64_t ua = a < 0 ? (uint64_t)0 - (uint64_t)a : (uint64_t)a;
    uint64_t ub = b < 0 ? (uint64_t)0 - (uint64_t)b : (uint64_t)b;
    if (ua <= limit && ub <= limit)
        return (double)a / (double)b;
    if (ua == 0)  /* the long division below needs a > 0; 0 / b keeps the sign of b */
        return b < 0 ? -0.0 : 0.0;
    int shift_in = 127 - rt_bit_length(ua);
    rt_u128 numerator = (rt_u128)ua << shift_in;
    rt_u128 q = numerator / ub;
    bool sticky = numerator % ub != 0;
    int extra = rt_bit_length(q) - 53;  /* at least 63 - 53 = 10 */
    rt_u128 half = (rt_u128)1 << (extra - 1);
    rt_u128 rest = q & (((rt_u128)1 << extra) - 1);
    uint64_t mantissa = (uint64_t)(q >> extra);
    if (rest > half || (rest == half && (sticky || (mantissa & 1))))
        mantissa++;
    double result = ldexp((double)mantissa, extra - shift_in);  /* exact: 2^53 fits too */
    return (a < 0) != (b < 0) ? -result : result;
}

/* ----- floats ----- */

static inline double rt_div_f(double a, double b, int site) {
    if (b == 0.0)
        rt_fail(site, RT_DIV_ZERO, NULL);
    return a / b;
}

/* a % b and a // b: CPython's float_rem and float_divmod, line for line. */
static inline double rt_mod_f(double a, double b, int site) {
    if (b == 0.0)
        rt_fail(site, RT_DIV_ZERO, NULL);
    double mod = fmod(a, b);
    if (mod != 0.0) {
        if ((b < 0) != (mod < 0))
            mod += b;
    } else {
        mod = copysign(0.0, b);
    }
    return mod;
}

static inline double rt_floordiv_f(double a, double b, int site) {
    if (b == 0.0)
        rt_fail(site, RT_DIV_ZERO, NULL);
    double mod = fmod(a, b);
    double div = (a - mod) / b;
    if (mod != 0.0) {
        if ((b < 0) != (mod < 0)) {
            mod += b;
            div -= 1.0;
        }
    }
    double floordiv;
    if (div != 0.0) {
        floordiv = floor(div);
        if (div - floordiv > 0.5)
            floordiv += 1.0;
    } else {
        floordiv = copysign(0.0, a / b);
    }
    return floordiv;
}

/* ----- conversions ----- */

static inline bool rt_fits_i64(double x) {
    return x >= -9223372036854775808.0 && x < 9223372036854775808.0;
}

/* int(x): nan and inf cannot be turned into an int; then the range; then cut toward zero. */
static inline int64_t rt_f2i(double x, int site) {
    if (isnan(x) || isinf(x)) {
        char text[40];
        rt_float_text(x, text);
        rt_fail(site, RT_CONVERT, text);
    }
    double t = trunc(x);
    if (!rt_fits_i64(t))
        rt_fail(site, RT_OVERFLOW, NULL);
    return (int64_t)t;
}

/* round(x): halves go to the even number. Written like CPython's float.__round__ (round, then
 * fix a half), so it does not depend on the rounding mode. */
static inline int64_t rt_round(double x, int site) {
    if (isnan(x) || isinf(x)) {
        char text[40];
        rt_float_text(x, text);
        rt_fail(site, RT_ROUND, text);
    }
    double r = round(x);
    if (fabs(x - r) == 0.5)
        r = 2.0 * round(x / 2.0);
    if (!rt_fits_i64(r))
        rt_fail(site, RT_OVERFLOW, NULL);
    return (int64_t)r;
}

/* ----- range ----- */

/* How many numbers range(start, stop, step) makes, counted in unsigned 64-bit arithmetic:
 * range(MIN, MAX) has 2^64 - 1 numbers, which does not fit in an int64. */
static inline int64_t rt_range_len(int64_t start, int64_t stop, int64_t step, int site) {
    if (step == 0)
        rt_fail(site, RT_RANGE_STEP, NULL);
    uint64_t length = 0;
    if (step > 0 && start < stop)
        length = ((uint64_t)stop - (uint64_t)start - 1) / (uint64_t)step + 1;
    else if (step < 0 && start > stop)
        length = ((uint64_t)start - (uint64_t)stop - 1) / ((uint64_t)0 - (uint64_t)step) + 1;
    if (length > (uint64_t)RAMEN_MAX_RANGE)
        rt_fail(site, RT_RANGE_BIG, NULL);
    return (int64_t)length;
}

/* ----- strings: UTF-8 text, counted in characters (STAGE5_DESIGN.md section 3) ----- */

#define RT_STRIDE 64  /* the position table has every 64th character */

/* The text a holder sees never changes (rt_str_append changes a string only when its caller
 * is the one holder). `table` is made only when a character far into a non-ASCII string is first
 * asked for, and kept. */
typedef struct {
    int64_t refs;      /* how many holders; 0: part of the program itself, never freed */
    int64_t chars;     /* length in characters (code points): what len() gives */
    int64_t bytes;     /* length in UTF-8 bytes; the same as `chars` for ASCII text */
    int64_t room;      /* how many bytes fit in its block (0 when it is part of the program) */
    const char *data;  /* the UTF-8 bytes; a 0 byte may be among them */
    uint32_t *table;   /* byte position of characters 0, 64, 128, ...; NULL until needed */
} rt_str;

static char rt_ascii_text[128][2];
static rt_str rt_ascii[128];  /* the 128 one-character ASCII strings, ready made */

static rt_str rt_true_text = {0, 4, 4, 0, "True", NULL};
static rt_str rt_false_text = {0, 5, 5, 0, "False", NULL};

/* A new string of this size; the caller fills in *data. */
static inline rt_str *rt_str_alloc(int64_t chars, int64_t bytes, char **data, int site) {
    rt_str *s = rt_alloc(sizeof *s + (size_t)bytes + 1, site);
    char *text = (char *)(s + 1);
    text[bytes] = '\0';
    s->refs = 1;
    s->chars = chars;
    s->bytes = bytes;
    s->room = bytes;
    s->data = text;
    s->table = NULL;
    *data = text;
    return s;
}

static inline size_t rt_str_table_size(const rt_str *s) {
    return (size_t)((s->chars - 1) / RT_STRIDE + 1) * sizeof(uint32_t);
}

/* Free the position table, if there is one. (A literal can have one too: the program frees
 * those just before it ends.) */
static inline void rt_str_forget_table(rt_str *s) {
    if (s->table != NULL) {
        rt_free(s->table, rt_str_table_size(s));
        s->table = NULL;
    }
}

/* one more holder */
static inline rt_str *rt_str_retain(rt_str *s) {
    RT_CHECK_ALIVE(s->refs, 0);
    if (s->refs != 0)
        s->refs++;
    return s;
}

/* The last holder let go. Not inline: freeing is the rare path (and where gcc can see that a
 * literal is released, it warns about freeing it, not seeing that its count of 0 stops that). */
__attribute__((noinline, unused)) static void rt_str_destroy(rt_str *s) {
    rt_str_forget_table(s);
    rt_free(s, sizeof *s + (size_t)s->room + 1);
}

/* one holder less; NULL is a variable that has no value yet */
static inline void rt_str_release(rt_str *s) {
    if (s == NULL)
        return;
    RT_CHECK_ALIVE(s->refs, 0);
    if (s->refs != 0 && --s->refs == 0)
        rt_str_destroy(s);
}

/* a variable that held `old` now gets `value`, which is already counted for it */
static inline rt_str *rt_str_move(rt_str *old, rt_str *value) {
    rt_str_release(old);
    return value;
}

static inline int rt_utf8_width(unsigned char lead) {
    return lead < 0x80 ? 1 : lead < 0xE0 ? 2 : lead < 0xF0 ? 3 : 4;
}

/* A string with a copy of these UTF-8 bytes. */
static inline rt_str *rt_str_of(const char *text, int64_t bytes, int site) {
    int64_t chars = 0;
    for (int64_t i = 0; i < bytes; i++)
        chars += ((unsigned char)text[i] & 0xC0) != 0x80;  /* not a continuation byte */
    char *data;
    rt_str *s = rt_str_alloc(chars, bytes, &data, site);
    memcpy(data, text, (size_t)bytes);
    return s;
}

static inline void rt_str_make_table(rt_str *s, int site) {
    uint32_t *table = rt_alloc(rt_str_table_size(s), site);
    int64_t at = 0;
    for (int64_t i = 0; i < s->chars; i++) {
        if (i % RT_STRIDE == 0)
            table[i / RT_STRIDE] = (uint32_t)at;
        at += rt_utf8_width((unsigned char)s->data[at]);
    }
    s->table = table;
}

/* The byte position of character `index` (0 <= index < chars). */
static inline int64_t rt_str_position(rt_str *s, int64_t index, int site) {
    if (s->bytes == s->chars)  /* ASCII */
        return index;
    int64_t from = 0, at = 0;
    if (index >= RT_STRIDE && s->bytes <= (int64_t)UINT32_MAX) {
        if (s->table == NULL)
            rt_str_make_table(s, site);
        from = index / RT_STRIDE * RT_STRIDE;
        at = s->table[index / RT_STRIDE];
    }
    for (; from < index; from++)
        at += rt_utf8_width((unsigned char)s->data[at]);
    return at;
}

/* `index` as written (negative counts from the end) -> 0 .. length-1, or the trap `kind` */
static inline int64_t rt_index(int64_t index, int64_t length, int kind, int site) {
    int64_t at = index < 0 ? index + length : index;
    if (at < 0 || at >= length)
        rt_fail_index(site, kind, index, length);
    return at;
}

/* s[i] */
static inline rt_str *rt_str_get(rt_str *s, int64_t index, int site) {
    int64_t at = rt_str_position(s, rt_index(index, s->chars, RT_INDEX, site), site);
    unsigned char lead = (unsigned char)s->data[at];
    if (lead < 0x80)
        return &rt_ascii[lead];
    return rt_str_of(s->data + at, rt_utf8_width(lead), site);
}

static inline rt_str *rt_str_concat(const rt_str *a, const rt_str *b, int site) {
    if (a->chars + b->chars > RAMEN_MAX_LENGTH)
        rt_fail(site, RT_TOO_BIG, NULL);
    char *data;
    rt_str *s = rt_str_alloc(a->chars + b->chars, a->bytes + b->bytes, &data, site);
    memcpy(data, a->data, (size_t)a->bytes);
    memcpy(data + a->bytes, b->data, (size_t)b->bytes);
    return s;
}

/* `s = s + more`: takes over the variable's count on `s` and gives back a counted string. When
 * that variable is the only holder, nobody can see whether the string is new or made longer, so
 * it is made longer, with spare room that doubles: a loop of `+=` does not copy everything
 * every time. (Not inline, for the same reason as rt_str_destroy: gcc would warn that a literal
 * could be resized.) */
__attribute__((noinline, unused)) static rt_str *rt_str_append(rt_str *s, const rt_str *more,
                                                              int site) {
    if (s->refs != 1 || s == more) {
        rt_str *result = rt_str_concat(s, more, site);
        rt_str_release(s);
        return result;
    }
    if (s->chars + more->chars > RAMEN_MAX_LENGTH)
        rt_fail(site, RT_TOO_BIG, NULL);
    int64_t bytes = s->bytes + more->bytes;
    rt_str_forget_table(s);  /* before the length changes */
    if (bytes > s->room) {
        int64_t room = 2 * s->room > bytes ? 2 * s->room : bytes;
        s = rt_resize(s, sizeof *s + (size_t)s->room + 1, sizeof *s + (size_t)room + 1, site);
        s->room = room;
        s->data = (char *)(s + 1);
    }
    char *text = (char *)(s + 1);
    memcpy(text + s->bytes, more->data, (size_t)more->bytes);
    text[bytes] = '\0';
    s->chars += more->chars;
    s->bytes = bytes;
    return s;
}

static inline bool rt_str_eq(const rt_str *a, const rt_str *b) {
    return a->bytes == b->bytes && memcmp(a->data, b->data, (size_t)a->bytes) == 0;
}

/* <0, 0 or >0. UTF-8 bytes sort in the same order as the code points they stand for. */
static inline int rt_str_cmp(const rt_str *a, const rt_str *b) {
    int c = memcmp(a->data, b->data, (size_t)(a->bytes < b->bytes ? a->bytes : b->bytes));
    if (c != 0)
        return c;
    return a->bytes < b->bytes ? -1 : a->bytes > b->bytes ? 1 : 0;
}

static inline void rt_print_s(const rt_str *s) {
    rt_put(s->data, (size_t)s->bytes);
}

/* ----- the text of a value: what print() and str() show (values.show) ----- */

/* A growing piece of text. There is one, used again for each print() and str(). */
typedef struct {
    char *data;
    size_t length;
    size_t capacity;
    int site;  /* where it is being used, for an out-of-memory error */
} rt_buf;

static rt_buf rt_text;

static inline void rt_buf_add(rt_buf *b, const char *text, size_t n) {
    if (n > b->capacity - b->length) {
        size_t bigger = b->capacity < 64 ? 64 : 2 * b->capacity;
        if (bigger < b->length + n)
            bigger = b->length + n;
        if (bigger > RT_MEMORY_LIMIT - rt_bytes_used)
            rt_no_memory(b->site, true);
        char *data = realloc(b->data, bigger);
        if (data == NULL)
            rt_no_memory(b->site, false);
        b->data = data;
        b->capacity = bigger;
    }
    memcpy(b->data + b->length, text, n);
    b->length += n;
}

static inline void rt_text_start(int site) {
    rt_text.length = 0;
    rt_text.site = site;
}

static inline void rt_text_print(void) {
    rt_put(rt_text.data, rt_text.length);
}

static inline rt_str *rt_text_string(int site) {
    return rt_str_of(rt_text.data, (int64_t)rt_text.length, site);
}

/* Does Python's repr() write this character (>= 128) as it is? */
static inline bool rt_printable(uint32_t code) {
    int low = 0, high = rt_prog->unprintable_pairs - 1;
    while (low <= high) {
        int middle = (low + high) / 2;
        if (code < rt_prog->unprintable[2 * middle])
            high = middle - 1;
        else if (code > rt_prog->unprintable[2 * middle + 1])
            low = middle + 1;
        else
            return false;
    }
    return true;
}

static inline void rt_buf_escape(rt_buf *b, const char *format, uint32_t code) {
    char text[16];
    int n = snprintf(text, sizeof text, format, (unsigned)code);
    rt_buf_add(b, text, (size_t)n);
}

/* A string inside a list: Python's repr(), rule for rule (CPython's unicode_repr). */
static inline void rt_str_show(rt_buf *b, const rt_str *s) {
    size_t n = (size_t)s->bytes;
    bool single_inside = memchr(s->data, '\'', n) != NULL;
    bool double_inside = memchr(s->data, '"', n) != NULL;
    char quote = single_inside && !double_inside ? '"' : '\'';
    rt_buf_add(b, &quote, 1);
    size_t at = 0;
    while (at < n) {
        const unsigned char *p = (const unsigned char *)s->data + at;
        int width = rt_utf8_width(p[0]);
        if (width == 1) {
            char c = s->data[at];
            if (c == quote || c == '\\') {
                char two[2] = {'\\', c};
                rt_buf_add(b, two, 2);
            } else if (c == '\t') {
                rt_buf_add(b, "\\t", 2);
            } else if (c == '\n') {
                rt_buf_add(b, "\\n", 2);
            } else if (c == '\r') {
                rt_buf_add(b, "\\r", 2);
            } else if (p[0] < 0x20 || p[0] == 0x7f) {
                rt_buf_escape(b, "\\x%02x", p[0]);
            } else {
                rt_buf_add(b, &c, 1);
            }
        } else {
            uint32_t code = (uint32_t)(p[0] & (0x7f >> width));
            for (int i = 1; i < width; i++)
                code = code << 6 | (uint32_t)(p[i] & 0x3f);
            if (rt_printable(code))
                rt_buf_add(b, s->data + at, (size_t)width);
            else if (code <= 0xff)
                rt_buf_escape(b, "\\x%02x", code);
            else if (code <= 0xffff)
                rt_buf_escape(b, "\\u%04x", code);
            else
                rt_buf_escape(b, "\\U%08x", code);
        }
        at += (size_t)width;
    }
    rt_buf_add(b, &quote, 1);
}

static inline void rt_i64_show(rt_buf *b, int64_t value) {
    char text[24];
    rt_buf_add(b, text, (size_t)rt_int_text(value, text));
}

static inline void rt_f64_show(rt_buf *b, double value) {
    char text[40];
    rt_buf_add(b, text, (size_t)rt_float_text(value, text));
}

static inline void rt_bool_show(rt_buf *b, bool value) {
    rt_buf_add(b, value ? "True" : "False", value ? 4 : 5);
}

/* str(x) of the simple types */
static inline rt_str *rt_i64_tostr(int64_t value, int site) {
    char text[24];
    int n = rt_int_text(value, text);
    return rt_str_of(text, n, site);
}

static inline rt_str *rt_f64_tostr(double value, int site) {
    char text[40];
    int n = rt_float_text(value, text);
    return rt_str_of(text, n, site);
}

static inline rt_str *rt_bool_tostr(bool value) {
    return value ? &rt_true_text : &rt_false_text;
}

/* ----- lists (STAGE5_DESIGN.md section 4) ----- */

/* what == , str() / print() and `let` need to know about a list's items, for the simple types */
static inline bool rt_i64_eq(int64_t a, int64_t b) { return a == b; }
static inline bool rt_f64_eq(double a, double b) { return a == b; }
static inline bool rt_bool_eq(bool a, bool b) { return a == b; }
static inline int64_t rt_i64_freeze(int64_t v, int site) { (void)site; return v; }
static inline double rt_f64_freeze(double v, int site) { (void)site; return v; }
static inline bool rt_bool_freeze(bool v, int site) { (void)site; return v; }
static inline rt_str *rt_str_freeze(rt_str *s, int site) { (void)site; return rt_str_retain(s); }
/* numbers and bools have no count */
static inline int64_t rt_i64_retain(int64_t v) { return v; }
static inline double rt_f64_retain(double v) { return v; }
static inline bool rt_bool_retain(bool v) { return v; }
static inline void rt_i64_release(int64_t v) { (void)v; }
static inline void rt_f64_release(double v) { (void)v; }
static inline void rt_bool_release(bool v) { (void)v; }

#ifdef RAMEN_NO_FROZEN_CHECKS
#define RT_CHECK_FROZEN(xs, site) ((void)(xs), (void)(site))
#else
#define RT_CHECK_FROZEN(xs, site)                                                             \
    do {                                                                                      \
        if ((xs)->frozen)                                                                     \
            rt_fail((site), RT_AT_SITE, NULL); /* the message names the variable */           \
    } while (0)
#endif

/* RT_LIST(L, T, EQ, SHOW, FREEZE, RETAIN, RELEASE) makes the type L, a list of T, and its
 * functions. The last five are those of T; for a list of lists they are the inner list's L##_eq
 * and so on, so the inner type is made first. The functions are not `static`, on purpose
 * (RESEARCH_LOG H13). A frozen list holds only frozen lists, and never changes.
 *
 * Counting: a list holds one count on each of its items. new, copy, freeze and pop give back a
 * value that is already counted for the caller; get does not (the caller retains it if it
 * keeps it). push and set retain what they put in. A list can never hold itself (the types do
 * not allow it, tests/test_no_cycles.py), so every count reaches 0. */
#define RT_LIST(L, T, EQ, SHOW, FREEZE, RETAIN, RELEASE)                                      \
    typedef struct {                                                                          \
        int64_t refs; /* how many holders */                                                  \
        int64_t length;                                                                       \
        int64_t capacity;                                                                     \
        bool frozen;                                                                          \
        T *items;                                                                             \
    } L;                                                                                      \
                                                                                              \
    L *L##_new(int site) {                                                                    \
        L *xs = rt_alloc(sizeof *xs, site);                                                   \
        xs->refs = 1;                                                                         \
        xs->length = 0;                                                                       \
        xs->capacity = 0;                                                                     \
        xs->frozen = false;                                                                   \
        xs->items = NULL;                                                                     \
        return xs;                                                                            \
    }                                                                                         \
                                                                                              \
    L *L##_retain(L *xs) {                                                                    \
        RT_CHECK_ALIVE(xs->refs, 1);                                                          \
        xs->refs++;                                                                           \
        return xs;                                                                            \
    }                                                                                         \
                                                                                              \
    /* one holder less; the last one frees the list and lets go of its items */               \
    void L##_release(L *xs) {                                                                 \
        if (xs == NULL)                                                                       \
            return;                                                                           \
        RT_CHECK_ALIVE(xs->refs, 1);                                                          \
        if (--xs->refs != 0)                                                                  \
            return;                                                                           \
        for (int64_t i = 0; i < xs->length; i++)                                              \
            RELEASE(xs->items[i]);                                                            \
        if (xs->items != NULL)                                                                \
            rt_free(xs->items, (size_t)xs->capacity * sizeof(T));                             \
        rt_free(xs, sizeof *xs);                                                              \
    }                                                                                         \
                                                                                              \
    L *L##_move(L *old, L *value) {                                                           \
        L##_release(old);                                                                     \
        return value;                                                                         \
    }                                                                                         \
                                                                                              \
    void L##_push(L *xs, T value, int site) {                                                 \
        RT_CHECK_FROZEN(xs, site);                                                            \
        if (xs->length == xs->capacity) {                                                     \
            int64_t bigger = xs->capacity ? 2 * xs->capacity : 4;                             \
            xs->items = rt_resize(xs->items, (size_t)xs->capacity * sizeof(T),                \
                                  (size_t)bigger * sizeof(T), site);                          \
            xs->capacity = bigger;                                                            \
        }                                                                                     \
        xs->items[xs->length++] = RETAIN(value);                                              \
    }                                                                                         \
                                                                                              \
    T L##_get(const L *xs, int64_t index, int site) {                                         \
        return xs->items[rt_index(index, xs->length, RT_INDEX, site)];                        \
    }                                                                                         \
                                                                                              \
    void L##_set(L *xs, int64_t index, T value, int site) {                                   \
        RT_CHECK_FROZEN(xs, site);                                                            \
        int64_t at = rt_index(index, xs->length, RT_INDEX, site);                             \
        T kept = RETAIN(value); /* first: it may be the item that is there now */             \
        RELEASE(xs->items[at]);                                                               \
        xs->items[at] = kept;                                                                 \
    }                                                                                         \
                                                                                              \
    /* xs.pop(i); xs.pop() is index -1. The list's count on the item goes to the caller. */   \
    T L##_pop(L *xs, int64_t index, int site) {                                               \
        RT_CHECK_FROZEN(xs, site);                                                            \
        if (xs->length == 0)                                                                  \
            rt_fail(site, RT_POP_EMPTY, NULL);                                                \
        int64_t at = rt_index(index, xs->length, RT_POP_INDEX, site);                         \
        T value = xs->items[at];                                                              \
        memmove(xs->items + at, xs->items + at + 1,                                           \
                (size_t)(xs->length - at - 1) * sizeof(T));                                   \
        xs->length--;                                                                         \
        return value;                                                                         \
    }                                                                                         \
                                                                                              \
    /* a new, changeable list with the same items */                                          \
    L *L##_copy(const L *xs, int site) {                                                      \
        L *result = L##_new(site);                                                            \
        if (xs->length > 0) {                                                                 \
            result->items = rt_alloc((size_t)xs->length * sizeof(T), site);                   \
            for (int64_t i = 0; i < xs->length; i++)                                          \
                result->items[i] = RETAIN(xs->items[i]);                                      \
            result->length = result->capacity = xs->length;                                   \
        }                                                                                     \
        return result;                                                                        \
    }                                                                                         \
                                                                                              \
    /* `let`: a deep copy with every list in it frozen. A list that is already frozen can    \
     * never change, so it is shared (SPEC.md section 6). */                                  \
    L *L##_freeze(L *xs, int site) {                                                          \
        if (xs->frozen)                                                                       \
            return L##_retain(xs);                                                            \
        L *result = L##_new(site);                                                            \
        if (xs->length > 0) {                                                                 \
            result->items = rt_alloc((size_t)xs->length * sizeof(T), site);                   \
            for (int64_t i = 0; i < xs->length; i++)                                          \
                result->items[i] = FREEZE(xs->items[i], site);                                \
            result->length = result->capacity = xs->length;                                   \
        }                                                                                     \
        result->frozen = true;                                                                \
        return result;                                                                        \
    }                                                                                         \
                                                                                              \
    /* no shortcut for the same list: a list with a nan in it is not equal to itself */       \
    bool L##_eq(const L *a, const L *b) {                                                     \
        if (a->length != b->length)                                                           \
            return false;                                                                     \
        for (int64_t i = 0; i < a->length; i++)                                               \
            if (!EQ(a->items[i], b->items[i]))                                                \
                return false;                                                                 \
        return true;                                                                          \
    }                                                                                         \
                                                                                              \
    void L##_show(rt_buf *b, const L *xs) {                                                   \
        rt_buf_add(b, "[", 1);                                                                \
        for (int64_t i = 0; i < xs->length; i++) {                                            \
            if (i > 0)                                                                        \
                rt_buf_add(b, ", ", 2);                                                       \
            SHOW(b, xs->items[i]);                                                            \
        }                                                                                     \
        rt_buf_add(b, "]", 1);                                                                \
    }

/* RT_OPTION(O, T, EQ, SHOW, FREEZE, RETAIN, RELEASE) makes the type O, an Option of T, and its
 * functions; RT_RESULT(R, T, E, <the five of T>, <the five of E>) makes a Result. The five are
 * those of T (and E), as for RT_LIST. A value is a small struct passed by value (STAGE7_DESIGN.md
 * section 3): the tag, and the value of the active side; the other side is all zero bits.
 *
 * Counting: the struct has no count of its own. A slot that holds it owns one count on the
 * counted thing inside its active side (a string, a list, or a struct that has one). So O_retain
 * and O_release only pass the call on, and for a type with nothing counted inside they do
 * nothing. O_some, O_none, R_ok and R_err take over the count of what they are given. Not
 * `static`, like RT_LIST (RESEARCH_LOG H13). */
#define RT_OPTION(O, T, EQ, SHOW, FREEZE, RETAIN, RELEASE)                                    \
    typedef struct {                                                                          \
        bool some;                                                                            \
        T value;                                                                              \
    } O;                                                                                      \
                                                                                              \
    O O##_some(T value) {                                                                     \
        O o = {0};                                                                            \
        o.some = true;                                                                        \
        o.value = value;                                                                      \
        return o;                                                                             \
    }                                                                                         \
                                                                                              \
    O O##_none(void) {                                                                        \
        O o = {0};                                                                            \
        return o;                                                                             \
    }                                                                                         \
                                                                                              \
    O O##_retain(O o) {                                                                       \
        if (o.some)                                                                           \
            (void)RETAIN(o.value);                                                            \
        return o;                                                                             \
    }                                                                                         \
                                                                                              \
    void O##_release(O o) {                                                                   \
        if (o.some)                                                                           \
            RELEASE(o.value);                                                                 \
    }                                                                                         \
                                                                                              \
    O O##_move(O old, O value) {                                                              \
        O##_release(old);                                                                     \
        return value;                                                                         \
    }                                                                                         \
                                                                                              \
    /* `let`: the same side with the inside frozen; the answer is counted for the caller */   \
    O O##_freeze(O o, int site) {                                                             \
        if (o.some)                                                                           \
            o.value = FREEZE(o.value, site);                                                  \
        return o;                                                                             \
    }                                                                                         \
                                                                                              \
    bool O##_eq(O a, O b) {                                                                   \
        return a.some == b.some && (!a.some || EQ(a.value, b.value));                         \
    }                                                                                         \
                                                                                              \
    void O##_show(rt_buf *b, O o) {                                                           \
        if (!o.some) {                                                                        \
            rt_buf_add(b, "None", 4);                                                         \
            return;                                                                           \
        }                                                                                     \
        rt_buf_add(b, "Some(", 5);                                                            \
        SHOW(b, o.value);                                                                     \
        rt_buf_add(b, ")", 1);                                                                \
    }

#define RT_RESULT(R, T, E, TEQ, TSHOW, TFREEZE, TRETAIN, TRELEASE, EEQ, ESHOW, EFREEZE,       \
                  ERETAIN, ERELEASE)                                                          \
    typedef struct {                                                                          \
        bool ok;                                                                              \
        T value;                                                                              \
        E error;                                                                              \
    } R;                                                                                      \
                                                                                              \
    R R##_ok(T value) {                                                                       \
        R r = {0};                                                                            \
        r.ok = true;                                                                          \
        r.value = value;                                                                      \
        return r;                                                                             \
    }                                                                                         \
                                                                                              \
    R R##_err(E error) {                                                                      \
        R r = {0};                                                                            \
        r.error = error;                                                                      \
        return r;                                                                             \
    }                                                                                         \
                                                                                              \
    R R##_retain(R r) {                                                                       \
        if (r.ok)                                                                             \
            (void)TRETAIN(r.value);                                                           \
        else                                                                                  \
            (void)ERETAIN(r.error);                                                           \
        return r;                                                                             \
    }                                                                                         \
                                                                                              \
    void R##_release(R r) {                                                                   \
        if (r.ok)                                                                             \
            TRELEASE(r.value);                                                                \
        else                                                                                  \
            ERELEASE(r.error);                                                                \
    }                                                                                         \
                                                                                              \
    R R##_move(R old, R value) {                                                              \
        R##_release(old);                                                                     \
        return value;                                                                         \
    }                                                                                         \
                                                                                              \
    R R##_freeze(R r, int site) {                                                             \
        if (r.ok)                                                                             \
            r.value = TFREEZE(r.value, site);                                                 \
        else                                                                                  \
            r.error = EFREEZE(r.error, site);                                                 \
        return r;                                                                             \
    }                                                                                         \
                                                                                              \
    bool R##_eq(R a, R b) {                                                                   \
        if (a.ok != b.ok)                                                                     \
            return false;                                                                     \
        return a.ok ? TEQ(a.value, b.value) : EEQ(a.error, b.error);                          \
    }                                                                                         \
                                                                                              \
    void R##_show(rt_buf *b, R r) {                                                           \
        if (r.ok) {                                                                           \
            rt_buf_add(b, "Ok(", 3);                                                          \
            TSHOW(b, r.value);                                                                \
        } else {                                                                              \
            rt_buf_add(b, "Err(", 4);                                                         \
            ESHOW(b, r.error);                                                                \
        }                                                                                     \
        rt_buf_add(b, ")", 1);                                                                \
    }

/* ----- start and end ----- */

#ifdef _WIN32
static UINT rt_old_code_page;

static void rt_restore_console(void) {
    SetConsoleOutputCP(rt_old_code_page);
}
#endif

static inline void rt_start(const rt_program *program) {
#ifndef _WIN32
    /* `program | head -1` ends the program quietly, also when its parent ignores the signal */
    signal(SIGPIPE, SIG_DFL);
#else
    /* our text is UTF-8: tell the console, and put its old setting back at the end */
    rt_old_code_page = GetConsoleOutputCP();
    if (rt_old_code_page != 0 && SetConsoleOutputCP(CP_UTF8))
        atexit(rt_restore_console);
#endif
    rt_prog = program;
    rt_depth = 0;
    rt_blocks_made = rt_blocks_freed = rt_bytes_used = rt_bytes_most = 0;
    rt_report_memory = getenv("RAMEN_MEMORY_REPORT") != NULL;
    for (int c = 0; c < 128; c++) {
        rt_ascii_text[c][0] = (char)c;
        rt_ascii[c].refs = rt_ascii[c].room = 0;
        rt_ascii[c].chars = rt_ascii[c].bytes = 1;
        rt_ascii[c].data = rt_ascii_text[c];
        rt_ascii[c].table = NULL;
    }
    rt_console = isatty(fileno(stdout)) != 0;
    if (!rt_console)
        setvbuf(stdout, NULL, _IOFBF, 1 << 16);
}

/* The normal end of a program: by now every value must have been released. (A program that
 * stops with an error does not come here; the system takes its memory back.) */
static inline int rt_finish(void) {
    fflush(stdout);
    free(rt_text.data);  /* the text buffer of print and str() */
    rt_text.data = NULL;
    rt_text.length = rt_text.capacity = 0;
    rt_memory_report();
#ifdef RAMEN_CHECK_MEMORY
    if (rt_blocks_made != rt_blocks_freed || rt_bytes_used != 0) {
        fprintf(stderr, "InternalError: memory leak: %llu blocks made, %llu freed, %llu bytes "
                        "still in use (a bug in ramen, not in your program)\n",
                (unsigned long long)rt_blocks_made, (unsigned long long)rt_blocks_freed,
                (unsigned long long)rt_bytes_used);
        return 70;
    }
#endif
    return 0;
}

#endif /* RAMEN_RT_H */

#define RAMEN_MAX_DEPTH 100
#define RAMEN_MAX_RANGE 1000000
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
 * The generated C file defines RAMEN_MAX_DEPTH and RAMEN_MAX_RANGE (from interpreter.py)
 * before it includes this file, then gives rt_start() its table of error texts.
 *
 * Benchmark-only switches (CBACKEND.md section 5g), all off by default:
 *   RAMEN_NO_OVERFLOW_CHECKS  add/sub/mul/neg of ints wrap around instead of trapping
 *   RAMEN_NO_POSITIONS        a trap prints only the message, line and column: no call trail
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
#include <unistd.h>
#endif

#if !defined(RAMEN_MAX_DEPTH) || !defined(RAMEN_MAX_RANGE)
#error "define RAMEN_MAX_DEPTH and RAMEN_MAX_RANGE before including ramen_rt.h"
#endif

#define RT_NORETURN __attribute__((noreturn, cold, noinline))

/* ----- the kinds of trap, and the program's table of error texts ----- */

enum {
    RT_OVERFLOW, RT_DIV_ZERO, RT_CONVERT, RT_ROUND, RT_RANGE_STEP, RT_RANGE_BIG, RT_TOO_DEEP,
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
    const char *deep_message;  /* call sites: the too_deep message (it names the function) */
    const char *deep_fix;      /* call sites: its Fix: text */
} rt_site;

typedef struct {
    const char *path;                /* the .rmn file, full path (UTF-8) */
    const rt_site *sites;
    const char *before[RT_KINDS];    /* the message; for CONVERT and ROUND the text before the number */
    const char *after[RT_KINDS];     /* the text after the number (CONVERT, ROUND), else "" */
    const char *fix[RT_KINDS];
} rt_program;

static const rt_program *rt_prog;
static int rt_depth;
static int rt_trail[RAMEN_MAX_DEPTH + 1];
static bool rt_console;  /* stdout is a terminal: flush after every line, like Python */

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

/* Stop the program with a runtime error, exactly as ramen.print_problem shows it. `number` is
 * the text of the value in the message (CONVERT, ROUND), else NULL. */
RT_NORETURN static void rt_fail(int site, int kind, const char *number) {
#ifdef RAMEN_TRAP_HOOK
    rt_trap_hook(site, kind, number);
#endif
    fflush(stdout);  /* the program's output comes before the error */
    const rt_program *p = rt_prog;
    const rt_site *here = &p->sites[site];
    const char *message = kind == RT_TOO_DEEP ? here->deep_message : p->before[kind];
    const char *after = kind == RT_TOO_DEEP ? "" : p->after[kind];
    const char *fix = kind == RT_TOO_DEEP ? here->deep_fix : p->fix[kind];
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
    fflush(stderr);
    exit(1);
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

static inline int rt_bit_length(unsigned __int128 v) {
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
    unsigned __int128 numerator = (unsigned __int128)ua << shift_in;
    unsigned __int128 q = numerator / ub;
    bool sticky = numerator % ub != 0;
    int extra = rt_bit_length(q) - 53;  /* at least 63 - 53 = 10 */
    unsigned __int128 half = (unsigned __int128)1 << (extra - 1);
    unsigned __int128 rest = q & (((unsigned __int128)1 << extra) - 1);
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

/* ----- start and end ----- */

static inline void rt_start(const rt_program *program) {
    rt_prog = program;
    rt_depth = 0;
    rt_console = isatty(fileno(stdout)) != 0;
    if (!rt_console)
        setvbuf(stdout, NULL, _IOFBF, 1 << 16);
}

static inline int rt_finish(void) {
    fflush(stdout);
    return 0;
}

#endif /* RAMEN_RT_H */


/* p52_made by `ramen build` from s108152.rmn -- do not edit */

/* the error texts: one site for each place that can stop the program */
static const rt_site p52_SITES[] = {
    {68, 1, "\", line 68, in <program>\n    main()\n", ", line 68, column 1\n    main()\n    ^\n", "too many calls inside each other (does 'main' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {19, 12, "\", line 19, in f1\n    if (c0 - a) <= (-2 - c0):\n", ", line 19, column 12 (in f1)\n        if (c0 - a) <= (-2 - c0):\n               ^\n", 0, 0},
    {19, 24, "\", line 19, in f1\n    if (c0 - a) <= (-2 - c0):\n", ", line 19, column 24 (in f1)\n        if (c0 - a) <= (-2 - c0):\n                           ^\n", 0, 0},
    {23, 21, "\", line 23, in f1\n    c0 = c0 + 1\n", ", line 23, column 21 (in f1)\n                c0 = c0 + 1\n                        ^\n", 0, 0},
    {25, 24, "\", line 25, in f1\n    x = f1(abs(4), a, d - 1)\n", ", line 25, column 24 (in f1)\n                    x = f1(abs(4), a, d - 1)\n                           ^\n", 0, 0},
    {25, 37, "\", line 25, in f1\n    x = f1(abs(4), a, d - 1)\n", ", line 25, column 37 (in f1)\n                    x = f1(abs(4), a, d - 1)\n                                        ^\n", 0, 0},
    {25, 21, "\", line 25, in f1\n    x = f1(abs(4), a, d - 1)\n", ", line 25, column 21 (in f1)\n                    x = f1(abs(4), a, d - 1)\n                        ^\n", "too many calls inside each other (does 'f1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {26, 13, "\", line 26, in f1\n    elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n", ", line 26, column 13 (in f1)\n        elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n                ^\n", 0, 0},
    {26, 25, "\", line 26, in f1\n    elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n", ", line 26, column 25 (in f1)\n        elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n                            ^\n", 0, 0},
    {26, 38, "\", line 26, in f1\n    elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n", ", line 26, column 38 (in f1)\n        elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n                                         ^\n", 0, 0},
    {26, 49, "\", line 26, in f1\n    elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n", ", line 26, column 49 (in f1)\n        elif (y % -1) <= (z + c1) or ((b % 2) >= (y * z)):\n                                                    ^\n", 0, 0},
    {29, 21, "\", line 29, in f1\n    c0 = c0 + 1\n", ", line 29, column 21 (in f1)\n                c0 = c0 + 1\n                        ^\n", 0, 0},
    {31, 30, "\", line 31, in f1\n    y = f1(b, (y + c0), d - 1)\n", ", line 31, column 30 (in f1)\n                    y = f1(b, (y + c0), d - 1)\n                                 ^\n", 0, 0},
    {31, 39, "\", line 31, in f1\n    y = f1(b, (y + c0), d - 1)\n", ", line 31, column 39 (in f1)\n                    y = f1(b, (y + c0), d - 1)\n                                          ^\n", 0, 0},
    {31, 21, "\", line 31, in f1\n    y = f1(b, (y + c0), d - 1)\n", ", line 31, column 21 (in f1)\n                    y = f1(b, (y + c0), d - 1)\n                        ^\n", "too many calls inside each other (does 'f1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {33, 24, "\", line 33, in f1\n    y = ((--1) + (-0))\n", ", line 33, column 24 (in f1)\n                y = ((--1) + (-0))\n                           ^\n", 0, 0},
    {34, 15, "\", line 34, in f1\n    if (z * a) > (x % (abs(b) + 1)):\n", ", line 34, column 15 (in f1)\n            if (z * a) > (x % (abs(b) + 1)):\n                  ^\n", 0, 0},
    {34, 28, "\", line 34, in f1\n    if (z * a) > (x % (abs(b) + 1)):\n", ", line 34, column 28 (in f1)\n            if (z * a) > (x % (abs(b) + 1)):\n                               ^\n", 0, 0},
    {34, 35, "\", line 34, in f1\n    if (z * a) > (x % (abs(b) + 1)):\n", ", line 34, column 35 (in f1)\n            if (z * a) > (x % (abs(b) + 1)):\n                                      ^\n", 0, 0},
    {34, 25, "\", line 34, in f1\n    if (z * a) > (x % (abs(b) + 1)):\n", ", line 34, column 25 (in f1)\n            if (z * a) > (x % (abs(b) + 1)):\n                            ^\n", 0, 0},
    {35, 25, "\", line 35, in f1\n    z = max((-1 + 1), z)\n", ", line 35, column 25 (in f1)\n                z = max((-1 + 1), z)\n                            ^\n", 0, 0},
    {36, 24, "\", line 36, in f1\n    if y >= (z // a) or not (b <= 5):\n", ", line 36, column 24 (in f1)\n                if y >= (z // a) or not (b <= 5):\n                           ^\n", 0, 0},
    {37, 34, "\", line 37, in f1\n    return abs((y % (abs(a) + 1)))\n", ", line 37, column 34 (in f1)\n                    return abs((y % (abs(a) + 1)))\n                                     ^\n", 0, 0},
    {37, 41, "\", line 37, in f1\n    return abs((y % (abs(a) + 1)))\n", ", line 37, column 41 (in f1)\n                    return abs((y % (abs(a) + 1)))\n                                            ^\n", 0, 0},
    {37, 31, "\", line 37, in f1\n    return abs((y % (abs(a) + 1)))\n", ", line 37, column 31 (in f1)\n                    return abs((y % (abs(a) + 1)))\n                                  ^\n", 0, 0},
    {37, 24, "\", line 37, in f1\n    return abs((y % (abs(a) + 1)))\n", ", line 37, column 24 (in f1)\n                    return abs((y % (abs(a) + 1)))\n                           ^\n", 0, 0},
    {38, 21, "\", line 38, in f1\n    y = ((y + y) - (c1 % 2))\n", ", line 38, column 21 (in f1)\n                y = ((y + y) - (c1 % 2))\n                        ^\n", 0, 0},
    {38, 32, "\", line 38, in f1\n    y = ((y + y) - (c1 % 2))\n", ", line 38, column 32 (in f1)\n                y = ((y + y) - (c1 % 2))\n                                   ^\n", 0, 0},
    {38, 26, "\", line 38, in f1\n    y = ((y + y) - (c1 % 2))\n", ", line 38, column 26 (in f1)\n                y = ((y + y) - (c1 % 2))\n                             ^\n", 0, 0},
    {39, 37, "\", line 39, in f1\n    elif (--1) >= z or (4 > (c0 + c1)):\n", ", line 39, column 37 (in f1)\n            elif (--1) >= z or (4 > (c0 + c1)):\n                                        ^\n", 0, 0},
    {41, 33, "\", line 41, in f1\n    if c0 != y and ((c1 - 9) >= (1000000007 // -2)):\n", ", line 41, column 33 (in f1)\n                if c0 != y and ((c1 - 9) >= (1000000007 // -2)):\n                                    ^\n", 0, 0},
    {41, 53, "\", line 41, in f1\n    if c0 != y and ((c1 - 9) >= (1000000007 // -2)):\n", ", line 41, column 53 (in f1)\n                if c0 != y and ((c1 - 9) >= (1000000007 // -2)):\n                                                        ^\n", 0, 0},
    {42, 29, "\", line 42, in f1\n    return ((-1 * 4611686018427387904) * (9 + -1))\n", ", line 42, column 29 (in f1)\n                    return ((-1 * 4611686018427387904) * (9 + -1))\n                                ^\n", 0, 0},
    {42, 57, "\", line 42, in f1\n    return ((-1 * 4611686018427387904) * (9 + -1))\n", ", line 42, column 57 (in f1)\n                    return ((-1 * 4611686018427387904) * (9 + -1))\n                                                            ^\n", 0, 0},
    {42, 52, "\", line 42, in f1\n    return ((-1 * 4611686018427387904) * (9 + -1))\n", ", line 42, column 52 (in f1)\n                    return ((-1 * 4611686018427387904) * (9 + -1))\n                                                       ^\n", 0, 0},
    {43, 9, "\", line 43, in f1\n    z = abs(-1)\n", ", line 43, column 9 (in f1)\n        z = abs(-1)\n            ^\n", 0, 0},
    {45, 13, "\", line 45, in f1\n    x = ((x + 4) // (c1 // (abs(c1) + 1)))\n", ", line 45, column 13 (in f1)\n        x = ((x + 4) // (c1 // (abs(c1) + 1)))\n                ^\n", 0, 0},
    {45, 29, "\", line 45, in f1\n    x = ((x + 4) // (c1 // (abs(c1) + 1)))\n", ", line 45, column 29 (in f1)\n        x = ((x + 4) // (c1 // (abs(c1) + 1)))\n                                ^\n", 0, 0},
    {45, 37, "\", line 45, in f1\n    x = ((x + 4) // (c1 // (abs(c1) + 1)))\n", ", line 45, column 37 (in f1)\n        x = ((x + 4) // (c1 // (abs(c1) + 1)))\n                                        ^\n", 0, 0},
    {45, 25, "\", line 45, in f1\n    x = ((x + 4) // (c1 // (abs(c1) + 1)))\n", ", line 45, column 25 (in f1)\n        x = ((x + 4) // (c1 // (abs(c1) + 1)))\n                            ^\n", 0, 0},
    {45, 18, "\", line 45, in f1\n    x = ((x + 4) // (c1 // (abs(c1) + 1)))\n", ", line 45, column 18 (in f1)\n        x = ((x + 4) // (c1 // (abs(c1) + 1)))\n                     ^\n", 0, 0},
    {46, 44, "\", line 46, in f1\n    return (min(-9223372036854775807, x) - abs(y))\n", ", line 46, column 44 (in f1)\n        return (min(-9223372036854775807, x) - abs(y))\n                                               ^\n", 0, 0},
    {46, 42, "\", line 46, in f1\n    return (min(-9223372036854775807, x) - abs(y))\n", ", line 46, column 42 (in f1)\n        return (min(-9223372036854775807, x) - abs(y))\n                                             ^\n", 0, 0},
    {66, 11, "\", line 66, in main\n    print(f1(-3, -2, 3))\n", ", line 66, column 11 (in main)\n        print(f1(-3, -2, 3))\n              ^\n", "too many calls inside each other (does 'f1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
};
static const rt_program p52_PROGRAM = {
    "s108152.rmn",
    p52_SITES,
    {"integer overflow (ints are 64-bit: -9223372036854775808 to 9223372036854775807)", "division by zero", "cannot turn ", "cannot round ", "range step cannot be 0", "range is too big (limit 1000000)", ""},
    {"", "", " into an int", "", "", "", ""},
    {"Use smaller numbers: ints are 64-bit (up to 9223372036854775807).", "Check the number you divide by before dividing.", "Read the message and check the code near that line.", "Read the message and check the code near that line.", "Read the message and check the code near that line.", "Use a smaller range.", ""},
};

static int64_t r_p52_f1(int64_t v_p52_a, int64_t v_p52_b, int64_t v_p52_d);
static void r_p52_main(void);

/* fn f1(a: i64, b: i64, d: i64) -> i64   (line 13) */
static int64_t r_p52_f1(int64_t v_p52_a, int64_t v_p52_b, int64_t v_p52_d) {
    int64_t v_p52_x = 0;
    int64_t v_p52_y = 0;
    int64_t v_p52_z = 0;
    int64_t v_p52_c0 = 0;
    int64_t v_p52_c1 = 0;
    int64_t v_p52_t0 = 0;
    int64_t v_p52_t1 = 0;
    bool v_p52_t2 = 0;
    bool v_p52_t3 = 0;
    bool v_p52_t4 = 0;
    int64_t v_p52_t5 = 0;
    bool v_p52_t6 = 0;
    int64_t v_p52_t7 = 0;
    int64_t v_p52_t8 = 0;
    int64_t v_p52_t9 = 0;
    bool v_p52_t10 = 0;
    int64_t v_p52_t11 = 0;
    int64_t v_p52_t12 = 0;
    bool v_p52_t13 = 0;
    bool v_p52_t14 = 0;
    bool v_p52_t15 = 0;
    int64_t v_p52_t16 = 0;
    int64_t v_p52_t17 = 0;
    int64_t v_p52_t18 = 0;
    int64_t v_p52_t19 = 0;
    bool v_p52_t20 = 0;
    int64_t v_p52_t21 = 0;
    int64_t v_p52_t22 = 0;
    bool v_p52_t23 = 0;
    int64_t v_p52_t24 = 0;
    int64_t v_p52_t25 = 0;
    bool v_p52_t26 = 0;
    int64_t v_p52_t27 = 0;
    bool v_p52_t28 = 0;
    bool v_p52_t29 = 0;
    int64_t v_p52_t30 = 0;
    bool v_p52_t31 = 0;
    int64_t v_p52_t32 = 0;
    int64_t v_p52_t33 = 0;
    int64_t v_p52_t34 = 0;
    bool v_p52_t35 = 0;
    int64_t v_p52_t36 = 0;
    int64_t v_p52_t37 = 0;
    bool v_p52_t38 = 0;
    int64_t v_p52_t39 = 0;
    bool v_p52_t40 = 0;
    bool v_p52_t41 = 0;
    int64_t v_p52_t42 = 0;
    int64_t v_p52_t43 = 0;
    bool v_p52_t44 = 0;
    int64_t v_p52_t45 = 0;
    int64_t v_p52_t46 = 0;
    int64_t v_p52_t47 = 0;
    int64_t v_p52_t48 = 0;
    bool v_p52_t49 = 0;
    int64_t v_p52_t50 = 0;
    int64_t v_p52_t51 = 0;
    bool v_p52_t52 = 0;
    int64_t v_p52_t53 = 0;
    int64_t v_p52_t54 = 0;
    int64_t v_p52_t55 = 0;
    bool v_p52_t56 = 0;
    int64_t v_p52_t57 = 0;
    bool v_p52_t58 = 0;
    int64_t v_p52_t59 = 0;
    (void)v_p52_a;
    (void)v_p52_b;
    (void)v_p52_d;
    v_p52_x = v_p52_a;
    v_p52_y = INT64_C(9);
    v_p52_z = v_p52_a;
    v_p52_c0 = INT64_C(0);
    v_p52_c1 = INT64_C(0);
    v_p52_t0 = rt_sub_i(v_p52_c0, v_p52_a, 1);  /* line 19 */
    v_p52_t1 = rt_sub_i(INT64_C(-2), v_p52_c0, 2);  /* line 19 */
    v_p52_t2 = v_p52_t0 <= v_p52_t1;
    if (v_p52_t2) goto L_p52_if1_then; else goto L_p52_if1_else;
L_p52_if1_then:;
    rt_print_i(v_p52_z);
    rt_print_nl();
    v_p52_c0 = INT64_C(0);
    goto L_p52_while1_head;
L_p52_while1_head:;
    v_p52_t3 = v_p52_c0 < INT64_C(4);
    if (v_p52_t3) goto L_p52_while1_body; else goto L_p52_while1_end;
L_p52_while1_body:;
    v_p52_c0 = rt_add_i(v_p52_c0, INT64_C(1), 3);  /* line 23 */
    v_p52_t4 = v_p52_d > INT64_C(0);
    if (v_p52_t4) goto L_p52_if2_then; else goto L_p52_if2_end;
L_p52_if2_then:;
    v_p52_t5 = INT64_C(4);
    v_p52_t6 = INT64_C(4) < INT64_C(0);
    if (v_p52_t6) goto L_p52_abs1_neg; else goto L_p52_abs1_end;
L_p52_abs1_neg:;
    v_p52_t5 = rt_neg_i(INT64_C(4), 4);  /* line 25 */
    goto L_p52_abs1_end;
L_p52_abs1_end:;
    v_p52_t7 = rt_sub_i(v_p52_d, INT64_C(1), 5);  /* line 25 */
    rt_push(6);  /* line 25 */
    v_p52_x = r_p52_f1(v_p52_t5, v_p52_a, v_p52_t7);
    rt_pop();
    goto L_p52_if2_end;
L_p52_if2_end:;
    goto L_p52_while1_head;
L_p52_while1_end:;
    goto L_p52_if1_end;
L_p52_if1_else:;
    v_p52_t8 = rt_mod_i(v_p52_y, INT64_C(-1), 7);  /* line 26 */
    v_p52_t9 = rt_add_i(v_p52_z, v_p52_c1, 8);  /* line 26 */
    v_p52_t10 = v_p52_t8 <= v_p52_t9;
    if (v_p52_t10) goto L_p52_if3_then; else goto L_p52_or1_rhs;
L_p52_or1_rhs:;
    v_p52_t11 = rt_mod_i(v_p52_b, INT64_C(2), 9);  /* line 26 */
    v_p52_t12 = rt_mul_i(v_p52_y, v_p52_z, 10);  /* line 26 */
    v_p52_t13 = v_p52_t11 >= v_p52_t12;
    if (v_p52_t13) goto L_p52_if3_then; else goto L_p52_if3_end;
L_p52_if3_then:;
    v_p52_c0 = INT64_C(0);
    goto L_p52_while2_head;
L_p52_while2_head:;
    v_p52_t14 = v_p52_c0 < INT64_C(5);
    if (v_p52_t14) goto L_p52_while2_body; else goto L_p52_while2_end;
L_p52_while2_body:;
    v_p52_c0 = rt_add_i(v_p52_c0, INT64_C(1), 11);  /* line 29 */
    v_p52_t15 = v_p52_d > INT64_C(0);
    if (v_p52_t15) goto L_p52_if4_then; else goto L_p52_if4_end;
L_p52_if4_then:;
    v_p52_t16 = rt_add_i(v_p52_y, v_p52_c0, 12);  /* line 31 */
    v_p52_t17 = rt_sub_i(v_p52_d, INT64_C(1), 13);  /* line 31 */
    rt_push(14);  /* line 31 */
    v_p52_y = r_p52_f1(v_p52_b, v_p52_t16, v_p52_t17);
    rt_pop();
    goto L_p52_if4_end;
L_p52_if4_end:;
    v_p52_x = INT64_C(-3);
    v_p52_y = rt_add_i(INT64_C(1), INT64_C(0), 15);  /* line 33 */
    goto L_p52_while2_head;
L_p52_while2_end:;
    v_p52_t18 = rt_mul_i(v_p52_z, v_p52_a, 16);  /* line 34 */
    v_p52_t19 = v_p52_b;
    v_p52_t20 = v_p52_b < INT64_C(0);
    if (v_p52_t20) goto L_p52_abs2_neg; else goto L_p52_abs2_end;
L_p52_abs2_neg:;
    v_p52_t19 = rt_neg_i(v_p52_b, 17);  /* line 34 */
    goto L_p52_abs2_end;
L_p52_abs2_end:;
    v_p52_t21 = rt_add_i(v_p52_t19, INT64_C(1), 18);  /* line 34 */
    v_p52_t22 = rt_mod_i(v_p52_x, v_p52_t21, 19);  /* line 34 */
    v_p52_t23 = v_p52_t18 > v_p52_t22;
    if (v_p52_t23) goto L_p52_if5_then; else goto L_p52_if5_else;
L_p52_if5_then:;
    v_p52_t24 = rt_add_i(INT64_C(-1), INT64_C(1), 20);  /* line 35 */
    v_p52_t25 = v_p52_t24;
    v_p52_t26 = v_p52_z > v_p52_t25;
    if (v_p52_t26) goto L_p52_max1_take1; else goto L_p52_max1_next1;
L_p52_max1_take1:;
    v_p52_t25 = v_p52_z;
    goto L_p52_max1_next1;
L_p52_max1_next1:;
    v_p52_z = v_p52_t25;
    v_p52_t27 = rt_floordiv_i(v_p52_z, v_p52_a, 21);  /* line 36 */
    v_p52_t28 = v_p52_y >= v_p52_t27;
    if (v_p52_t28) goto L_p52_if6_then; else goto L_p52_or2_rhs;
L_p52_or2_rhs:;
    v_p52_t29 = v_p52_b <= INT64_C(5);
    if (v_p52_t29) goto L_p52_if6_end; else goto L_p52_if6_then;
L_p52_if6_then:;
    v_p52_t30 = v_p52_a;
    v_p52_t31 = v_p52_a < INT64_C(0);
    if (v_p52_t31) goto L_p52_abs3_neg; else goto L_p52_abs3_end;
L_p52_abs3_neg:;
    v_p52_t30 = rt_neg_i(v_p52_a, 22);  /* line 37 */
    goto L_p52_abs3_end;
L_p52_abs3_end:;
    v_p52_t32 = rt_add_i(v_p52_t30, INT64_C(1), 23);  /* line 37 */
    v_p52_t33 = rt_mod_i(v_p52_y, v_p52_t32, 24);  /* line 37 */
    v_p52_t34 = v_p52_t33;
    v_p52_t35 = v_p52_t33 < INT64_C(0);
    if (v_p52_t35) goto L_p52_abs4_neg; else goto L_p52_abs4_end;
L_p52_abs4_neg:;
    v_p52_t34 = rt_neg_i(v_p52_t33, 25);  /* line 37 */
    goto L_p52_abs4_end;
L_p52_abs4_end:;
    return v_p52_t34;
L_p52_if6_end:;
    v_p52_t36 = rt_add_i(v_p52_y, v_p52_y, 26);  /* line 38 */
    v_p52_t37 = rt_mod_i(v_p52_c1, INT64_C(2), 27);  /* line 38 */
    v_p52_y = rt_sub_i(v_p52_t36, v_p52_t37, 28);  /* line 38 */
    goto L_p52_if5_end;
L_p52_if5_else:;
    v_p52_t38 = INT64_C(1) >= v_p52_z;
    if (v_p52_t38) goto L_p52_if7_then; else goto L_p52_or3_rhs;
L_p52_or3_rhs:;
    v_p52_t39 = rt_add_i(v_p52_c0, v_p52_c1, 29);  /* line 39 */
    v_p52_t40 = INT64_C(4) > v_p52_t39;
    if (v_p52_t40) goto L_p52_if7_then; else goto L_p52_if7_end;
L_p52_if7_then:;
    rt_print_i(v_p52_z);
    rt_print_nl();
    v_p52_t41 = v_p52_c0 != v_p52_y;
    if (v_p52_t41) goto L_p52_and1_rhs; else goto L_p52_if8_end;
L_p52_and1_rhs:;
    v_p52_t42 = rt_sub_i(v_p52_c1, INT64_C(9), 30);  /* line 41 */
    v_p52_t43 = rt_floordiv_i(INT64_C(1000000007), INT64_C(-2), 31);  /* line 41 */
    v_p52_t44 = v_p52_t42 >= v_p52_t43;
    if (v_p52_t44) goto L_p52_if8_then; else goto L_p52_if8_end;
L_p52_if8_then:;
    v_p52_t45 = rt_mul_i(INT64_C(-1), INT64_C(4611686018427387904), 32);  /* line 42 */
    v_p52_t46 = rt_add_i(INT64_C(9), INT64_C(-1), 33);  /* line 42 */
    v_p52_t47 = rt_mul_i(v_p52_t45, v_p52_t46, 34);  /* line 42 */
    return v_p52_t47;
L_p52_if8_end:;
    goto L_p52_if7_end;
L_p52_if7_end:;
    goto L_p52_if5_end;
L_p52_if5_end:;
    goto L_p52_if3_end;
L_p52_if3_end:;
    goto L_p52_if1_end;
L_p52_if1_end:;
    v_p52_t48 = INT64_C(-1);
    v_p52_t49 = INT64_C(-1) < INT64_C(0);
    if (v_p52_t49) goto L_p52_abs5_neg; else goto L_p52_abs5_end;
L_p52_abs5_neg:;
    v_p52_t48 = rt_neg_i(INT64_C(-1), 35);  /* line 43 */
    goto L_p52_abs5_end;
L_p52_abs5_end:;
    v_p52_z = v_p52_t48;
    rt_print_i(v_p52_a);
    rt_print_nl();
    v_p52_t50 = rt_add_i(v_p52_x, INT64_C(4), 36);  /* line 45 */
    v_p52_t51 = v_p52_c1;
    v_p52_t52 = v_p52_c1 < INT64_C(0);
    if (v_p52_t52) goto L_p52_abs6_neg; else goto L_p52_abs6_end;
L_p52_abs6_neg:;
    v_p52_t51 = rt_neg_i(v_p52_c1, 37);  /* line 45 */
    goto L_p52_abs6_end;
L_p52_abs6_end:;
    v_p52_t53 = rt_add_i(v_p52_t51, INT64_C(1), 38);  /* line 45 */
    v_p52_t54 = rt_floordiv_i(v_p52_c1, v_p52_t53, 39);  /* line 45 */
    v_p52_x = rt_floordiv_i(v_p52_t50, v_p52_t54, 40);  /* line 45 */
    v_p52_t55 = INT64_C(-9223372036854775807);
    v_p52_t56 = v_p52_x < v_p52_t55;
    if (v_p52_t56) goto L_p52_min1_take1; else goto L_p52_min1_next1;
L_p52_min1_take1:;
    v_p52_t55 = v_p52_x;
    goto L_p52_min1_next1;
L_p52_min1_next1:;
    v_p52_t57 = v_p52_y;
    v_p52_t58 = v_p52_y < INT64_C(0);
    if (v_p52_t58) goto L_p52_abs7_neg; else goto L_p52_abs7_end;
L_p52_abs7_neg:;
    v_p52_t57 = rt_neg_i(v_p52_y, 41);  /* line 46 */
    goto L_p52_abs7_end;
L_p52_abs7_end:;
    v_p52_t59 = rt_sub_i(v_p52_t55, v_p52_t57, 42);  /* line 46 */
    return v_p52_t59;
}

/* fn main() -> unit   (line 65) */
static void r_p52_main(void) {
    int64_t v_p52_t0 = 0;
    rt_push(43);  /* line 66 */
    v_p52_t0 = r_p52_f1(INT64_C(-3), INT64_C(-2), INT64_C(3));
    rt_pop();
    rt_print_i(v_p52_t0);
    rt_print_nl();
    return;
}

int p52_run(void) {
    rt_start(&p52_PROGRAM);
    rt_push(0);
    r_p52_main();
    rt_pop();
    return rt_finish();
}

/* p61_made by `ramen build` from s108161.rmn -- do not edit */

/* the error texts: one site for each place that can stop the program */
static const rt_site p61_SITES[] = {
    {96, 1, "\", line 96, in <program>\n    main()\n", ", line 96, column 1\n    main()\n    ^\n", "too many calls inside each other (does 'main' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {7, 17, "\", line 7, in f0\n    z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n", ", line 7, column 17 (in f0)\n        z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n                    ^\n", 0, 0},
    {7, 24, "\", line 7, in f0\n    z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n", ", line 7, column 24 (in f0)\n        z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n                           ^\n", 0, 0},
    {7, 14, "\", line 7, in f0\n    z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n", ", line 7, column 14 (in f0)\n        z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n                 ^\n", 0, 0},
    {7, 32, "\", line 7, in f0\n    z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n", ", line 7, column 32 (in f0)\n        z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n                                   ^\n", 0, 0},
    {7, 30, "\", line 7, in f0\n    z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n", ", line 7, column 30 (in f0)\n        z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n                                 ^\n", 0, 0},
    {7, 41, "\", line 7, in f0\n    z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n", ", line 7, column 41 (in f0)\n        z = (((4 % (abs(b) + 1)) * abs(1))) % 1009\n                                            ^\n", 0, 0},
    {8, 30, "\", line 8, in f0\n    z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n", ", line 8, column 30 (in f0)\n        z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n                                 ^\n", 0, 0},
    {8, 37, "\", line 8, in f0\n    z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n", ", line 8, column 37 (in f0)\n        z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n                                        ^\n", 0, 0},
    {8, 27, "\", line 8, in f0\n    z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n", ", line 8, column 27 (in f0)\n        z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n                              ^\n", 0, 0},
    {8, 22, "\", line 8, in f0\n    z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n", ", line 8, column 22 (in f0)\n        z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n                         ^\n", 0, 0},
    {8, 45, "\", line 8, in f0\n    z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n", ", line 8, column 45 (in f0)\n        z = ((max(c0, x) + (4 % (abs(x) + 1)))) % 1009\n                                                ^\n", 0, 0},
    {9, 8, "\", line 9, in f0\n    if abs(a) != (b // 1) and not (-3 <= (x % 5)):\n", ", line 9, column 8 (in f0)\n        if abs(a) != (b // 1) and not (-3 <= (x % 5)):\n           ^\n", 0, 0},
    {9, 21, "\", line 9, in f0\n    if abs(a) != (b // 1) and not (-3 <= (x % 5)):\n", ", line 9, column 21 (in f0)\n        if abs(a) != (b // 1) and not (-3 <= (x % 5)):\n                        ^\n", 0, 0},
    {9, 45, "\", line 9, in f0\n    if abs(a) != (b // 1) and not (-3 <= (x % 5)):\n", ", line 9, column 45 (in f0)\n        if abs(a) != (b // 1) and not (-3 <= (x % 5)):\n                                                ^\n", 0, 0},
    {10, 19, "\", line 10, in f0\n    return (-(-a))\n", ", line 10, column 19 (in f0)\n            return (-(-a))\n                      ^\n", 0, 0},
    {10, 17, "\", line 10, in f0\n    return (-(-a))\n", ", line 10, column 17 (in f0)\n            return (-(-a))\n                    ^\n", 0, 0},
    {12, 19, "\", line 12, in f0\n    z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n", ", line 12, column 19 (in f0)\n            z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n                      ^\n", 0, 0},
    {12, 32, "\", line 12, in f0\n    z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n", ", line 12, column 32 (in f0)\n            z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n                                   ^\n", 0, 0},
    {12, 39, "\", line 12, in f0\n    z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n", ", line 12, column 39 (in f0)\n            z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n                                          ^\n", 0, 0},
    {12, 28, "\", line 12, in f0\n    z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n", ", line 12, column 28 (in f0)\n            z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n                               ^\n", 0, 0},
    {12, 48, "\", line 12, in f0\n    z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n", ", line 12, column 48 (in f0)\n            z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n                                                   ^\n", 0, 0},
    {12, 13, "\", line 12, in f0\n    z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n", ", line 12, column 13 (in f0)\n            z = f0((y - y), (y // (abs(9) + 1)), d - 1)\n                ^\n", "too many calls inside each other (does 'f0' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {13, 11, "\", line 13, in f0\n    if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n", ", line 13, column 11 (in f0)\n        if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n              ^\n", 0, 0},
    {13, 22, "\", line 13, in f0\n    if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n", ", line 13, column 22 (in f0)\n        if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n                         ^\n", 0, 0},
    {13, 38, "\", line 13, in f0\n    if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n", ", line 13, column 38 (in f0)\n        if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n                                         ^\n", 0, 0},
    {13, 45, "\", line 13, in f0\n    if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n", ", line 13, column 45 (in f0)\n        if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n                                                ^\n", 0, 0},
    {13, 34, "\", line 13, in f0\n    if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n", ", line 13, column 34 (in f0)\n        if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n                                     ^\n", 0, 0},
    {13, 57, "\", line 13, in f0\n    if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n", ", line 13, column 57 (in f0)\n        if (x - b) != (0 - 2) or ((0 // (abs(b) + 1)) >= (z * 1)):\n                                                            ^\n", 0, 0},
    {14, 17, "\", line 14, in f0\n    x = (b) % 1009\n", ", line 14, column 17 (in f0)\n            x = (b) % 1009\n                    ^\n", 0, 0},
    {15, 14, "\", line 15, in f0\n    elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n", ", line 15, column 14 (in f0)\n        elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n                 ^\n", 0, 0},
    {15, 24, "\", line 15, in f0\n    elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n", ", line 15, column 24 (in f0)\n        elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n                           ^\n", 0, 0},
    {15, 52, "\", line 15, in f0\n    elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n", ", line 15, column 52 (in f0)\n        elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n                                                       ^\n", 0, 0},
    {15, 60, "\", line 15, in f0\n    elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n", ", line 15, column 60 (in f0)\n        elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n                                                               ^\n", 0, 0},
    {15, 48, "\", line 15, in f0\n    elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n", ", line 15, column 48 (in f0)\n        elif (c1 * 4) > (b * c1) and not (c0 >= (a // (abs(c1) + 1))):\n                                                   ^\n", 0, 0},
    {17, 19, "\", line 17, in f0\n    p2((z % -2), (b % (abs(z) + 1)), d - 1)\n", ", line 17, column 19 (in f0)\n                p2((z % -2), (b % (abs(z) + 1)), d - 1)\n                      ^\n", 0, 0},
    {17, 32, "\", line 17, in f0\n    p2((z % -2), (b % (abs(z) + 1)), d - 1)\n", ", line 17, column 32 (in f0)\n                p2((z % -2), (b % (abs(z) + 1)), d - 1)\n                                   ^\n", 0, 0},
    {17, 39, "\", line 17, in f0\n    p2((z % -2), (b % (abs(z) + 1)), d - 1)\n", ", line 17, column 39 (in f0)\n                p2((z % -2), (b % (abs(z) + 1)), d - 1)\n                                          ^\n", 0, 0},
    {17, 29, "\", line 17, in f0\n    p2((z % -2), (b % (abs(z) + 1)), d - 1)\n", ", line 17, column 29 (in f0)\n                p2((z % -2), (b % (abs(z) + 1)), d - 1)\n                                ^\n", 0, 0},
    {17, 48, "\", line 17, in f0\n    p2((z % -2), (b % (abs(z) + 1)), d - 1)\n", ", line 17, column 48 (in f0)\n                p2((z % -2), (b % (abs(z) + 1)), d - 1)\n                                                   ^\n", 0, 0},
    {17, 13, "\", line 17, in f0\n    p2((z % -2), (b % (abs(z) + 1)), d - 1)\n", ", line 17, column 13 (in f0)\n                p2((z % -2), (b % (abs(z) + 1)), d - 1)\n                ^\n", "too many calls inside each other (does 'p2' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {18, 15, "\", line 18, in f0\n    if (3 + 7) > (c1 + a):\n", ", line 18, column 15 (in f0)\n            if (3 + 7) > (c1 + a):\n                  ^\n", 0, 0},
    {18, 26, "\", line 18, in f0\n    if (3 + 7) > (c1 + a):\n", ", line 18, column 26 (in f0)\n            if (3 + 7) > (c1 + a):\n                             ^\n", 0, 0},
    {19, 25, "\", line 19, in f0\n    return (c1) % 1009\n", ", line 19, column 25 (in f0)\n                return (c1) % 1009\n                            ^\n", 0, 0},
    {20, 13, "\", line 20, in f0\n    elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n", ", line 20, column 13 (in f0)\n        elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n                ^\n", 0, 0},
    {20, 27, "\", line 20, in f0\n    elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n", ", line 20, column 27 (in f0)\n        elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n                              ^\n", 0, 0},
    {20, 42, "\", line 20, in f0\n    elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n", ", line 20, column 42 (in f0)\n        elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n                                             ^\n", 0, 0},
    {20, 50, "\", line 20, in f0\n    elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n", ", line 20, column 50 (in f0)\n        elif (x // -2) == (c0 - -2) and ((c1 + z) != abs(b)):\n                                                     ^\n", 0, 0},
    {21, 13, "\", line 21, in f0\n    if (-c1) < x and ((z // a) != (c1 - y)):\n", ", line 21, column 13 (in f0)\n            if (-c1) < x and ((z // a) != (c1 - y)):\n                ^\n", 0, 0},
    {21, 30, "\", line 21, in f0\n    if (-c1) < x and ((z // a) != (c1 - y)):\n", ", line 21, column 30 (in f0)\n            if (-c1) < x and ((z // a) != (c1 - y)):\n                                 ^\n", 0, 0},
    {21, 43, "\", line 21, in f0\n    if (-c1) < x and ((z // a) != (c1 - y)):\n", ", line 21, column 43 (in f0)\n            if (-c1) < x and ((z // a) != (c1 - y)):\n                                              ^\n", 0, 0},
    {22, 22, "\", line 22, in f0\n    return ((-a)) % 1009\n", ", line 22, column 22 (in f0)\n                return ((-a)) % 1009\n                         ^\n", 0, 0},
    {22, 27, "\", line 22, in f0\n    return ((-a)) % 1009\n", ", line 22, column 27 (in f0)\n                return ((-a)) % 1009\n                              ^\n", 0, 0},
    {23, 15, "\", line 23, in f0\n    z = (((c1 * y) % 3)) % 1009\n", ", line 23, column 15 (in f0)\n        z = (((c1 * y) % 3)) % 1009\n                  ^\n", 0, 0},
    {23, 20, "\", line 23, in f0\n    z = (((c1 * y) % 3)) % 1009\n", ", line 23, column 20 (in f0)\n        z = (((c1 * y) % 3)) % 1009\n                       ^\n", 0, 0},
    {23, 26, "\", line 23, in f0\n    z = (((c1 * y) % 3)) % 1009\n", ", line 23, column 26 (in f0)\n        z = (((c1 * y) % 3)) % 1009\n                             ^\n", 0, 0},
    {24, 20, "\", line 24, in f0\n    return (min((z * y), max(y, x))) % 1009\n", ", line 24, column 20 (in f0)\n        return (min((z * y), max(y, x))) % 1009\n                       ^\n", 0, 0},
    {24, 38, "\", line 24, in f0\n    return (min((z * y), max(y, x))) % 1009\n", ", line 24, column 38 (in f0)\n        return (min((z * y), max(y, x))) % 1009\n                                         ^\n", 0, 0},
    {32, 13, "\", line 32, in f1\n    z = ((y + -2) + (-1 - 5))\n", ", line 32, column 13 (in f1)\n        z = ((y + -2) + (-1 - 5))\n                ^\n", 0, 0},
    {32, 25, "\", line 32, in f1\n    z = ((y + -2) + (-1 - 5))\n", ", line 32, column 25 (in f1)\n        z = ((y + -2) + (-1 - 5))\n                            ^\n", 0, 0},
    {32, 19, "\", line 32, in f1\n    z = ((y + -2) + (-1 - 5))\n", ", line 32, column 19 (in f1)\n        z = ((y + -2) + (-1 - 5))\n                      ^\n", 0, 0},
    {33, 15, "\", line 33, in f1\n    if c0 >= (-c1):\n", ", line 33, column 15 (in f1)\n        if c0 >= (-c1):\n                  ^\n", 0, 0},
    {35, 13, "\", line 35, in f1\n    y = (y) % 1009\n", ", line 35, column 13 (in f1)\n        y = (y) % 1009\n                ^\n", 0, 0},
    {36, 17, "\", line 36, in f1\n    return (((b - a) - (b + -1))) % 1009\n", ", line 36, column 17 (in f1)\n        return (((b - a) - (b + -1))) % 1009\n                    ^\n", 0, 0},
    {36, 27, "\", line 36, in f1\n    return (((b - a) - (b + -1))) % 1009\n", ", line 36, column 27 (in f1)\n        return (((b - a) - (b + -1))) % 1009\n                              ^\n", 0, 0},
    {36, 22, "\", line 36, in f1\n    return (((b - a) - (b + -1))) % 1009\n", ", line 36, column 22 (in f1)\n        return (((b - a) - (b + -1))) % 1009\n                         ^\n", 0, 0},
    {36, 35, "\", line 36, in f1\n    return (((b - a) - (b + -1))) % 1009\n", ", line 36, column 35 (in f1)\n        return (((b - a) - (b + -1))) % 1009\n                                      ^\n", 0, 0},
    {44, 15, "\", line 44, in p2\n    if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n", ", line 44, column 15 (in p2)\n        if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n                  ^\n", 0, 0},
    {44, 22, "\", line 44, in p2\n    if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n", ", line 44, column 22 (in p2)\n        if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n                         ^\n", 0, 0},
    {44, 11, "\", line 44, in p2\n    if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n", ", line 44, column 11 (in p2)\n        if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n              ^\n", 0, 0},
    {44, 34, "\", line 44, in p2\n    if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n", ", line 44, column 34 (in p2)\n        if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n                                     ^\n", 0, 0},
    {44, 47, "\", line 44, in p2\n    if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n", ", line 44, column 47 (in p2)\n        if (y // (abs(7) + 1)) <= (7 + c1) or ((1 - c0) >= (-4)):\n                                                  ^\n", 0, 0},
    {46, 16, "\", line 46, in p2\n    if b != (x * b):\n", ", line 46, column 16 (in p2)\n        if b != (x * b):\n                   ^\n", 0, 0},
    {47, 22, "\", line 47, in p2\n    print(min((x - c1), 5))\n", ", line 47, column 22 (in p2)\n            print(min((x - c1), 5))\n                         ^\n", 0, 0},
    {50, 13, "\", line 50, in p2\n    elif (z % 2) > abs(a):\n", ", line 50, column 13 (in p2)\n        elif (z % 2) > abs(a):\n                ^\n", 0, 0},
    {50, 20, "\", line 50, in p2\n    elif (z % 2) > abs(a):\n", ", line 50, column 20 (in p2)\n        elif (z % 2) > abs(a):\n                       ^\n", 0, 0},
    {51, 23, "\", line 51, in p2\n    print(x == (b - c1))\n", ", line 51, column 23 (in p2)\n            print(x == (b - c1))\n                          ^\n", 0, 0},
    {52, 18, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 18 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                     ^\n", 0, 0},
    {52, 25, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 25 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                            ^\n", 0, 0},
    {52, 15, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 15 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                  ^\n", 0, 0},
    {52, 48, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 48 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                                                   ^\n", 0, 0},
    {52, 64, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 64 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                                                                   ^\n", 0, 0},
    {52, 71, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 71 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                                                                          ^\n", 0, 0},
    {52, 60, "\", line 52, in p2\n    if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n", ", line 52, column 60 (in p2)\n            if (b % (abs(1) + 1)) >= b and not ((2 - b) >= (-2 // (abs(y) + 1))):\n                                                               ^\n", 0, 0},
    {54, 14, "\", line 54, in p2\n    elif b < abs(b) and not ((c1 // 1) >= (z + 4)):\n", ", line 54, column 14 (in p2)\n        elif b < abs(b) and not ((c1 // 1) >= (z + 4)):\n                 ^\n", 0, 0},
    {54, 34, "\", line 54, in p2\n    elif b < abs(b) and not ((c1 // 1) >= (z + 4)):\n", ", line 54, column 34 (in p2)\n        elif b < abs(b) and not ((c1 // 1) >= (z + 4)):\n                                     ^\n", 0, 0},
    {54, 46, "\", line 54, in p2\n    elif b < abs(b) and not ((c1 // 1) >= (z + 4)):\n", ", line 54, column 46 (in p2)\n        elif b < abs(b) and not ((c1 // 1) >= (z + 4)):\n                                                 ^\n", 0, 0},
    {55, 20, "\", line 55, in p2\n    x = abs((5 - c0))\n", ", line 55, column 20 (in p2)\n            x = abs((5 - c0))\n                       ^\n", 0, 0},
    {55, 13, "\", line 55, in p2\n    x = abs((5 - c0))\n", ", line 55, column 13 (in p2)\n            x = abs((5 - c0))\n                ^\n", 0, 0},
    {79, 17, "\", line 79, in p4\n    c0 = c0 + 1\n", ", line 79, column 17 (in p4)\n            c0 = c0 + 1\n                    ^\n", 0, 0},
    {80, 15, "\", line 80, in p4\n    if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n", ", line 80, column 15 (in p4)\n            if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n                  ^\n", 0, 0},
    {80, 23, "\", line 80, in p4\n    if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n", ", line 80, column 23 (in p4)\n            if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n                          ^\n", 0, 0},
    {80, 38, "\", line 80, in p4\n    if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n", ", line 80, column 38 (in p4)\n            if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n                                         ^\n", 0, 0},
    {80, 49, "\", line 80, in p4\n    if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n", ", line 80, column 49 (in p4)\n            if (x * 4) != abs(5) or ((c0 * x) <= (3 - x)):\n                                                    ^\n", 0, 0},
    {84, 21, "\", line 84, in p4\n    c1 = c1 + 1\n", ", line 84, column 21 (in p4)\n                c1 = c1 + 1\n                        ^\n", 0, 0},
    {85, 36, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 36 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                                       ^\n", 0, 0},
    {85, 44, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 44 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                                               ^\n", 0, 0},
    {85, 33, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 33 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                                    ^\n", 0, 0},
    {85, 26, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 26 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                             ^\n", 0, 0},
    {85, 51, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 51 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                                                      ^\n", 0, 0},
    {85, 22, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 22 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                         ^\n", 0, 0},
    {85, 58, "\", line 85, in p4\n    x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n", ", line 85, column 58 (in p4)\n                x = ((c0 // (abs((x % (abs(-2) + 1))) + 1))) % 1009\n                                                             ^\n", 0, 0},
    {87, 49, "\", line 87, in p4\n    z = f0(max(1, x), min(1, c0), d - 1)\n", ", line 87, column 49 (in p4)\n                    z = f0(max(1, x), min(1, c0), d - 1)\n                                                    ^\n", 0, 0},
    {87, 21, "\", line 87, in p4\n    z = f0(max(1, x), min(1, c0), d - 1)\n", ", line 87, column 21 (in p4)\n                    z = f0(max(1, x), min(1, c0), d - 1)\n                        ^\n", "too many calls inside each other (does 'f0' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {88, 16, "\", line 88, in p4\n    if (-3 + 2) <= (9 * 5):\n", ", line 88, column 16 (in p4)\n            if (-3 + 2) <= (9 * 5):\n                   ^\n", 0, 0},
    {88, 27, "\", line 88, in p4\n    if (-3 + 2) <= (9 * 5):\n", ", line 88, column 27 (in p4)\n            if (-3 + 2) <= (9 * 5):\n                              ^\n", 0, 0},
    {92, 5, "\", line 92, in main\n    p4(3, -3, 0)\n", ", line 92, column 5 (in main)\n        p4(3, -3, 0)\n        ^\n", "too many calls inside each other (does 'p4' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {93, 5, "\", line 93, in main\n    p4(7, 5, 0)\n", ", line 93, column 5 (in main)\n        p4(7, 5, 0)\n        ^\n", "too many calls inside each other (does 'p4' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {94, 11, "\", line 94, in main\n    print(f1(0, 0, 0))\n", ", line 94, column 11 (in main)\n        print(f1(0, 0, 0))\n              ^\n", "too many calls inside each other (does 'f1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
};
static const rt_program p61_PROGRAM = {
    "s108161.rmn",
    p61_SITES,
    {"integer overflow (ints are 64-bit: -9223372036854775808 to 9223372036854775807)", "division by zero", "cannot turn ", "cannot round ", "range step cannot be 0", "range is too big (limit 1000000)", ""},
    {"", "", " into an int", "", "", "", ""},
    {"Use smaller numbers: ints are 64-bit (up to 9223372036854775807).", "Check the number you divide by before dividing.", "Read the message and check the code near that line.", "Read the message and check the code near that line.", "Read the message and check the code near that line.", "Use a smaller range.", ""},
};

static int64_t r_p61_f0(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d);
static int64_t r_p61_f1(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d);
static void r_p61_p2(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d);
static void r_p61_p4(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d);
static void r_p61_main(void);

/* fn f0(a: i64, b: i64, d: i64) -> i64   (line 1) */
static int64_t r_p61_f0(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d) {
    int64_t v_p61_x = 0;
    int64_t v_p61_y = 0;
    int64_t v_p61_z = 0;
    int64_t v_p61_c0 = 0;
    int64_t v_p61_c1 = 0;
    int64_t v_p61_t0 = 0;
    bool v_p61_t1 = 0;
    int64_t v_p61_t2 = 0;
    int64_t v_p61_t3 = 0;
    int64_t v_p61_t4 = 0;
    bool v_p61_t5 = 0;
    int64_t v_p61_t6 = 0;
    int64_t v_p61_t7 = 0;
    bool v_p61_t8 = 0;
    int64_t v_p61_t9 = 0;
    bool v_p61_t10 = 0;
    int64_t v_p61_t11 = 0;
    int64_t v_p61_t12 = 0;
    int64_t v_p61_t13 = 0;
    int64_t v_p61_t14 = 0;
    bool v_p61_t15 = 0;
    int64_t v_p61_t16 = 0;
    bool v_p61_t17 = 0;
    int64_t v_p61_t18 = 0;
    bool v_p61_t19 = 0;
    int64_t v_p61_t20 = 0;
    int64_t v_p61_t21 = 0;
    bool v_p61_t22 = 0;
    int64_t v_p61_t23 = 0;
    int64_t v_p61_t24 = 0;
    bool v_p61_t25 = 0;
    int64_t v_p61_t26 = 0;
    int64_t v_p61_t27 = 0;
    int64_t v_p61_t28 = 0;
    int64_t v_p61_t29 = 0;
    int64_t v_p61_t30 = 0;
    bool v_p61_t31 = 0;
    int64_t v_p61_t32 = 0;
    bool v_p61_t33 = 0;
    int64_t v_p61_t34 = 0;
    int64_t v_p61_t35 = 0;
    int64_t v_p61_t36 = 0;
    bool v_p61_t37 = 0;
    int64_t v_p61_t38 = 0;
    int64_t v_p61_t39 = 0;
    bool v_p61_t40 = 0;
    int64_t v_p61_t41 = 0;
    bool v_p61_t42 = 0;
    int64_t v_p61_t43 = 0;
    int64_t v_p61_t44 = 0;
    bool v_p61_t45 = 0;
    bool v_p61_t46 = 0;
    int64_t v_p61_t47 = 0;
    int64_t v_p61_t48 = 0;
    bool v_p61_t49 = 0;
    int64_t v_p61_t50 = 0;
    int64_t v_p61_t51 = 0;
    int64_t v_p61_t52 = 0;
    int64_t v_p61_t53 = 0;
    int64_t v_p61_t54 = 0;
    bool v_p61_t55 = 0;
    int64_t v_p61_t56 = 0;
    int64_t v_p61_t57 = 0;
    int64_t v_p61_t58 = 0;
    bool v_p61_t59 = 0;
    int64_t v_p61_t60 = 0;
    int64_t v_p61_t61 = 0;
    bool v_p61_t62 = 0;
    bool v_p61_t63 = 0;
    int64_t v_p61_t64 = 0;
    bool v_p61_t65 = 0;
    int64_t v_p61_t66 = 0;
    int64_t v_p61_t67 = 0;
    bool v_p61_t68 = 0;
    int64_t v_p61_t69 = 0;
    int64_t v_p61_t70 = 0;
    int64_t v_p61_t71 = 0;
    int64_t v_p61_t72 = 0;
    int64_t v_p61_t73 = 0;
    int64_t v_p61_t74 = 0;
    bool v_p61_t75 = 0;
    int64_t v_p61_t76 = 0;
    bool v_p61_t77 = 0;
    int64_t v_p61_t78 = 0;
    (void)v_p61_a;
    (void)v_p61_b;
    (void)v_p61_d;
    v_p61_x = INT64_C(-3);
    v_p61_y = INT64_C(7);
    v_p61_z = v_p61_b;
    v_p61_c0 = INT64_C(0);
    v_p61_c1 = INT64_C(0);
    v_p61_t0 = v_p61_b;
    v_p61_t1 = v_p61_b < INT64_C(0);
    if (v_p61_t1) goto L_p61_abs1_neg; else goto L_p61_abs1_end;
L_p61_abs1_neg:;
    v_p61_t0 = rt_neg_i(v_p61_b, 1);  /* line 7 */
    goto L_p61_abs1_end;
L_p61_abs1_end:;
    v_p61_t2 = rt_add_i(v_p61_t0, INT64_C(1), 2);  /* line 7 */
    v_p61_t3 = rt_mod_i(INT64_C(4), v_p61_t2, 3);  /* line 7 */
    v_p61_t4 = INT64_C(1);
    v_p61_t5 = INT64_C(1) < INT64_C(0);
    if (v_p61_t5) goto L_p61_abs2_neg; else goto L_p61_abs2_end;
L_p61_abs2_neg:;
    v_p61_t4 = rt_neg_i(INT64_C(1), 4);  /* line 7 */
    goto L_p61_abs2_end;
L_p61_abs2_end:;
    v_p61_t6 = rt_mul_i(v_p61_t3, v_p61_t4, 5);  /* line 7 */
    v_p61_z = rt_mod_i(v_p61_t6, INT64_C(1009), 6);  /* line 7 */
    v_p61_t7 = v_p61_c0;
    v_p61_t8 = v_p61_x > v_p61_t7;
    if (v_p61_t8) goto L_p61_max1_take1; else goto L_p61_max1_next1;
L_p61_max1_take1:;
    v_p61_t7 = v_p61_x;
    goto L_p61_max1_next1;
L_p61_max1_next1:;
    v_p61_t9 = v_p61_x;
    v_p61_t10 = v_p61_x < INT64_C(0);
    if (v_p61_t10) goto L_p61_abs3_neg; else goto L_p61_abs3_end;
L_p61_abs3_neg:;
    v_p61_t9 = rt_neg_i(v_p61_x, 7);  /* line 8 */
    goto L_p61_abs3_end;
L_p61_abs3_end:;
    v_p61_t11 = rt_add_i(v_p61_t9, INT64_C(1), 8);  /* line 8 */
    v_p61_t12 = rt_mod_i(INT64_C(4), v_p61_t11, 9);  /* line 8 */
    v_p61_t13 = rt_add_i(v_p61_t7, v_p61_t12, 10);  /* line 8 */
    v_p61_z = rt_mod_i(v_p61_t13, INT64_C(1009), 11);  /* line 8 */
    v_p61_t14 = v_p61_a;
    v_p61_t15 = v_p61_a < INT64_C(0);
    if (v_p61_t15) goto L_p61_abs4_neg; else goto L_p61_abs4_end;
L_p61_abs4_neg:;
    v_p61_t14 = rt_neg_i(v_p61_a, 12);  /* line 9 */
    goto L_p61_abs4_end;
L_p61_abs4_end:;
    v_p61_t16 = rt_floordiv_i(v_p61_b, INT64_C(1), 13);  /* line 9 */
    v_p61_t17 = v_p61_t14 != v_p61_t16;
    if (v_p61_t17) goto L_p61_and1_rhs; else goto L_p61_if1_end;
L_p61_and1_rhs:;
    v_p61_t18 = rt_mod_i(v_p61_x, INT64_C(5), 14);  /* line 9 */
    v_p61_t19 = INT64_C(-3) <= v_p61_t18;
    if (v_p61_t19) goto L_p61_if1_end; else goto L_p61_if1_then;
L_p61_if1_then:;
    v_p61_t20 = rt_neg_i(v_p61_a, 15);  /* line 10 */
    v_p61_t21 = rt_neg_i(v_p61_t20, 16);  /* line 10 */
    return v_p61_t21;
L_p61_if1_end:;
    v_p61_t22 = v_p61_d > INT64_C(0);
    if (v_p61_t22) goto L_p61_if2_then; else goto L_p61_if2_end;
L_p61_if2_then:;
    v_p61_t23 = rt_sub_i(v_p61_y, v_p61_y, 17);  /* line 12 */
    v_p61_t24 = INT64_C(9);
    v_p61_t25 = INT64_C(9) < INT64_C(0);
    if (v_p61_t25) goto L_p61_abs5_neg; else goto L_p61_abs5_end;
L_p61_abs5_neg:;
    v_p61_t24 = rt_neg_i(INT64_C(9), 18);  /* line 12 */
    goto L_p61_abs5_end;
L_p61_abs5_end:;
    v_p61_t26 = rt_add_i(v_p61_t24, INT64_C(1), 19);  /* line 12 */
    v_p61_t27 = rt_floordiv_i(v_p61_y, v_p61_t26, 20);  /* line 12 */
    v_p61_t28 = rt_sub_i(v_p61_d, INT64_C(1), 21);  /* line 12 */
    rt_push(22);  /* line 12 */
    v_p61_z = r_p61_f0(v_p61_t23, v_p61_t27, v_p61_t28);
    rt_pop();
    goto L_p61_if2_end;
L_p61_if2_end:;
    v_p61_t29 = rt_sub_i(v_p61_x, v_p61_b, 23);  /* line 13 */
    v_p61_t30 = rt_sub_i(INT64_C(0), INT64_C(2), 24);  /* line 13 */
    v_p61_t31 = v_p61_t29 != v_p61_t30;
    if (v_p61_t31) goto L_p61_if3_then; else goto L_p61_or1_rhs;
L_p61_or1_rhs:;
    v_p61_t32 = v_p61_b;
    v_p61_t33 = v_p61_b < INT64_C(0);
    if (v_p61_t33) goto L_p61_abs6_neg; else goto L_p61_abs6_end;
L_p61_abs6_neg:;
    v_p61_t32 = rt_neg_i(v_p61_b, 25);  /* line 13 */
    goto L_p61_abs6_end;
L_p61_abs6_end:;
    v_p61_t34 = rt_add_i(v_p61_t32, INT64_C(1), 26);  /* line 13 */
    v_p61_t35 = rt_floordiv_i(INT64_C(0), v_p61_t34, 27);  /* line 13 */
    v_p61_t36 = rt_mul_i(v_p61_z, INT64_C(1), 28);  /* line 13 */
    v_p61_t37 = v_p61_t35 >= v_p61_t36;
    if (v_p61_t37) goto L_p61_if3_then; else goto L_p61_if3_else;
L_p61_if3_then:;
    v_p61_x = rt_mod_i(v_p61_b, INT64_C(1009), 29);  /* line 14 */
    goto L_p61_if3_end;
L_p61_if3_else:;
    v_p61_t38 = rt_mul_i(v_p61_c1, INT64_C(4), 30);  /* line 15 */
    v_p61_t39 = rt_mul_i(v_p61_b, v_p61_c1, 31);  /* line 15 */
    v_p61_t40 = v_p61_t38 > v_p61_t39;
    if (v_p61_t40) goto L_p61_and2_rhs; else goto L_p61_if4_else;
L_p61_and2_rhs:;
    v_p61_t41 = v_p61_c1;
    v_p61_t42 = v_p61_c1 < INT64_C(0);
    if (v_p61_t42) goto L_p61_abs7_neg; else goto L_p61_abs7_end;
L_p61_abs7_neg:;
    v_p61_t41 = rt_neg_i(v_p61_c1, 32);  /* line 15 */
    goto L_p61_abs7_end;
L_p61_abs7_end:;
    v_p61_t43 = rt_add_i(v_p61_t41, INT64_C(1), 33);  /* line 15 */
    v_p61_t44 = rt_floordiv_i(v_p61_a, v_p61_t43, 34);  /* line 15 */
    v_p61_t45 = v_p61_c0 >= v_p61_t44;
    if (v_p61_t45) goto L_p61_if4_else; else goto L_p61_if4_then;
L_p61_if4_then:;
    v_p61_t46 = v_p61_d > INT64_C(0);
    if (v_p61_t46) goto L_p61_if5_then; else goto L_p61_if5_end;
L_p61_if5_then:;
    v_p61_t47 = rt_mod_i(v_p61_z, INT64_C(-2), 35);  /* line 17 */
    v_p61_t48 = v_p61_z;
    v_p61_t49 = v_p61_z < INT64_C(0);
    if (v_p61_t49) goto L_p61_abs8_neg; else goto L_p61_abs8_end;
L_p61_abs8_neg:;
    v_p61_t48 = rt_neg_i(v_p61_z, 36);  /* line 17 */
    goto L_p61_abs8_end;
L_p61_abs8_end:;
    v_p61_t50 = rt_add_i(v_p61_t48, INT64_C(1), 37);  /* line 17 */
    v_p61_t51 = rt_mod_i(v_p61_b, v_p61_t50, 38);  /* line 17 */
    v_p61_t52 = rt_sub_i(v_p61_d, INT64_C(1), 39);  /* line 17 */
    rt_push(40);  /* line 17 */
    r_p61_p2(v_p61_t47, v_p61_t51, v_p61_t52);
    rt_pop();
    goto L_p61_if5_end;
L_p61_if5_end:;
    v_p61_t53 = rt_add_i(INT64_C(3), INT64_C(7), 41);  /* line 18 */
    v_p61_t54 = rt_add_i(v_p61_c1, v_p61_a, 42);  /* line 18 */
    v_p61_t55 = v_p61_t53 > v_p61_t54;
    if (v_p61_t55) goto L_p61_if6_then; else goto L_p61_if6_end;
L_p61_if6_then:;
    v_p61_t56 = rt_mod_i(v_p61_c1, INT64_C(1009), 43);  /* line 19 */
    return v_p61_t56;
L_p61_if6_end:;
    goto L_p61_if4_end;
L_p61_if4_else:;
    v_p61_t57 = rt_floordiv_i(v_p61_x, INT64_C(-2), 44);  /* line 20 */
    v_p61_t58 = rt_sub_i(v_p61_c0, INT64_C(-2), 45);  /* line 20 */
    v_p61_t59 = v_p61_t57 == v_p61_t58;
    if (v_p61_t59) goto L_p61_and3_rhs; else goto L_p61_if7_end;
L_p61_and3_rhs:;
    v_p61_t60 = rt_add_i(v_p61_c1, v_p61_z, 46);  /* line 20 */
    v_p61_t61 = v_p61_b;
    v_p61_t62 = v_p61_b < INT64_C(0);
    if (v_p61_t62) goto L_p61_abs9_neg; else goto L_p61_abs9_end;
L_p61_abs9_neg:;
    v_p61_t61 = rt_neg_i(v_p61_b, 47);  /* line 20 */
    goto L_p61_abs9_end;
L_p61_abs9_end:;
    v_p61_t63 = v_p61_t60 != v_p61_t61;
    if (v_p61_t63) goto L_p61_if7_then; else goto L_p61_if7_end;
L_p61_if7_then:;
    v_p61_t64 = rt_neg_i(v_p61_c1, 48);  /* line 21 */
    v_p61_t65 = v_p61_t64 < v_p61_x;
    if (v_p61_t65) goto L_p61_and4_rhs; else goto L_p61_if8_end;
L_p61_and4_rhs:;
    v_p61_t66 = rt_floordiv_i(v_p61_z, v_p61_a, 49);  /* line 21 */
    v_p61_t67 = rt_sub_i(v_p61_c1, v_p61_y, 50);  /* line 21 */
    v_p61_t68 = v_p61_t66 != v_p61_t67;
    if (v_p61_t68) goto L_p61_if8_then; else goto L_p61_if8_end;
L_p61_if8_then:;
    v_p61_t69 = rt_neg_i(v_p61_a, 51);  /* line 22 */
    v_p61_t70 = rt_mod_i(v_p61_t69, INT64_C(1009), 52);  /* line 22 */
    return v_p61_t70;
L_p61_if8_end:;
    goto L_p61_if7_end;
L_p61_if7_end:;
    goto L_p61_if4_end;
L_p61_if4_end:;
    goto L_p61_if3_end;
L_p61_if3_end:;
    v_p61_t71 = rt_mul_i(v_p61_c1, v_p61_y, 53);  /* line 23 */
    v_p61_t72 = rt_mod_i(v_p61_t71, INT64_C(3), 54);  /* line 23 */
    v_p61_z = rt_mod_i(v_p61_t72, INT64_C(1009), 55);  /* line 23 */
    v_p61_t73 = rt_mul_i(v_p61_z, v_p61_y, 56);  /* line 24 */
    v_p61_t74 = v_p61_y;
    v_p61_t75 = v_p61_x > v_p61_t74;
    if (v_p61_t75) goto L_p61_max2_take1; else goto L_p61_max2_next1;
L_p61_max2_take1:;
    v_p61_t74 = v_p61_x;
    goto L_p61_max2_next1;
L_p61_max2_next1:;
    v_p61_t76 = v_p61_t73;
    v_p61_t77 = v_p61_t74 < v_p61_t76;
    if (v_p61_t77) goto L_p61_min1_take1; else goto L_p61_min1_next1;
L_p61_min1_take1:;
    v_p61_t76 = v_p61_t74;
    goto L_p61_min1_next1;
L_p61_min1_next1:;
    v_p61_t78 = rt_mod_i(v_p61_t76, INT64_C(1009), 57);  /* line 24 */
    return v_p61_t78;
}

/* fn f1(a: i64, b: i64, d: i64) -> i64   (line 26) */
static int64_t r_p61_f1(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d) {
    int64_t v_p61_x = 0;
    (void)v_p61_x;
    int64_t v_p61_y = 0;
    int64_t v_p61_z = 0;
    (void)v_p61_z;
    int64_t v_p61_c0 = 0;
    int64_t v_p61_c1 = 0;
    int64_t v_p61_t0 = 0;
    int64_t v_p61_t1 = 0;
    int64_t v_p61_t2 = 0;
    bool v_p61_t3 = 0;
    int64_t v_p61_t4 = 0;
    int64_t v_p61_t5 = 0;
    int64_t v_p61_t6 = 0;
    int64_t v_p61_t7 = 0;
    (void)v_p61_a;
    (void)v_p61_b;
    (void)v_p61_d;
    v_p61_x = v_p61_a;
    v_p61_y = v_p61_b;
    v_p61_z = v_p61_a;
    v_p61_c0 = INT64_C(0);
    v_p61_c1 = INT64_C(0);
    v_p61_t0 = rt_add_i(v_p61_y, INT64_C(-2), 58);  /* line 32 */
    v_p61_t1 = rt_sub_i(INT64_C(-1), INT64_C(5), 59);  /* line 32 */
    v_p61_z = rt_add_i(v_p61_t0, v_p61_t1, 60);  /* line 32 */
    v_p61_t2 = rt_neg_i(v_p61_c1, 61);  /* line 33 */
    v_p61_t3 = v_p61_c0 >= v_p61_t2;
    if (v_p61_t3) goto L_p61_if1_then; else goto L_p61_if1_end;
L_p61_if1_then:;
    return INT64_C(4);
L_p61_if1_end:;
    v_p61_y = rt_mod_i(v_p61_y, INT64_C(1009), 62);  /* line 35 */
    v_p61_t4 = rt_sub_i(v_p61_b, v_p61_a, 63);  /* line 36 */
    v_p61_t5 = rt_add_i(v_p61_b, INT64_C(-1), 64);  /* line 36 */
    v_p61_t6 = rt_sub_i(v_p61_t4, v_p61_t5, 65);  /* line 36 */
    v_p61_t7 = rt_mod_i(v_p61_t6, INT64_C(1009), 66);  /* line 36 */
    return v_p61_t7;
}

/* fn p2(a: i64, b: i64, d: i64) -> unit   (line 38) */
static void r_p61_p2(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d) {
    int64_t v_p61_x = 0;
    int64_t v_p61_y = 0;
    int64_t v_p61_z = 0;
    int64_t v_p61_c0 = 0;
    int64_t v_p61_c1 = 0;
    int64_t v_p61_t0 = 0;
    bool v_p61_t1 = 0;
    int64_t v_p61_t2 = 0;
    int64_t v_p61_t3 = 0;
    int64_t v_p61_t4 = 0;
    bool v_p61_t5 = 0;
    int64_t v_p61_t6 = 0;
    bool v_p61_t7 = 0;
    int64_t v_p61_t8 = 0;
    bool v_p61_t9 = 0;
    int64_t v_p61_t10 = 0;
    int64_t v_p61_t11 = 0;
    bool v_p61_t12 = 0;
    int64_t v_p61_t13 = 0;
    bool v_p61_t14 = 0;
    int64_t v_p61_t15 = 0;
    bool v_p61_t16 = 0;
    bool v_p61_t17 = 0;
    int64_t v_p61_t18 = 0;
    int64_t v_p61_t19 = 0;
    bool v_p61_t20 = 0;
    bool v_p61_t21 = 0;
    int64_t v_p61_t22 = 0;
    bool v_p61_t23 = 0;
    int64_t v_p61_t24 = 0;
    bool v_p61_t25 = 0;
    int64_t v_p61_t26 = 0;
    int64_t v_p61_t27 = 0;
    bool v_p61_t28 = 0;
    int64_t v_p61_t29 = 0;
    int64_t v_p61_t30 = 0;
    bool v_p61_t31 = 0;
    int64_t v_p61_t32 = 0;
    int64_t v_p61_t33 = 0;
    bool v_p61_t34 = 0;
    int64_t v_p61_t35 = 0;
    bool v_p61_t36 = 0;
    bool v_p61_t37 = 0;
    int64_t v_p61_t38 = 0;
    int64_t v_p61_t39 = 0;
    bool v_p61_t40 = 0;
    int64_t v_p61_t41 = 0;
    int64_t v_p61_t42 = 0;
    bool v_p61_t43 = 0;
    (void)v_p61_a;
    (void)v_p61_b;
    (void)v_p61_d;
    v_p61_x = INT64_C(1);
    v_p61_y = v_p61_b;
    v_p61_z = v_p61_a;
    v_p61_c0 = INT64_C(0);
    v_p61_c1 = INT64_C(0);
    v_p61_t0 = INT64_C(7);
    v_p61_t1 = INT64_C(7) < INT64_C(0);
    if (v_p61_t1) goto L_p61_abs1_neg; else goto L_p61_abs1_end;
L_p61_abs1_neg:;
    v_p61_t0 = rt_neg_i(INT64_C(7), 67);  /* line 44 */
    goto L_p61_abs1_end;
L_p61_abs1_end:;
    v_p61_t2 = rt_add_i(v_p61_t0, INT64_C(1), 68);  /* line 44 */
    v_p61_t3 = rt_floordiv_i(v_p61_y, v_p61_t2, 69);  /* line 44 */
    v_p61_t4 = rt_add_i(INT64_C(7), v_p61_c1, 70);  /* line 44 */
    v_p61_t5 = v_p61_t3 <= v_p61_t4;
    if (v_p61_t5) goto L_p61_if1_then; else goto L_p61_or1_rhs;
L_p61_or1_rhs:;
    v_p61_t6 = rt_sub_i(INT64_C(1), v_p61_c0, 71);  /* line 44 */
    v_p61_t7 = v_p61_t6 >= INT64_C(-4);
    if (v_p61_t7) goto L_p61_if1_then; else goto L_p61_if1_end;
L_p61_if1_then:;
    return;
L_p61_if1_end:;
    v_p61_t8 = rt_mul_i(v_p61_x, v_p61_b, 72);  /* line 46 */
    v_p61_t9 = v_p61_b != v_p61_t8;
    if (v_p61_t9) goto L_p61_if2_then; else goto L_p61_if2_else;
L_p61_if2_then:;
    v_p61_t10 = rt_sub_i(v_p61_x, v_p61_c1, 73);  /* line 47 */
    v_p61_t11 = v_p61_t10;
    v_p61_t12 = INT64_C(5) < v_p61_t11;
    if (v_p61_t12) goto L_p61_min1_take1; else goto L_p61_min1_next1;
L_p61_min1_take1:;
    v_p61_t11 = INT64_C(5);
    goto L_p61_min1_next1;
L_p61_min1_next1:;
    rt_print_i(v_p61_t11);
    rt_print_nl();
    v_p61_t13 = INT64_C(1);
    v_p61_t14 = INT64_C(2) < v_p61_t13;
    if (v_p61_t14) goto L_p61_min2_take1; else goto L_p61_min2_next1;
L_p61_min2_take1:;
    v_p61_t13 = INT64_C(2);
    goto L_p61_min2_next1;
L_p61_min2_next1:;
    v_p61_t15 = v_p61_c1;
    v_p61_t16 = INT64_C(5) > v_p61_t15;
    if (v_p61_t16) goto L_p61_max1_take1; else goto L_p61_max1_next1;
L_p61_max1_take1:;
    v_p61_t15 = INT64_C(5);
    goto L_p61_max1_next1;
L_p61_max1_next1:;
    v_p61_t17 = v_p61_t13 > v_p61_t15;
    if (v_p61_t17) goto L_p61_if3_then; else goto L_p61_if3_end;
L_p61_if3_then:;
    return;
L_p61_if3_end:;
    goto L_p61_if2_end;
L_p61_if2_else:;
    v_p61_t18 = rt_mod_i(v_p61_z, INT64_C(2), 74);  /* line 50 */
    v_p61_t19 = v_p61_a;
    v_p61_t20 = v_p61_a < INT64_C(0);
    if (v_p61_t20) goto L_p61_abs2_neg; else goto L_p61_abs2_end;
L_p61_abs2_neg:;
    v_p61_t19 = rt_neg_i(v_p61_a, 75);  /* line 50 */
    goto L_p61_abs2_end;
L_p61_abs2_end:;
    v_p61_t21 = v_p61_t18 > v_p61_t19;
    if (v_p61_t21) goto L_p61_if4_then; else goto L_p61_if4_else;
L_p61_if4_then:;
    v_p61_t22 = rt_sub_i(v_p61_b, v_p61_c1, 76);  /* line 51 */
    v_p61_t23 = v_p61_x == v_p61_t22;
    rt_print_b(v_p61_t23);
    rt_print_nl();
    v_p61_t24 = INT64_C(1);
    v_p61_t25 = INT64_C(1) < INT64_C(0);
    if (v_p61_t25) goto L_p61_abs3_neg; else goto L_p61_abs3_end;
L_p61_abs3_neg:;
    v_p61_t24 = rt_neg_i(INT64_C(1), 77);  /* line 52 */
    goto L_p61_abs3_end;
L_p61_abs3_end:;
    v_p61_t26 = rt_add_i(v_p61_t24, INT64_C(1), 78);  /* line 52 */
    v_p61_t27 = rt_mod_i(v_p61_b, v_p61_t26, 79);  /* line 52 */
    v_p61_t28 = v_p61_t27 >= v_p61_b;
    if (v_p61_t28) goto L_p61_and1_rhs; else goto L_p61_if5_end;
L_p61_and1_rhs:;
    v_p61_t29 = rt_sub_i(INT64_C(2), v_p61_b, 80);  /* line 52 */
    v_p61_t30 = v_p61_y;
    v_p61_t31 = v_p61_y < INT64_C(0);
    if (v_p61_t31) goto L_p61_abs4_neg; else goto L_p61_abs4_end;
L_p61_abs4_neg:;
    v_p61_t30 = rt_neg_i(v_p61_y, 81);  /* line 52 */
    goto L_p61_abs4_end;
L_p61_abs4_end:;
    v_p61_t32 = rt_add_i(v_p61_t30, INT64_C(1), 82);  /* line 52 */
    v_p61_t33 = rt_floordiv_i(INT64_C(-2), v_p61_t32, 83);  /* line 52 */
    v_p61_t34 = v_p61_t29 >= v_p61_t33;
    if (v_p61_t34) goto L_p61_if5_end; else goto L_p61_if5_then;
L_p61_if5_then:;
    return;
L_p61_if5_end:;
    goto L_p61_if4_end;
L_p61_if4_else:;
    v_p61_t35 = v_p61_b;
    v_p61_t36 = v_p61_b < INT64_C(0);
    if (v_p61_t36) goto L_p61_abs5_neg; else goto L_p61_abs5_end;
L_p61_abs5_neg:;
    v_p61_t35 = rt_neg_i(v_p61_b, 84);  /* line 54 */
    goto L_p61_abs5_end;
L_p61_abs5_end:;
    v_p61_t37 = v_p61_b < v_p61_t35;
    if (v_p61_t37) goto L_p61_and2_rhs; else goto L_p61_if6_end;
L_p61_and2_rhs:;
    v_p61_t38 = rt_floordiv_i(v_p61_c1, INT64_C(1), 85);  /* line 54 */
    v_p61_t39 = rt_add_i(v_p61_z, INT64_C(4), 86);  /* line 54 */
    v_p61_t40 = v_p61_t38 >= v_p61_t39;
    if (v_p61_t40) goto L_p61_if6_end; else goto L_p61_if6_then;
L_p61_if6_then:;
    v_p61_t41 = rt_sub_i(INT64_C(5), v_p61_c0, 87);  /* line 55 */
    v_p61_t42 = v_p61_t41;
    v_p61_t43 = v_p61_t41 < INT64_C(0);
    if (v_p61_t43) goto L_p61_abs6_neg; else goto L_p61_abs6_end;
L_p61_abs6_neg:;
    v_p61_t42 = rt_neg_i(v_p61_t41, 88);  /* line 55 */
    goto L_p61_abs6_end;
L_p61_abs6_end:;
    v_p61_x = v_p61_t42;
    goto L_p61_if6_end;
L_p61_if6_end:;
    goto L_p61_if4_end;
L_p61_if4_end:;
    goto L_p61_if2_end;
L_p61_if2_end:;
    return;
}

/* fn p4(a: i64, b: i64, d: i64) -> unit   (line 70) */
static void r_p61_p4(int64_t v_p61_a, int64_t v_p61_b, int64_t v_p61_d) {
    int64_t v_p61_x = 0;
    int64_t v_p61_y = 0;
    (void)v_p61_y;
    int64_t v_p61_z = 0;
    (void)v_p61_z;
    int64_t v_p61_c0 = 0;
    int64_t v_p61_c1 = 0;
    bool v_p61_t0 = 0;
    int64_t v_p61_t1 = 0;
    int64_t v_p61_t2 = 0;
    bool v_p61_t3 = 0;
    bool v_p61_t4 = 0;
    int64_t v_p61_t5 = 0;
    int64_t v_p61_t6 = 0;
    bool v_p61_t7 = 0;
    bool v_p61_t8 = 0;
    int64_t v_p61_t9 = 0;
    bool v_p61_t10 = 0;
    int64_t v_p61_t11 = 0;
    int64_t v_p61_t12 = 0;
    int64_t v_p61_t13 = 0;
    bool v_p61_t14 = 0;
    int64_t v_p61_t15 = 0;
    int64_t v_p61_t16 = 0;
    bool v_p61_t17 = 0;
    int64_t v_p61_t18 = 0;
    bool v_p61_t19 = 0;
    int64_t v_p61_t20 = 0;
    bool v_p61_t21 = 0;
    int64_t v_p61_t22 = 0;
    int64_t v_p61_t23 = 0;
    int64_t v_p61_t24 = 0;
    bool v_p61_t25 = 0;
    (void)v_p61_a;
    (void)v_p61_b;
    (void)v_p61_d;
    v_p61_x = v_p61_b;
    v_p61_y = INT64_C(7);
    v_p61_z = v_p61_b;
    v_p61_c0 = INT64_C(0);
    v_p61_c1 = INT64_C(0);
    rt_print_i(INT64_C(1));
    rt_print_nl();
    v_p61_c0 = INT64_C(0);
    goto L_p61_while1_head;
L_p61_while1_head:;
    v_p61_t0 = v_p61_c0 < INT64_C(5);
    if (v_p61_t0) goto L_p61_while1_body; else goto L_p61_while1_end;
L_p61_while1_body:;
    v_p61_c0 = rt_add_i(v_p61_c0, INT64_C(1), 89);  /* line 79 */
    v_p61_t1 = rt_mul_i(v_p61_x, INT64_C(4), 90);  /* line 80 */
    v_p61_t2 = INT64_C(5);
    v_p61_t3 = INT64_C(5) < INT64_C(0);
    if (v_p61_t3) goto L_p61_abs1_neg; else goto L_p61_abs1_end;
L_p61_abs1_neg:;
    v_p61_t2 = rt_neg_i(INT64_C(5), 91);  /* line 80 */
    goto L_p61_abs1_end;
L_p61_abs1_end:;
    v_p61_t4 = v_p61_t1 != v_p61_t2;
    if (v_p61_t4) goto L_p61_if1_then; else goto L_p61_or1_rhs;
L_p61_or1_rhs:;
    v_p61_t5 = rt_mul_i(v_p61_c0, v_p61_x, 92);  /* line 80 */
    v_p61_t6 = rt_sub_i(INT64_C(3), v_p61_x, 93);  /* line 80 */
    v_p61_t7 = v_p61_t5 <= v_p61_t6;
    if (v_p61_t7) goto L_p61_if1_then; else goto L_p61_if1_end;
L_p61_if1_then:;
    goto L_p61_while1_end;
L_p61_if1_end:;
    v_p61_c1 = INT64_C(0);
    goto L_p61_while2_head;
L_p61_while2_head:;
    v_p61_t8 = v_p61_c1 < INT64_C(5);
    if (v_p61_t8) goto L_p61_while2_body; else goto L_p61_while2_end;
L_p61_while2_body:;
    v_p61_c1 = rt_add_i(v_p61_c1, INT64_C(1), 94);  /* line 84 */
    v_p61_t9 = INT64_C(-2);
    v_p61_t10 = INT64_C(-2) < INT64_C(0);
    if (v_p61_t10) goto L_p61_abs2_neg; else goto L_p61_abs2_end;
L_p61_abs2_neg:;
    v_p61_t9 = rt_neg_i(INT64_C(-2), 95);  /* line 85 */
    goto L_p61_abs2_end;
L_p61_abs2_end:;
    v_p61_t11 = rt_add_i(v_p61_t9, INT64_C(1), 96);  /* line 85 */
    v_p61_t12 = rt_mod_i(v_p61_x, v_p61_t11, 97);  /* line 85 */
    v_p61_t13 = v_p61_t12;
    v_p61_t14 = v_p61_t12 < INT64_C(0);
    if (v_p61_t14) goto L_p61_abs3_neg; else goto L_p61_abs3_end;
L_p61_abs3_neg:;
    v_p61_t13 = rt_neg_i(v_p61_t12, 98);  /* line 85 */
    goto L_p61_abs3_end;
L_p61_abs3_end:;
    v_p61_t15 = rt_add_i(v_p61_t13, INT64_C(1), 99);  /* line 85 */
    v_p61_t16 = rt_floordiv_i(v_p61_c0, v_p61_t15, 100);  /* line 85 */
    v_p61_x = rt_mod_i(v_p61_t16, INT64_C(1009), 101);  /* line 85 */
    v_p61_t17 = v_p61_d > INT64_C(0);
    if (v_p61_t17) goto L_p61_if2_then; else goto L_p61_if2_end;
L_p61_if2_then:;
    v_p61_t18 = INT64_C(1);
    v_p61_t19 = v_p61_x > v_p61_t18;
    if (v_p61_t19) goto L_p61_max1_take1; else goto L_p61_max1_next1;
L_p61_max1_take1:;
    v_p61_t18 = v_p61_x;
    goto L_p61_max1_next1;
L_p61_max1_next1:;
    v_p61_t20 = INT64_C(1);
    v_p61_t21 = v_p61_c0 < v_p61_t20;
    if (v_p61_t21) goto L_p61_min1_take1; else goto L_p61_min1_next1;
L_p61_min1_take1:;
    v_p61_t20 = v_p61_c0;
    goto L_p61_min1_next1;
L_p61_min1_next1:;
    v_p61_t22 = rt_sub_i(v_p61_d, INT64_C(1), 102);  /* line 87 */
    rt_push(103);  /* line 87 */
    v_p61_z = r_p61_f0(v_p61_t18, v_p61_t20, v_p61_t22);
    rt_pop();
    goto L_p61_if2_end;
L_p61_if2_end:;
    goto L_p61_while2_head;
L_p61_while2_end:;
    v_p61_t23 = rt_add_i(INT64_C(-3), INT64_C(2), 104);  /* line 88 */
    v_p61_t24 = rt_mul_i(INT64_C(9), INT64_C(5), 105);  /* line 88 */
    v_p61_t25 = v_p61_t23 <= v_p61_t24;
    if (v_p61_t25) goto L_p61_if3_then; else goto L_p61_if3_end;
L_p61_if3_then:;
    return;
L_p61_if3_end:;
    goto L_p61_while1_head;
L_p61_while1_end:;
    return;
}

/* fn main() -> unit   (line 91) */
static void r_p61_main(void) {
    int64_t v_p61_t0 = 0;
    rt_push(106);  /* line 92 */
    r_p61_p4(INT64_C(3), INT64_C(-3), INT64_C(0));
    rt_pop();
    rt_push(107);  /* line 93 */
    r_p61_p4(INT64_C(7), INT64_C(5), INT64_C(0));
    rt_pop();
    rt_push(108);  /* line 94 */
    v_p61_t0 = r_p61_f1(INT64_C(0), INT64_C(0), INT64_C(0));
    rt_pop();
    rt_print_i(v_p61_t0);
    rt_print_nl();
    return;
}

int p61_run(void) {
    rt_start(&p61_PROGRAM);
    rt_push(0);
    r_p61_main();
    rt_pop();
    return rt_finish();
}

/* p86_made by `ramen build` from s108186.rmn -- do not edit */

/* the error texts: one site for each place that can stop the program */
static const rt_site p86_SITES[] = {
    {51, 1, "\", line 51, in <program>\n    main()\n", ", line 51, column 1\n    main()\n    ^\n", "too many calls inside each other (does 'main' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {8, 19, "\", line 8, in p0\n    p1(-1, (2 * 5), d - 1)\n", ", line 8, column 19 (in p0)\n            p1(-1, (2 * 5), d - 1)\n                      ^\n", 0, 0},
    {8, 27, "\", line 8, in p0\n    p1(-1, (2 * 5), d - 1)\n", ", line 8, column 27 (in p0)\n            p1(-1, (2 * 5), d - 1)\n                              ^\n", 0, 0},
    {8, 9, "\", line 8, in p0\n    p1(-1, (2 * 5), d - 1)\n", ", line 8, column 9 (in p0)\n            p1(-1, (2 * 5), d - 1)\n            ^\n", "too many calls inside each other (does 'p1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {9, 15, "\", line 9, in p0\n    for i0 in range(2):\n", ", line 9, column 15 (in p0)\n        for i0 in range(2):\n                  ^\n", 0, 0},
    {11, 13, "\", line 11, in p0\n    if (-y) != 4 or ((-2) < (b - -1)):\n", ", line 11, column 13 (in p0)\n            if (-y) != 4 or ((-2) < (b - -1)):\n                ^\n", 0, 0},
    {11, 36, "\", line 11, in p0\n    if (-y) != 4 or ((-2) < (b - -1)):\n", ", line 11, column 36 (in p0)\n            if (-y) != 4 or ((-2) < (b - -1)):\n                                       ^\n", 0, 0},
    {14, 19, "\", line 14, in p0\n    p1(2, abs(9), d - 1)\n", ", line 14, column 19 (in p0)\n                p1(2, abs(9), d - 1)\n                      ^\n", 0, 0},
    {14, 29, "\", line 14, in p0\n    p1(2, abs(9), d - 1)\n", ", line 14, column 29 (in p0)\n                p1(2, abs(9), d - 1)\n                                ^\n", 0, 0},
    {14, 13, "\", line 14, in p0\n    p1(2, abs(9), d - 1)\n", ", line 14, column 13 (in p0)\n                p1(2, abs(9), d - 1)\n                ^\n", "too many calls inside each other (does 'p1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {9, 15, "\", line 9, in p0\n    for i0 in range(2):\n", ", line 9, column 15 (in p0)\n        for i0 in range(2):\n                  ^\n", 0, 0},
    {9, 15, "\", line 9, in p0\n    for i0 in range(2):\n", ", line 9, column 15 (in p0)\n        for i0 in range(2):\n                  ^\n", 0, 0},
    {15, 8, "\", line 15, in p0\n    if abs(c0) != c1 and not ((-y) <= abs(x)):\n", ", line 15, column 8 (in p0)\n        if abs(c0) != c1 and not ((-y) <= abs(x)):\n           ^\n", 0, 0},
    {15, 32, "\", line 15, in p0\n    if abs(c0) != c1 and not ((-y) <= abs(x)):\n", ", line 15, column 32 (in p0)\n        if abs(c0) != c1 and not ((-y) <= abs(x)):\n                                   ^\n", 0, 0},
    {15, 39, "\", line 15, in p0\n    if abs(c0) != c1 and not ((-y) <= abs(x)):\n", ", line 15, column 39 (in p0)\n        if abs(c0) != c1 and not ((-y) <= abs(x)):\n                                          ^\n", 0, 0},
    {16, 21, "\", line 16, in p0\n    z = ((z // (abs(y) + 1)) % (c0 * x))\n", ", line 16, column 21 (in p0)\n            z = ((z // (abs(y) + 1)) % (c0 * x))\n                        ^\n", 0, 0},
    {16, 28, "\", line 16, in p0\n    z = ((z // (abs(y) + 1)) % (c0 * x))\n", ", line 16, column 28 (in p0)\n            z = ((z // (abs(y) + 1)) % (c0 * x))\n                               ^\n", 0, 0},
    {16, 17, "\", line 16, in p0\n    z = ((z // (abs(y) + 1)) % (c0 * x))\n", ", line 16, column 17 (in p0)\n            z = ((z // (abs(y) + 1)) % (c0 * x))\n                    ^\n", 0, 0},
    {16, 40, "\", line 16, in p0\n    z = ((z // (abs(y) + 1)) % (c0 * x))\n", ", line 16, column 40 (in p0)\n            z = ((z // (abs(y) + 1)) % (c0 * x))\n                                           ^\n", 0, 0},
    {16, 34, "\", line 16, in p0\n    z = ((z // (abs(y) + 1)) % (c0 * x))\n", ", line 16, column 34 (in p0)\n            z = ((z // (abs(y) + 1)) % (c0 * x))\n                                     ^\n", 0, 0},
    {17, 31, "\", line 17, in p0\n    for i0 in range(0, 4, (c0 + 2)):\n", ", line 17, column 31 (in p0)\n        for i0 in range(0, 4, (c0 + 2)):\n                                  ^\n", 0, 0},
    {17, 15, "\", line 17, in p0\n    for i0 in range(0, 4, (c0 + 2)):\n", ", line 17, column 15 (in p0)\n        for i0 in range(0, 4, (c0 + 2)):\n                  ^\n", 0, 0},
    {18, 22, "\", line 18, in p0\n    y = (c1 - (y * 3))\n", ", line 18, column 22 (in p0)\n            y = (c1 - (y * 3))\n                         ^\n", 0, 0},
    {18, 17, "\", line 18, in p0\n    y = (c1 - (y * 3))\n", ", line 18, column 17 (in p0)\n            y = (c1 - (y * 3))\n                    ^\n", 0, 0},
    {20, 31, "\", line 20, in p0\n    if c0 != 0 or ((a // (abs(y) + 1)) >= c1):\n", ", line 20, column 31 (in p0)\n            if c0 != 0 or ((a // (abs(y) + 1)) >= c1):\n                                  ^\n", 0, 0},
    {20, 38, "\", line 20, in p0\n    if c0 != 0 or ((a // (abs(y) + 1)) >= c1):\n", ", line 20, column 38 (in p0)\n            if c0 != 0 or ((a // (abs(y) + 1)) >= c1):\n                                         ^\n", 0, 0},
    {20, 27, "\", line 20, in p0\n    if c0 != 0 or ((a // (abs(y) + 1)) >= c1):\n", ", line 20, column 27 (in p0)\n            if c0 != 0 or ((a // (abs(y) + 1)) >= c1):\n                              ^\n", 0, 0},
    {17, 15, "\", line 17, in p0\n    for i0 in range(0, 4, (c0 + 2)):\n", ", line 17, column 15 (in p0)\n        for i0 in range(0, 4, (c0 + 2)):\n                  ^\n", 0, 0},
    {17, 15, "\", line 17, in p0\n    for i0 in range(0, 4, (c0 + 2)):\n", ", line 17, column 15 (in p0)\n        for i0 in range(0, 4, (c0 + 2)):\n                  ^\n", 0, 0},
    {22, 18, "\", line 22, in p0\n    print(y < (b // 1))\n", ", line 22, column 18 (in p0)\n        print(y < (b // 1))\n                     ^\n", 0, 0},
    {23, 27, "\", line 23, in p0\n    for i0 in range(0, 4, abs(z)):\n", ", line 23, column 27 (in p0)\n        for i0 in range(0, 4, abs(z)):\n                              ^\n", 0, 0},
    {23, 15, "\", line 23, in p0\n    for i0 in range(0, 4, abs(z)):\n", ", line 23, column 15 (in p0)\n        for i0 in range(0, 4, abs(z)):\n                  ^\n", 0, 0},
    {24, 15, "\", line 24, in p0\n    if (z * a) < (a + x):\n", ", line 24, column 15 (in p0)\n            if (z * a) < (a + x):\n                  ^\n", 0, 0},
    {24, 25, "\", line 24, in p0\n    if (z * a) < (a + x):\n", ", line 24, column 25 (in p0)\n            if (z * a) < (a + x):\n                            ^\n", 0, 0},
    {26, 15, "\", line 26, in p0\n    if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n", ", line 26, column 15 (in p0)\n            if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n                  ^\n", 0, 0},
    {26, 31, "\", line 26, in p0\n    if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n", ", line 26, column 31 (in p0)\n            if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n                                  ^\n", 0, 0},
    {26, 39, "\", line 26, in p0\n    if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n", ", line 26, column 39 (in p0)\n            if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n                                          ^\n", 0, 0},
    {26, 28, "\", line 26, in p0\n    if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n", ", line 26, column 28 (in p0)\n            if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n                               ^\n", 0, 0},
    {26, 54, "\", line 26, in p0\n    if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n", ", line 26, column 54 (in p0)\n            if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n                                                         ^\n", 0, 0},
    {26, 66, "\", line 26, in p0\n    if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n", ", line 26, column 66 (in p0)\n            if (0 - i0) <= (c1 % (abs(c1) + 1)) and ((c0 // y) == (x - c1)):\n                                                                     ^\n", 0, 0},
    {23, 15, "\", line 23, in p0\n    for i0 in range(0, 4, abs(z)):\n", ", line 23, column 15 (in p0)\n        for i0 in range(0, 4, abs(z)):\n                  ^\n", 0, 0},
    {23, 15, "\", line 23, in p0\n    for i0 in range(0, 4, abs(z)):\n", ", line 23, column 15 (in p0)\n        for i0 in range(0, 4, abs(z)):\n                  ^\n", 0, 0},
    {38, 17, "\", line 38, in p1\n    c0 = c0 + 1\n", ", line 38, column 17 (in p1)\n            c0 = c0 + 1\n                    ^\n", 0, 0},
    {40, 19, "\", line 40, in p1\n    for i0 in range(-3, 0, -1):\n", ", line 40, column 19 (in p1)\n            for i0 in range(-3, 0, -1):\n                      ^\n", 0, 0},
    {40, 19, "\", line 40, in p1\n    for i0 in range(-3, 0, -1):\n", ", line 40, column 19 (in p1)\n            for i0 in range(-3, 0, -1):\n                      ^\n", 0, 0},
    {40, 19, "\", line 40, in p1\n    for i0 in range(-3, 0, -1):\n", ", line 40, column 19 (in p1)\n            for i0 in range(-3, 0, -1):\n                      ^\n", 0, 0},
    {43, 50, "\", line 43, in p1\n    p0(min(9223372036854775807, 0), 2, d - 1)\n", ", line 43, column 50 (in p1)\n                p0(min(9223372036854775807, 0), 2, d - 1)\n                                                     ^\n", 0, 0},
    {43, 13, "\", line 43, in p1\n    p0(min(9223372036854775807, 0), 2, d - 1)\n", ", line 43, column 13 (in p1)\n                p0(min(9223372036854775807, 0), 2, d - 1)\n                ^\n", "too many calls inside each other (does 'p0' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {44, 35, "\", line 44, in p1\n    z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n", ", line 44, column 35 (in p1)\n        z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n                                      ^\n", 0, 0},
    {44, 42, "\", line 44, in p1\n    z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n", ", line 44, column 42 (in p1)\n        z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n                                             ^\n", 0, 0},
    {44, 32, "\", line 44, in p1\n    z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n", ", line 44, column 32 (in p1)\n        z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n                                   ^\n", 0, 0},
    {44, 51, "\", line 44, in p1\n    z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n", ", line 44, column 51 (in p1)\n        z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n                                                      ^\n", 0, 0},
    {44, 58, "\", line 44, in p1\n    z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n", ", line 44, column 58 (in p1)\n        z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n                                                             ^\n", 0, 0},
    {44, 48, "\", line 44, in p1\n    z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n", ", line 44, column 48 (in p1)\n        z = ((-9223372036854775807 % (abs(y) + 1)) % (abs(y) + 1))\n                                                   ^\n", 0, 0},
    {45, 13, "\", line 45, in p1\n    z = max(abs(-1), abs(b))\n", ", line 45, column 13 (in p1)\n        z = max(abs(-1), abs(b))\n                ^\n", 0, 0},
    {45, 22, "\", line 45, in p1\n    z = max(abs(-1), abs(b))\n", ", line 45, column 22 (in p1)\n        z = max(abs(-1), abs(b))\n                         ^\n", 0, 0},
    {48, 5, "\", line 48, in main\n    p1(7, -3, 1)\n", ", line 48, column 5 (in main)\n        p1(7, -3, 1)\n        ^\n", "too many calls inside each other (does 'p1' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
    {49, 5, "\", line 49, in main\n    p0(1, 7, 1)\n", ", line 49, column 5 (in main)\n        p0(1, 7, 1)\n        ^\n", "too many calls inside each other (does 'p0' ever stop\077)", "Make sure the function has a case where it stops calling itself."},
};
static const rt_program p86_PROGRAM = {
    "s108186.rmn",
    p86_SITES,
    {"integer overflow (ints are 64-bit: -9223372036854775808 to 9223372036854775807)", "division by zero", "cannot turn ", "cannot round ", "range step cannot be 0", "range is too big (limit 1000000)", ""},
    {"", "", " into an int", "", "", "", ""},
    {"Use smaller numbers: ints are 64-bit (up to 9223372036854775807).", "Check the number you divide by before dividing.", "Read the message and check the code near that line.", "Read the message and check the code near that line.", "Read the message and check the code near that line.", "Use a smaller range.", ""},
};

static void r_p86_p0(int64_t v_p86_a, int64_t v_p86_b, int64_t v_p86_d);
static void r_p86_p1(int64_t v_p86_a, int64_t v_p86_b, int64_t v_p86_d);
static void r_p86_main(void);

/* fn p0(a: i64, b: i64, d: i64) -> unit   (line 1) */
static void r_p86_p0(int64_t v_p86_a, int64_t v_p86_b, int64_t v_p86_d) {
    int64_t v_p86_x = 0;
    int64_t v_p86_y = 0;
    int64_t v_p86_z = 0;
    int64_t v_p86_c0 = 0;
    int64_t v_p86_c1 = 0;
    bool v_p86_t0 = 0;
    int64_t v_p86_t1 = 0;
    int64_t v_p86_t2 = 0;
    int64_t v_p86_t3 = 0;
    int64_t v_p86_t4 = 0;
    int64_t v_p86_t5 = 0;
    bool v_p86_t6 = 0;
    int64_t v_p86_i0 = 0;
    (void)v_p86_i0;
    int64_t v_p86_t7 = 0;
    bool v_p86_t8 = 0;
    int64_t v_p86_t9 = 0;
    bool v_p86_t10 = 0;
    bool v_p86_t11 = 0;
    int64_t v_p86_t12 = 0;
    bool v_p86_t13 = 0;
    int64_t v_p86_t14 = 0;
    bool v_p86_t15 = 0;
    int64_t v_p86_t16 = 0;
    bool v_p86_t17 = 0;
    bool v_p86_t18 = 0;
    int64_t v_p86_t19 = 0;
    int64_t v_p86_t20 = 0;
    bool v_p86_t21 = 0;
    bool v_p86_t22 = 0;
    int64_t v_p86_t23 = 0;
    bool v_p86_t24 = 0;
    int64_t v_p86_t25 = 0;
    int64_t v_p86_t26 = 0;
    int64_t v_p86_t27 = 0;
    int64_t v_p86_t28 = 0;
    int64_t v_p86_t29 = 0;
    int64_t v_p86_t30 = 0;
    int64_t v_p86_t31 = 0;
    int64_t v_p86_t32 = 0;
    bool v_p86_t33 = 0;
    int64_t v_p86_i0_2 = 0;
    (void)v_p86_i0_2;
    int64_t v_p86_t34 = 0;
    bool v_p86_t35 = 0;
    int64_t v_p86_t36 = 0;
    bool v_p86_t37 = 0;
    int64_t v_p86_t38 = 0;
    int64_t v_p86_t39 = 0;
    bool v_p86_t40 = 0;
    bool v_p86_t41 = 0;
    int64_t v_p86_t42 = 0;
    bool v_p86_t43 = 0;
    int64_t v_p86_t44 = 0;
    bool v_p86_t45 = 0;
    int64_t v_p86_t46 = 0;
    int64_t v_p86_t47 = 0;
    int64_t v_p86_t48 = 0;
    int64_t v_p86_t49 = 0;
    bool v_p86_t50 = 0;
    int64_t v_p86_i0_3 = 0;
    int64_t v_p86_t51 = 0;
    int64_t v_p86_t52 = 0;
    bool v_p86_t53 = 0;
    int64_t v_p86_t54 = 0;
    int64_t v_p86_t55 = 0;
    bool v_p86_t56 = 0;
    int64_t v_p86_t57 = 0;
    int64_t v_p86_t58 = 0;
    bool v_p86_t59 = 0;
    int64_t v_p86_t60 = 0;
    int64_t v_p86_t61 = 0;
    bool v_p86_t62 = 0;
    bool v_p86_t63 = 0;
    (void)v_p86_a;
    (void)v_p86_b;
    (void)v_p86_d;
    v_p86_x = INT64_C(4);
    v_p86_y = v_p86_b;
    v_p86_z = v_p86_b;
    v_p86_c0 = INT64_C(0);
    v_p86_c1 = INT64_C(0);
    v_p86_t0 = v_p86_d > INT64_C(0);
    if (v_p86_t0) goto L_p86_if1_then; else goto L_p86_if1_end;
L_p86_if1_then:;
    v_p86_t1 = rt_mul_i(INT64_C(2), INT64_C(5), 1);  /* line 8 */
    v_p86_t2 = rt_sub_i(v_p86_d, INT64_C(1), 2);  /* line 8 */
    rt_push(3);  /* line 8 */
    r_p86_p1(INT64_C(-1), v_p86_t1, v_p86_t2);
    rt_pop();
    goto L_p86_if1_end;
L_p86_if1_end:;
    v_p86_t3 = rt_range_len(INT64_C(0), INT64_C(2), INT64_C(1), 4);  /* line 9 */
    v_p86_t4 = INT64_C(0);
    v_p86_t5 = INT64_C(0);
    goto L_p86_for1_head;
L_p86_for1_head:;
    v_p86_t6 = v_p86_t5 < v_p86_t3;
    if (v_p86_t6) goto L_p86_for1_body; else goto L_p86_for1_end;
L_p86_for1_body:;
    v_p86_i0 = v_p86_t4;
    v_p86_z = v_p86_b;
    v_p86_t7 = rt_neg_i(v_p86_y, 5);  /* line 11 */
    v_p86_t8 = v_p86_t7 != INT64_C(4);
    if (v_p86_t8) goto L_p86_if2_then; else goto L_p86_or1_rhs;
L_p86_or1_rhs:;
    v_p86_t9 = rt_sub_i(v_p86_b, INT64_C(-1), 6);  /* line 11 */
    v_p86_t10 = INT64_C(-2) < v_p86_t9;
    if (v_p86_t10) goto L_p86_if2_then; else goto L_p86_if2_end;
L_p86_if2_then:;
    return;
L_p86_if2_end:;
    v_p86_t11 = v_p86_d > INT64_C(0);
    if (v_p86_t11) goto L_p86_if3_then; else goto L_p86_if3_end;
L_p86_if3_then:;
    v_p86_t12 = INT64_C(9);
    v_p86_t13 = INT64_C(9) < INT64_C(0);
    if (v_p86_t13) goto L_p86_abs1_neg; else goto L_p86_abs1_end;
L_p86_abs1_neg:;
    v_p86_t12 = rt_neg_i(INT64_C(9), 7);  /* line 14 */
    goto L_p86_abs1_end;
L_p86_abs1_end:;
    v_p86_t14 = rt_sub_i(v_p86_d, INT64_C(1), 8);  /* line 14 */
    rt_push(9);  /* line 14 */
    r_p86_p1(INT64_C(2), v_p86_t12, v_p86_t14);
    rt_pop();
    goto L_p86_if3_end;
L_p86_if3_end:;
    goto L_p86_for1_next;
L_p86_for1_next:;
    v_p86_t5 = rt_add_i(v_p86_t5, INT64_C(1), 10);  /* line 9 */
    v_p86_t15 = v_p86_t5 < v_p86_t3;
    if (v_p86_t15) goto L_p86_for1_step; else goto L_p86_for1_end;
L_p86_for1_step:;
    v_p86_t4 = rt_add_i(v_p86_t4, INT64_C(1), 11);  /* line 9 */
    goto L_p86_for1_body;
L_p86_for1_end:;
    v_p86_t16 = v_p86_c0;
    v_p86_t17 = v_p86_c0 < INT64_C(0);
    if (v_p86_t17) goto L_p86_abs2_neg; else goto L_p86_abs2_end;
L_p86_abs2_neg:;
    v_p86_t16 = rt_neg_i(v_p86_c0, 12);  /* line 15 */
    goto L_p86_abs2_end;
L_p86_abs2_end:;
    v_p86_t18 = v_p86_t16 != v_p86_c1;
    if (v_p86_t18) goto L_p86_and1_rhs; else goto L_p86_if4_end;
L_p86_and1_rhs:;
    v_p86_t19 = rt_neg_i(v_p86_y, 13);  /* line 15 */
    v_p86_t20 = v_p86_x;
    v_p86_t21 = v_p86_x < INT64_C(0);
    if (v_p86_t21) goto L_p86_abs3_neg; else goto L_p86_abs3_end;
L_p86_abs3_neg:;
    v_p86_t20 = rt_neg_i(v_p86_x, 14);  /* line 15 */
    goto L_p86_abs3_end;
L_p86_abs3_end:;
    v_p86_t22 = v_p86_t19 <= v_p86_t20;
    if (v_p86_t22) goto L_p86_if4_end; else goto L_p86_if4_then;
L_p86_if4_then:;
    v_p86_t23 = v_p86_y;
    v_p86_t24 = v_p86_y < INT64_C(0);
    if (v_p86_t24) goto L_p86_abs4_neg; else goto L_p86_abs4_end;
L_p86_abs4_neg:;
    v_p86_t23 = rt_neg_i(v_p86_y, 15);  /* line 16 */
    goto L_p86_abs4_end;
L_p86_abs4_end:;
    v_p86_t25 = rt_add_i(v_p86_t23, INT64_C(1), 16);  /* line 16 */
    v_p86_t26 = rt_floordiv_i(v_p86_z, v_p86_t25, 17);  /* line 16 */
    v_p86_t27 = rt_mul_i(v_p86_c0, v_p86_x, 18);  /* line 16 */
    v_p86_z = rt_mod_i(v_p86_t26, v_p86_t27, 19);  /* line 16 */
    goto L_p86_if4_end;
L_p86_if4_end:;
    v_p86_t28 = rt_add_i(v_p86_c0, INT64_C(2), 20);  /* line 17 */
    v_p86_t29 = rt_range_len(INT64_C(0), INT64_C(4), v_p86_t28, 21);  /* line 17 */
    v_p86_t32 = v_p86_t28;
    v_p86_t30 = INT64_C(0);
    v_p86_t31 = INT64_C(0);
    goto L_p86_for2_head;
L_p86_for2_head:;
    v_p86_t33 = v_p86_t31 < v_p86_t29;
    if (v_p86_t33) goto L_p86_for2_body; else goto L_p86_for2_end;
L_p86_for2_body:;
    v_p86_i0_2 = v_p86_t30;
    v_p86_t34 = rt_mul_i(v_p86_y, INT64_C(3), 22);  /* line 18 */
    v_p86_y = rt_sub_i(v_p86_c1, v_p86_t34, 23);  /* line 18 */
    v_p86_t35 = v_p86_c0 != INT64_C(0);
    if (v_p86_t35) goto L_p86_if5_then; else goto L_p86_or2_rhs;
L_p86_or2_rhs:;
    v_p86_t36 = v_p86_y;
    v_p86_t37 = v_p86_y < INT64_C(0);
    if (v_p86_t37) goto L_p86_abs5_neg; else goto L_p86_abs5_end;
L_p86_abs5_neg:;
    v_p86_t36 = rt_neg_i(v_p86_y, 24);  /* line 20 */
    goto L_p86_abs5_end;
L_p86_abs5_end:;
    v_p86_t38 = rt_add_i(v_p86_t36, INT64_C(1), 25);  /* line 20 */
    v_p86_t39 = rt_floordiv_i(v_p86_a, v_p86_t38, 26);  /* line 20 */
    v_p86_t40 = v_p86_t39 >= v_p86_c1;
    if (v_p86_t40) goto L_p86_if5_then; else goto L_p86_if5_end;
L_p86_if5_then:;
    goto L_p86_for2_end;
L_p86_if5_end:;
    goto L_p86_for2_next;
L_p86_for2_next:;
    v_p86_t31 = rt_add_i(v_p86_t31, INT64_C(1), 27);  /* line 17 */
    v_p86_t41 = v_p86_t31 < v_p86_t29;
    if (v_p86_t41) goto L_p86_for2_step; else goto L_p86_for2_end;
L_p86_for2_step:;
    v_p86_t30 = rt_add_i(v_p86_t30, v_p86_t32, 28);  /* line 17 */
    goto L_p86_for2_body;
L_p86_for2_end:;
    v_p86_t42 = rt_floordiv_i(v_p86_b, INT64_C(1), 29);  /* line 22 */
    v_p86_t43 = v_p86_y < v_p86_t42;
    rt_print_b(v_p86_t43);
    rt_print_nl();
    v_p86_t44 = v_p86_z;
    v_p86_t45 = v_p86_z < INT64_C(0);
    if (v_p86_t45) goto L_p86_abs6_neg; else goto L_p86_abs6_end;
L_p86_abs6_neg:;
    v_p86_t44 = rt_neg_i(v_p86_z, 30);  /* line 23 */
    goto L_p86_abs6_end;
L_p86_abs6_end:;
    v_p86_t46 = rt_range_len(INT64_C(0), INT64_C(4), v_p86_t44, 31);  /* line 23 */
    v_p86_t49 = v_p86_t44;
    v_p86_t47 = INT64_C(0);
    v_p86_t48 = INT64_C(0);
    goto L_p86_for3_head;
L_p86_for3_head:;
    v_p86_t50 = v_p86_t48 < v_p86_t46;
    if (v_p86_t50) goto L_p86_for3_body; else goto L_p86_for3_end;
L_p86_for3_body:;
    v_p86_i0_3 = v_p86_t47;
    v_p86_t51 = rt_mul_i(v_p86_z, v_p86_a, 32);  /* line 24 */
    v_p86_t52 = rt_add_i(v_p86_a, v_p86_x, 33);  /* line 24 */
    v_p86_t53 = v_p86_t51 < v_p86_t52;
    if (v_p86_t53) goto L_p86_if6_then; else goto L_p86_if6_end;
L_p86_if6_then:;
    goto L_p86_for3_next;
L_p86_if6_end:;
    v_p86_t54 = rt_sub_i(INT64_C(0), v_p86_i0_3, 34);  /* line 26 */
    v_p86_t55 = v_p86_c1;
    v_p86_t56 = v_p86_c1 < INT64_C(0);
    if (v_p86_t56) goto L_p86_abs7_neg; else goto L_p86_abs7_end;
L_p86_abs7_neg:;
    v_p86_t55 = rt_neg_i(v_p86_c1, 35);  /* line 26 */
    goto L_p86_abs7_end;
L_p86_abs7_end:;
    v_p86_t57 = rt_add_i(v_p86_t55, INT64_C(1), 36);  /* line 26 */
    v_p86_t58 = rt_mod_i(v_p86_c1, v_p86_t57, 37);  /* line 26 */
    v_p86_t59 = v_p86_t54 <= v_p86_t58;
    if (v_p86_t59) goto L_p86_and2_rhs; else goto L_p86_if7_end;
L_p86_and2_rhs:;
    v_p86_t60 = rt_floordiv_i(v_p86_c0, v_p86_y, 38);  /* line 26 */
    v_p86_t61 = rt_sub_i(v_p86_x, v_p86_c1, 39);  /* line 26 */
    v_p86_t62 = v_p86_t60 == v_p86_t61;
    if (v_p86_t62) goto L_p86_if7_then; else goto L_p86_if7_end;
L_p86_if7_then:;
    goto L_p86_for3_end;
L_p86_if7_end:;
    v_p86_z = v_p86_y;
    goto L_p86_for3_next;
L_p86_for3_next:;
    v_p86_t48 = rt_add_i(v_p86_t48, INT64_C(1), 40);  /* line 23 */
    v_p86_t63 = v_p86_t48 < v_p86_t46;
    if (v_p86_t63) goto L_p86_for3_step; else goto L_p86_for3_end;
L_p86_for3_step:;
    v_p86_t47 = rt_add_i(v_p86_t47, v_p86_t49, 41);  /* line 23 */
    goto L_p86_for3_body;
L_p86_for3_end:;
    return;
}

/* fn p1(a: i64, b: i64, d: i64) -> unit   (line 30) */
static void r_p86_p1(int64_t v_p86_a, int64_t v_p86_b, int64_t v_p86_d) {
    int64_t v_p86_x = 0;
    int64_t v_p86_y = 0;
    int64_t v_p86_z = 0;
    (void)v_p86_z;
    int64_t v_p86_c0 = 0;
    int64_t v_p86_c1 = 0;
    (void)v_p86_c1;
    bool v_p86_t0 = 0;
    int64_t v_p86_t1 = 0;
    int64_t v_p86_t2 = 0;
    int64_t v_p86_t3 = 0;
    bool v_p86_t4 = 0;
    int64_t v_p86_i0 = 0;
    bool v_p86_t5 = 0;
    bool v_p86_t6 = 0;
    int64_t v_p86_t7 = 0;
    bool v_p86_t8 = 0;
    int64_t v_p86_t9 = 0;
    int64_t v_p86_t10 = 0;
    bool v_p86_t11 = 0;
    int64_t v_p86_t12 = 0;
    int64_t v_p86_t13 = 0;
    int64_t v_p86_t14 = 0;
    bool v_p86_t15 = 0;
    int64_t v_p86_t16 = 0;
    int64_t v_p86_t17 = 0;
    bool v_p86_t18 = 0;
    int64_t v_p86_t19 = 0;
    bool v_p86_t20 = 0;
    int64_t v_p86_t21 = 0;
    bool v_p86_t22 = 0;
    (void)v_p86_a;
    (void)v_p86_b;
    (void)v_p86_d;
    v_p86_x = v_p86_a;
    v_p86_y = INT64_C(-1);
    v_p86_z = v_p86_b;
    v_p86_c0 = INT64_C(0);
    v_p86_c1 = INT64_C(0);
    v_p86_c0 = INT64_C(0);
    goto L_p86_while1_head;
L_p86_while1_head:;
    v_p86_t0 = v_p86_c0 < INT64_C(2);
    if (v_p86_t0) goto L_p86_while1_body; else goto L_p86_while1_end;
L_p86_while1_body:;
    v_p86_c0 = rt_add_i(v_p86_c0, INT64_C(1), 42);  /* line 38 */
    v_p86_z = v_p86_x;
    v_p86_t1 = rt_range_len(INT64_C(-3), INT64_C(0), INT64_C(-1), 43);  /* line 40 */
    v_p86_t2 = INT64_C(-3);
    v_p86_t3 = INT64_C(0);
    goto L_p86_for1_head;
L_p86_for1_head:;
    v_p86_t4 = v_p86_t3 < v_p86_t1;
    if (v_p86_t4) goto L_p86_for1_body; else goto L_p86_for1_end;
L_p86_for1_body:;
    v_p86_i0 = v_p86_t2;
    v_p86_x = v_p86_i0;
    goto L_p86_for1_next;
L_p86_for1_next:;
    v_p86_t3 = rt_add_i(v_p86_t3, INT64_C(1), 44);  /* line 40 */
    v_p86_t5 = v_p86_t3 < v_p86_t1;
    if (v_p86_t5) goto L_p86_for1_step; else goto L_p86_for1_end;
L_p86_for1_step:;
    v_p86_t2 = rt_add_i(v_p86_t2, INT64_C(-1), 45);  /* line 40 */
    goto L_p86_for1_body;
L_p86_for1_end:;
    v_p86_t6 = v_p86_d > INT64_C(0);
    if (v_p86_t6) goto L_p86_if1_then; else goto L_p86_if1_end;
L_p86_if1_then:;
    v_p86_t7 = INT64_C(9223372036854775807);
    v_p86_t8 = INT64_C(0) < v_p86_t7;
    if (v_p86_t8) goto L_p86_min1_take1; else goto L_p86_min1_next1;
L_p86_min1_take1:;
    v_p86_t7 = INT64_C(0);
    goto L_p86_min1_next1;
L_p86_min1_next1:;
    v_p86_t9 = rt_sub_i(v_p86_d, INT64_C(1), 46);  /* line 43 */
    rt_push(47);  /* line 43 */
    r_p86_p0(v_p86_t7, INT64_C(2), v_p86_t9);
    rt_pop();
    goto L_p86_if1_end;
L_p86_if1_end:;
    goto L_p86_while1_head;
L_p86_while1_end:;
    v_p86_t10 = v_p86_y;
    v_p86_t11 = v_p86_y < INT64_C(0);
    if (v_p86_t11) goto L_p86_abs1_neg; else goto L_p86_abs1_end;
L_p86_abs1_neg:;
    v_p86_t10 = rt_neg_i(v_p86_y, 48);  /* line 44 */
    goto L_p86_abs1_end;
L_p86_abs1_end:;
    v_p86_t12 = rt_add_i(v_p86_t10, INT64_C(1), 49);  /* line 44 */
    v_p86_t13 = rt_mod_i(INT64_C(-9223372036854775807), v_p86_t12, 50);  /* line 44 */
    v_p86_t14 = v_p86_y;
    v_p86_t15 = v_p86_y < INT64_C(0);
    if (v_p86_t15) goto L_p86_abs2_neg; else goto L_p86_abs2_end;
L_p86_abs2_neg:;
    v_p86_t14 = rt_neg_i(v_p86_y, 51);  /* line 44 */
    goto L_p86_abs2_end;
L_p86_abs2_end:;
    v_p86_t16 = rt_add_i(v_p86_t14, INT64_C(1), 52);  /* line 44 */
    v_p86_z = rt_mod_i(v_p86_t13, v_p86_t16, 53);  /* line 44 */
    v_p86_t17 = INT64_C(-1);
    v_p86_t18 = INT64_C(-1) < INT64_C(0);
    if (v_p86_t18) goto L_p86_abs3_neg; else goto L_p86_abs3_end;
L_p86_abs3_neg:;
    v_p86_t17 = rt_neg_i(INT64_C(-1), 54);  /* line 45 */
    goto L_p86_abs3_end;
L_p86_abs3_end:;
    v_p86_t19 = v_p86_b;
    v_p86_t20 = v_p86_b < INT64_C(0);
    if (v_p86_t20) goto L_p86_abs4_neg; else goto L_p86_abs4_end;
L_p86_abs4_neg:;
    v_p86_t19 = rt_neg_i(v_p86_b, 55);  /* line 45 */
    goto L_p86_abs4_end;
L_p86_abs4_end:;
    v_p86_t21 = v_p86_t17;
    v_p86_t22 = v_p86_t19 > v_p86_t21;
    if (v_p86_t22) goto L_p86_max1_take1; else goto L_p86_max1_next1;
L_p86_max1_take1:;
    v_p86_t21 = v_p86_t19;
    goto L_p86_max1_next1;
L_p86_max1_next1:;
    v_p86_z = v_p86_t21;
    return;
}

/* fn main() -> unit   (line 47) */
static void r_p86_main(void) {
    rt_push(56);  /* line 48 */
    r_p86_p1(INT64_C(7), INT64_C(-3), INT64_C(1));
    rt_pop();
    rt_push(57);  /* line 49 */
    r_p86_p0(INT64_C(1), INT64_C(7), INT64_C(1));
    rt_pop();
    return;
}

int p86_run(void) {
    rt_start(&p86_PROGRAM);
    rt_push(0);
    r_p86_main();
    rt_pop();
    return rt_finish();
}

int main(int argc, char **argv) {
    if (argc < 2)
        return 2;
    switch (atoi(argv[1])) {
    case 52: return p52_run();
    case 61: return p61_run();
    case 86: return p86_run();
    }
    return 2;
}

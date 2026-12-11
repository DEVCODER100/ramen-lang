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
#include <signal.h>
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
#ifndef _WIN32
    /* `program | head -1` ends the program quietly, also when its parent ignores the signal */
    signal(SIGPIPE, SIG_DFL);
#endif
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

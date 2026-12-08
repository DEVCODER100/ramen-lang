/* test_rt.c: a tiny program that tests the helpers of ramen_rt.h (tests/test_c_runtime.py).
 *
 * It reads one operation per line on stdin and prints one answer line. Ints are decimal;
 * floats are the 16 hex digits of their bits, so nothing is lost on the way. A trap prints
 * `trap <kind>` (and the number text for convert / round) and the test goes on.
 *
 *   add a b | sub a b | mul a b | neg a | floordiv a b | mod a b | rangelen a b step   -> int
 *   truediv a b | i2f a | divf X Y | floordivf X Y | modf X Y                          -> float bits
 *   f2i X | round X                                                                    -> int
 *   repr X                                                                             -> text
 */
#define RAMEN_MAX_DEPTH 100
#define RAMEN_MAX_RANGE 1000000
#define RAMEN_TRAP_HOOK
#include "ramen_rt.h"
#include <inttypes.h>
#include <setjmp.h>

static jmp_buf back;
static const char *const KIND_NAMES[RT_KINDS] = {
    "overflow", "div_zero", "convert", "round", "range_step", "range_big", "too_deep"};

static void rt_trap_hook(int site, int kind, const char *number) {
    (void)site;
    printf("trap %s%s%s\n", KIND_NAMES[kind], number ? " " : "", number ? number : "");
    longjmp(back, 1);
}

static double from_bits(const char *text) {
    uint64_t bits = strtoull(text, NULL, 16);
    double x;
    memcpy(&x, &bits, sizeof x);
    return x;
}

static void print_bits(double x) {
    if (isnan(x)) {  /* every nan prints as "nan"; its bits are not part of RAMEN */
        puts("nan");
        return;
    }
    uint64_t bits;
    memcpy(&bits, &x, sizeof bits);
    printf("%016" PRIx64 "\n", bits);
}

static void print_int(int64_t v) {
    char text[24];
    rt_int_text(v, text);
    puts(text);
}

int main(void) {
    static const rt_site sites[1] = {{0, 0, "", "", "", ""}};
    static const rt_program program = {"test.rmn", sites, {0}, {0}, {0}};
    rt_start(&program);
    static char line[256];
    while (fgets(line, sizeof line, stdin)) {
        char op[32], x[64], y[64], z[64];
        int got = sscanf(line, "%31s %63s %63s %63s", op, x, y, z);
        if (got < 1)
            continue;
        if (setjmp(back))
            continue;
        int64_t a = got > 1 ? strtoll(x, NULL, 10) : 0;
        int64_t b = got > 2 ? strtoll(y, NULL, 10) : 0;
        if (!strcmp(op, "add"))
            print_int(rt_add_i(a, b, 0));
        else if (!strcmp(op, "sub"))
            print_int(rt_sub_i(a, b, 0));
        else if (!strcmp(op, "mul"))
            print_int(rt_mul_i(a, b, 0));
        else if (!strcmp(op, "neg"))
            print_int(rt_neg_i(a, 0));
        else if (!strcmp(op, "floordiv"))
            print_int(rt_floordiv_i(a, b, 0));
        else if (!strcmp(op, "mod"))
            print_int(rt_mod_i(a, b, 0));
        else if (!strcmp(op, "rangelen"))
            print_int(rt_range_len(a, b, strtoll(z, NULL, 10), 0));
        else if (!strcmp(op, "truediv"))
            print_bits(rt_truediv_i(a, b, 0));
        else if (!strcmp(op, "i2f"))
            print_bits((double)a);
        else if (!strcmp(op, "divf"))
            print_bits(rt_div_f(from_bits(x), from_bits(y), 0));
        else if (!strcmp(op, "floordivf"))
            print_bits(rt_floordiv_f(from_bits(x), from_bits(y), 0));
        else if (!strcmp(op, "modf"))
            print_bits(rt_mod_f(from_bits(x), from_bits(y), 0));
        else if (!strcmp(op, "f2i"))
            print_int(rt_f2i(from_bits(x), 0));
        else if (!strcmp(op, "round"))
            print_int(rt_round(from_bits(x), 0));
        else if (!strcmp(op, "repr")) {
            char text[40];
            rt_float_text(from_bits(x), text);
            puts(text);
        } else
            printf("unknown %s\n", op);
    }
    return rt_finish();
}

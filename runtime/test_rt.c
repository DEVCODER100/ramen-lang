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
 *
 * Strings are the hex digits of their UTF-8 bytes ("-" for the empty string):
 *   unprintable FIRST LAST     one range of the table repr() needs (no answer)
 *   slen H -> int | sget H i -> H | scat H H -> H | scmp H H -> "sign equal"
 *   srepr H -> H | cprepr N -> H (repr of the one character with code N)
 *   swalk H -> "H H"           every s[i] from the start, then every s[-i] from the end
 *   tostr_i a -> H | tostr_f X -> H
 *   ilist OP...  and  slist OP...    one list of ints / strings, changed by each OP:
 *       +V push V   gI get   sI:V set   oI pop   c copy it and go on with the copy
 *       f freeze it and go on with the frozen one   q is it equal to the list it started as?
 *     Each OP adds one word of answer; the last word is the list as print() shows it. Then
 *     everything is released: `LEAK` is added if some block of the line is still held.
 *   sappend H W...             a new string with the text H, then each W: `+H` s += H,
 *       `2` s += s, `k` keep the string as it is now under a second holder, `d` let the
 *       second holder go, `iN` print s[N]
 *       -> the s[N] answers, then s, then the kept string
 */
#define RAMEN_MAX_DEPTH 100
#define RAMEN_MAX_RANGE 1000000
#define RAMEN_MAX_LENGTH 10000000
#define RAMEN_MEMORY_LIMIT_MB 4096  /* most lines free nothing, and there are over a million */
#define RAMEN_TRAP_HOOK
#include "ramen_rt.h"
#include <inttypes.h>
#include <setjmp.h>

static jmp_buf back;
static const char *const KIND_NAMES[RT_KINDS] = {
    "overflow", "div_zero", "convert", "round", "range_step", "range_big", "too_deep",
    "index", "pop_empty", "pop_index", "too_big", "at_site", "no_memory"};

RT_LIST(list_i64, int64_t, rt_i64_eq, rt_i64_show, rt_i64_freeze, rt_i64_retain, rt_i64_release)
RT_LIST(list_str, rt_str *, rt_str_eq, rt_str_show, rt_str_freeze, rt_str_retain, rt_str_release)

static uint32_t unprintable[4000];
static rt_program program;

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

static int hex_digit(char c) {
    return c <= '9' ? c - '0' : c - 'a' + 10;
}

/* the string that these hex digits spell */
static rt_str *from_hex(const char *hex) {
    static char bytes[1 << 19];
    size_t n = 0;
    if (strcmp(hex, "-") != 0)
        for (; hex[0] && hex[1]; hex += 2)
            bytes[n++] = (char)(hex_digit(hex[0]) * 16 + hex_digit(hex[1]));
    return rt_str_of(bytes, (int64_t)n, 0);
}

static void put_hex(const char *data, size_t n) {
    if (n == 0)
        putchar('-');
    for (size_t i = 0; i < n; i++)
        printf("%02x", (unsigned char)data[i]);
}

static void print_str(const rt_str *s) {
    put_hex(s->data, (size_t)s->bytes);
    putchar('\n');
}

static void print_repr(const rt_str *s) {
    rt_text_start(0);
    rt_str_show(&rt_text, s);
    put_hex(rt_text.data, rt_text.length);
    putchar('\n');
}

static void walk(rt_str *s) {
    static char out[1 << 19];
    for (int direction = 0; direction < 2; direction++) {
        size_t n = 0;
        for (int64_t i = 0; i < s->chars; i++) {
            rt_str *one = rt_str_get(s, direction ? -1 - i : i, 0);
            memcpy(out + n, one->data, (size_t)one->bytes);
            n += (size_t)one->bytes;
        }
        put_hex(out, n);
        putchar(direction ? '\n' : ' ');
    }
}

/* one list, changed by each operation of the line (strtok has read the first word) */
#define LIST_SCRIPT(NAME, L, T, READ, WRITE, DROP)                                            \
    static void NAME(void) {                                                                  \
        uint64_t held = rt_blocks_made - rt_blocks_freed;                                     \
        L *xs = L##_new(0);                                                                   \
        L *start = L##_retain(xs);                                                            \
        for (char *w = strtok(NULL, " \n"); w; w = strtok(NULL, " \n")) {                     \
            if (w[0] == '+') {                                                                \
                T v = READ(w + 1);                                                            \
                L##_push(xs, v, 0);                                                           \
                DROP(v);                                                                      \
                fputs("- ", stdout);                                                          \
            } else if (w[0] == 'g') {                                                         \
                T v = L##_get(xs, strtoll(w + 1, NULL, 10), 0);                               \
                WRITE(v);                                                                     \
                putchar(' ');                                                                 \
            } else if (w[0] == 's') {                                                         \
                char *colon = strchr(w, ':');                                                 \
                T v = READ(colon + 1);                                                        \
                L##_set(xs, strtoll(w + 1, NULL, 10), v, 0);                                  \
                DROP(v);                                                                      \
                fputs("- ", stdout);                                                          \
            } else if (w[0] == 'o') {                                                         \
                T v = L##_pop(xs, strtoll(w + 1, NULL, 10), 0);                               \
                WRITE(v);                                                                     \
                DROP(v);                                                                      \
                putchar(' ');                                                                 \
            } else if (w[0] == 'c') {                                                         \
                xs = L##_move(xs, L##_copy(xs, 0));                                           \
                fputs("- ", stdout);                                                          \
            } else if (w[0] == 'f') {                                                         \
                xs = L##_move(xs, L##_freeze(xs, 0));                                         \
                fputs("- ", stdout);                                                          \
            } else {                                                                          \
                fputs(L##_eq(xs, start) ? "True " : "False ", stdout);                        \
            }                                                                                 \
        }                                                                                     \
        rt_text_start(0);                                                                     \
        L##_show(&rt_text, xs);                                                               \
        put_hex(rt_text.data, rt_text.length);                                                \
        L##_release(xs);                                                                      \
        L##_release(start);                                                                   \
        if (rt_blocks_made - rt_blocks_freed != held)                                         \
            fputs(" LEAK", stdout);                                                           \
        putchar('\n');                                                                        \
    }

static int64_t read_int(const char *text) {
    return strtoll(text, NULL, 10);
}

static void write_int(int64_t v) {
    char text[24];
    rt_int_text(v, text);
    fputs(text, stdout);
}

static void write_str(const rt_str *s) {
    put_hex(s->data, (size_t)s->bytes);
}

LIST_SCRIPT(int_list, list_i64, int64_t, read_int, write_int, rt_i64_release)
LIST_SCRIPT(str_list, list_str, rt_str *, from_hex, write_str, rt_str_release)

/* `+=` on one string, with a second holder now and then, which must not see later changes */
static void append_script(void) {
    uint64_t held = rt_blocks_made - rt_blocks_freed;
    rt_str *s = from_hex(strtok(NULL, " \n"));
    rt_str *kept = rt_str_retain(s);
    for (char *w = strtok(NULL, " \n"); w; w = strtok(NULL, " \n")) {
        if (w[0] == '+') {
            rt_str *more = from_hex(w + 1);
            s = rt_str_append(s, more, 0);
            rt_str_release(more);
        } else if (w[0] == '2') {
            s = rt_str_append(s, s, 0);
        } else if (w[0] == 'k') {
            kept = rt_str_move(kept, rt_str_retain(s));
        } else if (w[0] == 'd') {
            kept = rt_str_move(kept, rt_str_of("", 0, 0)); /* s has one holder again */
        } else {
            rt_str *one = rt_str_get(s, strtoll(w + 1, NULL, 10), 0);
            put_hex(one->data, (size_t)one->bytes);
            putchar(' ');
            rt_str_release(one);
        }
    }
    put_hex(s->data, (size_t)s->bytes);
    putchar(' ');
    put_hex(kept->data, (size_t)kept->bytes);
    printf(" %lld", (long long)s->chars);
    rt_str_release(s);
    rt_str_release(kept);
    if (rt_blocks_made - rt_blocks_freed != held)
        fputs(" LEAK", stdout);
    putchar('\n');
}

/* the string and list operations (main sends only those here) */
static void text_operation(char *line) {
    char *op = strtok(line, " \n");
    if (!strcmp(op, "ilist")) {
        int_list();
        return;
    }
    if (!strcmp(op, "slist")) {
        str_list();
        return;
    }
    if (!strcmp(op, "sappend")) {
        append_script();
        return;
    }
    char *x = strtok(NULL, " \n");
    char *y = strtok(NULL, " \n");
    if (!strcmp(op, "unprintable")) {
        unprintable[2 * program.unprintable_pairs] = (uint32_t)strtoul(x, NULL, 10);
        unprintable[2 * program.unprintable_pairs + 1] = (uint32_t)strtoul(y, NULL, 10);
        program.unprintable_pairs++;
    } else if (!strcmp(op, "slen")) {
        print_int(from_hex(x)->chars);
    } else if (!strcmp(op, "sget")) {
        rt_str *s = from_hex(x);
        print_str(rt_str_get(s, strtoll(y, NULL, 10), 0));
    } else if (!strcmp(op, "scat")) {
        rt_str *a = from_hex(x);
        print_str(rt_str_concat(a, from_hex(y), 0));
    } else if (!strcmp(op, "scmp")) {
        rt_str *a = from_hex(x), *b = from_hex(y);
        int c = rt_str_cmp(a, b);
        printf("%d %d\n", c < 0 ? -1 : c > 0, rt_str_eq(a, b));
    } else if (!strcmp(op, "srepr")) {
        print_repr(from_hex(x));
    } else if (!strcmp(op, "swalk")) {
        walk(from_hex(x));
    } else if (!strcmp(op, "cprepr")) {
        uint32_t c = (uint32_t)strtoul(x, NULL, 10);
        char b[4];
        int n;
        if (c < 0x80) {
            b[0] = (char)c, n = 1;
        } else if (c < 0x800) {
            b[0] = (char)(0xC0 | c >> 6), b[1] = (char)(0x80 | (c & 63)), n = 2;
        } else if (c < 0x10000) {
            b[0] = (char)(0xE0 | c >> 12), b[1] = (char)(0x80 | ((c >> 6) & 63));
            b[2] = (char)(0x80 | (c & 63)), n = 3;
        } else {
            b[0] = (char)(0xF0 | c >> 18), b[1] = (char)(0x80 | ((c >> 12) & 63));
            b[2] = (char)(0x80 | ((c >> 6) & 63)), b[3] = (char)(0x80 | (c & 63)), n = 4;
        }
        print_repr(rt_str_of(b, n, 0));
    } else if (!strcmp(op, "tostr_i")) {
        print_str(rt_i64_tostr(strtoll(x, NULL, 10), 0));
    } else if (!strcmp(op, "tostr_f")) {
        print_str(rt_f64_tostr(from_bits(x), 0));
    } else {
        printf("unknown %s\n", op);
    }
}

int main(void) {
    static const rt_site sites[1] = {{0, 0, "", "", "", ""}};
    program.path = "test.rmn";
    program.file = "test.rmn";
    program.sites = sites;
    program.middle[RT_INDEX] = program.middle[RT_POP_INDEX] = "|";
    program.unprintable = unprintable;
    rt_start(&program);
    static char line[1 << 20];
    while (fgets(line, sizeof line, stdin)) {
        char op[32], x[64], y[64], z[64];
        int got = sscanf(line, "%31s %63s %63s %63s", op, x, y, z);
        if (got < 1)
            continue;
        if (setjmp(back))
            continue;
        if (!strcmp(op, "ilist") || !strcmp(op, "slist") || !strcmp(op, "unprintable") ||
            !strcmp(op, "sappend") ||
            !strcmp(op, "cprepr") || !strncmp(op, "tostr", 5) || !strcmp(op, "slen") ||
            !strcmp(op, "sget") || !strcmp(op, "scat") || !strcmp(op, "scmp") ||
            !strcmp(op, "srepr") || !strcmp(op, "swalk")) {
            text_operation(line);
            continue;
        }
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

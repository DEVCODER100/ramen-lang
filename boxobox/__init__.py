"""BOXoBOX: the RAMEN compiler. It turns the IR of a RAMEN program into C and builds a native
program with zig. It uses the language's own modules (lexer, parser, checker, lowering, IR); the
language never imports it, except that `ramen build` calls it when it is installed."""

VERSION = "0.8.0"  # the RAMEN version it compiles (BOXoBOX has its own number once it is a repo)

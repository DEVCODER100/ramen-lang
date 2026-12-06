"""The typed tree: the type the checker found for every expression in an annotated function.

The syntax tree is made of tuples and is never changed. The types live NEXT to it, in a
table keyed by the node object itself:  {id(node): (node, type)}.  The table keeps a
reference to each node, so an id can never be reused while the table exists.

This works only because no tuple is used in two places in a tree (the parser makes sure of
it; tests/test_typed_tree.py checks every example). A type is a string such as "int" or
"list[int]", or None when the checker cannot tell ("unknown", shown as ?).
"""

# Set to True by the tests: storing a different type for the same node is then an internal
# error, so that a checker mistake is found at once. Normal runs never raise from here.
PARANOID = False

# How tightly each operator binds, to put brackets in only where they are needed.
PRECEDENCE = {"or": 1, "and": 2, "not": 3, "==": 4, "!=": 4, "<": 4, ">": 4, "<=": 4,
              ">=": 4, "in": 4, "not in": 4, "+": 5, "-": 5, "*": 6, "/": 6, "//": 6,
              "%": 6, "neg": 7}
UNARY = ("not", "neg")


class InternalTypeError(Exception):
    """The checker disagreed with itself. Only raised while PARANOID is on."""


class FunctionTypes:
    """One annotated function: its signature, its variables, and where its body is."""

    def __init__(self, name, line, parameters, return_type, body, owner=None):
        self.name = name  # for a method: "Class.method"
        self.line = int(line)  # the parser's lines also remember a column; keep the number
        self.parameters = parameters  # [(name, type)]
        self.return_type = return_type
        self.body = body  # the ("body", ...) node, to walk in order
        self.owner = owner  # the class name for a method
        self.variables = []  # [(name, line, type, kind)]


class TypedTree:
    def __init__(self):
        self.types = {}  # id(node) -> (node, type)
        self.functions = []  # the annotated functions, in the order they were checked
        self.current = None  # the FunctionTypes being checked; None in loose code

    # ----- what the checker calls -----

    def begin_function(self, name, line, parameters, return_type, body, owner=None):
        """Start a function. Only an annotated one (every parameter and the return have
        types) is recorded. Give back what to pass to end_function."""
        before = self.current
        known = all(written for _, written in parameters) and bool(return_type)
        if not known:
            self.current = None
            return before
        function = FunctionTypes(name, line, parameters, return_type, body, owner)
        self.functions.append(function)
        self.current = function
        for parameter, written in parameters:
            function.variables.append((parameter, int(line), written, "param"))
        return before

    def end_function(self, before):
        self.current = before

    def record(self, node, kind):
        """Remember that this expression has this type (inside an annotated function)."""
        if self.current is None:
            return
        old = self.types.get(id(node))
        if PARANOID and old is not None and old[1] != kind:
            raise InternalTypeError(f"{show_expression(node)} was {old[1]}, now {kind}")
        self.types[id(node)] = (node, kind)

    def refine(self, node, kind):
        """A list or dict written out, given its type by a declaration: [] is list[int]
        when it is written where a list[int] is declared. This is the one allowed change."""
        if self.current is None or id(node) not in self.types:
            return
        self.types[id(node)] = (node, kind)

    def variable(self, name, line, kind, how):
        if self.current is not None:
            self.current.variables.append((name, int(line), kind, how))

    # ----- what a reader (ramen types, the compiler) calls -----

    def type_of(self, node):
        """The recorded type of a node, or None (unknown, or not recorded)."""
        found = self.types.get(id(node))
        return found[1] if found else None

    def has(self, node):
        return id(node) in self.types

    def entries(self, function):
        """Every expression of a function, outer one first, as (line, text, type, node)."""
        found = []

        def walk(node, line):
            if isinstance(node, list):
                for child in node:
                    walk(child, line)
                return
            if not (isinstance(node, tuple) and node and isinstance(node[0], str)):
                if isinstance(node, tuple):  # e.g. a ("params", ...) part or a pair
                    for child in node:
                        walk(child, line)
                return
            recorded = id(node) in self.types
            own = own_line(node)
            if own is None and not recorded:
                own = first_line(node)
            line = own or line
            if recorded:
                found.append((line, show_expression(node), self.types[id(node)][1], node))
            for child in node[1:]:
                walk(child, line)

        walk(function.body, function.line)
        return found


# ----- lines -----

def own_line(node):
    """The line a node carries, if it has one: the last whole number among its children."""
    line = None
    for child in node[1:]:
        if isinstance(child, int) and not isinstance(child, bool):
            line = int(child)
    return line


def first_line(node):
    """The first line found anywhere inside a node, or None."""
    if isinstance(node, tuple) and node and isinstance(node[0], str):
        own = own_line(node)
        if own is not None:
            return own
    if isinstance(node, (tuple, list)):
        for child in node:
            if isinstance(child, (tuple, list)):
                found = first_line(child)
                if found is not None:
                    return found
    return None


# ----- showing an expression as text -----

def show_expression(node):
    """An expression written the way a person would write it."""
    return render(node, 0)


def render(node, outer):
    if node is None:
        return ""
    label, *children = node
    operator = label if label in PRECEDENCE else None
    if operator in UNARY:
        inner = PRECEDENCE[operator]
        text = f"not {render(children[0], inner)}" if operator == "not" \
            else f"-{render(children[0], inner)}"
    elif operator:
        mine = PRECEDENCE[operator]
        text = (f"{render(children[0], mine)} {operator} "
                f"{render(children[1], mine + 1)}")
    else:
        return render_other(label, children)
    return f"({text})" if PRECEDENCE[operator] < outer else text


def render_other(label, children):
    kind, _, name = label.partition(" ")
    if kind in ("number", "bignum", "float", "name"):
        return name
    if kind == "string":
        return '"' + children[0].replace("\\", "\\\\").replace('"', '\\"') \
            .replace("\n", "\\n") + '"'
    if kind == "call":
        return f"{name}({', '.join(render(a, 0) for a in children[1:])})"
    if label == "const":
        return "None" if children[0] is not True and children[0] is not False \
            else str(children[0])
    if label == "list":
        return "[" + ", ".join(render(item, 0) for item in children) + "]"
    if label == "dict":
        return "{" + ", ".join(f"{render(pair[1], 0)}: {render(pair[2], 0)}"
                               for pair in children[1:]) + "}"
    if label == "index":
        return f"{render(children[0], 9)}[{render(children[1], 0)}]"
    if label == "slice":
        target, start, stop, step, _ = children
        inside = f"{render(start, 0)}:{render(stop, 0)}"
        if step is not None:
            inside += f":{render(step, 0)}"
        return f"{render(target, 9)}[{inside}]"
    if label == "attr":
        return f"{render(children[0], 9)}.{children[1]}"
    if label == "mcall":
        arguments = ", ".join(render(a, 0) for a in children[3:])
        return f"{render(children[0], 9)}.{children[1]}({arguments})"
    if label == "listcomp":
        element, name, items, condition, _ = children
        text = f"[{render(element, 0)} for {name} in {render(items, 0)}"
        return text + (f" if {render(condition, 0)}]" if condition is not None else "]")
    if label == "fstr":
        text = ""
        for part in children[1:]:
            if part[0].startswith("string "):
                text += part[1].replace("{", "{{").replace("}", "}}")
            elif part[0] == "fmt":
                text += "{" + render(part[1], 0) + ":" + str(part[2]) + "}"
            else:
                text += "{" + render(part, 0) + "}"
        return 'f"' + text + '"'
    if label == "noval":
        return ""
    return label

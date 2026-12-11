"""'let' freezes the VALUE, not just the name. Every case runs on both engines."""

import unittest

from tests.helpers import ProgramHelpers

FROZEN = "the value is frozen"

PRELUDE = """\
class P:
    fn init(self, n):
        self.n = n
        self.items = [1]
    fn add(self, x):
        self.items.append(x)
fn grow(xs):
    xs.append(9)
"""


class FrozenValues(ProgramHelpers):
    def run_program(self, code):
        output, problem = self.run_both(self.write("f.rmn", PRELUDE + code))
        self.assertIsNone(problem, code)
        return output

    def refused(self, statement, name):
        """The statement raises the 'frozen' error and names the variable."""
        code = (f"let a = [1, [2]]\nlet d = {{'k': [1]}}\nlet p = P(1)\nlet g = [[1], [2]]\n"
                f"let objs = [P(1)]\ntry:\n    {statement}\nexcept e:\n    print(e.message)")
        (message,) = self.run_program(code)
        self.assertIn(FROZEN, message, statement)
        self.assertIn(f"cannot change {name!r}", message, statement)

    def test_a_function_cannot_change_a_frozen_list(self):
        self.refused("grow(a)", "xs")

    def test_freezing_is_deep(self):
        self.refused("a[1].append(3)", "a")
        self.refused("g[0].append(3)", "g")
        self.refused("d['k'].append(2)", "d")

    def test_every_way_of_changing_a_frozen_value(self):
        self.refused("a[0] = 5", "a")
        self.refused("a.append(1)", "a")
        self.refused("a.sort()", "a")
        self.refused("d['z'] = [1]", "d")
        self.refused("d.pop('k')", "d")
        self.refused("p.n = 5", "p")
        self.refused("p.add(2)", "self")

    def test_the_message_suggests_the_way_out(self):
        (message,) = self.run_program(
            "let a = [1]\ntry:\n    a.append(2)\nexcept e:\n    print(e.message)")
        self.assertIn(".copy()", message)
        self.assertIn("let mut", message)

    def test_let_takes_a_copy_of_a_changeable_value(self):
        self.assertEqual(self.run_program(
            "let mut m = [1]\nlet b = m\nm.append(2)\nprint(m, b)"), ["[1, 2] [1]"])

    def test_let_mut_from_a_frozen_value_is_an_error(self):
        (message,) = self.run_program(
            "let a = [1]\ntry:\n    let mut c = a\nexcept e:\n    print(e.message)")
        self.assertIn("cannot make 'c' with 'let mut'", message)
        self.assertIn(".copy()", message)

    def test_copy_is_deep_and_changeable(self):
        self.assertEqual(self.run_program(
            "let a = [1, [2]]\nlet mut b = a.copy()\nb.append(5)\nb[1].append(6)\n"
            "print(b, a)\nlet d = {'k': [1]}\nlet mut e = d.copy()\ne['k'].append(2)\n"
            "print(e, d)"), ["[1, [2, 6], 5] [1, [2]]", "{'k': [1, 2]} {'k': [1]}"])

    def test_copy_of_an_object(self):
        self.assertEqual(self.run_program(
            "let p = P(1)\nlet mut q = p.copy()\nq.n = 8\nq.add(2)\nprint(q.n, q.items, p.n, p.items)"),
            ["8 [1, 2] 1 [1]"])

    def test_let_mut_values_stay_changeable_everywhere(self):
        self.assertEqual(self.run_program(
            "let mut xs = [1]\ngrow(xs)\nlet mut p = P(1)\np.add(2)\np.n = 4\n"
            "print(xs, p.items, p.n)"), ["[1, 9] [1, 2] 4"])

    def test_a_fresh_value_made_by_a_function_is_changeable(self):
        self.assertEqual(self.run_program(
            "fn make():\n    let mut r = [7]\n    r.append(8)\n    return r\n"
            "let mut r = make()\nr.append(9)\nprint(r)"), ["[7, 8, 9]"])

    def test_a_frozen_value_stays_frozen_when_returned(self):
        (message,) = self.run_program(
            "fn make():\n    let r = [7]\n    return r\nlet x = make()\n"
            "try:\n    x.append(1)\nexcept e:\n    print(e.message)")
        self.assertIn(FROZEN, message)

    def test_objects_get_a_frozen_copy_of_what_they_hold(self):
        self.assertEqual(self.run_program(
            "let mut xs = [1]\nclass Box:\n    fn init(self, v):\n        self.v = v\n"
            "let b = Box(xs)\nxs.append(2)\nprint(xs, b.v)"), ["[1, 2] [1]"])

    def test_loop_variables_and_matches_see_frozen_parts(self):
        program = ('let g = [[1], [2]]', 'for row in g:', '    try:', '        row.append(0)',
                   '    except e:', '        print(e.message[:19])',
                   'let o = Some([1])', 'match o:', '    case Some(xs):', '        try:', '            xs.append(1)',
                   '        except e:', '            print(e.message[:18])', '    case None:', "        print('none')")
        output = self.run_program(chr(10).join(program))
        self.assertEqual(output, ["cannot change 'row'", "cannot change 'row'",
                                  "cannot change 'xs'"])

    def test_new_values_made_from_frozen_ones_are_changeable(self):
        self.assertEqual(self.run_program(
            "let a = [3, 1, 2]\nlet mut s = sorted(a)\ns.append(0)\nlet mut t = a[0:2]\nt.append(9)\n"
            "let mut u = a + [4]\nu.append(5)\nprint(s, t, u, a)"),
            ["[1, 2, 3, 0] [3, 1, 9] [3, 1, 2, 4, 5] [3, 1, 2]"])

    def test_a_let_mut_name_cannot_be_given_a_frozen_value(self):
        (message,) = self.run_program(
            "let a = [1]\nlet mut z = [0]\ntry:\n    z = a\nexcept e:\n    print(e.message)")
        self.assertIn("cannot give 'z' a frozen value", message)
        self.assertIn(".copy()", message)

    def test_frozen_values_still_work_everywhere_else(self):
        self.assertEqual(self.run_program(
            "let a = [1, 2]\nlet d = {'k': 1}\nprint(a == [1, 2], d == {'k': 1}, type(a), type(d), str(a))\n"
            "print(len(a), a[0], a[-1], 2 in a, 'k' in d, d.get('k'), d.keys(), a[:1], [x for x in a])\n"
            "import json\nprint(json.stringify(a), json.stringify(d))"),
            ["True True list dict [1, 2]", "2 1 2 True True 1 ['k'] [1] [1, 2]", "[1, 2] {\"k\": 1}"])

    def test_frozen_values_can_be_read_by_builtins_and_methods(self):
        self.assertEqual(self.run_program(
            "let a = [3, 1, 2]\nprint(sorted(a), max(a), sum(a), a.index(1), a.count(2))\n"
            "print(','.join(['x', 'y']), ','.join(['p']), a.try_get(1), a.try_get(9))\n"
            "let mut b = [0]\nb.extend(a)\nprint(b)"), ["[1, 2, 3] 3 6 1 1", "x,y p Some(1) None", "[0, 3, 1, 2]"])

    def test_objects_inside_a_frozen_list_are_frozen(self):
        self.refused("objs[0].n = 3", "objs")

    def test_imported_let_values_are_frozen(self):
        self.write("m.rmn", "let xs = [1]\nlet mut ys = [1]\n")
        program = ("import m", "try:", "    m.xs.append(1)", "except e:", "    print(e.message[:32])",
                   "m.ys.append(2)", "print(m.ys, m.xs)")
        self.assertEqual(self.run_program(chr(10).join(program)),
                         ["cannot change a value: the value", "[1, 2] [1]"])

    def test_python_objects_are_not_frozen_but_a_let_name_still_refuses(self):
        (first, second) = self.run_program(
            "pyimport argparse\nlet r = argparse.Namespace()\ntry:\n    r.x = 2\nexcept e:\n"
            "    print(e.message[:22])\nlet mut m = argparse.Namespace()\nm.x = 5\nprint(m.x)")
        self.assertEqual((first, second), ("cannot change 'r' (dec", "5"))

    def test_class_fields_follow_the_object(self):
        self.assertEqual(self.run_program(
            "class Q:\n    let tags = []\nlet mut a = Q()\na.tags.append(1)\nprint(a.tags)\n"
            "let b = Q()\ntry:\n    b.tags.append(1)\nexcept e:\n    print(e.message[:17])"),
            ["[1]", "cannot change 'b'"])

    def test_each_object_gets_its_own_copy_of_a_class_default(self):
        self.assertEqual(self.run_program(
            "class Q:\n    let tags = []\nlet mut a = Q()\nlet mut b = Q()\n"
            "a.tags.append(1)\nb.tags.append(2)\nb.tags.append(3)\nprint(a.tags, b.tags)\n"
            "print(Q().tags)"),
            ["[1] [2, 3]", "[]"])

    def test_very_deep_values_give_a_ramen_error_not_a_crash(self):
        # How deep is too deep depends on the system (Linux copes with 3000, Windows does not),
        # so go far past every limit (RESEARCH_LOG H10).
        output, problem = self.run_both(self.write(
            "deep.rmn", "let mut n = []\nfor i in range(100000):\n    n = [n]\nlet x = n\n"))
        self.assertEqual(problem["type"], "RuntimeError")
        self.assertIn("nested too deeply", problem["message"])

    def test_deep_copy_with_a_cycle_is_safe(self):
        self.assertEqual(self.run_program(
            "let mut a = [1]\na.append(a)\nlet b = a.copy()\nprint(len(b))"), ["2"])


if __name__ == "__main__":
    unittest.main()

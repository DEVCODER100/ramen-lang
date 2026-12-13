"""An installed RAMEN (install.sh) has its own environment, so the hint after a failed
`pyimport` must name that environment's Python. Anywhere else it stays `python`."""

import os
import sys
import tempfile
import unittest
from unittest import mock

import pyffi


class PipHint(unittest.TestCase):
    def test_a_checkout_says_python(self):
        self.assertEqual(pyffi.pip_command("requests"), "python -m pip install requests")

    def test_an_installed_ramen_names_its_own_python(self):
        with tempfile.TemporaryDirectory() as folder:
            base = os.path.join(folder, "with space")
            os.makedirs(os.path.join(base, "venv"))
            with open(os.path.join(base, pyffi.INSTALL_MARKER), "w", encoding="utf-8"):
                pass
            with mock.patch.object(sys, "prefix", os.path.join(base, "venv")), \
                    mock.patch.object(sys, "executable", os.path.join(base, "venv", "python")):
                hint = pyffi.pip_command("requests")
        self.assertEqual(hint, f"'{os.path.join(base, 'venv', 'python')}' -m pip install requests")


if __name__ == "__main__":
    unittest.main()

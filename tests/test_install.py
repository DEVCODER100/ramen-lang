"""The release file, and install.sh / uninstall.sh, in a temporary HOME (Linux only).

The release file is made with tools/pack_release.sh and unpacked; install.sh gets no network
(pip --no-index). The HOME and the release folder have a space in their names on purpose."""

import glob
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from tests.helpers import ROOT


def can_build_the_wheel():
    try:
        import setuptools
        import wheel  # noqa: F401
    except ImportError:
        return False
    return int(setuptools.__version__.split(".")[0]) >= 77


@unittest.skipUnless(sys.platform == "linux", "install.sh is for Linux")
@unittest.skipUnless(can_build_the_wheel(), "setuptools>=77 and wheel are needed to build the wheel")
@unittest.skipUnless(shutil.which("git") and os.path.exists(os.path.join(ROOT, ".git")),
                     "the release is packed from a git checkout")
class Install(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.work = folder.name
        out = os.path.join(cls.work, "dist")
        done = subprocess.run(["bash", os.path.join(ROOT, "tools", "pack_release.sh"), out],
                              env={**os.environ, "PYTHON": sys.executable},
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.archive = os.path.join(out, "ramen-linux.tar.gz")
        unpacked = os.path.join(cls.work, "down loads")
        with tarfile.open(cls.archive) as archive:
            cls.names = archive.getnames()
            # our own archive, made a moment ago
            archive.extractall(unpacked, **({"filter": "data"} if hasattr(tarfile, "data_filter")
                                            else {}))
        cls.release = os.path.join(unpacked, "ramen-linux")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = os.path.join(folder.name, "my home")
        os.mkdir(self.home)
        self.link = os.path.join(self.home, ".local", "bin", "ramen")
        self.base = os.path.join(self.home, ".local", "share", "ramen")
        self.python = os.path.join(self.base, "venv", "bin", "python")

    def run_in_home(self, *command, cwd=None):
        environment = {**os.environ, "HOME": self.home, "PIP_NO_INDEX": "1"}
        for name in ("PYTHONPATH", "VIRTUAL_ENV", "RAMEN_BUILD_STARTED_BOXOBOX"):
            environment.pop(name, None)
        return subprocess.run(command, cwd=cwd or self.release, env=environment,
                              capture_output=True, text=True)

    def script(self, name):
        return self.run_in_home(os.path.join(self.release, name), cwd=self.home)

    def ok(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_what_is_in_the_release_file(self):
        for name in ("install.sh", "uninstall.sh", "README.md", "LICENSE",
                     "examples/functions.rmn", "examples/lib/greetings.rmn"):
            self.assertIn("ramen-linux/" + name, self.names)
        self.assertEqual(len(glob.glob(os.path.join(glob.escape(self.release), "*.whl"))), 1)
        done = subprocess.run(["sha256sum", "-c", "ramen-linux.tar.gz.sha256"], text=True,
                              cwd=os.path.dirname(self.archive), capture_output=True)
        self.ok(done)

    def test_install_use_upgrade_uninstall(self):
        from ramen import VERSION
        self.ok(self.script("install.sh"))
        self.assertEqual(self.ok(self.run_in_home(self.link, "--version")), f"RAMEN {VERSION}\n")
        for example in ("functions", "imports", "lesson22_python"):
            self.ok(self.run_in_home(self.link, "run", f"examples/{example}.rmn"))

        with open(os.path.join(self.home, "need.rmn"), "w", encoding="utf-8") as file:
            file.write("pyimport no_such_module_xyz\n")
        done = self.run_in_home(self.link, "run", "need.rmn", cwd=self.home)
        self.assertEqual(done.returncode, 1, done.stdout)
        hint = f"'{self.python}' -m pip install"  # quoted: the HOME has a space
        self.assertIn(f"(try: {hint} no_such_module_xyz)", done.stderr)
        self.assertIn(f"Fix: Install it with: {hint} <name>", done.stderr)

        keep = os.path.join(self.base, "venv", "kept by the upgrade")
        with open(keep, "w", encoding="utf-8"):
            pass
        self.ok(self.script("install.sh"))  # again: an upgrade in the same environment
        self.assertTrue(os.path.exists(keep))
        self.ok(self.run_in_home(self.link, "--version"))

        os.remove(self.python)  # a broken environment is made again
        self.ok(self.script("install.sh"))
        self.assertFalse(os.path.exists(keep))
        self.ok(self.run_in_home(self.link, "--version"))

        self.ok(self.script("uninstall.sh"))
        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.base))
        self.assertIn("Nothing to remove", self.ok(self.script("uninstall.sh")))

    def test_a_ramen_that_is_not_ours_stays(self):
        os.makedirs(os.path.dirname(self.link))
        with open(self.link, "w", encoding="utf-8") as file:
            file.write("mine\n")
        done = self.script("install.sh")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("was not made by this installer", done.stderr)
        self.assertFalse(os.path.exists(self.base))
        self.ok(self.script("uninstall.sh"))
        with open(self.link, encoding="utf-8") as file:
            self.assertEqual(file.read(), "mine\n")

    def test_an_environment_that_is_not_ours_stays(self):
        os.makedirs(os.path.join(self.base, "venv"))
        done = self.script("install.sh")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("did not make it", done.stderr)
        self.ok(self.script("uninstall.sh"))
        self.assertTrue(os.path.isdir(os.path.join(self.base, "venv")))

    def test_missing_venv_support_names_the_apt_package(self):
        fake = os.path.join(self.home, "fake")
        os.mkdir(fake)
        with open(os.path.join(fake, "python3"), "w", encoding="utf-8") as file:
            # a python3 that cannot make environments, like Debian without python3-venv
            file.write('#!/bin/sh\n[ "$1" = -m ] && exit 1\nexec "$REAL_PYTHON" "$@"\n')
        os.chmod(os.path.join(fake, "python3"), 0o755)
        environment = {**os.environ, "HOME": self.home, "REAL_PYTHON": sys.executable,
                       "PATH": fake + os.pathsep + os.environ["PATH"]}
        done = subprocess.run([os.path.join(self.release, "install.sh")], env=environment,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 1, done.stdout)
        version = "%d.%d" % sys.version_info[:2]
        self.assertIn(f"sudo apt install python{version}-venv", done.stderr)
        self.assertFalse(os.path.exists(self.base))
        self.assertFalse(os.path.lexists(self.link))


if __name__ == "__main__":
    unittest.main()

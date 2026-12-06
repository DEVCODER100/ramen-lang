"""ramen install <github-url>: download a package into the packages/ folder.

    ramen install https://github.com/someone/their-package
    ramen install someone/their-package

Then, in a program:   import their_package   (any .rmn file inside the package)
RAMEN looks in packages/<name>/ and packages/<name>/lib/ (see interpreter.search_folders).

It uses 'git clone' when git is installed, and otherwise downloads the
repository as a zip file from GitHub. Only the downloaded files are saved;
nothing in a package runs until you import it.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile


class InstallError(Exception):
    pass


def parse_source(source):
    """Return (clone_url, github 'user/repo' or None, package name)."""
    text = source.strip()
    if not text or text.startswith("-"):
        raise InstallError("give the address of a package, such as "
                           "https://github.com/user/repo")
    match = re.fullmatch(r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)"
                         r"(?:\.git)?/?", text) \
        or re.fullmatch(r"git@github\.com:([\w.-]+)/([\w.-]+?)(?:\.git)?", text) \
        or re.fullmatch(r"([\w.-]+)/([\w.-]+?)(?:\.git)?", text)
    if match and not os.path.exists(text):
        user, repo = match.groups()
        return f"https://github.com/{user}/{repo}.git", f"{user}/{repo}", repo
    if os.path.isdir(text) or text.startswith("file://"):
        # a folder or a git repository on this computer (useful for tests)
        local = text[7:] if text.startswith("file://") else text
        return os.path.abspath(local), None, os.path.basename(os.path.abspath(local))
    raise InstallError(f"{source!r} does not look like a GitHub address")


def package_name(name):
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name).strip(".")
    if not name:
        raise InstallError("could not work out a name for the package")
    return name


def clone(url, target):
    git = shutil.which("git")
    if not git:
        raise InstallError("git is not installed")
    result = subprocess.run([git, "clone", "--depth", "1", "--quiet", "--", url, target],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise InstallError("git could not download it: "
                           + (result.stderr.strip().splitlines() or ["unknown error"])[-1])


def download_zip(github, target):
    """Fallback without git: GitHub's zip of the default branch."""
    url = f"https://github.com/{github}/archive/HEAD.zip"
    try:
        with urllib.request.urlopen(url, timeout=30) as reply:
            data = reply.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise InstallError(f"could not download {url}: {getattr(error, 'reason', error)}")
    with tempfile.TemporaryDirectory() as scratch:
        archive = os.path.join(scratch, "package.zip")
        with open(archive, "wb") as file:
            file.write(data)
        with zipfile.ZipFile(archive) as zipped:
            root = os.path.realpath(os.path.join(scratch, "unzipped"))
            for member in zipped.namelist():  # refuse paths that escape the folder
                destination = os.path.realpath(os.path.join(root, member))
                if destination != root and not destination.startswith(root + os.sep):
                    raise InstallError("the zip file contains an unsafe path")
            zipped.extractall(root)
        entries = os.listdir(root)
        top = os.path.join(root, entries[0]) if len(entries) == 1 else root
        shutil.copytree(top, target)


def install(source, base="."):
    """Download a package into base/packages/. Returns the folder it made."""
    url, github, name = parse_source(source)
    name = package_name(name)
    target = os.path.join(base, "packages", name)
    if os.path.exists(target):
        raise InstallError(f"{target} already exists (delete that folder to install again)")
    os.makedirs(os.path.join(base, "packages"), exist_ok=True)
    try:
        clone(url, target)
    except InstallError as error:
        if github is None or shutil.which("git"):
            raise
        download_zip(github, target)  # no git at all: use the zip
    return target


def main(arguments):
    if len(arguments) != 1:
        print("Usage: ramen install <github-url>   (for example: "
              "ramen install https://github.com/user/repo)")
        return 1
    try:
        target = install(arguments[0])
    except InstallError as error:
        print(f"Install failed: {error}")
        return 1
    modules = sorted(name[:-4] for folder, _, names in os.walk(target)
                     if ".git" not in folder.split(os.sep) for name in names
                     if name.endswith(".rmn"))
    print(f"Installed into {target}")
    if modules:
        print("You can now write:  " + ", ".join(f"import {m}" for m in modules[:5]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

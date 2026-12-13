#!/usr/bin/env bash
# Install RAMEN for you (no sudo). Run it again to upgrade.
#   RAMEN goes to  ~/.local/share/ramen/venv
#   the command is ~/.local/bin/ramen
# Works in the folder of the release file (it has the wheel, no internet needed) and in a
# git clone (pip downloads one build tool, setuptools, so it needs the internet).

[ -n "${BASH_VERSION:-}" ] || exec bash "$0" "$@"  # `sh install.sh` works too
set -euo pipefail

fail() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

need() {
    printf 'install.sh: a system package is missing. Install it, then run ./install.sh again:\n\n' >&2
    printf '    sudo apt install %s\n\n' "$*" >&2
    exit 1
}

[ -n "${HOME:-}" ] || fail "HOME is not set"
[ "$(id -u)" -ne 0 ] || fail "do not run this with sudo: RAMEN installs into your home folder"
unset PYTHONPATH PYTHONHOME  # they would change which files the installed RAMEN gets

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
base="$HOME/.local/share/ramen"
venv="$base/venv"
marker="$base/.ramen-install"  # "this installer made the venv here" (pyffi.py looks for it too)
bin="$HOME/.local/bin"
link="$bin/ramen"

# ----- check everything before changing anything -----

command -v python3 >/dev/null 2>&1 || need python3 python3-venv
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
    fail "RAMEN needs Python 3.10 or newer; python3 here is $(python3 --version 2>&1)"

shopt -s nullglob
wheels=("$here"/ramen_lang-*.whl)
shopt -u nullglob
if [ "${#wheels[@]}" -gt 1 ]; then
    fail "more than one ramen_lang wheel in $here; keep only one"
elif [ "${#wheels[@]}" -eq 0 ] && [ ! -f "$here/pyproject.toml" ]; then
    fail "nothing to install in $here (no ramen_lang wheel and no source code)"
fi

if [ -e "$link" ] || [ -L "$link" ]; then
    if [ ! -L "$link" ] || [ "$(readlink "$link")" != "$venv/bin/ramen" ]; then
        fail "$link was not made by this installer, so it stays as it is. Move or remove it,
then run ./install.sh again. (If pip made it: pip uninstall ramen-lang)"
    fi
fi
if { [ -e "$venv" ] || [ -L "$venv" ]; } && [ ! -f "$marker" ]; then
    fail "$venv exists, but this installer did not make it. Move it away and run again."
fi

# ----- the virtual environment: keep a working one, else make a new one -----

venv_works() {
    "$venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1 &&
        "$venv/bin/python" -m pip --version >/dev/null 2>&1
}

if ! venv_works; then
    mkdir -p "$base"
    echo "made by RAMEN's install.sh; uninstall.sh needs this file" >"$marker"
    rm -rf -- "$venv"
    echo "Making a Python environment in $venv ..."
    if ! python3 -m venv "$venv" || ! venv_works; then
        rm -rf -- "$venv"
        rm -f -- "$marker"
        rmdir -- "$base" 2>/dev/null || true
        need "python$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')-venv"
    fi
fi

# ----- RAMEN itself -----

export PIP_DISABLE_PIP_VERSION_CHECK=1
install_it() { "$venv/bin/python" -m pip install --quiet --no-deps --force-reinstall "$@"; }

if [ "${#wheels[@]}" -eq 1 ]; then
    echo "Installing ${wheels[0]##*/} ..."
    install_it --no-index "${wheels[0]}"
else
    echo "Installing from the source code (this downloads setuptools from the internet) ..."
    work="$(mktemp -d)"
    trap 'rm -rf -- "$work"' EXIT
    # a copy, so that old build/ and *.egg-info folders in the clone cannot get in
    cp -- "$here"/*.py "$here/pyproject.toml" "$here/README.md" "$here/LICENSE" "$work"/
    install_it "$work" ||
        fail "could not install from the source code. It needs the internet; the release
file (ramen-linux.tar.gz) installs without it."
fi

mkdir -p "$bin"
ln -sfn -- "$venv/bin/ramen" "$link"
installed="$("$link" --version)" || fail "RAMEN was installed but does not start"

echo
echo "Installed $installed as $link"
found="$(command -v ramen || true)"
if [ -n "$found" ] && [ "$found" != "$link" ]; then
    echo "Note: typing 'ramen' runs $found, which comes first in your PATH."
fi
case ":$PATH:" in
*":$bin:"*) ;;
*)
    echo "Note: $bin is not in your PATH yet. Log out and in again, or run:"
    echo "    export PATH=\"\$HOME/.local/bin:\$PATH\""
    ;;
esac
echo
echo "First program:          ramen run examples/functions.rmn"
echo "Python libraries:       $(printf '%q' "$venv/bin/python") -m pip install NAME"
echo "Remove RAMEN:           ./uninstall.sh"

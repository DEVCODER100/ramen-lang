#!/usr/bin/env bash
# Remove what install.sh made: ~/.local/share/ramen/venv and the link ~/.local/bin/ramen.
# The Python libraries you added to that environment go with it. Your .rmn files and the
# packages/ folders that `ramen install` made next to them are not touched.

[ -n "${BASH_VERSION:-}" ] || exec bash "$0" "$@"
set -euo pipefail

[ -n "${HOME:-}" ] || { echo "uninstall.sh: HOME is not set" >&2; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "uninstall.sh: do not run this with sudo" >&2; exit 1; }

base="$HOME/.local/share/ramen"
venv="$base/venv"
marker="$base/.ramen-install"
link="$HOME/.local/bin/ramen"
removed=no

if [ -L "$link" ] && [ "$(readlink "$link")" = "$venv/bin/ramen" ]; then
    rm -f -- "$link"
    echo "Removed $link"
    removed=yes
elif [ -e "$link" ] || [ -L "$link" ]; then
    echo "Left $link alone: install.sh did not make it."
fi

if [ -f "$marker" ]; then
    rm -rf -- "$venv"
    rm -f -- "$marker"
    echo "Removed $venv"
    removed=yes
    rmdir -- "$base" 2>/dev/null || echo "Kept $base: it has other files in it."
elif [ -e "$venv" ]; then
    echo "Left $venv alone: install.sh did not make it."
fi

if [ "$removed" = yes ]; then
    echo "RAMEN is uninstalled."
else
    echo "Nothing to remove: install.sh has not installed RAMEN here."
fi

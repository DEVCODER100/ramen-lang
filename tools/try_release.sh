#!/usr/bin/env bash
# Install the packed release in a temporary HOME, without the package index, use it, remove it.
#   tools/try_release.sh [ramen-linux.tar.gz]   (default: dist/ramen-linux.tar.gz)
set -euo pipefail

archive="$(readlink -f "${1:-$(dirname "${BASH_SOURCE[0]}")/../dist/ramen-linux.tar.gz}")"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
export HOME="$work/home" PIP_NO_INDEX=1
mkdir -p "$HOME"
tar -xzf "$archive" -C "$work"
cd "$work/ramen-linux"

./install.sh
ramen="$HOME/.local/bin/ramen"
"$ramen" --version
"$ramen" run examples/functions.rmn
"$ramen" run examples/build_scores.rmn
"$ramen" run examples/lesson22_python.rmn  # pyimport
./uninstall.sh
test ! -e "$ramen"
test ! -e "$HOME/.local/share/ramen"
echo "try_release: OK"

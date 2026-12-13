#!/usr/bin/env bash
# Make the release file:  tools/pack_release.sh [out-folder]   (default: dist)
#   ramen-linux.tar.gz          the wheel, install.sh, uninstall.sh, README, LICENSE, examples
#   ramen-linux.tar.gz.sha256   its checksum (`sha256sum -c`)
# Only files git knows about go in (as they are on disk now). The Python that builds the wheel
# ($PYTHON, default python3) needs setuptools 77 or newer and wheel; no network is used.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-$root/dist}"
python="${PYTHON:-python3}"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/src" "$work/ramen-linux" "$out"
out="$(cd "$out" && pwd)"
cd "$root"

git ls-files -z -- ':(glob)*.py' pyproject.toml README.md LICENSE |
    xargs -0 cp -t "$work/src" --
"$python" -m pip wheel "$work/src" --no-deps --no-build-isolation --quiet -w "$work/ramen-linux"

cp -- install.sh uninstall.sh README.md LICENSE "$work/ramen-linux/"
git ls-files -z -- examples | xargs -0 cp --parents -t "$work/ramen-linux" --
chmod 755 "$work/ramen-linux/install.sh" "$work/ramen-linux/uninstall.sh"

tar --sort=name --owner=0 --group=0 --numeric-owner -C "$work" -czf "$out/ramen-linux.tar.gz" ramen-linux
(cd "$out" && sha256sum ramen-linux.tar.gz >ramen-linux.tar.gz.sha256)
echo "made $out/ramen-linux.tar.gz"

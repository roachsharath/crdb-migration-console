#!/usr/bin/env bash
# Build a customer bundle from this checkout: dist/migration-console-<date>.tar.gz
#
#   tools/package.sh                 code only (install.sh builds the toolbox on site, needs internet)
#   tools/package.sh --with-image    also the toolbox image (mm-toolbox.tar, ~1 GB) for sites without internet
#   tools/package.sh --with-wheels   also the Python wheels (Linux x86_64, Python 3.10-3.12) for offline pip
#
# The image contains Oracle Instant Client: check Oracle's redistribution terms before shipping --with-image.
# Lab secrets live in ~/.mm-lab, never in the checkout; workspaces (~/migrations) are not included.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMG=0; WHEELS=0
for a in "$@"; do case "$a" in --with-image) IMG=1;; --with-wheels) WHEELS=1;; *) echo "unknown option $a"; exit 2;; esac; done
VER="$(date +%Y.%m.%d)"; NAME="migration-console-$VER"
OUT="$ROOT/dist"; STAGE="$(mktemp -d)/$NAME"
mkdir -p "$OUT" "$STAGE"
rsync -a --exclude .git --exclude dist --exclude __pycache__ --exclude '*.pyc' --exclude '.DS_Store' \
  --exclude '/fetch-*.log' --exclude '/verify-*.log' --exclude 'recipes/*.log' --exclude '*.env' "$ROOT/" "$STAGE/"
if [ "$IMG" = 1 ]; then
  CT="$(command -v podman || command -v docker)"
  "$CT" save -o "$STAGE/mm-toolbox.tar" mm-toolbox:latest
fi
if [ "$WHEELS" = 1 ]; then
  for v in 3.10 3.11 3.12; do
    python3 -m pip download -q --only-binary=:all: --platform manylinux2014_x86_64 --platform manylinux_2_17_x86_64 \
      --python-version "$v" -d "$STAGE/wheels" oracledb "psycopg[binary]" pyyaml
  done
fi
echo "$VER" > "$STAGE/VERSION"
( cd "$STAGE" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 shasum -a 256 > SHA256SUMS )
# no macOS extended attributes in the archive (GNU tar on Linux warns about every file otherwise)
if tar --version 2>/dev/null | grep -q bsdtar; then
  COPYFILE_DISABLE=1 tar --no-mac-metadata --no-xattrs -C "$(dirname "$STAGE")" -czf "$OUT/$NAME.tar.gz" "$NAME"
else
  tar -C "$(dirname "$STAGE")" -czf "$OUT/$NAME.tar.gz" "$NAME"
fi
rm -rf "$(dirname "$STAGE")"
ls -lh "$OUT/$NAME.tar.gz" | awk '{print $5, $9}'
echo "Give the customer the .tar.gz and DEPLOY.md: tar xzf $NAME.tar.gz && cd $NAME && ./install.sh"

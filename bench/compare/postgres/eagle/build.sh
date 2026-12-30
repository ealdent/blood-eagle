#!/usr/bin/env bash
# Run from the repository root after blood pkg fetch.
set -euo pipefail
mkdir -p build
variant=$(mktemp -d "$PWD/build/pg-eagle.XXXXXXXX")
printf 'PostgreSQL variant in %s\n' "$variant" >&2
cp package.lock workspace.blood "$variant/"
git ls-files --cached --others --exclude-standard -z -- '*.blood' |
    tar --null -T - -cf - | tar -C "$variant" -xf -
patch --batch --fuzz=0 -d "$variant" -p1 < bench/compare/postgres/eagle/postgres.patch
(cd "$variant" && blood build compareapp.main --release --frozen -o pg-eagle)
mv "$variant/pg-eagle" build/pg-eagle

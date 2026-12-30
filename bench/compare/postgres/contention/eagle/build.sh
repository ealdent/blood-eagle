#!/usr/bin/env bash
# Run from the repository root after blood pkg fetch. Only the private
# build tree receives framework and application instrumentation.
set -euo pipefail
mkdir -p build
variant=$(mktemp -d "$PWD/build/pg-profile.XXXXXXXX")
printf 'PostgreSQL instrumentation in %s\n' "$variant" >&2
cp package.lock workspace.blood "$variant/"
git ls-files --cached --others --exclude-standard -z -- '*.blood' |
    tar --null -T - -cf - | tar -C "$variant" -xf -
patch --batch --fuzz=0 -d "$variant" -p1 < bench/compare/postgres/eagle/postgres.patch
patch --batch --fuzz=0 -d "$variant" -p1 < bench/compare/postgres/contention/eagle/profile.patch
(cd "$variant" && blood build compareapp.main --release --frozen -o pg-eagle-profile)
mv "$variant/pg-eagle-profile" build/pg-eagle-profile

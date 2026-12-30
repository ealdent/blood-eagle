#!/bin/sh
# Build the original PostgreSQL release first. Reuse a copy of its locked
# dependencies, leaving both the original sources and release untouched.
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
base="$here/../../phoenix"
out="$here/../../../../../build/pg-phoenix-profile"
test -d "$base/_build/prod/lib/postgrex" || {
  echo "Run bench/compare/postgres/phoenix/build.sh first." >&2
  exit 1
}
mkdir -p "$out/config" "$out/lib" "$out/_build/prod/lib"
cp "$base/mix.exs" "$base/mix.lock" "$out/"
cp -L "$base"/config/*.exs "$out/config/"
cp -L "$base"/lib/*.ex "$here/profile.ex" "$out/lib/"
cp -a "$base/deps" "$out/"
for dep in "$base"/_build/prod/lib/*; do
  if [ "${dep##*/}" != comparison ]; then
    cp -a "$dep" "$out/_build/prod/lib/"
  fi
done
cd "$out"
patch -p1 --batch --fuzz=0 < "$here/instrument.patch"
MIX_ENV=prod mix release --overwrite

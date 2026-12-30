#!/usr/bin/env bash
# Isolate the 64-worker build without changing the main run's source or binary.
# Run from the repository root after building both apps and the load generator.
set -euo pipefail
variant=$(mktemp -d "$PWD/build/comparison.XXXXXXXX")
printf 'Worker variant in %s\n' "$variant" >&2
mkdir -p "$variant/build" "$variant/bench/compare/phoenix"
cp package.lock workspace.blood "$variant/"
# Copy package inputs, excluding dependency caches and generated releases.
git ls-files --cached --others --exclude-standard -z -- '*.blood' |
    tar --null -T - -cf - | tar -C "$variant" -xf -
cp -R bench/compare/load bench/compare/run.py bench/compare/summarize.py "$variant/bench/compare/"
cp -R bench/compare/phoenix/{config,lib,mix.exs,mix.lock} "$variant/bench/compare/phoenix/"
ln -s "$PWD/bench/compare/phoenix/_build" "$variant/bench/compare/phoenix/_build"
ln -s "$PWD/build/compare-load" "$variant/build/compare-load"
cd "$variant"
sed -i 's/workers: 32, max_in_flight: 128/workers: 64, max_in_flight: 128/' bench/compare/eagle/main.blood
grep -q 'workers: 64, max_in_flight: 128' bench/compare/eagle/main.blood
blood build compareapp.main --release --frozen -o build/compareapp >&2
exec python3 bench/compare/run.py "$@" --cases wait

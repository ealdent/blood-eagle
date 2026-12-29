#!/usr/bin/env bash
# Run from a checkout containing all three revisions, using Blood 0.0.25.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=${1:-build/log-buffer}
mkdir -p "$out"
out=$(cd "$out" && pwd)
baseline=$(git rev-parse c4559f9d^{commit})
expanded=$(git rev-parse b9520d95^{commit})
compact=$(git rev-parse 0b49ed36^{commit})
printf '%s\n' "$baseline" "$expanded" "$compact" > "$out/revisions"
for variant in baseline expanded compact; do
  mkdir -p "$out/$variant/layers"
  git archive "${!variant}" pkg/telemetry | tar -xf - -C "$out/$variant"
  git show "$compact:bench/layers/telemetry.blood" > "$out/$variant/layers/telemetry.blood"
  echo 'Workspace { toolchain: "0.0.25", members: ["pkg/telemetry", "layers"] }' > "$out/$variant/workspace.blood"
  echo 'Package { name: "layers", caps: [], deps: [ Dep { name: "telemetry", caps: [] } ] }' > "$out/$variant/layers/package.blood"
done
export BLOOD_THREADS=1
# Each version appears twice in each position.
round=0
for order in 'baseline expanded compact' 'compact baseline expanded' 'expanded compact baseline' \
             'baseline compact expanded' 'expanded baseline compact' 'compact expanded baseline'; do
  round=$((round + 1))
  for variant in $order; do
    echo "Round $round, $variant"
    (cd "$out/$variant" && blood bench layers -k bench_telemetry_ --samples 33 --min-ms 300 --warmup-ms 150 --json) \
        > "$out/$round-$variant.json"
  done
done

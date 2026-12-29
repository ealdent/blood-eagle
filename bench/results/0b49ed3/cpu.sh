#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$(git rev-parse --show-toplevel)"
out=${1:-build/log-buffer}
out=$(cd "$out" && pwd)
export BLOOD_THREADS=1
for variant in baseline expanded compact; do
  cp "$here/cycle.blood.in" "$out/$variant/layers/cycle.blood"
  echo 'Package { name: "layers", entry: "layers.main", caps: [], deps: [ Dep { name: "telemetry", caps: [] } ] }' > "$out/$variant/layers/package.blood"
  (cd "$out/$variant" && blood build layers.main --release --all-errors -o cycles)
done
python3 "$here/cpu.py" "$out" > "$out/cpu.json"

# Rendering JSON from shared settings

The [rollout application](../../../examples/rollout/) exposes its current
display settings at `/about`. The [benchmark](../../../examples/rollout/settings_bench.blood)
compares taking a snapshot and encoding it with looking up a cached body
for the same settings generation. The third case clears the cache, advances
the generation and computes a new body on every iteration. All cases return
an owned string. The wider input includes longer labels, quotes and
backslashes.

**Cache a repeated, expensive computation.** The longer escaped text showed a
clear benefit here. The small document was sensitive to machine load. A
warm result still needs an owned copy, and rebuilding the cached value
costs an additional allocation. Updating on every request doubles the
allocation volume for either document.

## Three runs on one logical CPU

Blood 0.0.25, Linux x86-64, source at 7cb032f.
Each row shows the median of the three run medians and the full range
of those medians. Counts and bytes are per iteration. The 18 cases
together measured 14,254,080 iterations.

| Input | Operation | Median ns | Range ns | Allocations | Bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| Small | Encode snapshot | 146.7 | 142.9–513.4 | 1 | 104 |
| Small | Cache hit | 128.0 | 107.7–196.9 | 1 | 104 |
| Small | Invalidate and rebuild | 796.2 | 557.6–920.4 | 2 | 208 |
| Wider | Encode snapshot | 534.9 | 434.1–853.2 | 1 | 264 |
| Wider | Cache hit | 114.1 | 69.9–216.9 | 1 | 264 |
| Wider | Invalidate and rebuild | 1,200.6 | 730.3–2,228.1 | 2 | 528 |

One logical CPU was selected by affinity on a shared host with a
four-core quota. Other builds ran at the same time. Individual batch
timings in the raw reports vary widely. This measures a single caller
including the settings mutex. It excludes socket I/O, competing readers,
and reading and validating the settings file. The benchmark checks the
initial cached response against the encoder and checks lengths inside
the loop. The [listener tests](../../../tests/rollout/settings.py) check
the actual values across reloads, including rejected updates.

## Reproduce

The [three pinned samples](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7cb032f) use filenames beginning with `pinned-`.

Choose an allowed logical CPU. The recorded runs used CPU 4.

```sh
mkdir -p build
for n in 1 2 3; do
  BLOOD_THREADS=2 taskset -c 4 blood bench examples/rollout -k settings_ \
    --samples 24 --warmup-ms 80 --min-ms 200 --json > "build/pinned-$n.json"
done
python3 bench/settings.py build/pinned-{1,2,3}.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 bench/settings.py bench/results/7cb032f/pinned-*.json
```

An earlier [three-case run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7cb032f/small.json) had a slower small hit than
encoding directly, 1,035.6 vs 765.6 ns. A first [expanded run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7cb032f/expanded.json)
measured 74.4 vs 368.1 ns for the same comparison. These exploratory
measurements used 12 and 18 samples respectively, without fixed affinity.
They are retained separately from the table. Read them with
`python3 bench/settings.py --small bench/results/7cb032f/small.json`
and `python3 bench/settings.py bench/results/7cb032f/expanded.json`.

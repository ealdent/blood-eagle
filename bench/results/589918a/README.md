# Static content encoding

A 200,652-byte generated stylesheet became 9,204 bytes with gzip, 9,192
with deflate and 7,031 with Zstandard. **Zstandard saved 23.6% over gzip
on this input.** Generating all three increased first-build CPU by 48%
over the new default. The example has a repeated URL and predictable
selectors. Measure your own files before choosing additional formats.

## Cost of preparing the entire example site

Medians over 20 rounds in [the repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/589918a/repeat.jsonl). Each first build
starts in a fresh directory. Each repeat starts a new CLI process over the
same files and manifest. Directory totals include sources, fingerprints,
encoded variants and the manifest. CPU includes the CLI process startup.

| Build policy | First CPU ms | Repeat CPU ms | Bytes on disk |
| --- | ---: | ---: | ---: |
| Before, gzip | 33.74 | 32.31 | 349,765 |
| Default, gzip | 34.82 | 31.65 | 349,792 |
| Zstandard only | 23.94 | 21.48 | 345,591 |
| Deflate only | 33.29 | 31.24 | 349,703 |
| All three | 51.57 | 52.94 | 389,249 |

## Cost of serving one fingerprint over HTTP/1.1

Medians over 20 per-process measurements. The latency columns include
the client. Each 95th percentile is computed within a run before taking
the median across runs. CPU sums the server's Linux thread scheduling
counters and divides by the response count.

| Build policy | Selected file | Bytes | Median µs | 95th percentile µs | CPU µs |
| --- | --- | ---: | ---: | ---: | ---: |
| Before | Original | 200,652 | 321.85 | 762.90 | 201.00 |
| Default | Original | 200,652 | 316.59 | 809.82 | 201.42 |
| Before | Gzip | 9,204 | 139.92 | 458.83 | 77.05 |
| Default | Gzip | 9,204 | 132.02 | 441.17 | 75.51 |
| Zstandard only | Zstandard | 7,031 | 127.39 | 417.28 | 72.71 |
| Deflate only | Deflate | 9,192 | 128.51 | 372.83 | 72.39 |
| All three | Original | 200,652 | 310.69 | 748.61 | 191.39 |
| All three | Gzip | 9,204 | 133.52 | 425.63 | 76.41 |
| All three | Zstandard | 7,031 | 133.22 | 447.42 | 75.30 |
| All three | Deflate | 9,192 | 144.52 | 481.93 | 85.14 |

The new default used less CPU in 10 of 20 identity pairs and 11 of 20
gzip pairs. The paired median changes were −0.36 and −2.28 µs respectively.
The [busier run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/589918a/busy.jsonl) had the opposite sign, +9.11 and +7.49 µs.
These measurements give no clear evidence of a default-path speed change.
The smaller representation is the most reliable difference here.

## Method and limitations

[The driver](../../../tests/assets/encoding_bench.py) adds 2,048 CSS rules to
[the streaming site](../../../examples/streaming/site/). Rewriting repeats
the fingerprinted URL for `mark.svg`. The driver builds the manifest twice,
starts a fresh release listener, checks each selected representation with
an independent decoder and checks each subsequent body against the verified
bytes. Zstandard uses the system `zstd` command. Gzip and deflate use Python's
standard decoders. All compressors in the build are pure Blood.

Each group uses one persistent connection and 12 warmups, then measures
400 sequential replies. The driver rotates five build policies and reverses
the rotation every five rounds. The [first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/589918a/busy-host.txt) verified
40,000 timed responses under CPU quota throttling in 204 of 233 periods.
The [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/589918a/repeat-host.txt) verified 80,000 with no throttling in 402
periods. Other virtual machines still competed for CPU. Both processes
share a CPU, so client contention affects timings. These results describe
loopback reads with a warm filesystem cache. They say little about network
throughput or concurrent clients. The CLI peak RSS field in the raw files
can include the Python parent's inherited high-water mark. It does not
isolate encoder memory.

## Reproduce

Use Blood 0.0.25, Python 3, Linux with `/proc` and Zstandard 1.5.7. Run
from the repository root with full history in a scratch area. The measured
checkout was based on `4109aaf4`. The three asset commits were integrated
after other unrelated work. Applying just their diff recreates the measured
tree. The assertion checks the full Git tree including the earlier CLI pin.

```sh
set -eu
work=$(mktemp -d)
git clone -q --no-hardlinks . "$work/old"
git clone -q --no-hardlinks . "$work/new"
for dir in old new; do
  git -C "$work/$dir" checkout -q --detach 4109aaf4
done
git diff --binary 0170c246 589918a5 | git -C "$work/new" apply --index
test "$(git -C "$work/new" write-tree)" = 21409d24bf46f12988c0ee25d4f9f9dc8f263fc6
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
for dir in old new; do
  (
    cd "$work/$dir"
    mkdir -p build
    blood pkg lock --frozen
    blood build streaming.main --release --frozen -o build/streaming
    blood build eagle.main --dev --frozen -o build/eagle
  )
done
taskset -c 4 python3 tests/assets/encoding_bench.py \
  "$work/old/build/eagle" "$work/old/build/streaming" \
  "$work/new/build/eagle" "$work/new/build/streaming" \
  --count 400 --repeats 20 > "$work/samples.jsonl"
python3 bench/results/589918a/summarize.py "$work/samples.jsonl"
```

Choose another permitted CPU if needed. Both build directories and
the raw report remain in `$work` for inspection.

To summarize the archived repeat, run `python3 bench/raw.py fetch`
from the repository root, then `python3 bench/results/589918a/summarize.py`.

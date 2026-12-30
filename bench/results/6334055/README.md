# Receiving files and selecting a socket

**Staging a 16 MiB file as it arrived reduced the median rise in resident memory from 16,520 to 306 KiB.** The 64 KiB input block performed best for large transfers on this host. For a fixed-length 64 KiB file, the simpler buffered handler still had lower median latency. The application chooses which routes stream.

## Uploads

The [driver](../../../tests/intake/bench.py) ran two versions of the same operation in one release executable. Both received a multipart form, staged the same files on local temporary storage, checked the byte count and removed the files. The buffered route dispatched a complete request to a regular worker. The streaming route authorized the head on a dedicated writer and delivered at most one outstanding block to it. We varied the maximum size of that block. The ordinary TCP reader was unchanged.

Each of the four runs used a fresh listener per scenario. Two runs reversed the order of the configurations. Each timing process received one warmup and 250 small or 16 large uploads over a persistent HTTP/1.1 connection. A second connection requested a health check with a 1 ms pause after each reply. The driver checked **8,512 timed uploads, 64 warmups and 18,327 concurrent health replies**. Every completed process left the directory empty. The additional 16 paused uploads used separate processes.

Tables show medians of four per-process results. Throughput uses file bytes divided by the sum of client round-trip times. Server CPU includes concurrent health checks and uses Linux per-thread scheduling counters. Peak RSS includes the warmup. The client, listener and files were on the same machine. Disk writes could use the page cache. No fsync, remote storage or durability test was involved.

### Eight MiB file

| Framing | Route / block bytes | MiB/s | Server CPU ms/file | Median file ms | Health p95 ms | Peak RSS KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fixed | Buffered | 482.8 | 14.65 | 11.49 | 0.99 | 19,608 |
| Fixed | Stream 4,088 | 88.3 | 75.01 | 89.76 | 0.71 | 2,940 |
| Fixed | Stream 16,384 | 259.0 | 26.28 | 29.31 | 0.94 | 2,986 |
| Fixed | Stream 65,536 | 507.3 | 14.03 | 14.26 | 1.26 | 3,186 |
| Chunked | Buffered | 179.2 | 44.98 | 35.88 | 6.28 | 40,180 |
| Chunked | Stream 4,088 | 78.8 | 81.34 | 97.58 | 0.88 | 2,948 |
| Chunked | Stream 16,384 | 238.6 | 28.50 | 31.69 | 1.16 | 3,052 |
| Chunked | Stream 65,536 | 514.6 | 13.63 | 13.45 | 1.29 | 3,400 |

The throughput and median file latency can point in different directions. For fixed-length bodies the median was lower with buffering while the slowest samples cost more. With just 16 large samples per process, nearest-rank p95 is the maximum. Avoid drawing a tail-latency conclusion for large files from those measurements.

### Sixty-four KiB file

| Framing | Route | MiB/s | Server CPU µs/file | Median / p95 file µs | Health p95 µs |
| --- | --- | ---: | ---: | ---: | ---: |
| Fixed | Buffered | 118.6 | 323 | 452 / 902 | 690 |
| Fixed | Stream 65,536 | 108.8 | 335 | 483 / 1,027 | 966 |
| Chunked | Buffered | 96.5 | 414 | 582 / 1,024 | 702 |
| Chunked | Stream 65,536 | 132.0 | 279 | 408 / 865 | 628 |

### Hold the final boundary

The [partial transfer](../../../tests/intake/bench.py) sent the file, waited for it to reach disk on streamed routes, paused 100 ms and sampled the server before sending the final multipart boundary. The buffered route had written zero file bytes and grew by 16,520 KiB. The streamed routes had written all 16 MiB. The increases were 44, 92 and 306 KiB for the three block limits in ascending order. These are process-level changes from the initial resident set. They exclude the kernel page cache.

## Socket mounts

The [socket driver](../../../tests/chat/mount_bench.py) ran three times on each of two chat executables. Each run alternated literal, compiled, compiled and literal configurations. Each phase used 12 warmups followed by 300 checked operations per case, for 28,800 timed operations between both builds. A compiled table contained a literal and a parameterized mount. The parameterized case matched a reader name in the path. No extra connection metadata was requested. The long-poll measurement includes both POST and GET. HTTP used keep-alive.

| Executable | Selection | Health µs | Upgrade + close µs | Poll heartbeat µs | Upgrade listener CPU µs |
| --- | --- | ---: | ---: | ---: | ---: |
| Named paths | Fixed | 136 | 156 | 188 | 52.8 |
| Named paths | Compiled literal | 125 | 149 | 177 | 52.8 |
| Named paths | Compiled capture | — | 154 | 180 | 57.3 |
| With protocol selection | Fixed | 129 | 150 | 180 | 49.9 |
| With protocol selection | Compiled literal | 136 | 175 | 208 | 68.1 |
| With protocol selection | Compiled capture | — | 181 | 206 | 70.0 |

Values are medians of six process medians or listener-thread CPU averages. The second build incurred more CPU with the compiled table on this host. The processes used different builds and shared a machine with the client. Treat this as a reason to compare against the fixed paths in the intended application. The named table provides captures and binds poll tokens to their original path. The two capabilities can be selected independently of custom subprotocols.

## Reproduce

Blood 0.0.24, default optimized build, Linux with a quota of four CPUs and 16 GiB of memory. The local build and test compilers were paused during these comparisons. All times include host scheduling noise. Run from the repository root.

```sh
mkdir -p build
export BLOOD_THREADS=4
blood build intake_demo.main -o build/intake
for n in 1 2 3 4; do
    reverse=
    if [ $((n % 2)) -eq 0 ]; then reverse=--reverse; fi
    python3 tests/intake/bench.py build/intake $reverse >"build/input-$n.json"
done
blood build chat.main -o build/chat
python3 tests/chat/mount_bench.py build/chat --samples 300 >build/mount.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 bench/results/6334055/summarize.py
```

The [summary script](summarize.py) reads the [archived JSON files](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6334055) after you fetch them. Each upload file records all per-request durations and process memory readings. The socket files contain all measured round trips. The named-path and metadata executables were built in parallel working copies of the changes integrated as 19298d5 and 7a3a1f3. Other listener changes landed independently between these integrations.

| File prefix | SHA-256 of executable |
| --- | --- |
| input | `43d778145bb537ac5786dd5a8f8aaa85b9dbab076176b250df9c4cd6d57b29b2` |
| mount-chat | `17593d53e8fad3fff526da3b543b58aef6f96ca1896f609e15da68fe5c2a4bbf` |
| metadata-chat | `d0be9733d096ca16999793e0a22c5b19885136ebd32fcf0ce4d923148d97f373` |

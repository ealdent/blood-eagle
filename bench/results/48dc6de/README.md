# Recovering HTTP/2 workers after stream cancellation

[Raw data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/48dc6de/linked.json) from one optimized Blood 0.0.25 binary, with
and without [linked reads](../../../pkg/endpoint/LINKS.md). An independent
Node 24 client checked **54,746 replies** under load. After each run it
opened a new TLS connection to a fresh process and timed recovery from
two cancelled streams. Linked workers recovered sooner in **32 of 32
paired trials**. CPU per completed lookup increased in both comparisons.

| Listener | Policy | Median recovery ms | Recovery p95 ms | Median CPU µs per lookup |
| --- | --- | ---: | ---: | ---: |
| HTTP/2 | Ordinary | 195.706 | 593.437 | 105.85 |
| HTTP/2 | Linked | 9.980 | 50.705 | 114.04 |
| Shared with channels | Ordinary | 199.828 | 395.894 | 104.96 |
| Shared with channels | Linked | 6.588 | 35.145 | 110.67 |

There are 16 reset trials per row. The nearest-rank p95 is the maximum
at this sample size. Each starts two 200 ms waits on one connection,
observes two active handlers via the inline health route and requires
a third lookup to return 503. Timing runs from closing both streams
with CANCEL to receiving the correct JSON for book 7 on the same
connection. Retries wait 2 ms after each 503. This includes scheduling,
transport and retry time. It measures a cooperative handler with a
cancellable wait. An application can keep a worker busy after a reset
if it ignores cancellation.

A full admission queue can include a job that has yet to start. A
first attempt that waited a fixed 10 ms after saturation saw only one
active job. Requiring both waits to be active exposed a second issue.
Under contention the client itself can miss the entire 200 ms setup
window. Two starts were late in the final run, at 329.7 and 243.7 ms.
Those jobs finished normally and the driver repeated their setup.
The per-row `missed_starts` arrays retain both observations. The driver
does not retry after a timed reset.

## Connected traffic

Each listener ran eight rounds per workload in rotating order. The
lookup workload had two simultaneous clients fetching the same book.
In mixed traffic one repeatedly requested a 20 ms delay and the other
requested book 7. The fast column excludes delay responses. Each entry
is the median of the eight corresponding run statistics.

| Listener | Policy | Lookups/s | Mixed fast replies/s | Mixed fast p95 ms |
| --- | --- | ---: | ---: | ---: |
| HTTP/2 | Ordinary | 637.1 | 385.6 | 8.187 |
| HTTP/2 | Linked | 723.2 | 322.3 | 10.207 |
| Shared with channels | Ordinary | 679.1 | 398.0 | 7.984 |
| Shared with channels | Linked | 700.7 | 401.5 | 8.591 |

The server and client shared CPUs 3 and 4 on a Linux host with a
four-core quota. Existing builds were moved off those CPUs during
measurement. Other work still ran and some builds restarted. Individual
ordinary HTTP/2 runs ranged from 282 to 2,208 lookups/s. The throughput
ordering is too noisy to use for choosing a default. The CPU column
uses process ticks during each lookup run divided by verified replies.
Resolution was 10 ms per process sample. Each timed load lasted at
least 1,400 ms, after 300 ms of warmup. The shared listener supported
channels, with no active socket clients in these measurements.

## Repeat

The measured server used 48dc6de
with `examples/multiplex/main.blood` and `reports.blood` from
fdbe334
to expose the wait count. The comparison driver is from
7309bfa.
The executable SHA-256 appears in the report. In a fresh checkout
with the current driver and a local test environment, select two
available CPUs.

```sh
mkdir -p build
blood pkg fetch --frozen
BLOOD_THREADS=2 blood build multiplex.main --frozen -o build/multiplex
BLOOD_THREADS=2 taskset -c 3,4 node tests/http2/load.mjs build/multiplex 1400 8 300 --linked > build/linked.json
python3 bench/http2_links.py build/linked.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 bench/http2_links.py bench/results/48dc6de/linked.json
```

Use [the transport checks](../../../tests/http2/linked.mjs) to verify
single-stream isolation, HTTP/1.1 disconnects, peer departure and
deadline handling independently of elapsed-time comparisons.

# When a slow request leaves a queue of expired work

Keep a cap of **four** skipped requests or **256 KiB** of receive buffers per
collection, whichever comes first. Once a slot opens, the [keyed
listener](../../../pkg/endpoint/keyed/) can answer a few stale requests
itself. The next one goes to a worker, which always rechecks its age.
This bounds the extra work on the thread that reads unrelated connections.

## What changes at the client

With four skips, 128 expired requests cleared 5.8 to 6.7 ms earlier in the
median paired run than when every request visited a worker. A probe sent at
the start of cleanup took 0.17 to 0.26 ms longer. With 32 skips that cost
reached 5.2 ms on the linked listener. Eight skips also cleared the queue
quickly. The direct comparison of four and eight shows mixed results,
including a slower first probe for four on the linked listener. We chose
the smaller bound to limit uninterrupted work. The data cannot establish
an optimal batch size.

All times are milliseconds. Each row summarizes 24 pairs of fresh
processes. Arrows compare separate medians. Δ is the median of the
within-pair differences (right minus left). “Earlier” counts pairs where
the right side was faster. A few large scheduling delays can move the
separate medians in the opposite direction to the paired result.

| Skip cap | Listener | Drain | Δ | Earlier | Follow-up | Δ | Earlier | First probe Δ | Server CPU |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worker → 32 | serve | 15.004 → 5.922 | -9.036 | 21/24 | 4.070 → 3.542 | +0.657 | 11/24 | +0.059 | 53.868 → 34.188 |
| worker → 32 | linked | 15.305 → 8.729 | -6.810 | 16/24 | 0.624 → 5.628 | +5.209 | 4/24 | -0.763 | 38.982 → 40.676 |
| worker → 8 | serve | 14.261 → 6.859 | -7.232 | 24/24 | 0.525 → 0.756 | +0.253 | 8/24 | +0.805 | 33.516 → 28.764 |
| worker → 8 | linked | 14.322 → 6.987 | -8.037 | 21/24 | 0.502 → 1.521 | +0.540 | 5/24 | +0.839 | 37.890 → 32.406 |
| worker → 4 | serve | 12.472 → 8.232 | -5.771 | 17/24 | 0.660 → 0.855 | +0.168 | 11/24 | +0.010 | 37.081 → 31.582 |
| worker → 4 | linked | 12.834 → 7.770 | -6.728 | 17/24 | 0.637 → 1.323 | +0.263 | 10/24 | +0.363 | 36.188 → 33.178 |
| 32 → 8 | serve | 6.057 → 7.137 | +2.293 | 10/24 | 2.786 → 0.901 | -0.104 | 12/24 | -0.047 | 30.054 → 33.852 |
| 32 → 8 | linked | 5.554 → 8.669 | +4.282 | 6/24 | 2.950 → 2.347 | -0.717 | 14/24 | -0.166 | 31.322 → 36.112 |
| 8 → 4 | serve | 7.470 → 8.246 | -0.807 | 13/24 | 0.859 → 1.683 | -0.011 | 12/24 | -0.088 | 33.114 → 29.206 |
| 8 → 4 | linked | 8.171 → 10.874 | +0.852 | 11/24 | 3.089 → 2.201 | -0.438 | 13/24 | +1.437 | 33.131 → 35.413 |

- **Drain** runs from the first readable slow reply to the last readable
  queued reply, before the client parses bodies. One poll can return
  several sockets together.
- **Follow-up** starts on a preconnected socket as soon as the client sees
  the slow reply. The listener can already have cleared some of the queue
  by then. The raw data records how many replies the client had yet to see.
- **First probe** uses a new connection immediately after submission of the
  queued requests, while the first handler is still running.
- **Server CPU** includes startup, all requests, tracing and shutdown.
  The changes here vary in both directions.

Raw pairs in table order are [worker → 32](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/679fc71/worker-32.json), [worker → 8](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/679fc71/worker-8.json), [worker → 4](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/679fc71/worker-4.json), [32 → 8](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/679fc71/32-8.json), [8 → 4](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/679fc71/8-4.json).

### Earlier trial on two shared CPUs

This trial ran alongside other builds with a 1,200 ms handler and a
600 ms queue budget. Twelve pairs per listener. These results stay
separate because of the different delay and heavy scheduling contention.
An earlier 400 ms attempt failed the setup deadline and yielded no sample.

| Skip cap | Listener | Drain | Δ | Earlier | Follow-up | Δ | Earlier | First probe Δ | Server CPU |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worker → 32 | serve | 276.019 → 9.338 | -260.801 | 12/12 | 4.926 → 5.192 | -0.360 | 6/12 | -15.071 | 67.122 → 36.585 |
| worker → 32 | linked | 114.543 → 18.542 | -83.648 | 10/12 | 3.963 → 13.350 | +7.130 | 5/12 | +21.391 | 42.922 → 46.350 |

Raw pairs for the shared run [worker → 32](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/679fc71/worker-32-shared.json).

## Reproduce

Build each version of the catalog with Blood 0.0.25 in a separate
checkout. The revisions below identify the matching sources in this
repository. For `56b52485+`, start at `56b52485` and apply only the
change from eight to four in `pkg/endpoint/keyed/promotion.blood` from
`2cf2ebd7`. The [cheaper 503 headers](../f7c9da8/) are absent from every
listener binary here. The binary digests identify the actual local builds.

```text
skip    revision  SHA-256
worker  675524fa  a7c871221d0f34b544d27acf202a159a6dae8f96758d6be80fcc1eecf9a9b7ad
32      679fc712  cfa5202a420750e5d1d60f5b5959652b9929ee550fc37667263650e0f1fc79ea
8       56b52485  8f247982393d962447e9028af03fae15f4cba02a3dfa8f07b7ed9bccca598e5a
4       56b52485+  34ae67f9a0dc4300a88bf81d24cb0f69fe2d29e8965b29b4c8e2c670bf3bbdae
```

```sh
blood build catalog.main --frozen -o build/catalog
# Run from the checkout that contains the driver.
BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict taskset -c 2 \
    python3 bench/queued_expiry.py BEFORE AFTER --rounds 24 --delay 600 > pairs.json
```

The [driver](../../queued_expiry.py) alternates order within each pair
on Linux x86-64 (Xeon Platinum 8573C). Client and server shared one logical
CPU. Other builds used other CPUs in the same container and competed for
the host CPU quota. The built-in server and the separately wired listener
both use two workers with one slot for book 42. The first handler for
book 42 waits 600 ms, so its 128 followers pass the 300 ms dispatch limit.
Both probes request book 7. Every trial checks status codes, retry headers,
absence of request IDs on skipped jobs, the four dispatches in order, and
a final health request. The results concern a burst on one busy key.
For ordinary traffic see [the key limit runs](../824ba98/).

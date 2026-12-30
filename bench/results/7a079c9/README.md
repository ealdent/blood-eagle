# Sharing the encoded part of long-poll broadcasts

For 32 waiting readers, the 64 KiB cache cut listener CPU per
heavily escaped text update from **1,448 to 515 µs** in the longer
comparison. Median end-to-end time fell from 3.99 to 2.80 ms and p95
from 9.51 to 6.99 ms. The enabled and disabled CPU ranges were
separate for escaped text at both 8 and 32 readers in both comparisons.

**Keep reuse off by default.** Plain text at 32 readers cost 8.6% more
CPU in the longer runs. The binary results were mixed. V2 binary
showed little median CPU benefit and a higher wall p95. The one-reader
case took the direct path at both settings and still varied by as much
as 21% in median CPU in the longer runs. Treat small differences and
overlapping ranges as inconclusive. Test the application's payload mix,
client timing and output budgets before opting in.

[Wire driver](../../../tests/chat/poll_fanout.py) · [Baseline comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7a079c9/poll-fanout.json) · [Sustained samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7a079c9/sustained.json) · [Release builds and host counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7a079c9/runs.txt) · [Listener configuration](../../../pkg/channels/socket/#reusing-long-poll-broadcast-output)

## What the listener can reuse

[Phoenix 1.8.19](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L94-L155)
calls the serializer once per broadcast for eligible subscribers.
A channel that intercepts the event receives the original message
and decides what to send. A [V2 broadcast](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/serializers/v2_json_serializer.ex#L11-L31)
contains neither a request reference nor an individual join reference.
[Long polling](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/transports/long_poll_server.ex#L144-L157)
adds a second encoding step. Text becomes a JSON string inside the
page. Binary data becomes a base64 object.

Blood Eagle already [shares serialized packets](../../../pkg/channels/intercept.blood)
across ordinary readers. The [poll cache](../../../pkg/channels/socket/poll_cache.blood)
can now reuse the second encoding in one pass over ready clients.
The private token, headers, response budget, authorization and FIFO queue
still belong to one reader. A muted reader skips the event. A tagged
reader gets a private push, which has no shared packet key.

## Measurement

A Python client and the release server shared logical CPU 1 on Linux.
The host exposed five CPUs with a four-CPU quota. A separate HTTP/2
measurement could use CPUs 3 and 4. These are loopback costs including
the client and local scheduling. No Phoenix runtime was benchmarked.

Each operation issues one GET per reader on persistent HTTP connections,
then sends one pre-masked WebSocket frame. The sender waits for its
acknowledgement and broadcast. The driver checks the exact response
from every GET against that reader's fully decoded warm-up body. These
are concurrent readers of one update, with no second update in flight.
The GETs can become ready in different listener passes. One reader
always takes the direct path.

The 32-byte and 1,800-byte plain posts contain ASCII. The escaped post
contains 600 repetitions of a quote, backslash and newline. Binary posts
contain all byte values repeated 64 times, for 16 KiB. Mixed runs start
with an [application-codec](../../../examples/chat/compact.blood)
reader and alternate with V2. There is one WebSocket publisher on V2
in every run. V1, private delivery, muted readers, malformed attachments
and paged responses have separate functional checks.

Each run started a fresh process and warmed up for 12 operations.
The first comparison timed 120 updates per run with and without
reuse, including the previous release where it supported the event.
A second comparison timed 600 updates per run on the new binary to
check the effect of noise. Each comparison alternated the setting
order over four rounds.

The [shared cgroup counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7a079c9/runs.txt) reported one throttled period
out of 452 during the 45-second comparison and 1.721 ms of aggregate
throttled time. That is 0.0038% of the elapsed interval for scale.
The counters cover all jobs and cannot identify which requests, if
any, were delayed. The 140-second repeat recorded zero throttled
periods out of 1,397. Both sets are retained, including outliers.

The CPU figures use Linux `/proc/PID/schedstat` deltas for the main
thread, excluding worker threads. The wall times and throughput include
the Python client. Each cell summarizes four runs by their median.
Parentheses give the range across runs. Arrows compare disabled and
enabled in the same binary.

### 600 updates per run

| Payload | GETs | Off CPU µs | 64 KiB CPU µs | CPU change | Wall p50 µs | Wall p95 µs | Updates/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32-byte text | 1 | 36 (25–40) | 43 (33–67) | +20.6% | 97 → 97 | 489 → 561 | 5,663 → 4,886 |
| 32-byte text | 8 | 143 (129–204) | 144 (130–179) | +1.0% | 642 → 666 | 2,651 → 2,903 | 1,044 → 948 |
| 32-byte text | 32 | 471 (357–506) | 479 (357–587) | +1.7% | 3,131 → 3,177 | 7,577 → 6,963 | 265 → 266 |
| Plain text | 1 | 37 (30–53) | 39 (28–72) | +3.9% | 104 → 104 | 582 → 658 | 5,253 → 5,096 |
| Plain text | 8 | 162 (113–167) | 160 (119–233) | −1.4% | 662 → 740 | 2,958 → 3,422 | 971 → 802 |
| Plain text | 32 | 464 (360–557) | 504 (389–580) | +8.6% | 2,962 → 3,176 | 6,335 → 7,701 | 288 → 258 |
| Escaped text | 1 | 104 (77–109) | 87 (68–105) | −16.4% | 179 → 163 | 1,081 → 680 | 3,066 → 3,960 |
| Escaped text | 8 | 418 (299–456) | 210 (182–292) | −49.7% | 929 → 765 | 3,423 → 3,064 | 720 → 847 |
| Escaped text | 32 | 1,448 (1,127–1,718) | 515 (462–605) | −64.5% | 3,989 → 2,802 | 9,507 → 6,990 | 205 → 300 |
| V2 binary | 1 | 52 (46–73) | 53 (46–76) | +3.1% | 133 → 130 | 419 → 441 | 5,005 → 5,200 |
| V2 binary | 8 | 201 (161–254) | 189 (173–228) | −5.9% | 864 → 827 | 2,261 → 2,752 | 922 → 918 |
| V2 binary | 32 | 615 (558–781) | 604 (519–683) | −1.8% | 3,013 → 2,984 | 6,416 → 8,286 | 285 → 263 |
| Mixed binary | 1 | 72 (61–80) | 69 (46–155) | −5.2% | 146 → 144 | 704 → 569 | 3,919 → 4,378 |
| Mixed binary | 8 | 299 (177–374) | 267 (196–312) | −10.8% | 972 → 882 | 3,746 → 3,384 | 679 → 728 |
| Mixed binary | 32 | 830 (610–848) | 725 (531–841) | −12.6% | 3,856 → 3,566 | 9,371 → 8,144 | 205 → 230 |

### 120 updates per run

The previous release lacks the binary broadcast event. Its text
figures provide context for changes to the default path.

| Payload | GETs | Earlier CPU µs | Off CPU µs | 64 KiB CPU µs | CPU change | Wall p50 µs | Wall p95 µs | Updates/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32-byte text | 1 | 40 | 34 (23–92) | 23 (18–54) | −32.6% | 99 → 100 | 808 → 729 | 4,809 → 5,471 |
| 32-byte text | 8 | 106 | 139 (120–570) | 137 (134–168) | −1.2% | 664 → 654 | 2,224 → 2,652 | 1,122 → 1,020 |
| 32-byte text | 32 | 516 | 388 (361–437) | 487 (418–604) | +25.5% | 2,815 → 3,671 | 6,286 → 7,352 | 290 → 250 |
| Plain text | 1 | 32 | 37 (31–56) | 43 (24–80) | +16.2% | 109 → 124 | 584 → 809 | 4,881 → 4,000 |
| Plain text | 8 | 186 | 138 (111–175) | 145 (133–190) | +5.3% | 772 → 785 | 2,621 → 2,883 | 913 → 876 |
| Plain text | 32 | 611 | 440 (387–600) | 535 (388–616) | +21.6% | 2,942 → 3,557 | 6,561 → 8,371 | 284 → 223 |
| Escaped text | 1 | 103 | 115 (59–127) | 104 (81–189) | −9.7% | 181 → 171 | 907 → 693 | 3,270 → 3,776 |
| Escaped text | 8 | 429 | 369 (301–637) | 237 (148–275) | −35.8% | 858 → 808 | 3,640 → 3,091 | 769 → 847 |
| Escaped text | 32 | 1,247 | 1,422 (1,205–1,590) | 588 (476–618) | −58.6% | 3,977 → 3,108 | 9,887 → 7,212 | 208 → 262 |
| V2 binary | 1 | — | 65 (56–88) | 59 (52–70) | −9.5% | 145 → 133 | 741 → 542 | 4,032 → 4,438 |
| V2 binary | 8 | — | 203 (171–291) | 203 (174–361) | +0.3% | 865 → 785 | 2,551 → 2,659 | 901 → 927 |
| V2 binary | 32 | — | 739 (716–816) | 630 (594–809) | −14.7% | 3,426 → 3,274 | 8,128 → 7,371 | 233 → 257 |
| Mixed binary | 1 | — | 88 (57–148) | 74 (61–80) | −16.4% | 153 → 149 | 1,085 → 778 | 3,619 → 3,678 |
| Mixed binary | 8 | — | 213 (190–256) | 217 (168–238) | +1.9% | 829 → 831 | 2,629 → 2,419 | 930 → 916 |
| Mixed binary | 32 | — | 745 (632–1,011) | 631 (580–770) | −15.3% | 3,495 → 3,455 | 7,377 → 6,863 | 239 → 249 |

## Memory

At 32 readers, these are the combined HTTP body bytes per update and
the space needed for one copy of each eligible fragment. Cache bytes
are calculated from the exact response body sizes after removing the
71-byte envelope for each 32-character token. The small case skips
reuse. Mixed readers have two formats and therefore two distinct keys.

| Payload | Response bytes | Fragment bytes | Private dirty increase off, KiB | Private dirty increase on, KiB |
| --- | ---: | ---: | ---: | ---: |
| 32-byte text | 5,792 | 0 | 0 | 0 |
| Plain text | 62,368 | 1,878 | 12 | 12 |
| Escaped text | 215,968 | 6,678 | 216 | 224 |
| V2 binary | 702,720 | 21,889 | 848 | 874 |
| Mixed binary | 703,312 | 43,815 | 904 | 944 |

Private dirty memory in the 600-update runs is the median change in `/proc/PID/smaps_rollup`
from after joins to after timing. It includes output buffers and
allocator reuse. It can miss transient peaks. The cache holds at most
16 fragments, bounded by encoded bytes, plus index storage. It clears
the data after each listener pass. The [native tests](../../../pkg/channels/socket/poll_cache_tests.blood)
check that the stored vector capacity equals the encoded byte count
and that a hit on each tested 8 KiB binary packet allocates at most
the exact page size plus 512 bytes. The upper bound covers bookkeeping.
Each HTTP response still needs its own writable output.

## Repeat

Run from the checkout containing this report with Blood 0.0.25 and
the pinned dependencies available. The candidate uses the same base
plus the source changes from the local implementation commit. The
commands locate that patch by subject so a cherry-pick also works.

```sh
base=d4dde4b117c8ea23e9ecba3a52adb9aa3ceeb58e
patch=$(git log --format=%H -1 --grep='^Reuse bounded broadcast fragments across long-poll readers in one output pass$')
test -n "$patch"
mkdir -p build/cache-control build/cache-candidate
git archive "$base" | tar -xf - -C build/cache-control
git archive "$base" | tar -xf - -C build/cache-candidate
git diff "$patch^" "$patch" -- 'pkg/channels/socket/*.blood' 'examples/chat/*.blood' |
  git apply --directory=build/cache-candidate
export BLOOD_THREADS=2
(cd build/cache-control && taskset -c 1 blood build chat.main --release -o ../poll-control-bin)
(cd build/cache-candidate && taskset -c 1 blood build chat.main --release -o ../poll-shared-bin)
taskset -c 1 python3 tests/chat/poll_fanout.py build/poll-shared-bin
taskset -c 1 python3 tests/chat/poll_fanout.py build/poll-shared-bin \
  --baseline build/poll-control-bin --samples 120 --rounds 4 --readers 1,8,32 \
  >build/poll-fanout.json
taskset -c 1 python3 tests/chat/poll_fanout.py build/poll-shared-bin \
  --samples 600 --rounds 4 --readers 1,8,32 >build/sustained.json
```

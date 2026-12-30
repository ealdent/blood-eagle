# Publishing on behalf of a channel

A server task that has saved a channel reference can now publish a
public event and skip just that membership. Previously, passing an
excluded peer to the publisher would also skip subscribers on the
same socket. [The new API](../../../pkg/channels/publisher/#broadcast-on-behalf-of-a-channel)
preserves the original socket-wide exclusion and adds an explicit
choice for a current channel.

The owner checks the sender's session and join lifetime before any
publication. A direct member is excluded from direct delivery, and an
origin that follows the destination through a subscription is excluded
before its outgoing policy runs. These checks apply only to local
recipients. The public feed and peer listeners receive the event under
the existing scope rules. The [owner tests](../../../pkg/channels/broadcast_sender_tests.blood)
cover direct and subscribed origins, binary payloads and matching peer
IDs on independent nodes. The [publisher tests](../../../pkg/channels/publisher/sender_tests.blood)
exercise queue credits, stale addresses after rejoin and session revocation.

## Cost per public post

The [driver](../../../tests/cluster/sender_bench.py) opens one or 16
WebSockets following `room:books` through `room:alerts`. The producer
uses a persistent HTTP connection to post a JSON index to the example.
The direct routes have no direct books join. In the saved sender case
the first socket also joins books and the producer uses that address.
Every run must produce exactly one alert for every connection and
nothing else. In particular, the first socket must receive its own
alert without receiving the ordinary books post.

Both the [first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3fe590e/broadcasts.json) and [longer repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3fe590e/repeat.json)
cover all six orders of earlier direct, revised direct and revised
saved-sender requests for each reader count. Each case starts a fresh
process with six warmups and 32 or 256 samples. The driver checks
admission tickets, contents, order and all 11,628 then 80,172
deliveries including warmups. It confirms counters settle and finishes
with a heartbeat on every socket.

Latency pairs show the median and p95 across 192 or 1,536 measurements in
microseconds. Admission runs through receipt of the 202 response and
its ticket. Delivery continues through receipt and validation of the
last alert. CPU columns show the median across runs of scheduling time
per publication for the listener and for the whole server, respectively.

### First run

| Readers | Path | Admission | All alerts | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Earlier direct | 299.54 / 2,489.13 | 332.60 / 2,699.97 | 160.12 | 201.14 |
| 1 | Revised direct | 308.75 / 3,581.34 | 350.24 / 3,612.36 | 262.92 | 285.96 |
| 1 | Saved sender | 266.29 / 3,616.15 | 294.34 / 3,813.72 | 116.52 | 189.44 |
| 16 | Earlier direct | 420.35 / 3,061.47 | 634.36 / 3,715.67 | 417.91 | 469.15 |
| 16 | Revised direct | 395.11 / 3,164.02 | 624.24 / 4,069.28 | 383.05 | 449.74 |
| 16 | Saved sender | 384.49 / 3,454.63 | 599.98 / 4,002.39 | 273.99 | 341.78 |

Linux reported 89 of 183 CPU scheduling ticks as stolen.
The shared cgroup was throttled in 19 periods.
One-reader listener CPU was higher on the revised direct route in all
six paired rounds. The same new binary had lower observed CPU on the
more complex saved-sender route. I repeated the test with eight times
as many requests per process to check whether that result held.

### Longer repeat

| Readers | Path | Admission | All alerts | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Earlier direct | 213.04 / 2,707.14 | 232.67 / 2,855.44 | 147.90 | 200.03 |
| 1 | Revised direct | 224.00 / 2,599.83 | 246.65 / 2,733.11 | 149.65 | 195.55 |
| 1 | Saved sender | 233.57 / 2,821.23 | 254.09 / 2,866.11 | 155.37 | 208.73 |
| 16 | Earlier direct | 348.23 / 3,049.32 | 569.87 / 3,779.70 | 319.08 | 363.85 |
| 16 | Revised direct | 357.21 / 3,410.68 | 575.08 / 4,112.13 | 338.59 | 402.23 |
| 16 | Saved sender | 358.34 / 3,331.63 | 566.51 / 3,804.60 | 310.43 | 372.63 |

Linux reported 564 of 1,207 CPU scheduling ticks as stolen.
The shared cgroup was throttled in 122 periods.

The first run's one-reader change did not repeat consistently.
Comparing the same direct request across releases, the median paired
change in listener CPU was +7.28 µs with one reader and +5.38 µs
with 16. The individual differences ranged from −71.65 to +42.70 µs
and −16.41 to +234.09 µs, respectively.

Using the saved sender instead of the revised direct route changed
median delivery time by +7.44 µs for one reader and −8.57 µs for 16.
The six rounds overlap substantially. At 16 readers, median delivery
took 536–643 µs on the revised direct route and 495–680 µs on the
saved sender route. These measurements confirm exact fan-out under
load, but the host was too noisy to establish a small speed change.

The direct comparison between releases uses the same requests and
memberships. The saved sender comparison includes the extra books join,
an authenticated producer route, reading the saved address, queueing
the extra reference and checking the live membership. It measures that
whole path. It cannot isolate the cost of the skip inside fan-out.

## Reproduction

Build the earlier server at `14ae76cd982df85adf637648a71eed3d822603bc`,
the revised one at `3fe590ec76e3f74d5b87ec339adbf51d5944179d`. Both used Blood 0.0.25,
store vintage `e480e909`. The client and listener shared CPU 1
on a Linux host with four cores of quota.
These serial local runs do not measure peak throughput or peer links.
[The browser checks](../../../tests/chat/publisher_client.mjs)
also use stock Phoenix long polling, same-socket alerts and an
authenticated two-node link.

The hashes identify the measured branch. On a branch with cherry-picked
changes, find the corresponding entries by subject, earlier change first.
Other commits can affect timings and binary hashes.

```sh
git log -1 --format=%H --fixed-strings --grep='Order private server calls behind selected channel work'
git log -1 --format=%H --fixed-strings --grep='Publish for one current channel without excluding sibling subscriptions'
```

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
# Save the earlier binary before changing checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-calls
# In the revised checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-origin
taskset -c 1 python3 tests/cluster/sender_bench.py build/publisher-origin \
  --earlier build/publisher-calls --rounds 6 --samples 32 >build/broadcasts.json
python3 tests/cluster/sender_bench.py --check build/broadcasts.json
taskset -c 1 python3 tests/cluster/sender_bench.py build/publisher-origin \
  --earlier build/publisher-calls --rounds 6 --samples 256 >build/repeat.json
python3 tests/cluster/sender_bench.py --check build/repeat.json
```

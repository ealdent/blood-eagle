# Replacing a waiting PubSub consumer

A consumer can spend up to 30 seconds waiting for the next message.
Unsubscribing it removes the topic but leaves its current read waiting.
`Broker.handoff`, which gives the inbox to a replacement task, must
decline while a reader is active. The new [retire operation](../../../pkg/pubsub/#stopping-one-task)
wakes that receiver and closes just its inbox to new admissions. A
later handoff can reopen the slot. All other tasks continue normally.

The native [task tests](../../../pkg/pubsub/retire_tests.blood) cover a
blocked read, one consumer stopping during ongoing publication, a
callback still using the old message, a loss marker behind a full
mailbox, and a late signal that misses the former read.

## One blocked HTTP worker

The [driver](../../../tests/cluster/retire_profile.py) opens a fresh
listener, two independent server inboxes and one WebSocket. It starts a
300 ms receive on inbox zero from a second HTTP connection, waits for
the server to confirm the read has started, then posts a leave or
retirement. After a leave it confirms the busy handoff response. It
sends a numbered post, receives it on the WebSocket and on inbox one,
waits for the first read to finish, then replaces inbox zero and
confirms it is empty. Every run ends by delivering a new message to both
tasks and the socket. The driver checks each payload, delivery count
and HTTP status, including timeout after leave and closure after
retirement.

[Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/e5da181/readers.json) cover all six orders of earlier leave, revised
leave and retire, with one warmup and five measured replacements per
case. Entries show the median and p95 in milliseconds over 30 trials.
The first column of measurements shows how long the worker request was
already in flight. All other intervals start when the producer asks to
stop the consumer. The columns overlap.

| Method | Already waiting | Stop response | Read finished | Other task and socket | Handoff finished |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier leave | 4.57 / 37.62 | 1.22 / 4.67 | 297.17 / 342.00 | 4.77 / 11.09 | 299.93 / 356.88 |
| Revised leave | 3.87 / 31.47 | 1.36 / 7.11 | 299.49 / 399.99 | 5.18 / 22.62 | 301.10 / 545.80 |
| Retire | 3.35 / 7.77 | 0.72 / 3.25 | 0.59 / 3.24 | 3.21 / 5.96 | 4.14 / 8.18 |

On the revised binary, leaving the topic kept the old read parked
for a median 299.49 ms. Retirement brought that to 0.59 ms. Replacing
the inbox, including the intervening post and both sibling checks,
took 4.14 ms instead of 301.10 ms at the median. Every retirement
completed the whole sequence within 19.12 ms. Even the fastest leave
took 283.24 ms on that binary.

The leave path includes one additional request to verify that a
premature handoff is busy. That and shared host contention make this a
poor comparison for small changes to sibling delivery time. A timeout
does not guarantee a client-visible response at the deadline. Some
leave operations took over 500 ms on this host.

No message is published to wake the old consumer. Earlier accepted
messages and their ordered loss marker can still drain. A producer
must stop the old task from issuing more requests before handing its
inbox to another task. Retirement cannot interrupt a running callback.

The [state model](../../../tests/cluster/retire_states.py) explores one
inbox independently of the timing driver. At the 1,024-message limit
it visits 41,005 states and 86,100 transitions. It checks the order of
bodies and loss markers, space for a terminal wake and the fate of
unclaimed wakes after a timeout. The model collapses nonzero loss counts
to one marker and treats queue operations as atomic. It does not test
runtime scheduling. The [native cases](../../../pkg/pubsub/retire_tests.blood)
exercise actual readers, callbacks and concurrent publications.

## Existing handoffs

The [owner profile](../../../tests/cluster/handoff_profile.py) repeats
the [existing handoff measurement](../../../examples/publisher_chat/handoff_profile.blood)
with ordinary, idle inboxes. [Four alternating rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/e5da181/handoff.json)
contain 256 switches per group. Entries give median and p95 in
microseconds and mean allocated bytes per switch. The last group shares
the body with a surviving task. The raw data also includes the manual
disconnect, drain and subscribe loop.

| Pending | Bytes per body | Previous handoff | Previous bytes | Revised handoff | Revised bytes |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 32 | 0.57 / 0.76 | 0 | 0.58 / 0.76 | 0 |
| 1 | 32 | 0.82 / 1.07 | 264 | 0.82 / 1.07 | 264 |
| 32 | 32 | 2.80 / 5.46 | 4104 | 2.64 / 4.70 | 4104 |
| 1024 | 32 | 71.71 / 1,305.81 | 123008 | 68.97 / 1,039.97 | 123008 |
| 32 | 32768 | 3.20 / 7.84 | 4104 | 3.09 / 6.96 | 4104 |

The measured heap charges match in every group. An empty handoff still
allocated nothing. Discarding a full 1,024-message inbox still required
123,008 bytes of temporary storage. Tail latency remained variable,
including a p95 above one millisecond for that case.

The terminal signal occupies the already reserved loss position only
when the active inbox is empty. New sends cannot fill that inbox after
retirement. If a timeout wins the race, the handoff discards the
remaining signal. The release adds one boolean to the reader's stats.
It keeps the previous number of channel slots.

## Reproduction

Built with Blood 0.0.25, store vintage `e480e909`, on shared x86-64
Linux. Both listener and client used CPU 1 with a shared cgroup quota
of four cores. Linux reported 279 of 2100 CPU ticks as stolen and 123 throttled cgroup periods.
These are local coordination costs under load. The waiting interval is
chosen by the driver. No speedup of ordinary message delivery follows
from the shorter shutdown interval.

Build the earlier binary at `3fe590ec76e3f74d5b87ec339adbf51d5944179d`,
then the revised one at `e5da18199022cc0a2df0df849dc316238ff484b7`. Save the first binary between checkouts.

The hashes identify the measured branch. On a branch with cherry-picked
changes, find the corresponding entries by subject, earlier change first.
Other commits can affect timings and binary hashes.

```sh
git log -1 --format=%H --fixed-strings --grep='Publish for one current channel without excluding sibling subscriptions'
git log -1 --format=%H --fixed-strings --grep='Retire one waiting PubSub reader without closing its siblings'
```

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
# Earlier checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-origin
# Revised checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-retire
taskset -c 1 python3 tests/cluster/retire_profile.py build/publisher-retire \
  --earlier build/publisher-origin --rounds 6 --samples 5 --wait 300 >build/readers.json
taskset -c 1 python3 tests/cluster/handoff_profile.py build/publisher-retire \
  --baseline build/publisher-origin --rounds 4 >build/handoff.json
python3 tests/cluster/retire_states.py
python3 tests/cluster/retire_profile.py --check build/readers.json
python3 tests/cluster/handoff_profile.py --check build/handoff.json
```

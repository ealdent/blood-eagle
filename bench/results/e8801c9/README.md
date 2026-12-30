# One slow lookup while the same reader opens extra tabs

A long-poll device stays connected to a remote owner. Three WebSocket
tabs under the same public name join and leave there. A second listener
watches the room over an authenticated link. Its example directory
returns one public label after a simulated 900 ms delay.

The owner normally discards the first result because another device
joined. With [`follow_public_keys`](../../../pkg/channels/PROFILES.md#keep-a-lookup-while-names-stay-the-same)
it can use the first result. The application must derive its labels only
from public names. Device changes can still queue a later refresh.

| Configuration | First result discarded | Label visible on first completion | Observed wait |
|---|---|---|---:|
| Default | Yes | No | 1,843.72 ms |
| Follow public names | No | Yes | 924.68 ms |

[Raw observations](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/e8801c9/key-churn.json) · [Two-owner test](../../../tests/cluster/profiles.py) ·
[Browser check](../../../tests/chat/profiles_client.mjs)

The test verifies each increase and decrease in device count before
the first lookup returns. It checks the projected state once the owner
has answered the worker's second request. The same owner queue processes
the first result before answering that request. The surviving device keeps its
original reference, and the remote owner never receives the label.

This is a functional comparison. The delay is deliberate. The clock
starts just after the first request is visible in the publisher counters
and stops when the test reads the label over HTTP. Measurements include
polling intervals, the worker's interruptible sleep and scheduling on a
shared Linux host. The release server, peer and clients shared CPU 1.
These samples used the source at `e8801c99`.
There is no network or directory latency estimate here.

For comparison, [Phoenix.Presence.fetch/2](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/presence.ex#L322-L355)
can add fields alongside each public key's device list. Blood Eagle's
background adapter sends those fields separately when a lookup completes.

## Reproduce

Use Blood 0.0.25, Linux, Python 3 and OpenSSL for temporary credentials.
Use an available CPU if CPU 1 is unavailable.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-keys
taskset -c 1 python3 tests/cluster/profiles.py build/publisher-keys --key-churn
```

The [full suite](../../../examples/publisher_chat/#resolve-public-labels-in-the-background)
also opens real Phoenix clients in Chromium while additional tabs keep
joining and leaving. The [native tests](../../../pkg/channels/profile_key_tests.blood)
check stale results, loss of a peer, a replaced public name, an observer
gap and a last device leaving before the same name returns.
The [allocation check](../../../pkg/channels/profile_cost_tests.blood)
compares replay of a single peer edit in rooms of one and 128 names.

## Why a count alone is insufficient

Two people can trade places in one update. Replay checks every joining
name against the room before the change, then compares the counts.
A change without any newly introduced name can only preserve or shrink
the set, so equal counts establish equality. We also checked the rule
against direct set comparison for four names, each with zero to two
initial devices, all possible departures and zero to two arrivals.

```python
from itertools import product

cases = swaps = 0
for old in product(range(3), repeat=4):
    for gone in product(*(range(n + 1) for n in old)):
        for added in product(range(3), repeat=4):
            new = [n - d + a for n, d, a in zip(old, gone, added)]
            before = {i for i, n in enumerate(old) if n}
            after = {i for i, n in enumerate(new) if n}
            known = all(i in before for i, n in enumerate(added) if n)
            equal_count = len(before) == len(after)
            assert (known and equal_count) == (before == after)
            cases += 1
            swaps += int(equal_count and before != after)
assert (cases, swaps) == (104976, 9504)
```

"""Explore possible orders at one task inbox around retirement and handoff.

Model one accepted body as one item. Collapse any nonzero loss count to
one marker, and include a loss even at an empty queue to model a large
body or upstream gap. This checks ordering and terminal wake placement.
The native tests exercise Blood's actual locks, channels and wakeups.
"""

from typing import NamedTuple


class Inbox(NamedTuple):
    closed: bool = False
    retired: bool = False
    read: str = ""
    pending: int = 0
    gap: bool = False
    queue: str = ""  # P for payload, G for a gap and C for the wake signal


def transitions(s, capacity):
    if not s.closed:
        yield s._replace(closed=True)
        if not s.retired:
            if not s.gap and s.pending < capacity:
                yield s._replace(pending=s.pending + 1, queue=s.queue + "P")
            if not s.gap:
                yield s._replace(gap=True, queue=s.queue + "G")
            signal = "C" if s.read and not s.pending and not s.gap else ""
            yield s._replace(retired=True, queue=s.queue + signal)
        if not s.read:
            # Handoff drains the counted backlog. Only a retired inbox
            # can need a final non-blocking receive without tracked data.
            discard = s.pending + int(s.gap)
            if not discard and s.retired and s.queue:
                discard = 1
            assert discard == len(s.queue), s
            yield Inbox()

    if not s.read:
        ended = s.retired and not s.pending and not s.gap
        yield s._replace(read="C" if ended else "waiting")
    elif s.read == "waiting":
        if s.queue:
            yield s._replace(read=s.queue[0], queue=s.queue[1:])
        else:
            yield s._replace(read="C" if s.closed else "timeout")
    elif s.read == "G":
        # A gap is claimed before calling the consumer. A payload stays
        # charged until the consumer returns.
        yield s._replace(read="gap callback", gap=False)
    else:
        yield s._replace(read="", pending=s.pending - int(s.read == "P"))


def explore(capacity):
    reached = set()
    pending = [Inbox()]
    steps = 0
    while pending:
        s = pending.pop()
        if s in reached:
            continue
        reached.add(s)
        assert 0 <= s.pending <= capacity and len(s.queue) <= capacity + 1, s
        assert s.pending == s.queue.count("P") + int(s.read == "P"), s
        assert int(s.gap) == s.queue.count("G") + int(s.read == "G"), s
        if "C" in s.queue:
            assert s.retired and s.queue == "C", s
        else:
            assert s.queue == "P" * s.queue.count("P") + "G" * s.queue.count("G"), s
        if s.retired and s.read == "waiting":
            assert s.queue, s
        for later in transitions(s, capacity):
            steps += 1
            pending.append(later)
    print(f"capacity {capacity} checked {len(reached):,} states and {steps:,} transitions")
    return len(reached), steps


if __name__ == "__main__":
    for limit in (1, 2, 3, 4, 8, 16, 64, 1024):
        states, changes = explore(limit)
        assert states > limit and changes > states

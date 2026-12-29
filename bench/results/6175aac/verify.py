"""Recompute every summary and check order, fixtures and listener outcomes."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import body_limits
import interleave
import receiver


def read(name):
    return json.loads((HERE / f"{name}.json").read_text())


def check_receiver(name, suite, rounds):
    data = read(name)
    builds = data["revisions"]
    assert [r[:8] for r in builds] == ["ec2c20a8", "5e99b0c5", "6175aac2"]
    assert data["cpus"] == [4] and data["compiler"].startswith("blood 0.0.25 ")
    assert data["command"] == receiver.BUILD
    assert data["rounds"] == rounds and data["samples"] == 7 and data["min_ms"] == 10
    assert sha256(suite.driver.read_bytes()).hexdigest() == data["driver_sha256"]
    assert sha256(suite.runner.read_bytes()).hexdigest() == data["runner_sha256"]
    assert set(data["locks"]) == set(data["binaries"]) == set(builds)
    assert len(set(data["locks"].values())) == 1 and len(set(data["binaries"].values())) == 3
    runs = data["runs"]
    assert len(runs) == rounds * 3
    measured = {}
    for i, run in enumerate(runs):
        cycle, position = divmod(i, 3)
        step = 1 if cycle % 6 < 3 else -1
        build = builds[(cycle + step * position) % 3]
        assert run["round"] == cycle and run["revision"] == build
        assert run["cgroup"]["nr_throttled"] == 0
        stats = receiver.verify(run["report"], suite)
        for row in stats.values():
            assert row["samples"] == 7 and row["total_iters"] == 7 * row["iters_per_sample"]
        measured[cycle, build] = stats
    rows = receiver.summarize(builds, runs, suite)
    assert rows == data["summary"]
    print(name, len(runs) * len(suite.names), "cases")
    ns = "median_ns_per_iter"
    for case in suite.names:
        series = [row for row in rows if row["name"] == case]
        assert [row["revision"] for row in series] == builds
        times = [f"{row[ns] / 1000:.2f}" for row in series]
        wins = [sum(measured[i, builds[-1]][case][ns] < measured[i, ref][case][ns]
                    for i in range(rounds)) for ref in builds[:-1]]
        print(case, *times, "wins", *wins,
              *("/".join(f"{row[k]:g}" for row in series) for k in receiver.COSTS[1:]))
    return builds, data["locks"]


def check_listeners(name, concurrent=False):
    data = read(name)
    runs, rounds = data["runs"], data["rounds"]
    assert len(runs) == rounds * 2
    assert data["client_cpus"] == [1] and data["listener_cpu"] == 4
    assert data["cgroup"]["nr_throttled"] == 0 and int(data["threads"]) == 2
    for i, run in enumerate(runs):
        assert run["round"] == i // 2 and run["baseline"] is (i % 4 in (0, 3))
        assert run["samples"] == (9 if concurrent else 36)
    rows = (interleave if concurrent else body_limits).summary(runs)
    assert rows == data["summary"]
    if concurrent:
        assert rounds == 12
        assert sum(r["checks"] for r in rows) == 2 * 12 * 3 * 2 * 9 * 64
        assert sum(r["echoes"] for r in rows) == 2 * 12 * 3 * 33 * 9
        assert sum(r["writes"] for r in rows) == 2 * 12 * 3 * 33 * 9 * 64
        assert sum(r["bytes"] for r in rows) == 2 * 12 * 3 * 33 * 9 * 65536
    else:
        assert rounds == 8
        assert sum(r["count"] for r in rows) == 38_016
        assert all(not r["continued"] for r in runs)
        assert all(r["sent"] == 0 for r in rows if r["operation"] == "refused")

    def key(row):
        return (row["adapter"], row["streams"] if concurrent else row["protocol"] + "/" + row["operation"])

    costs = {(key(row), run["round"], run["baseline"]): row["listener_us"]
             for run in runs for row in run["rows"]}
    print(name, data["before"][:7], data["after"][:7])
    for a in rows:
        if not a["baseline"]:
            continue
        b, = [r for r in rows if not r["baseline"] and key(a) == key(r)]
        wins = sum(costs[key(a), i, False] < costs[key(a), i, True] for i in range(rounds))
        names = ("p50_ms", "p95_ms", "listener_us", "writes_per_s") if concurrent else (
            "median_ms", "p95_ms", "listener_us")
        print(*key(a), *(f"{a[k]:.4f} → {b[k]:.4f}" for k in names), f"CPU {wins}/{rounds}")
    return data["before"], data["after"], runs[0]["sha256"], runs[1]["sha256"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable verification")
    builds, locks = check_receiver("paced", receiver.PACED, 12)
    assert (builds, locks) == check_receiver("bursts", receiver.BURST, 6)
    pair = check_listeners("bodies")
    assert pair == check_listeners("shared", True)
    assert pair[:2] == (builds[0], builds[-1]) and pair[2] != pair[3]

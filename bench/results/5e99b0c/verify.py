"""Verify the saved receiver and listener results without rebuilding Blood."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import body_limits
import interleave
import receiver


def profile(name):
    data = json.loads((HERE / f"{name}.json").read_text())
    builds = data["revisions"]
    assert [b[:8] for b in builds] == [
        "ec2c20a8", "be9908bf", "4685e523", "87d16554", "5e99b0c5"]
    assert data["cpus"] == [4] and data["compiler"].startswith("blood 0.0.25 ")
    assert data["command"] == receiver.BUILD
    assert data["rounds"] == 10 and data["samples"] == 7 and data["min_ms"] == 10
    assert sha256(receiver.DRIVER.read_bytes()).hexdigest() == data["driver_sha256"]
    assert sha256(receiver.RUNNER.read_bytes()).hexdigest() == data["runner_sha256"]
    assert set(data["locks"]) == set(data["binaries"]) == set(builds)
    assert len(set(data["locks"].values())) == 1 and len(set(data["binaries"].values())) == 5
    runs = data["runs"]
    assert len(runs) == 50
    throttled = sum(run["cgroup"]["nr_throttled"] for run in runs)
    if name == "receiver":
        assert throttled == 0
    measured = {}
    for i, run in enumerate(runs):
        cycle, position = divmod(i, len(builds))
        step = 1 if cycle < 5 else -1
        build = builds[(cycle + step * position) % len(builds)]
        assert run["round"] == cycle and run["revision"] == build
        stats = receiver.verify(run["report"])
        for row in stats.values():
            assert row["samples"] == 7 and row["total_iters"] == 7 * row["iters_per_sample"]
        measured[cycle, build] = stats
    rows = receiver.summarize(builds, runs)
    assert rows == data["summary"]
    print(name, "throttled periods", throttled)
    before, after = builds[0], builds[-1]
    ns = "median_ns_per_iter"
    for case in receiver.NAMES:
        series = [row for row in rows if row["name"] == case]
        assert [row["revision"] for row in series] == builds
        speed = " ".join(f"{row[ns] / 1000:.2f}" for row in series)
        wins = sum(measured[i, after][case][ns] < measured[i, before][case][ns] for i in range(10))
        first, last = series[0], series[-1]
        print(case, speed, f"wins {wins}/10",
              *(f"{first[k]:g} → {last[k]:g}" for k in receiver.COSTS[1:]))
    return before, after, data["binaries"], data["locks"]


def pair(name, concurrent=False):
    report = json.loads((HERE / f"{name}.json").read_text())
    runs = report["runs"]
    rounds = report["rounds"]
    assert len(runs) == rounds * 2
    assert report["client_cpus"] == [1] and report["listener_cpu"] == 4
    assert report["cgroup"]["nr_throttled"] == 0
    assert int(report["threads"]) == 2
    for i, run in enumerate(runs):
        assert run["round"] == i // 2 and run["baseline"] is (i % 4 in (0, 3))
    rows = (interleave if concurrent else body_limits).summary(runs)
    assert rows == report["summary"]
    if concurrent:
        assert rounds == 8
        assert sum(r["checks"] for r in rows) == 36_864
        assert sum(r["echoes"] for r in rows) == 9_504
        assert sum(r["writes"] for r in rows) == 608_256
        assert sum(r["bytes"] for r in rows) == 622_854_144
    else:
        assert rounds == 6
        assert sum(r["count"] for r in rows) == 19_008
        assert all(not r["continued"] for r in runs)
        assert all(r["sent"] == 0 for r in rows if r["operation"] == "refused")

    def key(row):
        return (row["adapter"], row["streams"] if concurrent else row["protocol"] + "/" + row["operation"])

    costs = {(key(row), run["round"], run["baseline"]): row["listener_us"]
             for run in runs for row in run["rows"]}
    print(name, report["before"][:7], report["after"][:7], "throttled", report["cgroup"]["nr_throttled"])
    for a in rows:
        if not a["baseline"]:
            continue
        b, = [r for r in rows if not r["baseline"] and key(a) == key(r)]
        wins = sum(costs[key(a), i, False] < costs[key(a), i, True] for i in range(rounds))
        names = ("p50_ms", "p95_ms", "listener_us", "writes_per_s") if concurrent else (
            "median_ms", "p95_ms", "listener_us")
        print(*key(a), *(f"{a[k]:.4f} → {b[k]:.4f}" for k in names), f"CPU {wins}/{rounds}")
    return report["before"], report["after"], runs[0]["sha256"], runs[1]["sha256"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable verification")
    first = profile("shared")
    assert first == profile("receiver")
    listeners = pair("contiguous")
    assert listeners == pair("interleaved", True)
    assert listeners[:2] == first[:2] and listeners[2] != listeners[3]

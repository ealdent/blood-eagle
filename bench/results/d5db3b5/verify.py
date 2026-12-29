"""Check the saved workloads and print the matched receiver measurements."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import body_limits
import interleave


def pair(name, concurrent=False):
    report = json.loads((HERE / f"{name}.json").read_text())
    runs = report["runs"]
    rounds = report["rounds"]
    assert len(runs) == rounds * 2
    assert report["client_cpus"] == [3] and report["listener_cpu"] == 4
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
    pair("contiguous")
    identity = pair("in-place")
    for name in ("interleaved", "shared"):
        assert pair(name, True) == identity

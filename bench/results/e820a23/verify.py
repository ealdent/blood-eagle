"""Recompute HTTP/2 interleaving measurements, including paired CPU comparisons."""

from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import interleave_series as series

BUILDS = {
    "ec2c20a87d78fce54ee53569e0bdda290c45925a":
        "b0e05e587288f1803707b215033faeac4398873c4daadbab5661d572a35b9836",
    "6175aac2aaa7fa72bfd3f9b2c3fb65db27063e5d":
        "c3f0bae44b2702c404aa6600d41ab19693527f83a3bf1edf3969275dded9d109",
    "fb9c4032fa5ea1c7cdfde8c106222af9afd2bfc3":
        "af2fffa747f73b0dd704c13df148a3868259c91af34d9546c5530ee6255ff3e4",
    "1d025d50d9cf7e0e9d8f245f375267c1de8222a1":
        "7213dc2f62d1689f49c53ce6507b328c4bbb35ddcbb0e24453805632534362bd",
    "e820a2399b9365e244c942d03b0099b18f8c7ca4":
        "7f7d421d7a59a6d549eb03990fe3672c994c0a69b2a36aa1c21c2272c9c276c2"
}
CLIENT = "db6c672539b4e5cfb722e35221b84a173e056dc1597aa5ada023bef27ba73f99"


def check(name, throttled):
    data = json.loads((HERE / f"{name}.json").read_text())
    assert data["client_sha256"] == CLIENT == sha256((HERE / "interleave.mjs.txt").read_bytes()).hexdigest()
    assert data["binaries"] == BUILDS and data["build_order"] == list(BUILDS)
    assert data["compiler"] == "blood 0.0.25 (store vintage #e480e909)"
    assert set(data["locks"]) == set(BUILDS) and len(set(data["locks"].values())) == 1
    assert data["cycles"] == 1 and data["batches"] == 12
    assert data["client_cpus"] == [3] and data["listener_cpu"] == 4 and data["threads"] == "2"
    rows = series.summary(data)
    assert rows == data["summary"]
    runs = data["runs"]
    assert len(runs) == 50 and runs[0]["node"] == "v24.22.3"
    assert sum(r["checks"] for r in rows) == 50 * 12 * 64 * 2 * 3
    assert sum(r["echoes"] for r in rows) == 50 * 12 * 33 * 3
    assert sum(r["writes"] for r in rows) == 50 * 12 * 33 * 3 * 64
    assert sum(r["bytes"] for r in rows) == 50 * 12 * 33 * 3 * 65536
    limits = [(r["round"], r["build"][:8], r["cgroup"]["nr_throttled"], r["cgroup"]["throttled_usec"])
              for r in runs if r["cgroup"]["nr_throttled"] or r["cgroup"]["throttled_usec"]]
    assert limits == throttled
    print(name, "throttled", limits, "periods", sum(r["cgroup"]["nr_periods"] for r in runs))
    builds = data["build_order"]
    for size in (1, 32):
        for adapter in ("h2c", "negotiate", "channels"):
            def matches(row):
                return row["streams"] == size and row["adapter"] == adapter

            group = [row for row in rows if matches(row)]
            assert [row["build"] for row in group] == builds
            cpu = {(r["round"], r["build"]): row["listener_us"]
                   for r in runs for row in r["rows"] if matches(row)}
            wins = [sum(cpu[i, builds[-1]] < cpu[i, b] for i in range(10)) for b in builds[:-1]]
            print(size, adapter, *("/".join(f"{r[k]:.3f}" for r in group)
                                  for k in ("listener_us", "p50_ms", "p95_ms")),
                  "/".join(str(round(r["writes_per_s"])) for r in group), "lower CPU", *wins)
    return data["locks"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable verification")
    locks = check("balanced", [(1, "ec2c20a8", 1, 1721)])
    assert locks == check("controlled", [])

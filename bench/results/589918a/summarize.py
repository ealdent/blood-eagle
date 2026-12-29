"""Report medians over complete listener runs, pairing by repeat number."""
from collections import defaultdict
from pathlib import Path
import json
from statistics import median
import sys


def summarize(path):
    with Path(path).open() as stream:
        print(path, json.loads(next(stream)))
        samples = [json.loads(line) for line in stream]
    runs = defaultdict(dict)
    replies = 0
    for row in samples:
        label, rep = row["label"], row["repeat"]
        assert rep not in runs[label]
        runs[label][rep] = row
        replies += sum(r["count"] for r in row["requests"].values())
    expected = runs["before"].keys()
    assert expected and all(rows.keys() == expected for rows in runs.values())
    print(f"{replies:,} measured replies, {len(expected)} rounds")
    for label in ("before", "default", "zstd", "deflate", "all"):
        rows = list(runs[label].values())
        example = rows[0]
        assert all(r["stored_bytes"] == example["stored_bytes"] for r in rows)
        assert all(r["decoded_bytes"] == runs["before"][0]["decoded_bytes"] for r in rows)
        build_ms = [round(median(r[k]["cpu_ms"] for r in rows), 2) for k in ("cold", "repeat_build")]
        print(f"{label}: build CPU ms {build_ms}, total on disk {example['stored_bytes']:,} bytes")
        for coding, series in example["requests"].items():
            group = [r["requests"][coding] for r in rows]
            assert all(g["bytes"] == series["bytes"] for g in group)
            costs = [round(median(r[k] for r in group), 2) for k in ("median_us", "p95_us", "cpu_us")]
            print(f"  {coding}: {series['bytes']:,} bytes, median / p95 / CPU in µs {costs}")
    for coding in ("identity", "gzip"):
        delta = [runs["default"][rep]["requests"][coding]["cpu_us"]
                 - runs["before"][rep]["requests"][coding]["cpu_us"] for rep in expected]
        print(f"{coding}: median paired CPU change {median(delta):+.2f} µs, "
              f"lower in {sum(x < 0 for x in delta)}/{len(delta)} pairs")


if __name__ == "__main__":
    for source in sys.argv[1:] or [Path(__file__).with_name("repeat.jsonl")]:
        summarize(source)

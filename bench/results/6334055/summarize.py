"""Summarize the recorded upload and socket samples without re-running a server."""
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

root = Path(__file__).resolve().parent


def rows(prefix):
    paths = sorted(root.glob(prefix + "-*.json"))
    if not paths:
        raise SystemExit(f"Missing {prefix} samples. Run python3 bench/raw.py fetch from the repository root.")
    for path in paths:
        yield from json.loads(path.read_text())


def typical(group, *fields):
    values = []
    for row in group:
        for field in fields:
            row = row[field]
        values.append(row)
    return median(values)


groups = defaultdict(list)
pings = uploads = paused = 0
for row in rows("input"):
    groups[row["file_bytes"], row.get("chunked"), row["mode"], row["read"]].append(row)
    if "upload" in row:
        uploads += row["upload"]["count"]
        pings += row["health"]["count"]
    else:
        paused += 1

print("timed uploads, paused uploads, concurrent health replies", uploads, paused, pings)
for k, v in sorted(groups.items()):
    if k[1] is None:
        print(k, "median held delta KiB", typical(v, "rss_increase_kib"),
              "staged", typical(v, "written_before_boundary"))
    else:
        print(k, "MiB/s, server CPU us, upload median/p95 us, health p95 us, HWM KiB",
              *[round(n, 2) for n in [typical(v, "mib_per_second"),
                  typical(v, "server_cpu_us_per_upload"), typical(v, "upload", "median_us"),
                  typical(v, "upload", "p95_us"), typical(v, "health", "p95_us"),
                  typical(v, "end_kib", "VmHWM")]])

for name in ("mount-chat", "metadata-chat"):
    groups.clear()
    count = 0
    for row in rows(name):
        groups[row["scenario"], row["mounts"], row.get("target", "")].append(row)
        count += row["count"]
    print(name, "timed operations", count)
    for k, v in sorted(groups.items()):
        print(k, "median/p95 us and listener CPU us", *[round(typical(v, key), 2)
              for key in ("median_us", "p95_us", "server_main_thread_us")])

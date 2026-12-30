"""Validate the paired PostgreSQL samples and regenerate the tables and CSV."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import sys

from paired import QUERIES, RATIOS, SERVERS, check_sql, ensure, run

NAMES = {"read": "Read", "bump": "Update", "mixed80": "80/20 hot",
         "mixed50": "50/50 hot", "spread": "50/50 separate"}


def validate(meta, rows, check_source=False):
    settings = meta["postgres"]["settings"]
    ensure(settings["default_transaction_isolation"] == "read committed", "isolation")
    assigned = sum(meta["cpus"].values(), [])
    ensure(len(set(assigned)) == len(assigned), "overlapping CPU assignments")
    ensure(meta["rounds"] > 0 and meta["matrix"], "empty matrix")
    for key in ("fsync", "synchronous_commit", "full_page_writes"):
        ensure(settings[key] == "on", key)
    for app in SERVERS:
        names = [name for name, sql in meta["prepared"][app]]
        ensure(len(set(names)) == 2 and all(n and n != "<unnamed>" for n in names),
               "expected two named statements")
        ensure([sql for name, sql in meta["prepared"][app]] == list(QUERIES.values()),
               "different SQL statements")
    expected = {}
    for r in range(1, meta["rounds"]+1):
        for i, cell in enumerate(meta["matrix"]):
            expected[(r, *cell)] = list(SERVERS)[::1 if (i+r-1)%2 == 0 else -1]
    ensure(len(rows) == len(expected)*2, "incomplete or duplicate runs")
    for a, b in zip(rows[::2], rows[1::2]):
        fields = ["round", "case", "pool", "clients", "requests", "warmup"]
        key = tuple(a[k] for k in fields)
        ensure(tuple(b[k] for k in fields) == key, f"unpaired {key}")
        ensure(expected.pop(key, None) == [a["server"], b["server"]], f"order {key}")
        ensure(a["sent"] == b["sent"], "different HTTP request sizes")
    for row in rows:
        check_sql(row)
        n = row["clients"] * (row["warmup"] + row["requests"])
        ensure(row["committed"] == n * RATIOS[row["case"]] // 10, "database versions")
        ensure(len(set(row["backends"])) == len(row["backends"]) == row["pool"], "pool size")
        ensure(all(row[phase]["rss_kib"] > 0 for phase in ("base", "warm", "end")), "missing memory")
        ensure(min(row[k] for k in ("server_cpu_ns", "driver_cpu_ns", "pg_cpu_ns",
                                    "elapsed_ns", "sent", "received")) > 0, "empty sample")
        for group in ("all", "read", "bump"):
            if group in row:
                v = row[group]
                ensure(0 < v["p50_ns"] <= v["p95_ns"] <= v["p99_ns"] <= v["max_ns"]
                       <= row["elapsed_ns"], "invalid latency")
    if check_source:
        check_files(meta)


def check_files(meta):
    for file, digest in meta["sha256"].items():
        if not file.startswith("build/") and "/_build/" not in file:
            ensure(hashlib.sha256((run.ROOT / file).read_bytes()).hexdigest() == digest,
                   f"source changed: {file}")


def metrics(row, meta, group="all"):
    t = row[group]
    ns = row["elapsed_ns"]
    n = t["count"]
    result = dict(ops_s=n*1e9/ns, p50_ms=t["p50_ns"]/1e6,
                  p95_ms=t["p95_ns"]/1e6, p99_ms=t["p99_ns"]/1e6)
    if group == "all":
        result.update(app_us=row["server_cpu_ns"]/1000/n, pg_us=row["pg_cpu_ns"]/1000/n,
                      driver_us=row["driver_cpu_ns"]/1000/n, rss_MiB=row["end"]["rss_kib"]/1024,
                      peak_MiB=row["end"]["hwm_kib"]/1024,
                      up_B=row["sent"]/n, down_B=row["received"]/n,
                      wal_B=sum(stmt["wal_bytes"] for stmt in row["sql"].values())/n)
        for side in meta["cpus"]:
            result[side+"_steal_pct"] = row[side+"_steal_ticks"]*1e11/(
                ns * meta["hz"] * len(meta["cpus"][side]))
    else:
        result["sql_us"] = row["sql"][group]["exec_ms"]*1000/n
    return result


def paired(meta, rows):
    for case, pool, clients, requests, warmup in meta["matrix"]:
        cell = [r for r in rows if (r["case"], r["pool"], r["clients"]) == (case, pool, clients)]
        groups = ["all"] + [k for k in ("read", "bump") if k in cell[0]]
        for group in groups:
            pair = []
            for name in SERVERS:
                samples = sorted((r for r in cell if r["server"] == name), key=lambda r: r["round"])
                data = [metrics(row, meta, group) for row in samples]
                pair.append(dict(case=case, clients=clients, pool=pool, server=name, group=group,
                                 checked=sum(r[group]["count"] for r in samples),
                                 **{k: median(d[k] for d in data) for k in data[0]}, runs=data))
            yield pair


def write_csv(pairs):
    fields = list(dict.fromkeys(k for pair in pairs for row in pair for k in row if k != "runs"))
    writer = csv.DictWriter(sys.stdout, fields, lineterminator="\n")
    writer.writeheader()
    for pair in pairs:
        for row in pair:
            writer.writerow({k: round(v, 6) if isinstance(v, float) else v
                             for k, v in row.items() if k != "runs"})


def ratios(a, b, key):
    return [x[key]/y[key] for x, y in zip(a["runs"], b["runs"])]


def title(a):
    return f"{NAMES[a['case']]} | {a['clients']} | {a['pool']}"


def table(*columns):
    print("\n| Mix | Clients | Pool | " + " | ".join(columns) + " |")
    print("| --- |" + " ---: |" * (len(columns)+2))


def report(meta, rows, pairs):
    all_ops = [(a, b) for a, b in pairs if a["group"] == "all"]
    r = meta["rounds"]
    repeat = "primary_sha256" in meta
    print("# PostgreSQL " + ("longer 64-client repeat" if repeat else "measurements") + "\n")
    stem = "repeat" if repeat else "summary"
    raw = "repeat" if repeat else "samples"
    print("[Report](../README.md) · [Reproduction](../../../compare/postgres/README.md) · "
          f"[Medians CSV]({stem}.csv) · [Raw samples]({raw}.jsonl)\n")
    reads, writes = [sum(row.get(k, {}).get("count", 0) for row in rows) for k in ("read", "bump")]
    print(f"{len(rows)} runs, {reads:,} reads and {writes:,} updates, excluding "
          f"{sum(row['warm_count'] for row in rows):,} warm-up requests. "
          f"Both apps completed the same request counts. Each reported value is the median "
          f"of {r} samples per app unless marked otherwise. E means Blood Eagle and P means Phoenix. "
          "In every column with two numbers, Blood Eagle comes first.\n")
    print("Mixes give the percentage of reads followed by updates. Reads, updates and hot mixes "
          "target book 42. Separate gives each client its own book. Pool is the number of "
          "PostgreSQL connections per app. Clients are concurrent HTTP connections.\n")
    print("## Throughput\n")
    print("The ratio is the median of within-round rate ratios, which can differ from dividing "
          "the two rate columns. Below 1× favors Phoenix. The range covers all pairs. "
          "A Phoenix lead counts one round with strictly higher throughput.")
    table("Ops per app, total", "E/s", "P/s", "E / P", "Range", "Phoenix leads")
    for a, b in all_ops:
        rates = ratios(a, b, "ops_s")
        print(f"| {title(a)} | {a['checked']:,} | {a['ops_s']:,.0f} | {b['ops_s']:,.0f} | "
              f"{median(rates):.2f}× | {min(rates):.2f}–{max(rates):.2f}× | "
              f"{sum(x < 1 for x in rates)}/{r} |")

    def dual(a, b, key, digits=3):
        return f"{a[key]:,.{digits}f} / {b[key]:,.{digits}f}"

    print("\n## End-to-end latency\n")
    print("Milliseconds from send through response validation. Each percentile is a nearest "
          "rank within a run. Lead counts use unrounded p95 and p99 times.")
    table("E / P p50", "E / P p95", "E / P p99", "Phoenix lower p95", "Phoenix lower p99")
    for a, b in all_ops:
        print(f"| {title(a)} | {dual(a,b,'p50_ms')} | {dual(a,b,'p95_ms')} | "
              f"{dual(a,b,'p99_ms')} | {sum(x>1 for x in ratios(a,b,'p95_ms'))}/{r} | "
              f"{sum(x>1 for x in ratios(a,b,'p99_ms'))}/{r} |")

    print("\n## Reads and updates separately\n")
    print("Request latencies in ms. PostgreSQL execution time is the mean per statement in each "
          "run, then the median across runs, in µs. It includes time waiting for row locks. "
          "It excludes application queuing, network transit and the implicit commit after the statement. "
          "Concurrent statements can overlap. Use the end-to-end time for a user-facing comparison.")
    table("Operation", "E / P p50", "E / P p95", "E / P p99", "Phoenix lower p95", "E / P SQL µs")
    for a, b in pairs:
        if a["group"] != "all":
            print(f"| {title(a)} | {NAMES[a['group']]} | {dual(a,b,'p50_ms')} | "
                  f"{dual(a,b,'p95_ms')} | {dual(a,b,'p99_ms')} | "
                  f"{sum(x>1 for x in ratios(a,b,'p95_ms'))}/{r} | {dual(a,b,'sql_us',1)} |")

    print("\n## Resource cost\n")
    print("CPU is process time in µs per completed request, separately for app, PostgreSQL "
          "sessions and client. PostgreSQL background work is excluded. Memory is app-only "
          "resident set size (RSS) in MiB with HTTP connections open. Peak is the process "
          "high-water mark including startup.")
    table("E / P app CPU", "E / P DB CPU", "E / P client CPU", "E / P RSS", "E / P peak")
    for a, b in all_ops:
        print(f"| {title(a)} | " + " | ".join(dual(a,b,k,1) for k in
              ("app_us", "pg_us", "driver_us", "rss_MiB", "peak_MiB")) + " |")

    print("\n## Traffic and logging\n")
    print("Bytes per request. The HTTP columns count the client’s TCP payload including headers. "
          "The separate write-ahead log (WAL) column counts records attributed to the two SQL "
          "statements, excluding commit records. It measures neither network bytes nor physical disk I/O.")
    table("HTTP request, both", "E / P HTTP response", "E / P statement WAL")
    for a, b in all_ops:
        print(f"| {title(a)} | {a['up_B']:.1f} | {dual(a,b,'down_B',1)} | {dual(a,b,'wal_B',1)} |")

    print("\n## Sensitivity to host scheduling\n")
    print("CPU steal is time the virtual CPUs were unavailable to the guest, expressed as "
          "a percentage of elapsed time across each assigned set. Short samples make these "
          "tick counters coarse. The sensitivity check keeps a round only when all three sets "
          "lost at most 10% in both runs. No rounds are dropped from the main figures. "
          "The final column shows the median paired rate ratio for the retained subset.")
    table("E / P app steal %", "E / P DB steal %", "E / P driver steal %", "Retained", "E / P subset")
    for a, b in all_ops:
        keys = [side+"_steal_pct" for side in ("server","db","driver")]
        kept = [x["ops_s"]/y["ops_s"] for x,y in zip(a["runs"],b["runs"])
                if max(d[k] for d in (x,y) for k in keys) <= 10]
        ratio = f"{median(kept):.2f}×" if kept else "—"
        print(f"| {title(a)} | " + " | ".join(dual(a,b,k,1) for k in keys)
              + f" | {len(kept)}/{r} | {ratio} |")


def traffic_csv(meta, rows, check_source):
    ensure(meta.get("purpose") == "untimed relay byte counts", "expected traffic.py output")
    ensure(len(rows) == 2*meta["rounds"]*len(meta["matrix"]), "incomplete traffic sample")
    if check_source:
        check_files(meta)
    fields = ["http_up", "http_down", "db_up", "db_down"]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["case", "pool", "clients", "server", "checked"] +
                    [k + "_B" for k in fields] + ["total_B"])
    for case, pool, clients, requests, warm in meta["matrix"]:
        n = clients * requests
        updates = n * RATIOS[case] // 10
        sent = set()
        for server in SERVERS:
            batch = [x for x in rows if x["case"] == case and x["server"] == server]
            ensure([x["round"] for x in batch] == list(range(1,meta["rounds"]+1)), "missing round")
            for x in batch:
                ensure((x["pool"], x["clients"], x["operations"], x["warmup"]) ==
                       (pool, clients, n, clients*warm), "traffic fixture changed")
                ensure(x["calls"].get("read", 0) == n-updates and
                       x["calls"].get("bump", 0) == updates, "SQL call mismatch")
                ensure(min(x[f] for f in fields) > 0, "missing byte counters")
                sent.add(x["http_up"])
            size = n*len(batch)
            values = [sum(x[k] for x in batch)/size for k in fields]
            writer.writerow([case, pool, clients, server, size] +
                            [round(v, 6) for v in values + [sum(values)]])
        ensure(len(sent) == 1, "different HTTP requests")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    parser.add_argument("--check-source", action="store_true")
    parser.add_argument("--csv", action="store_true")
    args = parser.parse_args()
    with args.samples.open() as f:
        meta, *rows = map(json.loads, f)
    if "purpose" in meta:
        if not args.csv:
            parser.error("use --csv for traffic samples")
        return traffic_csv(meta, rows, args.check_source)
    validate(meta, rows, args.check_source)
    pairs = list(paired(meta, rows))
    if args.csv:
        write_csv(pairs)
    else:
        report(meta, rows, pairs)


if __name__ == "__main__":
    main()

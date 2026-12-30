"""Check a complete paired run and write Markdown tables or a CSV of medians."""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import sys

NAMES = {
    "health": "Health", "lookup": "JSON lookup", "missing": "400 / 404",
    "html": "HTML list", "quote": "JSON quote", "echo": "64 KiB echo",
    "read": "SQL read", "bump": "SQL update", "wait": "5 ms wait",
    "isolation": "Mixed", "paced": "Paced JSON", "heartbeat": "Heartbeat",
    "fanout": "Broadcast", "idle": "Idle room",
}
SERVERS = {"eagle": "Blood Eagle", "phoenix": "Phoenix"}


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def validate(meta, runs):
    # A truncated run, an accidental duplicate or a change in order is not a pair.
    expected = {}
    for r in range(1, meta["rounds"] + 1):
        for i, (case, clients) in enumerate(meta["matrix"]):
            order = list(SERVERS)
            if (i + r - 1) % 2:
                order.reverse()
            expected[r, case, clients] = order
    require(len(runs) == 2 * len(expected), "incomplete sample matrix")
    for a, b in zip(runs[::2], runs[1::2]):
        key = (a["round"], a["case"], a["clients"])
        require(key == (b["round"], b["case"], b["clients"]), f"unpaired {key}")
        require(expected.pop(key) == [a["server"], b["server"]], f"order changed for {key}")
    for row in runs:
        case, clients = row["case"], row["clients"]
        for phase in ["base", "warm", "end"]:
            require(row[phase]["rss_kib"] > 0, "missing memory")
        if case == "idle":
            require(row["closed"]["rss_kib"] > 0 and row["setup_received"] > 0, "idle room")
            continue
        count = row["all"]["count"]
        require(row["warm_count"] > 0 and row["server_cpu_ns"] > 0 and
                row["driver_cpu_ns"] > 0 and row["received"] > 0, "empty sample")
        for field in ("all", "health", "wait", "scheduled"):
            if field in row:
                values = row[field]
                require(values["count"] > 0 and 0 < values["p50_ns"] <= values["p95_ns"]
                        <= values["p99_ns"] <= values["max_ns"] <= row["elapsed_ns"],
                        f"bad distribution in {case}/{field}")
        if case == "paced":
            require(count == row["scheduled"]["count"] == math.ceil(meta["duration_ms"]/2)*clients,
                    "schedule did not complete")
        else:
            require(row["elapsed_ns"] >= meta["duration_ms"] * 1e6, "short run")
        if case == "isolation":
            require(count == row["health"]["count"] + row["wait"]["count"], "mixed count")
        if case in ("heartbeat", "fanout"):
            sent, received = (50, 73) if case == "heartbeat" else (74, 75 + 63 * clients)
            require((row["sent"], row["received"]) == (sent*count, received*count),
                    "WebSocket framing changed")
        if case == "echo":
            require(row["received"] > count * 65536 and row["sent"] > count * 65536,
                    "incomplete payloads")


def metrics(row, meta, group="all"):
    values = row[group]
    ns, count = row["elapsed_ns"], values["count"]
    out = dict(ops_s=1e9 * count / ns, p50_ms=values["p50_ns"]/1e6,
               p95_ms=values["p95_ns"]/1e6, p99_ms=values["p99_ns"]/1e6)
    if group == "all":
        out.update(cpu_us=row["server_cpu_ns"]/count/1000,
                   server_cores=row["server_cpu_ns"]/ns, driver_cores=row["driver_cpu_ns"]/ns,
                   up_B=row["sent"]/count, down_B=row["received"]/count,
                   rss_MiB=row["end"]["rss_kib"]/1024,
                   high_MiB=row["end"]["hwm_kib"]/1024)
        for side in ("server", "driver"):
            out[side + "_steal_pct"] = row[side + "_steal_ticks"] * 1e11 / (
                meta["hz"] * ns * len(meta["cpus"][side]))
    return out


def summarize(meta, runs):
    buckets = defaultdict(list)
    for row in runs:
        if row["case"] != "idle":
            for group in ("all", "health", "wait", "scheduled"):
                if group in row:
                    buckets[row["case"], row["clients"], group, row["server"]].append(row)
    for case, clients in meta["matrix"]:
        for group in ("all", "health", "wait", "scheduled"):
            if (case, clients, group, "eagle") not in buckets:
                continue
            pair = {}
            for server in SERVERS:
                rows = sorted(buckets[case, clients, group, server], key=lambda r: r["round"])
                data = [metrics(row, meta, group) for row in rows]
                rates = [d["ops_s"] for d in data]
                pair[server] = dict(case=case, clients=clients, group=group, server=server,
                                    checked=sum(row[group]["count"] for row in rows),
                                    **{k: median(d[k] for d in data) for k in data[0]},
                                    min_ops_s=min(rates), max_ops_s=max(rates), rates=rates)
            yield pair["eagle"], pair["phoenix"]


def write_csv(pairs):
    fields = [field for field in pairs[0][0] if field != "rates"]
    writer = csv.DictWriter(sys.stdout, fields, lineterminator="\n")
    writer.writeheader()
    for pair in pairs:
        for record in pair:
            writer.writerow({k: round(v, 5) if isinstance(v, float) else v
                             for k, v in record.items() if k in fields})


def label(record):
    suffix = {"all": "", "health": " · health", "wait": " · wait", "scheduled": " · from due time"}
    return f"{NAMES[record['case']]} ({record['clients']})" + suffix[record["group"]]


def heading(title, text, fields):
    print(f"\n## {title}\n\n{text}\n")
    print("| " + " | ".join(fields) + " |")
    print("| --- |" + " ---: |" * (len(fields)-1))


def sensitivity(meta, timed):
    heading("Sensitivity to host scheduling",
            "Secondary check only. Keep a pair when both the server and driver CPU sets "
            "lost at most 10% of their respective wall-clock budgets to steal time in both "
            "runs. Ratios are paired Blood Eagle / Phoenix throughput. A dash means fewer "
            "than two pairs qualified. Small samples do not establish statistical significance. "
            "The primary tables include every pair.",
            ["Workload", "Pairs retained", "All pairs", "Retained pairs"])
    for case, clients in meta["matrix"]:
        if case in ("isolation", "paced", "idle"):
            continue
        matched = [r for r in timed if r["case"] == case and r["clients"] == clients]
        full, quiet = [], []
        for first, second in zip(matched[::2], matched[1::2]):
            a, b = sorted((first, second), key=lambda row: row["server"])
            x, y = metrics(a, meta), metrics(b, meta)
            full.append(x["ops_s"] / y["ops_s"])
            if max(v[side + "_steal_pct"] for side in ("server", "driver") for v in (x, y)) <= 10:
                quiet.append(full[-1])
        result = f"{median(quiet):.2f}×" if len(quiet) >= 2 else "—"
        print(f"| {NAMES[case]} ({clients}) | {len(quiet)} / {len(full)} | {median(full):.2f}× | {result} |")


def markdown(meta, runs, pairs):
    timed = [row for row in runs if "all" in row]
    total = sum(row["all"]["count"] for row in timed)
    rounds = meta["rounds"]
    print("# Paired benchmark tables\n")
    print(f"{total:,} timed operations across {len(timed)} runs and {len(runs)-len(timed)} separate idle "
          f"room tests. Values are medians of {rounds} runs per framework. Parentheses give the total number "
          "of connections. Each row uses persistent connections. A broadcast counts once after "
          "the acknowledgement and all recipients, including the sender, have been checked.")
    heading("Throughput", "Operations per second. Multipliers divide Blood Eagle by Phoenix "
            "within each round, then take the median and full range. The last column counts rounds "
            "with higher Blood Eagle throughput. Paced JSON has a fixed target. The two mixed "
            "rows share one measurement window.",
            ["Workload", "Blood Eagle", "Phoenix", "Ratio", "Paired range", "Eagle higher / " + str(rounds)])
    for a, b in pairs:
        if a["group"] == "scheduled" or (a["case"] == "isolation" and a["group"] == "all"):
            continue
        ratios = [x/y for x, y in zip(a["rates"], b["rates"])]
        detail = (f"{median(ratios):.2f}× | {min(ratios):.2f}–{max(ratios):.2f}× | "
                  f"{sum(x>1 for x in ratios)}") if a["case"] != "paced" else "— | — | —"
        print(f"| {label(a)} | {a['ops_s']:,.0f} | {b['ops_s']:,.0f} | {detail} |")
    heading("Client latency", "Milliseconds. Each value is the median of the per-run nearest-rank "
            "percentiles. The scheduled row includes client wake-up delay and backlog. Small sample "
            "counts make the 99th percentile particularly sensitive to isolated pauses.",
            ["Workload", "Blood Eagle p50", "p95", "p99", "Phoenix p50", "p95", "p99"])
    for a, b in pairs:
        if a["case"] == "isolation" and a["group"] == "all":
            continue
        delay = " | ".join(f"{v[k]:.3f}" for v in (a, b) for k in ("p50_ms", "p95_ms", "p99_ms"))
        print(f"| {label(a)} | {delay} |")
    full = [(a, b) for a, b in pairs if a["group"] == "all"]
    heading("CPU", "Server process CPU in microseconds per operation, then average logical "
            "CPUs used by each server and load generator. Two CPUs were available to each in the "
            "published run. Mixed values include both paths, weighted by completions.",
            ["Workload", "Blood Eagle µs", "Phoenix µs", "Eagle CPUs", "Phoenix CPUs",
             "Eagle driver", "Phoenix driver"])
    for a, b in full:
        print(f"| {label(a)} | {a['cpu_us']:.1f} | {b['cpu_us']:.1f} | "
              f"{a['server_cores']:.2f} | {b['server_cores']:.2f} | "
              f"{a['driver_cores']:.2f} | {b['driver_cores']:.2f} |")
    heading("Server memory and traffic", "Resident set size (RSS) in MiB at the end of timing "
            "with connections open. High is the kernel process high-water mark since launch, "
            "including warm-up. Linux accounts these counters separately and they can differ "
            "slightly. Up and down are mean TCP payload bytes per operation as seen by the client, "
            "including HTTP headers or WebSocket framing, excluding setup.",
            ["Workload", "Eagle RSS", "High", "Phoenix RSS", "High", "Eagle up", "Down", "Phoenix up", "Down"])
    for a, b in full:
        row = " | ".join(f"{v[k]:,.1f}" for keys in (("rss_MiB", "high_MiB"), ("up_B", "down_B"))
                         for v in (a, b) for k in keys)
        print(f"| {label(a)} | {row} |")
    heading("Start-up and host interference",
            "Time from process launch through a valid HTTP health response and process RSS 100 ms "
            "later, across all launches. Steal is CPU time the hypervisor withheld from the "
            "server's assigned virtual CPUs during a sample, as a percentage of their total "
            "wall-clock budget.",
            ["Server", "Launches", "Ready ms", "RSS MiB", "Median steal", "Max steal", "Throttled runs"])
    for key, server in SERVERS.items():
        all_runs = [r for r in runs if r["server"] == key]
        active = [r for r in timed if r["server"] == key]
        steal = [metrics(r, meta)["server_steal_pct"] for r in active]
        print(f"| {server} | {len(all_runs)} | {median(r['ready_ns'] for r in all_runs)/1e6:.2f} | "
              f"{median(r['base']['rss_kib'] for r in all_runs)/1024:.2f} | "
              f"{median(steal):.1f}% | {max(steal):.1f}% | {sum(r['throttled_us'] > 0 for r in active)} |")
    idle = [r for r in runs if r["case"] == "idle"]
    if idle:
        heading("Idle WebSocket room",
                "RSS in MiB at baseline, one second after all joins, and one second after closing "
                "the clients. Increase is the median within-run difference. The server delivers a "
                "checked broadcast between the joined and closed snapshots. Setup bytes include "
                "the upgrade and channel join per socket.",
                ["Server", "Sockets", "Base", "Joined", "Increase", "Closed", "Up B", "Down B"])
        for key, server in SERVERS.items():
            rows = [r for r in idle if r["server"] == key]
            n = rows[0]["clients"]
            base, joined, closed = [median(r[k]["rss_kib"] for r in rows)/1024
                                    for k in ("base", "warm", "closed")]
            delta = median(r["warm"]["rss_kib"]-r["base"]["rss_kib"] for r in rows)/1024
            print(f"| {server} | {n} | {base:.2f} | {joined:.2f} | {delta:.2f} | {closed:.2f} | "
                  f"{median(r['setup_sent'] for r in rows)/n:.0f} | "
                  f"{median(r['setup_received'] for r in rows)/n:.0f} |")
    sensitivity(meta, timed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    parser.add_argument("--csv", action="store_true")
    parser.add_argument("--check-source", action="store_true", help="verify source files against the run")
    args = parser.parse_args()
    meta, *runs = map(json.loads, args.samples.read_text().splitlines())
    validate(meta, runs)
    if args.check_source:
        root = Path(__file__).resolve().parents[2]
        for path, digest in meta["sha256"].items():
            if not path.startswith("build/") and "/_build/" not in path:
                require(hashlib.sha256((root/path).read_bytes()).hexdigest() == digest, f"changed {path}")
    pairs = list(summarize(meta, runs))
    if args.csv:
        write_csv(pairs)
    else:
        markdown(meta, runs, pairs)


if __name__ == "__main__":
    main()

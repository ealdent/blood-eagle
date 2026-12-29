"""Check and summarize HTTP/2 load.mjs --linked reports."""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median


ADAPTERS = ("h2", "linked-h2", "channels", "linked-channels")
LOOKUP = "/api/books/7"
SCENARIOS = {"lookup": {LOOKUP: 2}, "mixed": {LOOKUP: 1, "/delay/20": 1}}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(document):
    require(re.fullmatch("[a-f0-9]{64}", document["sha256"]), "missing executable digest")
    rounds = document["rounds"]
    require(1 <= rounds <= 50 and document["duration_ms"] > 0 and document["warmup_ms"] > 0, "settings")
    require(document["workers"] == document["admission"] == 2 and document["connections"] == 1, "limits")
    data = {}
    for row in document["rows"]:
        key = (row["round"], row["adapter"], row["scenario"])
        require(key not in data and row["connections"] == 1, f"duplicate or wrong connection count {key}")
        data[key] = row
        expected = SCENARIOS[row["scenario"]]
        require(expected.keys() == row["by_path"].keys(), f"unexpected paths {key}")
        count = 0
        for path, n in expected.items():
            record = row["by_path"][path]
            per_client = record["per_client"]
            require(len(per_client) == n and min(per_client) > 0, f"missing client {key}")
            require(sum(per_client) == record["count"], f"missing samples {key}")
            count += record["count"]
            times = [record[level] for level in ("p50_ms", "p95_ms", "p99_ms", "max_ms")]
            require(times == sorted(times) and times[0] >= 0 and math.isfinite(times[-1]), f"percentiles {key}")
        require(count == row["application_requests"] and row["elapsed_ms"] >= document["duration_ms"], f"totals {key}")
        require(math.isclose(row["application_rps"], count * 1000 / row["elapsed_ms"],
                             rel_tol=0.0001, abs_tol=0.001), f"request rate {key}")
        reset = row["reset"]
        require(reset["delay_ms"] == 200 and reset["retry_delay_ms"] == 2 and
                reset["waiting"] == 2, f"reset settings {key}")
        require(0 < reset["before_reset_ms"] < reset["delay_ms"] and
                0 < reset["fast_reply_ms"] <= 10000 and reset["refusals_after_reset"] >= 0, f"reset sample {key}")
        require(len(row["missed_starts"]) < 3, f"too many setup failures {key}")
        for attempt in row["missed_starts"]:
            require(attempt["setup_ms"] >= reset["delay_ms"] and attempt["waiting"] in (0, 1, 2) and
                    attempt["admission_status"] in (None, 200, 503), f"unexplained setup failure {key}")
    require(set(data) == {(i, a, s) for i in range(1, rounds + 1) for a in ADAPTERS for s in SCENARIOS},
            "expected one row per adapter and scenario per round")
    return data


def report(document):
    rows = check(document)
    print(f"{len(rows)} runs, {sum(r['application_requests'] for r in rows.values()):,} checked load replies, "
          f"{sum(len(r['missed_starts']) for r in rows.values())} missed starts")
    print("listener            lookup /s  CPU us/reply  mixed fast /s  mixed fast p95 ms  reset median ms  reset p95 ms")
    for adapter in ADAPTERS:
        direct = [r for (_, a, s), r in rows.items() if a == adapter and s == "lookup"]
        mixed = [r for (_, a, s), r in rows.items() if a == adapter and s == "mixed"]
        replies = median(r["application_rps"] for r in direct)
        cpu = [r["server_cpu_ms"] * 1000 / r["application_requests"] for r in direct if r["server_cpu_ms"] is not None]
        rate = median(r["by_path"][LOOKUP]["count"] * 1000 / r["elapsed_ms"] for r in mixed)
        latency = median(r["by_path"][LOOKUP]["p95_ms"] for r in mixed)
        reset = sorted(r["reset"]["fast_reply_ms"] for r in direct + mixed)
        cpu_text = f"{median(cpu):.2f}" if cpu else "n/a"
        print(f"{adapter:<19} {replies:>9.1f}  {cpu_text:>12}  {rate:>13.1f}  {latency:>17.3f}"
              f"  {median(reset):>15.3f}  {reset[math.ceil(len(reset) * .95) - 1]:>12.3f}")
    for adapter in ("h2", "channels"):
        for scenario in SCENARIOS:
            pairs = [(r, rows[i, "linked-" + a, s]) for (i, a, s), r in rows.items() if (a, s) == (adapter, scenario)]
            faster = sum(b["reset"]["fast_reply_ms"] < a["reset"]["fast_reply_ms"] for a, b in pairs)
            print(f"{adapter} after {scenario} recovered earlier with linked workers in {faster}/{len(pairs)} pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        report(json.loads(args.report.read_text()))
    except (ValueError, KeyError, OSError, TypeError) as exc:
        parser.error(str(exc))

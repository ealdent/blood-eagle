"""Check the contention runs and summarize medians and within-round ratios."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

import study
import bookwide
import webcheck
import results as pg
import summarize as web
from paired import check_sql, ensure, run, QUERIES, RATIOS


def load(path, check_source=False):
    with path.open() as f:
        meta,*rows = map(json.loads,f)
    mode = meta["mode"]
    if mode=="bookwide":
        labels,cells = bookwide.LABELS,bookwide.CELLS
    elif mode=="webcheck":
        labels,cells = ["eagle","cap4"],webcheck.CELLS
    else:
        labels,cells,_ = study.design(mode,meta["cap"])
    ensure(meta["labels"]==labels and list(map(tuple, meta["matrix"]))==cells, "unexpected design")
    if check_source:
        pg.check_files(meta)
    ensure(len(rows)==len(cells)*len(labels)*meta["rounds"] and rows, "incomplete samples")
    pos = 0
    for r in range(meta["rounds"]):
        for label,cell in study.order(labels,cells,r):
            row = rows[pos]
            pos += 1
            fields = ("case","clients") if mode in ("web","webcheck") else ("case","pool","clients","requests","warmup")
            ensure((r+1,label,cell)==(row["round"],row["server"],tuple(row[k] for k in fields)),
                   f"unpaired run {pos}")
    if mode in ("web","webcheck"):
        # Reuse the original web contract checks. Its second arm is named phoenix.
        web.validate(meta,[dict(x,server="phoenix" if x["server"]!=labels[0] else "eagle") for x in rows])
        return meta,rows
    for app,prepared in meta["prepared"].items():
        ensure([q for n,q in prepared]==list(QUERIES.values()), app)
    ensure(all(meta["postgres"]["settings"][k]=="on" for k in
               ("fsync","synchronous_commit","full_page_writes")), "durability")
    for i in range(0,len(rows),len(labels)):
        ensure(len({x["sent"] for x in rows[i:i+len(labels)]})==1, "HTTP requests differ")
    for row in rows:
        check_sql(row)
        ensure(len(set(row["backends"]))==row["pool"]==len(row["backends"]), "connection count")
        ensure(row["committed"]==(row["warm_count"]+row["all"]["count"])*RATIOS[row["case"]]//10,
               "committed versions")
        ensure(min(row[k] for k in ("server_cpu_ns","pg_cpu_ns","driver_cpu_ns","elapsed_ns",
                                     "sent","received"))>0, "empty measurement")
        for k in ("all","read","bump"):
            if k in row:
                t=row[k]
                ensure(0<t["p50_ns"]<=t["p95_ns"]<=t["p99_ns"]<=t["max_ns"]<=row["elapsed_ns"],
                       "invalid latency distribution")
        if mode=="profile":
            ensure(set(row["stages"])==set(row["sql"]), "missing trace")
            ensure(sum(row["activity"].values())>0 and sum(row["activity"].values())%row["pool"]==0,
                   "missing activity snapshots")
    return meta,rows


def metrics(row, meta, group):
    if group=="idle":
        return {k+"_MiB": row[k]["rss_kib"]/1024 for k in ("base","warm","closed")}
    if meta["mode"] in ("web","webcheck"):
        out=web.metrics(row,meta,group)
        if group=="all":
            out["app_us"]=out.pop("cpu_us")
        return out
    out=pg.metrics(row,meta,group)
    if meta["mode"]=="profile":
        if group=="all":
            counts=row["activity"]
            total=sum(counts.values())
            for key,prefix in [("lock","Lock/"),("wal","IO/Wal"),("idle","idle"),("active","running")]:
                out[key+"_pct"]=100*sum(v for k,v in counts.items() if k.startswith(prefix))/total
            out["snapshots"]=total//row["pool"]
        else:
            for stage,data in row["stages"][group].items():
                out.update({stage+"_"+k:v for k,v in data.items()})
                # Integrate the number of requests occupying a stage over
                # the batch. The driver drains every request before stopping.
                out[stage+"_in_stage"] = row[group]["count"]*data["mean_us"]*1000/row["elapsed_ns"]
    return out


def summarize(meta,rows):
    for cell in meta["matrix"]:
        key = cell if meta["mode"] in ("web","webcheck") else cell[:3]
        case,clients = key[0],key[-1]
        pool = key[1] if len(key)==3 else None
        subset = [r for r in rows if (r["case"],r["clients"],r.get("pool"))==(case,clients,pool)]
        groups = ["idle"] if case=="idle" else [k for k in ("all","read","bump","health","wait","scheduled")
                                                 if k in subset[0]]
        for group in groups:
            arms=[]
            for name in meta["labels"]:
                batch=sorted((r for r in subset if r["server"]==name),key=lambda x:x["round"])
                ensure(len(batch)==meta["rounds"], "unpaired batches")
                values=[metrics(r,meta,group) for r in batch]
                arm=dict(mode=meta["mode"],case=case,clients=clients,pool=pool,group=group,server=name,
                         checked=sum(r.get(group,{}).get("count",0) for r in batch),
                         **{k:median(d[k] for d in values) for k in values[0]},runs=values)
                if arms and group!="idle":
                    for k in ("ops_s","p95_ms","p99_ms","app_us","rss_MiB"):
                        if k in arm:
                            ratios=pg.ratios(arm,arms[0],k)
                            arm[k+"_ratio"]=median(ratios)
                            arm[k+"_min_ratio"]=min(ratios)
                            arm[k+"_max_ratio"]=max(ratios)
                            arm[k+"_wins"]=sum(x>1 if k=="ops_s" else x<1 for x in ratios)
                arms.append(arm)
            yield arms


def table(meta,groups):
    print("\n## "+{"webcheck":"Longer SQLite and HTTP checks", "bookwide":"Follow-up · limit both operations or updates alone", "web":"HTTP, SQLite and WebSocket regression checks", "matrix":"PostgreSQL regression checks",
          "profile":"Instrumented builds", "pilot":"Selecting a write limit", "focus":"Three-way comparison"}[meta["mode"]])
    print(f"\n{meta['rounds']} rounds per configuration. [Samples]({meta['mode']}.jsonl)\n")
    if meta["mode"]=="profile":
        print("Median across runs of mean stage duration per operation, in milliseconds. "
              "The worker column includes time parked before dispatch. The queue and service boundaries "
              "differ between runtimes. Lock and WAL I/O are percentages of PostgreSQL session samples.\n")
        print("| Work | Build | Op | Worker | Queue | Service | PostgreSQL execution | Lock % | WAL I/O % |")
        print("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for arms in groups:
            for a in arms:
                if a["group"]=="all":
                    continue
                whole=next(g for g in groups if g[0]["case"]==a["case"] and g[0]["group"]=="all")
                overview=next(d for d in whole if d["server"]==a["server"])
                worker=f"{a['worker_mean_us']/1000:.3f}" if "worker_mean_us" in a else "—"
                print(f"| {a['case']} | {a['server']} | {a['group']} | {worker} | {a['queue_mean_us']/1000:.3f} | "
                      f"{a['service_mean_us']/1000:.3f} | {a['sql_us']/1000:.3f} | {overview['lock_pct']:.1f} | "
                      f"{overview['wal_pct']:.1f} |")
        return
    print("| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |")
    print("| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arms in groups:
        for a in arms:
            if a["group"] in ("read","bump"):
                continue
            case=a["case"]+(" / "+a["group"] if a["group"] not in ("all","idle") else "")
            prefix=f"| {case} | {a['clients']} | {a['pool'] or '—'} | {a['server']} |"
            if a["group"]=="idle":
                print(f"{prefix} — | — | — | — | — | — | {a['warm_MiB']:.1f} |")
                continue
            rel=wins="—"
            if "ops_s_ratio" in a:
                rel=f"{a['ops_s_ratio']:.2f} ({a['ops_s_min_ratio']:.2f}–{a['ops_s_max_ratio']:.2f})"
                wins=f"{a['ops_s_wins']}/{meta['rounds']}"
            cost=f"{a['app_us']:.1f} | {a['rss_MiB']:.1f}" if "app_us" in a else "— | —"
            print(f"{prefix} {a['ops_s']:,.0f} | {rel} | {wins} | {a['p95_ms']:.3f} | {a['p99_ms']:.3f} | {cost} |")
    if meta["mode"] not in ("web","webcheck"):
        print("\n### Latency by operation in mixed batches\n")
        print("Ratios compare the indicated p99 to original Eagle in the same round. Below 1 favors the listed build.\n")
        print("| Work | Clients | Pool | Build | Op | p50 ms | p95 ms | p99 ms | p99 ratio | Lower p99 |")
        print("| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |")
        for arms in groups:
            for a in arms:
                if a["case"] in ("read","bump") or a["group"]=="all":
                    continue
                rel=wins="—"
                if "p99_ms_ratio" in a:
                    rel=f"{a['p99_ms_ratio']:.2f}"
                    wins=f"{a['p99_ms_wins']}/{meta['rounds']}"
                print(f"| {a['case']} | {a['clients']} | {a['pool']} | {a['server']} | {a['group']} | "
                      f"{a['p50_ms']:.3f} | {a['p95_ms']:.3f} | {a['p99_ms']:.3f} | {rel} | {wins} |")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path, nargs="+")
    parser.add_argument("--check-source", action="store_true")
    parser.add_argument("--csv", action="store_true")
    args=parser.parse_args()
    datasets=[]
    for path in args.samples:
        meta,rows=load(path,args.check_source)
        datasets.append((meta,list(summarize(meta,rows))))
    if args.csv:
        pg.write_csv([g for meta,groups in datasets for g in groups])
        return
    print("# Contention study tables\n\n[Findings](README.md) · [All metrics](summary.csv) · "
          "[Reproduce](../../../compare/postgres/contention/README.md)\n")
    print("Each rate and percentile is the median of the per-run values. Rate ratios divide the "
          "listed build’s rate by original Eagle in the same round before taking the median. "
          "Above 1 favors the listed build. Ranges and wins cover every round. "
          "The cap4 build limits updates per book. The book4 build limits reads and updates together. Pool counts PostgreSQL connections. "
          "Read and update percentiles within mixed batches are separate rows in the CSV.\n")
    print("The 50/50 hot mix is mixed50, the 80/20 hot mix is mixed80, spread gives each client "
          "a separate key, and bump increments one shared book. The web cases include a scheduled "
          "clock for paced requests and a breakdown of the two simultaneous workloads in isolation. "
          "RSS is end-of-run app memory or the joined snapshot for idle sockets.")
    for meta,groups in datasets:
        table(meta,groups)


if __name__=="__main__":
    main()

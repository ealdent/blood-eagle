"""Pair the two unchanged apps in the three 64-client, shared-row experiments."""
import argparse
import csv
import json
from pathlib import Path
import sys

import study
import results as pg
from analyze import load


def pairs(base):
    for tag, path in [("original",base.parent/"postgres/samples.jsonl"),
                      ("longer",base.parent/"postgres/repeat.jsonl"),("fresh",base/"focus.jsonl")]:
        if tag=="fresh":
            m,rows=load(path)
        else:
            with path.open() as f:
                m,*rows=map(json.loads,f)
            pg.validate(m,rows)
        for r in range(1,m["rounds"]+1):
            data={"experiment":tag, "round":r}
            for server in ("eagle","phoenix"):
                [row]=[x for x in rows if x["case"]=="mixed50" and x["server"]==server
                       and x["clients"]==64 and x["pool"]==8 and x["round"]==r]
                val=pg.metrics(row,m)
                for key in ("ops_s","p99_ms","db_steal_pct","server_steal_pct","driver_steal_pct"):
                    data[f"{server}_{key}"]=round(val[key],6)
                data[server+"_update_sql_us"]=round(pg.metrics(row,m,"bump")["sql_us"],6)
            for key, larger in (("ops_s", True),("p99_ms",False),("db_steal_pct",False)):
                diff=data["eagle_"+key]-data["phoenix_"+key]
                data["better_"+key]=("eagle" if (diff>0)==larger else "phoenix") if diff else "tie"
            yield data


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    args=parser.parse_args()
    data=list(pairs(args.directory))
    writer=csv.DictWriter(sys.stdout,list(data[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)

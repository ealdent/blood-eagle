"""Compare one visible page with reading the entire generated collection."""

import argparse
import base64
from http.client import HTTPConnection
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.dont_write_bytecode = True
from push import fresh, ROOT


ROWS = 51
MODELS = {"Thin": 5, "Wide": 50}
PREFIX = {"api": "/api", "html": "", "pulse": "/pulse"}


def create(root, revision=None, *, summary=False, parents=False):
    flags = ["--rev", revision] if revision else []
    fresh.eagle(root, "new", "archive", "--workspace", *flags)
    app = root / "archive"
    if parents:
        fresh.eagle(app, "gen.json", "Writers", "Author", "authors", "name", "photo:binary")
    for model, size in MODELS.items():
        resource = ["Desk", model, model.lower() + "s"]
        if parents:
            keys = "author_id:name" if model == "Thin" else "author_id"
            fresh.eagle(app, "gen.context", *resource, "title", "author_id:references:authors",
                        "--page-size", "50", "--summary", "title", "--preload", keys)
            labels = ["--labels", "author_id:name"]
            fresh.eagle(app, "gen.resource", *resource, *labels)
            fresh.eagle(app, "gen.pulse", *resource, *labels)
            continue
        extra = ["--summary", "title"] if summary and model == "Thin" else []
        width = 50 if summary else size
        fresh.eagle(app, "gen.resource", *resource, "title", "photo:binary",
                    "--page-size", str(width), "--uploads", "photo", *extra)
        fresh.eagle(app, "gen.pulse", *resource)
    return app


def request(conn, path, payload=None):
    body = json.dumps(payload) if payload else None
    headers = {"Content-Type": "application/json"} if payload else {}
    start = perf_counter_ns()
    conn.request("POST" if payload else "GET", path, body, headers)
    response = conn.getresponse()
    data = response.read()
    elapsed = perf_counter_ns() - start
    assert response.status == (201 if payload else 200), (path, response.status)
    return data, elapsed


def label(number):
    return f"Volume-{number:04d}"


def fill(conn, field_bytes, parents):
    photo = base64.b64encode(b"A" * field_bytes).decode()
    if parents:
        for number in range(1, ROWS + 1):
            data, _ = request(conn, "/api/authors", {"name": f"Writer-{number:04d}", "photo": photo})
            row = json.loads(data)
            assert row["id"] == number and row["photo"] == photo
    for model in MODELS:
        for number in range(1, ROWS + 1):
            path = "/api/" + model.lower() + "s"
            details = {"author_id": number} if parents else {"photo": photo}
            data, _ = request(conn, path, {"title": label(number), **details})
            saved = json.loads(data)
            assert saved["id"] == number and details.items() <= saved.items()


def visit(conn, model, kind, walk, width, parents):
    path = PREFIX[kind] + "/" + model.lower() + "s"
    spent = total = pages = 0
    for offset in range(0, ROWS, width):
        data, elapsed = request(conn, path + (f"?after={offset}" if offset else ""))
        spent += elapsed
        total += len(data)
        pages += 1
        last = min(offset + width, ROWS)
        if kind == "api":
            result = json.loads(data)
            assert [row["id"] for row in result["entries"]] == list(range(offset + 1, last + 1))
            assert result["next"] == (last if last < ROWS else None)
            if parents:
                assert all(row["author_id"] == row["id"] for row in result["entries"])
                assert b"Writer-" not in data and b'"photo"' not in data
        else:
            if parents:
                assert data.count(b"Writer-") == last - offset
                assert all(f"Writer-{i:04d}".encode() in data for i in range(offset + 1, last + 1))
            assert data.count(b"Volume-") == last - offset
            assert all(label(i).encode() in data for i in range(offset + 1, last + 1))
            assert (b'rel="next"' in data) == (last < ROWS)
            if last < ROWS:
                assert f'href="{path}?after={last}"'.encode() in data
        if not walk:
            break
    return {"ms": round(spent / 1e6, 5), "bytes": total, "requests": pages}


def measure(conn, kind, walk, trials, widths, parents):
    data = {model: [] for model in MODELS}
    for i in range(trials + 2):
        for name in (MODELS if i % 2 == 0 else reversed(MODELS)):
            trial = visit(conn, name, kind, walk, widths[name], parents)
            if i >= 2:
                data[name].append(trial)
    return {name: {"median_ms": median(r["ms"] for r in rows),
                   "median_bytes": median(r["bytes"] for r in rows),
                   "samples": rows} for name, rows in data.items()}


def run(app, server):
    manifest = json.loads((app / "eagle.json").read_text())
    stores = [f for f in manifest["features"] if f["kind"] == "context"]
    parents = any(f.get("summary_parents") for f in stores)
    widths = {f["model"]: f["page_size"] for f in stores if f["model"] in MODELS}
    summaries = {f["model"]: f["summary_field"] for f in stores if f.get("summary_field")}
    if parents:
        assert summaries == {"Thin": "title", "Wide": "title"} and widths == {"Thin": 50, "Wide": 50}
        assert [f["model"] for f in stores if f.get("summary_parents")] == ["Thin"]
    elif summaries:
        assert summaries == {"Thin": "title"} and widths == {"Thin": 50, "Wide": 50}
    else:
        assert widths == MODELS
    rounds = []
    for field_bytes in (12, 12288):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "archive.sqlite3"
            with fresh.listener(app, server, BLOOD_THREADS="2", BLOOD_WORKERS="4", BLOOD_DB_PATH=str(db)) as port:
                conn = HTTPConnection(fresh.HOST, port, timeout=15)
                try:
                    fill(conn, field_bytes, parents)
                    for kind in PREFIX:
                        first = measure(conn, kind, False, 24, widths, parents)
                        walk = measure(conn, kind, True, 6, widths, parents)
                        if summaries:
                            for stats in (first, walk):
                                assert stats["Thin"]["median_bytes"] == stats["Wide"]["median_bytes"]
                                if parents:
                                    counts = {(s["bytes"], s["requests"]) for model in MODELS
                                              for s in stats[model]["samples"]}
                                    assert len(counts) == 1, counts
                        rounds.append({"field_bytes": field_bytes, "kind": kind, "first": first, "all": walk})
                    for model in (["Author"] if parents else MODELS):
                        page, _ = request(conn, "/api/" + model.lower() + "s")
                        expected = base64.b64encode(b"A" * field_bytes).decode()
                        assert all(row["photo"] == expected for row in json.loads(page)["entries"])
                finally:
                    conn.close()
    return {"rows": ROWS, "widths": widths, "rounds": rounds,
            **({"parent_column": "name"} if parents else {}),
            "revision": manifest["revision"], "summaries": summaries}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", nargs="?", type=Path, default=ROOT / "build/eagle")
    parser.add_argument("--rev")
    projection = parser.add_mutually_exclusive_group()
    projection.add_argument("--summary-parents", action="store_true",
                            help="Keep child summaries identical and change the parent selection")
    projection.add_argument("--summary", action="store_true",
                            help="Compare compact and full browser reads at the same 50-row page size")
    parser.add_argument("--runs", type=int, default=1,
                        help="Start fresh listeners repeatedly, writing an array for multiple runs")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as directory:
        if args.runs < 1:
            parser.error("--runs must be positive")
        project = create(Path(directory), args.rev, summary=args.summary, parents=args.summary_parents)
        fresh.eagle(project, "deps")
        binary = project / "server"
        fresh.command(project, "blood", "build", "archive.main", "--dev", "--frozen", "--all-errors", "-o", binary)
        reports = [run(project, binary) for _ in range(args.runs)]
        report = reports[0] if args.runs == 1 else reports
        if args.output:
            args.output.write_text(json.dumps(report, separators=(",", ":")) + "\n")
        else:
            print(json.dumps(report, indent=2))

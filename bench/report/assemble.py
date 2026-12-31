"""Build or check the standalone visual report from the recorded samples."""
import argparse
import base64
import csv
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from artwork import artwork
from preview import preview
from verify_data import check_manifest, require_samples, sample_url

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SUITE = ROOT / "bench/compare"
RES = ROOT / "bench/results/phoenix-2d9710d"
PG = RES / "postgres"
STUDY = RES / "contention"
sys.path[:0] = [str(SUITE), str(SUITE / "postgres")]
import summarize as web
import results as pg


def json_lines(path):
    meta, *rows = map(json.loads, path.read_text().splitlines())
    return meta, rows


def csv_rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def series(meta, rows):
    """Retain the round order so every win marker compares the same pair."""
    web.validate(meta, rows)
    pairs = list(web.summarize(meta, rows))
    for pair in pairs:
        for result in pair:
            cell = [r for r in rows if all(r[k] == result[k] for k in ("case", "clients", "server"))]
            result["runs"] = [web.metrics(r, meta, result["group"])
                              for r in sorted(cell, key=lambda x: x["round"])]
    return pairs


def data():
    meta, runs = json_lines(RES / "samples.jsonl")
    web_pairs = series(meta, runs)
    pg_pairs = []
    for path in [PG / "samples.jsonl", PG / "repeat.jsonl"]:
        header, rows = json_lines(path)
        check_manifest(path, header)
        pg.validate(header, rows)
        for pair in pg.paired(header, rows):
            for row in pair:
                row["repeat"] = path.stem == "repeat"
            pg_pairs.append(pair)

    startup = []
    for server in ("eagle", "phoenix"):
        app = [r for r in runs if r["server"] == server]
        idle = [r for r in app if r["case"] == "idle"]
        startup.append({
            "ms": median(r["ready_ns"] for r in app) / 1e6,
            "starts": len(app),
            **{key: median(r[key]["rss_kib"] for r in idle) / 1024
               for key in ("base", "warm", "closed")},
        })
    _, traces = json_lines(RES / "retention.jsonl")
    memory = [{
        "server": r["server"], "round": r["round"],
        "points": [[0, r["warm"]["rss_kib"] / 1024],
                   *[[v["seconds"], v["rss_kib"] / 1024] for v in r["samples"]],
                   [r["elapsed_ns"] / 1e9, r["end"]["rss_kib"] / 1024]],
        "closed": r["closed"]["rss_kib"] / 1024,
    } for r in traces]
    study = [r for r in csv_rows(STUDY / "summary.csv")
             if r["mode"] in ("focus", "bookwide", "profile")]
    return {
        "web": web_pairs, "pg": pg_pairs, "workers": series(*json_lines(RES / "workers.jsonl")),
        "traffic": csv_rows(PG / "traffic.csv"), "study": study,
        "schedule": csv_rows(STUDY / "scheduling.csv"),
        "blocked": json.loads((STUDY / "blocked.json").read_text())["samples"],
        "startup": startup, "memory": memory,
    }


def tracked(*paths):
    """Use the Git manifest, never local builds, caches or untracked files."""
    result = subprocess.check_output(
        ["git", "ls-files", "-z", "--", *paths], cwd=ROOT, text=True)
    return [ROOT / name for name in result.split("\0") if name]


def archive(paths, base=ROOT, start=None):
    """Normalize timestamps and permissions across checkouts."""
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as out:
        def write(name, blob):
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            out.writestr(entry, blob, compress_type=ZIP_DEFLATED, compresslevel=9)
        for path in sorted(paths):
            write(path.relative_to(base).as_posix(), path.read_bytes())
        if start:
            write("START.md", start)
    return output.getvalue()


def archives():
    source = archive(
        tracked("bench/compare", "workspace.blood", "package.lock", "LICENSE"),
        start="Extract into a clean Blood Eagle checkout at 9a41e87b78532e8fd3802e42b2ecfb2e76ab3ac7.\n"
              "Follow the measured framework instructions in bench/compare/README.md before building.\n")
    reports = tracked("bench/results/phoenix-2d9710d")
    notes = archive([p for p in reports if p.suffix in (".md", ".svg")] +
                    tracked("bench/compare/README.md", "bench/compare/postgres/README.md",
                            "bench/compare/postgres/contention/README.md"))
    return {"source": source, "notes": notes}


def archive_name(kind, payload):
    # Saved copies of the HTML must keep downloading the matching archives.
    return f"benchmark-{kind}-{sha256(payload).hexdigest()}.zip"


def downloads(zips):
    def external(url, title, label):
        return (f'<a href="{url}" target="_blank" rel="noopener">{title}'
                f'<small>{label} ↗</small></a>')

    def bundle(kind, title):
        name = archive_name(kind, zips[kind])
        base = "https://github.com/ealdent/blood-eagle/releases/download/benchmark-downloads"
        return external(f"{base}/{name}", title, "ZIP")

    def samples(path, title):
        return external(sample_url(path), title, "GitHub")

    def file(path, title):
        prefix = {PG: "postgres-", STUDY: "contention-"}.get(path.parent, "")
        link = "data:text/csv;base64," + base64.b64encode(path.read_bytes()).decode()
        return (f'<a download="{prefix}{path.name}" href="{link}">{title}'
                f'<small>CSV ↓</small></a>')

    return "".join([
        bundle("source", "Apps &amp; runners"),
        bundle("notes", "Methods &amp; reports"),
        file(RES / "summary.csv", "Web workloads"), samples(RES / "samples.jsonl", "Web samples"),
        samples(RES / "workers.jsonl", "Worker counts"), samples(RES / "retention.jsonl", "Memory traces"),
        file(PG / "summary.csv", "PostgreSQL"), samples(PG / "samples.jsonl", "PostgreSQL samples"),
        file(PG / "repeat.csv", "Longer repeat"), samples(PG / "repeat.jsonl", "Repeat samples"),
        file(PG / "traffic.csv", "Protocol traffic"), samples(PG / "traffic.jsonl", "Traffic samples"),
        file(STUDY / "summary.csv", "Contention & regressions"),
        file(STUDY / "scheduling.csv", "CPU scheduling"),
        samples(STUDY, "Contention samples"),
    ])


def tables():
    """Index the measurement tables without putting the notebooks on the page."""
    files = [
        (RES / "tables.md", "Web"), (RES / "workers.md", "64 workers"),
        (PG / "tables.md", "PostgreSQL"), (PG / "repeat.md", "Longer repeat"),
        (STUDY / "tables.md", "Contention"), (STUDY / "README.md", "Profiles"),
        (RES / "README.md", "Report"), (SUITE / "README.md", "Workloads"),
        (SUITE / "postgres/README.md", "SQL"), (SUITE / "postgres/contention/README.md", "Probes"),
    ]
    result = []
    for path, group in files:
        heading, current = group, None
        for line in path.read_text().splitlines():
            if line.startswith("#"):
                heading = line.lstrip("# ")
                if line.startswith("## "):
                    parent = heading
                elif line.startswith("### ") and group == "Contention":
                    heading = parent + " · " + heading
            if not line.startswith("|"):
                current = None
                continue
            if current is None:
                current = []
                result.append({"group": group, "name": heading, "rows": current})
            if re.fullmatch(r"[ |:-]+", line):
                continue
            cells = [re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", cell.strip()).replace("**", "").replace("`", "")
                     for cell in line.strip("|").split("|")]
            current.append(cells)
    return result


def build(zips):
    require_samples()
    values = data()
    values["tables"] = tables()
    payload = json.dumps(values, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    snapshot = preview(values["web"])
    template = artwork((HERE / "template.html").read_text())
    for marker, content in [
        ("/*STYLE*/", (HERE / "style.css").read_text()),
        ("/*CHARTS*/", (HERE / "charts.js").read_text()),
        ("<!--SCHEDULING-->", (STUDY / "scheduling.svg").read_text()),
        ("/*DATA*/", payload), ("<!--FILES-->", downloads(zips)), ("<!--PREVIEW-->", snapshot),
    ]:
        if template.count(marker) != 1:
            raise ValueError(f"Expected one {marker}")
        template = template.replace(marker, content)
    return {"index.html": template, "preview.svg": snapshot}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare without writing")
    parser.add_argument("--zip-dir", type=Path, help="also write or check the two release assets here")
    args = parser.parse_args()
    zips = archives()
    outputs = {HERE / name: text.encode() for name, text in build(zips).items()}
    if args.zip_dir:
        if not args.check:
            args.zip_dir.mkdir(parents=True, exist_ok=True)
        for kind, payload in zips.items():
            outputs[args.zip_dir / archive_name(kind, payload)] = payload
    for path, content in outputs.items():
        if args.check:
            if not path.is_file() or path.read_bytes() != content:
                raise SystemExit(f"Stale or missing {path}. Rebuild without --check.")
        else:
            path.write_bytes(content)
        print(f"{path.name} · {len(content):,} bytes")

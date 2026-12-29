"""Compile good and bad application path records against an external Git checkout."""

import argparse
import json
from math import isfinite
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
URL = "https://github.com/ealdent/blood-eagle.git"


# The standard HTTP, TLS and schedule permissions already used by a standalone app.
def manifest(ref, published):
    toolchain = re.search(r'toolchain: "([^"]+)"', (ROOT / "workspace.blood").read_text())[1]
    url = URL if published else ROOT.as_uri()
    rev = subprocess.check_output(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
                                  cwd=ROOT, text=True).strip()
    return f'''Package {{
    name: "consumer"
    entry: "consumer.main"
    toolchain: "{toolchain}"
    deps: [
        Dep {{ name: "routes", source: .Git {{ url: "{url}", rev: "{rev}", path: "pkg/routes" }}, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }}
        Dep {{ name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }}
        Dep {{ name: "tls", source: .Blood, caps: [.Fs] }}
        Dep {{ name: "tls.io", source: .Blood, caps: [.Fs, .Net] }}
    ]
    grants: [Grant {{ via: ["http", "schedule"], caps: [.Clock] }}]
}}
'''


CASES = {
    "Missing": ("/books/{isbn}", "", "missing field for path parameter 'isbn'"),
    "Unexpected": ("/books", "id: u64", "no matching parameter in the route pattern"),
    "Alias": ("/books/{id}", 'id: u64, @routes.Path(name: "id") alias: str', "duplicate path parameter name"),
    "Adjacent": ("/{id}{author}", "id: u64, author: str", "at most one parameter per path segment"),
    "Repeated": ("/{id}/{id}", "id: u64", "duplicate parameter name"),
    "Splat": ("/files/*path/tail", "path: str", "catch-all wildcard must be the final segment"),
    "Query": ("/books?offset=1", "", "expected an encoded origin path"),
    "Vector": ("/books/{id}", "id: Vec<u64>", "a vector requires a terminal wildcard"),
    "Defaulted": ("/books/{id}", "id: u64 = 1", "expected a required field"),
}


LITERALS = {
    "Both": ('pattern: "/encoded", literal: "/literal"', "", "choose either an encoded pattern or a decoded literal"),
    "Suffix": ('literal: "/ø?view=card"', "", "expected a local path without a query"),
    "Fragment": ('literal: "/x#y"', "", "expected a local path without a query"),
    "Dots": ('literal: "/a/./b"', "", "invalid path segment or capture name"),
    "Field": ('literal: "/{id}"', '@routes.Path(literal: "/wrong") id: u64', "put @routes.Path(literal: ...) on the struct"),
    "Name": ('literal: "/{nø}"', "", "invalid path segment or capture name"),
}


PARAM_CASES = {
    "DefaultKey": (None, "title: str", "missing URL key 'id'"),
    "WrongKey": ("slug", "id: u64", "missing URL key 'slug'"),
    "NoKey": ("", "id: u64", "expected a nonempty URL key"),
    "Misplaced": (None, 'id: u64, @routes.Param(key: "slug") slug: str', "put @routes.Param(key: ...) on the struct"),
}


def refuse(app, env, records, trait="Path", *, attributes=False):
    source = ["namespace consumer\n"]
    if "Codec" in records:
        source.append("priv struct NoCodec { first: u64, second: u64 }\n")
    attr = "pattern" if trait == "Path" else "key"
    for name, (value, fields, _) in records.items():
        source.append(f"@derive(routes.{trait})")
        if value is not None:
            options = value if attributes else f'{attr}: "{value}"'
            source.append(f'@routes.{trait}({options})')
        source.append(f"priv struct Refuse{name} {{ {fields} }}\n")
    (app / "bad.blood").write_text("\n".join(source))
    result = subprocess.run(["blood", "check", "--frozen", "--all-errors"], cwd=app, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert result.returncode, f"invalid {trait} record compiled"
    required = {}
    for name, (_, _, diagnostic) in records.items():
        required[diagnostic] = required.get(diagnostic, 0) + 1
        assert result.stdout.count(diagnostic) >= required[diagnostic], (name, diagnostic, result.stdout)


# Blood 0.0.25 uses 64 B for the typed destination, 104 B with an origin,
# and 264 B with fresh named pairs. Sixteen numeric wildcard components take
# 136 B directly or 528 B through text. A prepared scope takes 72 B, and
# parent dispatch plus mount capture takes 64 B. An already encoded service
# target takes 0 B locally, 84 B with a named origin and 64 B with one parent.
# Current-page dispatch and a short typed query replacement use 104 B.
# Preparing a typed sibling including named site selection takes 64 B.
# Two prepared mounts take 64 B via Script or 128 B in separate calls.
# Allow for capacity rounding.
BUDGETS = {
    "typed_path": (1, 96),
    "paired_path": (2, 320),
    "typed_read": (0, 0),
    "named_read": (0, 0),
    "registered_member": (0, 0),
    "local_member": (0, 0),
    "defaults_dense": (0, 0),
    "defaults_sparse": (0, 0),
    "form_switch": (0, 0),
    "form_bypass": (0, 0),
    "form_submission": (0, 0),
    "record_key": (0, 0),
    "scoped_path": (1, 128),
    "scoped_read": (0, 0),
    "literal_path": (1, 128),
    "custom_match": (0, 0),
    "forwarded_verify": (0, 0),
    "forwarded_lookup": (0, 0),
    "published_location": (0, 0),
    "current_status": (1, 160),
    "service_local": (0, 0),
    "service_hosted": (1, 160),
    "service_mounted": (1, 128),
    "forwarded_mount": (1, 96),
    "prepare_mount": (1, 128),
    "forwarded_script": (1, 128),
    "forwarded_separate": (2, 256),
    "hosted_url": (1, 160),
    "typed_trail": (1, 192),
    "text_trail": (2, 640),
}


def allocations(app, env):
    shutil.copy(HERE / "allocations.blood", app)
    cmd = ["blood", "bench", "allocations.blood", "--frozen", "--samples", "5",
           "--warmup-ms", "25", "--min-ms", "10", "--json"]
    run = subprocess.run(cmd, cwd=app, env=env, stdout=subprocess.PIPE, text=True)
    if run.returncode:
        print(run.stdout, flush=True)
        run.check_returncode()
    report = json.loads(run.stdout)
    assert report["ok"] is True, report
    observed = {}
    for row in report["benchmarks"]:
        key = row["name"].removeprefix("consumer.bench_")
        stats = row["stats"]
        assert stats["total_iters"] > 0 and stats["samples"] > 0 and row["checksum"], row
        calls, size = stats["allocs_per_iter"], stats["heap_bytes_per_iter"]
        assert isfinite(calls) and isfinite(size) and min(calls, size) >= 0, row
        noun = "allocation" if calls == 1 else "allocations"
        print(f"{key} used {calls:g} {noun} and {size:g} bytes per iteration", flush=True)
        assert key not in observed, key
        observed[key] = calls, size
    assert observed.keys() == BUDGETS.keys(), observed
    for key, (calls, size) in observed.items():
        max_calls, max_size = BUDGETS[key]
        assert calls <= max_calls and size <= max_size, (key, calls, size, BUDGETS[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", nargs="?", default="HEAD")
    parser.add_argument("--published", action="store_true", help="fetch from the public remote")
    parser.add_argument("--bench", action="store_true", help="measure warm reads and rendering")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="eagle-path-") as temp:
        app = Path(temp)
        subprocess.run(["git", "init", "-q"], cwd=app, check=True)
        (app / "package.blood").write_text(manifest(args.ref, args.published))
        shutil.copy(HERE / "consumer.blood", app)
        env = os.environ.copy()
        if not args.published:
            env["BLOOD_PKG_ALLOW_LOCAL"] = "1"
        subprocess.run(["blood", "pkg", "lock"], cwd=app, env=env, check=True)
        subprocess.run(["blood", "pkg", "fetch", "--frozen"], cwd=app, env=env, check=True)
        env.pop("GH_TOKEN", None)
        subprocess.run(["blood", "check", "--frozen", "--all-errors"], cwd=app, env=env, check=True)
        subprocess.run(["blood", "build", "consumer.main", "--dev", "--frozen", "-o", "check"],
                       cwd=app, env=env, check=True)
        subprocess.run([app / "check"], cwd=app, env=env, check=True)
        refuse(app, env, CASES)
        refuse(app, env, LITERALS, attributes=True)
        refuse(app, env, {"Codec": ("/{id}", "id: NoCodec", "ParamValue")})
        refuse(app, env, PARAM_CASES, "Param")
        refuse(app, env, {"Codec": (None, "id: NoCodec", "ParamValue")}, "Param")
        print(f"Checked {len(CASES) + len(LITERALS) + len(PARAM_CASES) + 2} compiler refusals.", flush=True)
        if args.bench:
            (app / "bad.blood").unlink()
            allocations(app, env)
    print("External path records, dynamic routes and compiler diagnostics passed.")


if __name__ == "__main__":
    main()

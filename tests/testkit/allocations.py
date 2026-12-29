"""Check warm allocation counts in standalone Git consumers of forms, layouts and test clients."""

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
CAPS = "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
# Allow a little layout variation while holding the steady-state call count.
BUDGETS = {
    "clean": (15, 3072),
    "follow": (15, 3072),
    "cookie": (17, 3328),
    "refresh": (22, 4352),
    "recycled": (15, 3200),
    "upload": (28, 76800),
}
FILE_BUDGETS = {
    "file_ordered": (0, 0),
    "file_large": (0, 0),
    "file_owned": (0, 0),
    "file_mixed": (1, 64),
}
SELECTION_BUDGETS = {
    "selection_absent": (0, 0),
    "selection_clear": (0, 0),
    "selection_ordered": (0, 0),
    "selection_mixed": (0, 0),
    "selection_owned": (5, 416),
}
ACTION_BUDGETS = {
    "action_get": (3, 320),
    "action_post": (7, 1216),
    "action_patch": (8, 1280),
    "action_detached": (10, 1536),
}
BODY_BUDGETS = {
    "form_only": (4, 448),
    "body_form": (4, 448),
    "body_json": (9, 1088),
    "merged_form": (5, 640),
    "merged_json": (10, 1280),
    "verb_form": (0, 0),
    "verb_json": (0, 0),
}
GRID_BUDGETS = {
    "grid_ordinary": (443, 74880),
    "grid_prepared": (140, 30016),
    "grid_empty": (3, 576),
    "grid_duplicate": (7, 11008),
}
RECORD_BUDGETS = {
    "records_encode": (14, 1984),
    "records_path": (1, 448),
    "records_read": (15, 2432),
    "records_review": (15, 2560),
    "records_invalid": (16, 2624),
    "records_absent": (0, 0),
    "records_refused": (0, 0),
}
RULE_BUDGETS = {
    "rules_validate": (1, 64),
    "rules_existing": (1, 64),
    "rules_bounds": (1, 256),
    "rules_basic": (7, 1280),
    "rules_number": (17, 2816),
    "rules_prepared": (16, 2624),
}
SUBMIT_BUDGETS = {
    "submit_build": (7, 1216),
    "submit_controls": (3, 896),
    "submit_read": (0, 0),
    "submit_unavailable": (0, 0),
}
TEMPLATE_BUDGETS = {
    "card_separate": (73, 34432),
    "card_batch": (2, 12352),
    "card_inline": (2, 448),
    "card_dynamic": (5, 576),
    "card_cached": (2, 448),
    "card_prepared": (2, 448),
}
CASES = {
    "client": (("testkit",), BUDGETS),
    "files": (("controller", "testkit"), FILE_BUDGETS),
    "selections": (("controller",), SELECTION_BUDGETS),
    "actions": (("views",), ACTION_BUDGETS),
    "templates": (("views",), TEMPLATE_BUDGETS),
    "grids": (("views",), GRID_BUDGETS),
    "records": (("routes", "controller"), RECORD_BUDGETS),
    "rules": (("views", "changes", "formdata"), RULE_BUDGETS),
    "submitters": (("views",), SUBMIT_BUDGETS),
    "bodies": (("controller",), BODY_BUDGETS),
}


def manifest(rev, names):
    rendering = "views" in names
    paths = {"formdata": "views/formdata"}
    caps = "[]" if rendering else CAPS
    library = "html" if rendering else "http"
    deps = "\n        ".join(
        f'Dep {{ name: "{name}", source: .Git {{ url: "{ROOT.as_uri()}", '
        f'rev: "{rev}", path: "pkg/{paths.get(name, name)}" }}, caps: {caps} }}'
        for name in names
    )
    version = re.search(r'toolchain: "([^"]+)"', (ROOT / "workspace.blood").read_text())[1]
    grants = "" if rendering else '''    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
'''
    return f'''Package {{
    name: "clients"
    toolchain: "{version}"
    deps: [
        {deps}
        Dep {{ name: "{library}", source: .Blood, caps: {caps} }}
    ]
{grants}}}
'''


def check_template_guide(folder, fixture, env):
    # Reuse the scratch project after measurement. The checked-in guide owns
    # the code in these examples, including the incompatible theme test.
    text = (ROOT / "pkg" / "views" / "TEMPLATES.md").read_text()
    sections = text.split("## Prepare a layout with a record\n", 1)[1]
    sections = sections.split("## Measure rendering a card\n", 1)[0]
    blocks = re.findall(r"^```blood\n(.*?)^```$", sections, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 4
    example = '''test "the named layout and the literal from the guide produce real markup" {
    let theme = layout(r#"<main {{attrs:panel}}><h1>{{heading}}</h1><a href="{{url:refresh}}">Refresh</a>{{html:controls}}</main>"#)?
    let body = card(theme, "Read & write", html.strict"<button>Save</button>"?)?
    assert body.as_str().contains("<h1>Read &amp; write</h1>")
    assert body.as_str().contains("<button>Save</button>")
    let link = receipt_layout()?
    let receipt = link.render(ReceiptLink { label: "Read", to: html.Url.parse_local("/notes")? })?
    assert receipt.as_str() == r#"<a href="/notes">Read</a>"#
    let items = [
        ReceiptLink { label: "First & second", to: html.Url.parse_local("/inbox")? },
        ReceiptLink { label: "Last", to: html.Url.parse_local("/done")? },
    ]
    let nav = links(link, items)?
    assert nav.as_str() == r#"<nav><a href="/inbox">First &amp; second</a><a href="/done">Last</a></nav>"#
}
'''
    (folder / fixture).write_text("namespace clients\n\n" + "\n".join(blocks) + "\n" + example)
    test_guide(folder, fixture, env, 2)
    print("Checked the guide's record, incompatible layout and embedded link.")


def test_guide(folder, fixture, env, count):
    examples = subprocess.run(
        ["blood", "test", fixture, "--engine", "native", "--frozen", "--all-errors"],
        cwd=folder, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    print(examples.stdout, flush=True)
    examples.check_returncode()
    assert f"passed={count} failed=0 skipped=0 refused=0" in examples.stdout


def check_grid_guide(folder, fixture, env):
    text = (ROOT / "pkg" / "views" / "KEYED_GRIDS.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 3
    (folder / fixture).write_text("namespace clients\n\n" + "\n".join(blocks))
    test_guide(folder, fixture, env, 1)
    print("Checked stable row identities and the rejected duplicate in the table guide.")


def check_record_guide(folder, fixture, env):
    text = (ROOT / "pkg" / "routes" / "RECORDS.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 2
    (folder / fixture).write_text("namespace clients\n\n" + "\n".join(blocks))
    test_guide(folder, fixture, env, 1)
    print("Checked the record guide's typed GET, form POST and invalid row index.")


def check_rule_guide(folder, fixture, env):
    text = (ROOT / "pkg" / "views" / "formdata" / "VALIDATIONS.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 2
    (folder / fixture).write_text("namespace clients\n\n" + "\n".join(blocks))
    test_guide(folder, fixture, env, 2)
    print("Checked native number bounds and multiline text in the validation guide.")


def check_submitter_guide(folder, fixture, env):
    text = (ROOT / "pkg" / "views" / "SUBMITTERS.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 3
    example = '''test "the guide's controls target their owner and include an enabled preview" {
    let page = editor("demo", false)?
    assert page.as_str().contains(r#"<form id="editor""#)
    assert page.as_str().contains(r#"name="intent" value="preview""#)
    assert page.as_str().contains(r#"form="editor">Preview</button>"#)
    assert page.as_str().contains(r#"value="publish" disabled"#)
}
'''
    (folder / fixture).write_text("namespace clients\n\n" + "\n".join(blocks) + "\n" + example)
    test_guide(folder, fixture, env, 2)
    print("Checked the submitter guide's editor and validation failures.")


def reject_assignments(folder, env):
    # Each declaration must fail at build time, including literals whose
    # records are otherwise valid. No listener or request is involved.
    invalid = folder / "invalid.blood"
    invalid.write_text('''namespace clients
@derive(views.Assigns)
priv struct Quantity { units: u64 }
@derive(views.Assigns)
priv struct Repeated {
    title: str,
    @views.Assigns(name: "title") subtitle: str,
}
@derive(views.Assigns)
priv struct Typo { @views.Assigns(name: "not a name") title: str }
@derive(views.Assigns)
@views.Assigns(name: "heading")
priv struct Misplaced { title: str }
@derive(views.Assigns)
priv struct Generic<T> { value: T }
@derive(views.Assigns)
priv enum NotARecord { Title }
@derive(views.Assigns)
@views.Assigns(template: "{{missing}}")
priv struct Absent {}
@derive(views.Assigns)
@views.Assigns(template: "{{a}}{{url:a}}")
priv struct Overlap { a: str }
@derive(views.Assigns)
@views.Assigns(template: "<h1>{{title}}</h1>")
priv struct Extra { title: str, footer: str }
@derive(views.Assigns)
@views.Assigns(template: "{{html:name}}")
priv struct Context { name: str }
@derive(views.Assigns)
@views.Assigns(template: "<p>{{title")
priv struct Incomplete { title: str }
@derive(views.Assigns)
priv struct NestedSource { @views.Assigns(template: "{{bad}}") bad: str }
''')
    refused = subprocess.run(["blood", "check", "--frozen", "--all-errors"], cwd=folder, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert refused.returncode != 0, "invalid assigns compiled"
    for reason in ("expected str, html.Html, html.Url or html.Attrs", "duplicate template field name",
                   "invalid template field name", "put @views.Assigns(name: ...) on a field",
                   "does not support generic types", "views.Assigns requires a non-linear struct",
                   "template hole 'a' has conflicting kinds",
                   "no field for template hole 'missing'", "no template hole for field 'footer'",
                   "wrong field type for template hole 'name'", "invalid template hole at byte 3",
                   "put @views.Assigns(template: ...) on the struct"):
        assert reason in refused.stdout, (reason, refused.stdout)
    print("Checked twelve template record refusals.")


def measure(ref, case):
    names, budgets = CASES[case]
    fixture = f"{case}.blood"
    rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"], cwd=ROOT, text=True).strip()
    with TemporaryDirectory(prefix="eagle-testkit-bench-") as name:
        folder = Path(name)
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        (folder / "package.blood").write_text(manifest(rev, names))
        shutil.copy(HERE / "bench" / fixture, folder)
        env = dict(os.environ, BLOOD_PKG_ALLOW_LOCAL="1")
        subprocess.run(["blood", "pkg", "lock"], cwd=folder, env=env, check=True)
        subprocess.run(["blood", "pkg", "fetch", "--frozen"], cwd=folder, env=env, check=True)
        env.pop("GH_TOKEN", None)
        report = subprocess.run([
            "blood", "bench", fixture, "--frozen", "--samples", "5", "--warmup-ms", "25",
            "--min-ms", "10", "--json",
        ], cwd=folder, env=env, stdout=subprocess.PIPE, text=True)
        if report.returncode:
            print(report.stdout)
            report.check_returncode()
        result = json.loads(report.stdout)
        assert result["ok"] is True, result
        observed = {}
        for row in result["benchmarks"]:
            key = row["name"].removeprefix("clients.bench_client_")
            stats = row["stats"]
            assert row["checksum"] and stats["samples"] and stats["total_iters"], row
            calls, size = stats["allocs_per_iter"], stats["heap_bytes_per_iter"]
            assert isfinite(calls) and isfinite(size) and min(calls, size) >= 0, row
            assert key not in observed, row
            observed[key] = calls, size
            print(f"{rev[:8]} {key} used {calls:g} allocations and {size:g} bytes per call", flush=True)
        assert set(observed) == set(budgets), observed
        if case == "templates":
            check_template_guide(folder, fixture, env)
            reject_assignments(folder, env)
        elif case == "grids":
            check_grid_guide(folder, fixture, env)
        elif case == "records":
            check_record_guide(folder, fixture, env)
        elif case == "rules":
            check_rule_guide(folder, fixture, env)
        elif case == "submitters":
            check_submitter_guide(folder, fixture, env)
        return observed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", nargs="?", default="HEAD")
    parser.add_argument("--compare", help="also run the same fixture against an earlier local commit")
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--files", dest="case", action="store_const", const="files",
                       help="measure multipart selectors on a parsed form")
    cases.add_argument("--selections", dest="case", action="store_const", const="selections",
                       help="measure marked choice groups on a parsed form")
    cases.add_argument("--actions", dest="case", action="store_const", const="actions",
                       help="measure native action links and detached forms without an HTTP dependency")
    cases.add_argument("--bodies", dest="case", action="store_const", const="bodies",
                       help="measure reading the submitted token and verb from forms and JSON")
    cases.add_argument("--templates", dest="case", action="store_const", const="templates",
                       help="check derived bindings and compare rendering a reusable record")
    cases.add_argument("--grids", dest="case", action="store_const", const="grids",
                       help="check stable row identities and compare two table renderers")
    cases.add_argument("--records", dest="case", action="store_const", const="records",
                       help="measure indexed records on verified links and decoded requests")
    cases.add_argument("--rules", dest="case", action="store_const", const="rules",
                       help="verify and measure native controls and shared server validation")
    cases.add_argument("--submitters", dest="case", action="store_const", const="submitters",
                       help="check native button preparation, controls and typed action selection")
    parser.set_defaults(case="client")
    args = parser.parse_args()
    _, budgets = CASES[args.case]
    current = measure(args.ref, args.case)
    for key, (calls, size) in current.items():
        max_calls, max_size = budgets[key]
        assert calls <= max_calls and size <= max_size, (key, current[key], budgets[key])
    if args.compare:
        previous = measure(args.compare, args.case)
        for key, (calls, size) in current.items():
            old_calls, old_size = previous[key]
            assert calls <= old_calls and size <= old_size, (key, current[key], previous[key])

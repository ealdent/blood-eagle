"""Compile a generated member against the current checkout in a disposable workspace."""

from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from fresh import describe, eagle, listener, request


def member(root):
    # Copy only the local Blood packages required by this app. Never edit
    # the developer's workspace inventory or lock.
    source = Path(__file__).resolve().parents[2]
    for name in ("routes", "flow", "endpoint", "contentcoding", "assets", "staticfiles", "controller", "views", "endpoint/errorview"):
        folder = root / "pkg" / name
        folder.mkdir(parents=True)
        for file in (source / "pkg" / name).glob("*.blood"):
            shutil.copyfile(file, folder / file.name)

    eagle(root, "new", "member", "--dir", "apps/member", "--member")
    app = root / "apps/member"
    (root / "workspace.blood").write_text("""Workspace {
    toolchain: "0.0.25"
    members: ["pkg/routes", "pkg/flow", "pkg/endpoint", "pkg/contentcoding", "pkg/assets", "pkg/staticfiles", "pkg/controller", "pkg/views", "pkg/endpoint/errorview", "apps/member"]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
""")
    eagle(app, "gen.assets")
    eagle(app, "gen.release")
    eagle(app, "pin", code=2)
    assert ".Git" not in (app / "package.blood").read_text()
    eagle(app, "deps")
    eagle(app, "release")
    bundle = app / "build/release"
    assert (bundle / "package.lock").read_bytes() == (root / "package.lock").read_bytes()
    binary = bundle / "member"
    routes = describe(bundle, "routes", "--app", binary)
    assert [entry["pattern"] for entry in routes] == ["/", "/health", "/assets", "/assets/*file"]
    with listener(bundle, binary) as port:
        assert request(port, "GET", "/assets/app.css")[0] == 200
        assert request(port, "GET", "/")[2] == b"Welcome to member!\n"
        assert b'be-voyage' in request(port, "GET", "/", headers={"Accept": "text/html"})[2]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        member(Path(tmp))
        print("Local workspace member build, release and static requests passed")

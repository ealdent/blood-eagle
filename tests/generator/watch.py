"""Build and replace a real standalone Blood application without changing ports."""

from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets"))
from listener import PATH, event, request as fetch, watch

EAGLE = Path(sys.argv[1] if len(sys.argv) > 1 else "build/eagle").resolve()


def request(port):
    client = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        client.request("GET", "/health")
        response = client.getresponse()
        assert response.status == 200, response.status
        return response.read().decode()
    finally:
        client.close()


def until(proc, log, marker, offset=0, timeout=600):
    deadline = monotonic() + timeout
    while proc.poll() is None and monotonic() < deadline:
        text = log.read_bytes()[offset:]
        if marker in text:
            return offset + text.index(marker) + len(marker)
        sleep(0.05)
    raise AssertionError((marker, proc.poll(), log.read_bytes()[-2500:]))


def edit(path, text):
    temp = path.with_suffix(".tmp")
    temp.write_text(text)
    temp.replace(path)


def watcher_commands(project):
    web = project / "web assets"
    web.mkdir()
    options = []
    for mode in ("once", "fail", "retry", "stuck"):
        command = {"program": sys.executable, "args": [str(Path(__file__).resolve().with_name("watch_child.py")),
                                                       mode, "with spaces", "$HOME", "a;b", "*"],
                   "cwd": web.name, "restart_ms": 100, "max_restarts": 1}
        options.extend(["--watcher", json.dumps(command)])
    options.extend(["--watcher", json.dumps({"program": "./missing-command", "args": ["not-logged"]})])
    return options


def child_events(project, mode):
    path = project / "web assets" / (mode + ".jsonl")
    return [json.loads(line) for line in path.read_text().splitlines()]


def watch_started(proc, log, project):
    for message in (b"watcher 1 finished", b"watcher 2 failed, restart limit reached", b"could not start watcher 5"):
        until(proc, log, message, timeout=30)
    until(proc, log, b"watcher 3 running", until(proc, log, b"watcher 3 running", timeout=30), timeout=30)
    deadline = monotonic() + 30
    while monotonic() < deadline:
        try:
            if len(child_events(project, "retry")) == 2 and len(child_events(project, "stuck")) == 1:
                break
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        sleep(.025)
    else:
        raise AssertionError(log.read_bytes()[-1500:])
    assert b"not-logged" not in log.read_bytes()
    for mode in ("once", "fail", "retry", "stuck"):
        records = child_events(project, mode)
        assert len(records) == (2 if mode in ("retry", "fail") else 1)
        assert all(row[0] == "start" and row[3] == ["with spaces", "$HOME", "a;b", "*"] for row in records)
        if len(records) == 2:
            assert records[1][2] - records[0][2] >= 100_000_000
    return child_events(project, "retry")[-1][1]


def watch_finished(project, pid):
    events = child_events(project, "retry")
    assert [r[0] for r in events] == ["start", "start", "stop"]
    assert events[-1][1] == pid
    assert len(child_events(project, "fail")) == 2
    assert len(child_events(project, "once")) == 1
    assert len(child_events(project, "stuck")) == 1
    for child in (pid, child_events(project, "stuck")[0][1]):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            continue
        raise AssertionError(f"watcher {child} survived shutdown")


def verify_generation():
    # The checker can implement application-specific expectations. HTTP
    # success on its own does not prove that a new generation is usable.
    assert sys.argv[2:] == ["one argument", "$HOME"]
    assert Path.cwd().name == "web assets"
    body = request(int(os.environ["BLOOD_PORT"]))
    with Path("checks.log").open("a") as report:
        print(body, file=report)
    print("probe-output-must-stay-private", flush=True)
    return 0 if body in ("ok", "latest") else 1


def status(port):
    code, headers, data = fetch(port, "/__eagle/status")
    assert code == 200 and headers["Cache-Control"] == "no-store"
    return data.decode()


def report(port, origin):
    code, headers, raw = fetch(port, "/__eagle/build.json", {"Origin": origin})
    assert code == 200 and headers["Cache-Control"] == "no-store"
    assert headers["Access-Control-Allow-Origin"] == origin and headers["Vary"] == "Origin"
    assert headers["Content-Type"].startswith("application/json")
    state = json.loads(raw)
    assert set(state) == {"attempt", "phase", "location", "serving"}, state
    assert b"private-build-text" not in raw and b".blood" not in raw
    return state


def next_progress(stream):
    item = event(stream)
    assert item["event"] == "build" and "id" not in item, item
    return json.loads(item["data"])


def reloaded(stream, port, previous, restored=False, phases=None):
    steps = []
    while True:
        update = event(stream)
        if update["event"] != "build":
            break
        assert "id" not in update and "private-build-text" not in update["data"]
        steps.append(json.loads(update["data"])["phase"])
    if phases is None:
        # The initial build can have started before the browser subscribed.
        assert steps in (["Starting", "Serving"], ["Compiling", "Starting", "Serving"]), steps
    else:
        assert steps == phases, steps
    assert update["event"] == "reload" and json.loads(update["data"]) == {
        "source": "application", "restored": restored,
    }, update
    epoch, number = previous.split("-")
    assert update["id"] == status(port) == f"{epoch}-{int(number) + 1}"
    return update["id"]


@contextmanager
def browser(port, feed, log):
    if os.environ.get("EAGLE_BROWSER") != "1":
        yield lambda *_: None
        return
    path = log.with_suffix(".browser")
    script = Path(__file__).with_suffix(".mjs")
    with path.open("wb") as out, subprocess.Popen(
        ["node", script, str(port), str(feed)], stdin=subprocess.PIPE, stdout=out, stderr=out,
    ) as proc:
        def page(number, value, revision):
            until(proc, path, f"page {number} {value} {revision}\n".encode(), timeout=45)

        try:
            yield page
        finally:
            proc.stdin.close()
            try:
                status = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
        assert status == 0, path.read_bytes()[-2000:]


def first_failure(project, port, log):
    """Exercise both reporting modes before any working application exists."""
    app = project / "app.blood"
    source = app.read_text()
    bad = source.replace('http.Response.ok("ok")', 'http.Response.ok(42u64)')
    assert bad != source
    edit(app, bad)
    try:
        for enabled in (False, True):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                feed = sock.getsockname()[1]
            cmd = [EAGLE, "server", "--watch", "--reload-port", str(feed)]
            if enabled:
                cmd.append("--build-report")
            env = {**os.environ, "BLOOD_PORT": str(port)}
            with log.open("wb") as out, subprocess.Popen(
                cmd, cwd=project, env=env, stdout=out, stderr=out,
            ) as proc:
                try:
                    until(proc, log, b"build failed, waiting for a source change")
                    assert b"app.blood" in log.read_bytes()
                    assert status(feed).endswith("-0")
                    if enabled:
                        state = report(feed, f"http://127.0.0.1:{feed}")
                        assert state["phase"] == "BuildFailed" and not state["serving"]
                        assert state["attempt"] == 1 and state["location"]["line"] > 0
                        assert b"No confirmed server" in fetch(feed, "/__eagle/build")[2]
                    else:
                        for path in ("/__eagle/build", "/__eagle/build.json"):
                            assert fetch(feed, path)[0] == 404
                finally:
                    proc.send_signal(signal.SIGTERM)
                    assert proc.wait(timeout=15) == 0
    finally:
        edit(app, source)
    print("Initial failures kept revision zero. Reports required an explicit flag.", flush=True)


def run(project, port, log):
    app = project / "app.blood"
    main = project / "main.blood"
    initial = app.read_text()
    code = main.read_text()
    assert 'http.Response.ok("ok")' in initial and 'let args = std.os.args()' in code
    cmd = [EAGLE, "server", "--watch", "--settle-ms", "100", "--poll-ms", "50"]
    cmd.extend(["--drain-ms", "1000", *watcher_commands(project)])
    check = {"program": sys.executable, "timeout_ms": 10000, "cwd": "web assets",
             "args": [str(Path(__file__).resolve()), "--probe", "one argument", "$HOME"]}
    invalid = subprocess.run([*cmd, "--ready-check", json.dumps({**check, "timeout_ms": 0})],
                             cwd=project, capture_output=True, timeout=10)
    assert invalid.returncode == 2 and b"readiness" in invalid.stderr
    cmd.extend(["--ready-check", json.dumps(check)])
    invalid = subprocess.run([*cmd, "--watcher", '{"program":"never","restart_ms":0}'], cwd=project,
                             timeout=10, capture_output=True)
    assert invalid.returncode == 2 and b"watcher" in invalid.stderr and b"not-logged" not in invalid.stderr
    assert not list((project / "web assets").iterdir()), "validate all commands before starting any"
    origin = f"http://127.0.0.1:{port}"
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        feed = occupied.getsockname()[1]
        assert feed != port
        cmd.extend(["--reload-port", str(feed), "--origin", origin, "--build-report"])
        conflict = subprocess.run(cmd, cwd=project, capture_output=True, timeout=10)
        assert conflict.returncode == 1, conflict
        assert not list((project / "web assets").iterdir()), "bind the feed before launching children"
    env = {**os.environ, "BLOOD_PORT": str(port)}
    with ExitStack() as streams, log.open("wb") as out, subprocess.Popen(
        cmd, cwd=project, env=env, stdout=out, stderr=out,
    ) as proc:
        try:
            until(proc, log, b"application reloads on", timeout=20)
            assert fetch(feed, PATH, {"Host": "example.invalid"})[0] == 403
            assert fetch(feed, PATH, {"Origin": "http://localhost:4000"})[0] == 403
            for url in ("/__eagle/build", "/__eagle/build.json"):
                assert fetch(feed, url, {"Host": "example.invalid"})[0] == 403
                assert fetch(feed, url, {"Origin": "http://localhost:4000"})[0] == 403
            for private in ["/", "/app.blood", "/eagle.json", "/.git/config"]:
                assert fetch(feed, private)[0] == 404, private
            stream = streams.enter_context(watch(feed, headers={"Origin": origin}))
            assert stream.headers["Access-Control-Allow-Origin"] == origin
            ready = event(stream)
            assert ready["event"] == "ready" and ready["id"] == status(feed)
            watcher = watch_started(proc, log, project)
            cursor = until(proc, log, b"serving with process")
            assert request(port) == "ok"
            first = reloaded(stream, feed, ready["id"])
            assert report(feed, origin) == {"phase": "Serving", "attempt": 1, "serving": True, "location": None}
            page = streams.enter_context(browser(port, feed, log))
            page(1, "ok", first)
            print("First build ready and announced.", flush=True)
            bad = initial.replace('http.Response.ok("ok")', 'http.Response.ok(42u64)')
            bad = "\n".join(line + " // private-build-text" if "42u64" in line else line
                            for line in bad.split("\n"))
            edit(app, bad)
            cursor = until(proc, log, b"build failed, keeping the running server", cursor)
            assert request(port) == "ok"
            assert status(feed) == first, "a failed build forced a reload"
            assert next_progress(stream)["phase"] == "Compiling"
            failure = next_progress(stream)
            assert failure == report(feed, origin)
            assert failure["phase"] == "BuildFailed" and failure["serving"] and failure["attempt"] == 2
            assert failure["location"]["line"] == bad[:bad.index("42u64")].count("\n") + 1, failure
            assert failure["location"]["column"] > 0
            result, headers, raw = fetch(feed, "/__eagle/build")
            assert result == 200 and headers["Cache-Control"] == "no-store"
            assert b"Compilation failed" in raw and b"Serving requests" in raw and b"First diagnostic" in raw
            assert b"private-build-text" not in raw and b"app.blood" not in raw and b"<script" not in raw
            assert b"private-build-text" in log.read_bytes()
            corrected = initial.replace('http.Response.ok("ok")', 'http.Response.ok("updated")')
            edit(app, corrected)
            cursor = until(proc, log, b"compiling bookroom.main", cursor)
            assert request(port) == "ok", "old app stopped before successful build"
            edit(app, corrected.replace('"updated"', '"latest"'))
            cursor = until(proc, log, b"discarding stale output", cursor)
            cursor = until(proc, log, b"serving with process", cursor)
            assert request(port) == "latest"
            latest = reloaded(stream, feed, first, phases=[
                "Compiling", "Superseded", "Compiling", "Starting", "Serving",
            ])
            assert report(feed, origin) == {"phase": "Serving", "attempt": 4, "serving": True, "location": None}
            page(2, "latest", latest)
            with watch(feed, headers={"Last-Event-ID": first}) as stale:
                assert event(stale) == {"event": "reload", "id": latest, "data": "{}"}
            with watch(feed, headers={"Last-Event-ID": latest}) as current:
                assert event(current)["event"] == "ready"
            print("Failed and superseded builds preserved the app without a reload.", flush=True)
            edit(app, corrected.replace('"updated"', '"unready"'))
            cursor = until(proc, log, b"readiness check failed", cursor)
            cursor = until(proc, log, b"restarting previous build", cursor)
            cursor = until(proc, log, b"serving with process", cursor)
            assert request(port) == "latest"
            rollback = ["Compiling", "Starting", "Restored"]
            recovered = reloaded(stream, feed, latest, restored=True, phases=rollback)
            assert report(feed, origin)["phase"] == "Restored"
            page(3, "latest", recovered)
            assert (project / "web assets/checks.log").read_text().splitlines() == [
                "ok", "latest", "unready", "latest",
            ]
            assert b"probe-output-must-stay-private" not in log.read_bytes()
            print("A healthy process with an unready application rolled back.", flush=True)
            fault = code.replace("let args = std.os.args()", "let args = std.os.args()\n        if args.len() == 1 { return 9 }")
            edit(main, fault)
            cursor = until(proc, log, b"restarting previous build", cursor)
            cursor = until(proc, log, b"serving with process", cursor)
            assert request(port) == "latest"
            final = reloaded(stream, feed, recovered, restored=True, phases=rollback)
            page(4, "latest", final)
            print("Previous binary recovered after startup failure.", flush=True)
            edit(main, code)
            cursor = until(proc, log, b"compiling bookroom.main", cursor)
            proc.send_signal(signal.SIGTERM)
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=15)
    watch_finished(project, watcher)
    assert not list((project / "build").glob(".eagle-watch-*"))
    for listener in [port, feed]:
        with socket.socket() as client:
            assert client.connect_ex(("127.0.0.1", listener)) != 0, "listener still running"
    print("Shutdown during compilation cleaned the server, compiler, watcher commands and scratch files.")


def main():
    with TemporaryDirectory(prefix="eagle-watch-") as tmp:
        root = Path(tmp)
        project = root / "bookroom"
        subprocess.run([EAGLE, "new", "bookroom"], cwd=root, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        subprocess.run([EAGLE, "deps"], cwd=project, check=True, timeout=600)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        first_failure(project, port, root / "first.log")
        run(project, port, root / "watch.log")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        raise SystemExit(verify_generation())
    main()

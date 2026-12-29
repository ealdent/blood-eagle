"""Round trips through a compiled server, including loopback client cost."""

from contextlib import ExitStack
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from listener import SITE, event, invoke, server, watch


def measure(label, operation, samples, **properties):
    for i in range(3):
        operation(i)
    ns = []
    for i in range(samples):
        start = time.perf_counter_ns()
        operation(i)
        ns.append(time.perf_counter_ns() - start)
    return {
        "scenario": label, "count": samples, **properties,
        "median_us": statistics.median(ns) / 1000,
        "p95_us": sorted(ns)[math.ceil(0.95 * samples) - 1] / 1000,
        "elapsed_ns": ns,
    }


def benchmark(executable, root, samples):
    # A moderately sized text file so precompression changes transfer cost.
    large = root / "screen.css"
    large.write_text("".join(f".cell-{i}{{height:{i % 40}px;color:#ac4422}}\n" for i in range(1024)))
    manifest = invoke(executable, root, "digest")
    yield measure("digest_incremental", lambda _: invoke(executable, root, "digest"), 5,
                  source_files=len(manifest["latest"]), includes_process_start=True)

    with server(executable, root) as port, ExitStack() as stack:
        path = "/" + manifest["latest"]["screen.css"]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        stack.callback(connection.close)
        source = large.read_bytes()

        def fetch(headers, expected=200):
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            assert response.status == expected
            return response.headers, response.read()

        headers, plain = fetch({})
        _, zipped = fetch({"Accept-Encoding": "gzip"})
        assert plain == source
        for label, accepted, size, status in [
            ("file_identity", {}, len(plain), 200),
            ("file_gzip", {"Accept-Encoding": "gzip"}, len(zipped), 200),
            ("file_revalidate", {"If-None-Match": headers["ETag"]}, 0, 304),
        ]:
            yield measure(label, lambda _: fetch(accepted, status), samples, body_bytes=size)

        def report(_):
            connection.request("GET", "/report.csv?rows=10000")
            response = connection.getresponse()
            assert response.status == 200
            assert response.read().endswith(b"10000,100000000\n")

        yield measure("generated_csv", report, min(30, samples), rows=10000)

        clients = []

        def broadcast(i):
            payload = f"news {i}"
            connection.request("POST", "/publish", payload)
            result = connection.getresponse()
            assert result.status == 200 and json.loads(result.read()) == len(clients)
            for peer in clients:
                assert event(peer)["data"] == payload

        for count in (1, 8, 32):
            while len(clients) < count:
                peer = stack.enter_context(watch(port, "/events"))
                assert event(peer)["event"] == "ready"
                clients.append(peer)
            yield measure("sse_publish_receive", broadcast, samples, subscribers=count)
            yield measure("file_revalidate", lambda _: fetch({"If-None-Match": headers["ETag"]}, 304),
                          samples, idle_sse=count)

    with server(executable, root, "dev") as port, watch(port) as live:
        assert event(live)["event"] == "ready"

        def edit(i):
            temp = root / ".staging"
            temp.write_text(f".cell{{height:{i}px}}")
            temp.replace(large)
            assert event(live)["event"] == "reload"

        yield measure("replace_to_reload", edit, min(10, samples), scan_interval_ms=100)


if __name__ == "__main__":
    binary = sys.argv[1] if len(sys.argv) > 1 else "build/streaming"
    samples = int(os.environ.get("BLOOD_SAMPLES", "100"))
    assert samples > 0
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder) / "public"
        shutil.copytree(SITE, directory)
        print(json.dumps(list(benchmark(binary, directory, samples))))

"""Measure admission recovery when only a per-key waiter disconnects."""
import argparse
from contextlib import closing
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter_ns, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tests"))
import listener as web
from linked import drop, slow


def lookup(client):
    client.request("GET", "/api/books/7")
    reply = client.getresponse()
    body = reply.read()
    if reply.status == 503 and reply.getheader("Retry-After") == "1":
        return False
    if reply.status != 200 or json.loads(body) != {"id": 7, "title": "The Secret Garden"}:
        raise ValueError(f"unexpected lookup response {reply.status}")
    return True


def sample(binary, mode, close, delay_ms):
    web.BINARY = str(binary.resolve())
    web.MODE = mode
    with tempfile.TemporaryFile(mode="w+") as log:
        with web.listener(log, delay=delay_ms, BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="4000",
                          BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="2",
                          BLOOD_PER_BOOK_WORKERS="1", BLOOD_PER_BOOK_MAX_IN_FLIGHT="2",
                          BLOOD_TRACE="lifecycle") as port:
            with closing(HTTPConnection(web.HOST, port, timeout=6)) as head, \
                    closing(HTTPConnection(web.HOST, port, timeout=6)) as other:
                other.connect()
                head.request("GET", "/api/books/42")
                web.wait_for_dispatch(log)
                with closing(slow(port)) as queued:
                    # The first lookup started. Confirm the queue accounts
                    # for the second permit before attempting a withdrawal.
                    web.get(port, "/health", 200)
                    if lookup(other):
                        return None
                    start = perf_counter_ns()
                    drop(queued, close == "reset")
                    retries = 0
                    while not lookup(other):
                        retries += 1
                        if perf_counter_ns() - start > 6_000_000_000:
                            raise TimeoutError("admission did not recover")
                        sleep(.001)
                    elapsed = perf_counter_ns() - start
                    reply = head.getresponse()
                    if reply.status != 200 or json.loads(reply.read()) != {
                            "id": 42, "title": "The Wind & the Willows <River Edition>"}:
                        raise ValueError("first lookup did not finish normally")
        events = web.read_events(log)
        ids = [event["request_id"] for event in events]
        # The inline health response is #2. If the original worker is
        # still busy, #3 is the independent lookup and #1 finishes last.
        if sorted(ids) not in ([1, 2, 3], [1, 2, 3, 4]):
            raise ValueError(f"unexpected dispatches {ids}")
        # On an older linked server the abandoned reader may get as far
        # as a worker before it sees the disconnect. Keep that dispatch.
        cancelled = False
        for event in events:
            if event["status"] == 200:
                continue
            if (mode == "linked" and len(ids) == 4 and event["request_id"] == 3
                    and event["status"] == 499 and event["stage"] == "catalog.cancelled"
                    and event["response_bytes"] == 0):
                cancelled = True
                continue
            raise ValueError(f"unexpected application outcome {events}")
        return dict(elapsed_ns=elapsed, retries=retries, order=ids, cancelled=cancelled)


def check(data):
    binaries = data["binaries"]
    if (set(binaries) != {"control", "linked"} or binaries["linked"]["mode"] != "linked"
            or binaries["control"]["mode"] not in ("linked", "serve")):
        raise ValueError("expected two catalog configurations")
    for executable in binaries.values():
        digest = executable["sha256"]
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("invalid binary checksum")
    if (binaries["control"]["mode"] == "serve"
            and binaries["control"]["sha256"] != binaries["linked"]["sha256"]):
        raise ValueError("the two modes must use the same executable")
    pairs = data["pairs"]
    if not 1 <= pairs <= 500 or not 10 <= data["delay_ms"] <= 3000:
        raise ValueError("invalid measurement configuration")
    if len(data["samples"]) != pairs * 4:
        raise ValueError("incomplete or extra samples")
    results = []
    for close in ("ordinary", "reset"):
        for name in ("control", "linked"):
            group = [s for s in data["samples"] if (s["name"], s["close"]) == (name, close)]
            if sorted(s["pair"] for s in group) != list(range(1, pairs + 1)):
                raise ValueError(f"missing or duplicate {close} {name} pair")
            for s in group:
                if (sorted(s["order"]) not in ([1, 2, 3], [1, 2, 3, 4])
                        or type(s["cancelled"]) is not bool
                        or s["cancelled"] and (len(s["order"]) != 4 or binaries[name]["mode"] != "linked")
                        or s["elapsed_ns"] <= 0 or s["retries"] < 0 or not 0 <= s["misses"] < 5):
                    raise ValueError("invalid observation")
            elapsed = [s["elapsed_ns"] / 1e6 for s in group]
            results.append(dict(close=close, name=name, median_ms=median(elapsed),
                                worst_ms=max(elapsed), setup_misses=sum(s["misses"] for s in group),
                                before_head=sum(s["order"] == [2, 3, 1] for s in group),
                                extra_dispatches=sum(len(s["order"]) == 4 for s in group),
                                cancelled_in_app=sum(s["cancelled"] for s in group),
                                median_refusals=median(s["retries"] for s in group)))
    if "summary" in data and results != data["summary"]:
        raise ValueError("the saved summary differs from the samples")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / "build/catalog")
    parser.add_argument("--previous", type=Path,
                        help="use a previous linked binary as control instead of serve in this binary")
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--delay-ms", type=int, default=200)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check(json.loads(args.check.read_text())), indent=2))
        return
    if not 1 <= args.pairs <= 500 or not 10 <= args.delay_ms <= 3000:
        parser.error("choose 1–500 pairs and 10–3000 ms")
    inputs = {"control": (args.previous or args.catalog, "linked" if args.previous else "serve"),
              "linked": (args.catalog, "linked")}
    binaries = {name: dict(mode=mode, sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
                for name, (binary, mode) in inputs.items()}
    data = dict(binaries=binaries, pairs=args.pairs, delay_ms=args.delay_ms, samples=[])
    for pair in range(1, args.pairs + 1):
        for close in ("ordinary", "reset"):
            order = list(inputs)
            if (pair + (close == "reset")) % 2:
                order.reverse()
            for name in order:
                for misses in range(5):
                    found = sample(*inputs[name], close, args.delay_ms)
                    if found is not None:
                        data["samples"].append(dict(pair=pair, name=name, close=close,
                                                    misses=misses, **found))
                        break
                else:
                    raise RuntimeError("could not observe a full queue before disconnect")
    data["summary"] = check(data)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()

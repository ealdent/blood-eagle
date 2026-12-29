"""Check per-operation allocation budgets in Blood's layer benchmark JSON.

Input may be a full bench/layers run or three filtered runs for
socket_assigns, membership_ and drain_json_. Use --admission with the
admission_ fixtures or --binary with binary_ingress_ to check a transport.
Use --session for JSONL from BLOOD_SESSION_PROFILE=1 or --chat for
BLOOD_CHAT_PROFILE=1. Use --versions for examples/chat vsn_ benchmarks.
There are no timing thresholds.
"""

import argparse
import json
import math
from pathlib import Path


def read_results(paths, *, session=False, chat=False):
    results = {}
    for path in paths:
        if session or chat:
            rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        else:
            report = json.loads(path.read_text())
            if report.get("ok") is not True:
                raise ValueError(f"{path} contains a failed benchmark run")
            rows = report["benchmarks"]
        for row in rows:
            name = row["name"].removeprefix("layers.bench_").removeprefix("chat.bench_")
            if not (session or chat) and not name.startswith((
                "socket_assigns_", "membership_", "drain_json_", "admission_", "binary_ingress_", "vsn_",
            )):
                continue
            if name in results:
                raise ValueError(f"duplicate result for {name}")
            stats = row["stats"]
            if not row["checksum"] or stats["total_iters"] < 1:
                raise ValueError(f"{name} did not process a complete fixture")
            counts = (stats["allocs_per_iter"], stats["heap_bytes_per_iter"])
            if not all(math.isfinite(value) and value >= 0 for value in counts):
                raise ValueError(f"invalid allocation counters for {name}")
            results[name] = counts
    return results


def check(results, *, admission=False, binary=False, session=False, chat=False, versions=False):
    def counts(name):
        if name not in results:
            raise ValueError(f"missing result for {name}")
        return results[name]

    def budget(name, ceiling):
        allocations, heap = counts(name)
        # Leave room for amortized setup, never a whole extra allocation.
        if allocations > ceiling[0] + 0.05 or heap > ceiling[1] + 16:
            raise ValueError(f"{name} used {allocations:g} allocations and {heap:g} bytes, budget {ceiling}")

    if versions:
        for mode in ("default", "exact", "first", "last", "miss",
                     "phoenix_first", "phoenix_last", "phoenix_miss"):
            budget("vsn_" + mode, (0, 0))
        return

    if chat:
        # Same wire, same peer, three outgoing frames. Setup is outside
        # the measured join/leave and must not get copied in either path.
        baseline = counts("join_leave_0")
        if baseline[0] <= 0 or baseline[1] <= 0:
            raise ValueError("join/leave fixture needs active heap counters")
        for size in (16, 1500):
            budget(f"join_leave_{size}", baseline)
        if "join_leave_custom" in results or "join_leave_v2_configured" in results:
            budget("join_leave_v2_configured", baseline)
            # Two custom JSON object bodies, decoded independently of the wire.
            budget("join_leave_custom", (baseline[0] + 2, baseline[1]))
        budget("decode_heartbeat", (0, 0))
        budget("decode_event", (2, 384))
        budget("decode_text", (3, 17 * 1024))
        budget("decode_rows", (392, 76 * 1024))
        return

    if session:
        base, size = counts("session_cookie")
        if base <= 0 or size <= 0:
            raise ValueError("session fixture needs active heap counters")
        # Charge the proof checks relative to normal cookie decryption.
        # A resumed poll also checks the original server-held binding.
        for name, extra in (("session_auth_token", 2), ("session_query", 2), ("session_resume", 3)):
            budget(name, (base + extra, size + 64 * extra))
        budget("session_invalid", (5, 384))
        return

    if binary:
        for transport, expected in (("websocket", 2), ("longpoll", 3)):
            name = "binary_ingress_" + transport
            # One 32 KiB payload plus metadata, batch and a tiny reply.
            budget(name, (expected, 40 * 1024))
            allocations, heap = counts(name)
            print(f"{transport} binary {allocations:g} allocs / {heap:g} bytes")
        return

    if admission:
        for suffix in ("origin_host", "origin_exact", "origin_subdomain", "origin_miss", "poll_oversized"):
            budget("admission_" + suffix, (0, 0))
        return

    for prefix in ("socket_assigns_", "socket_assigns_v1_"):
        budget(prefix + "empty", (1, 160))
        baseline = counts(prefix + "empty")
        for scenario in ("carry", "read", "large"):
            budget(prefix + scenario, baseline)
    budget("membership_empty", (1, 160))
    budget("membership_read", counts("membership_empty"))
    budget("membership_write", (6, 512))
    for handler in ("info", "cast", "call"):
        prefix = f"membership_{handler}_"
        budget(prefix + "empty", (0, 0))
        budget(prefix + "read", counts(prefix + "empty"))

    for version, serializers in (("v2", 1), ("v1", 1), ("mixed", 2)):
        shared = "drain_json_" + version
        owned = "drain_json_owned_" + version
        # A 1 KiB JSON body for 16 readers needs one encoded buffer per
        # serializer. Capacity may grow above wire length, up to 2 KiB.
        budget(shared, (serializers, serializers * 2048))
        budget(shared, counts(owned))
        allocated, size = counts(shared)
        print(f"{version} shared {allocated:g} allocs / {size:g} bytes, "
              f"owned {counts(owned)[0]:g} allocs / {counts(owned)[1]:g} bytes")
    budget("drain_json_assigned_mixed", counts("drain_json_mixed"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    fixture = parser.add_mutually_exclusive_group()
    fixture.add_argument("--versions", action="store_true", help="check chat serializer selection only")
    fixture.add_argument("--admission", action="store_true", help="check the admission_ fixtures only")
    fixture.add_argument("--binary", action="store_true", help="check the binary_ingress_ fixtures only")
    fixture.add_argument("--session", action="store_true", help="check a session_chat JSONL profile")
    fixture.add_argument("--chat", action="store_true", help="check a chat JSONL profile")
    args = parser.parse_args()
    try:
        results = read_results(args.reports, session=args.session, chat=args.chat)
        check(results, admission=args.admission, binary=args.binary, session=args.session,
              chat=args.chat, versions=args.versions)
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"channel allocation check failed: {error}") from error
    if args.versions:
        print("Exact, ranged and unsupported versions stayed within the zero-allocation selection budget.")
    elif args.chat:
        print("Socket decoding and assigned join/leave allocation budgets passed.")
    elif args.session:
        print("Socket admission and polling stayed within their session allocation budgets.")
    elif args.binary:
        print("Binary channel ingress stayed within one payload plus 8 KiB per operation.")
    elif args.admission:
        print("Socket origin and oversized binary poll allocation budgets passed.")
    else:
        print("Private assignment, membership and shared serializer budgets passed.")

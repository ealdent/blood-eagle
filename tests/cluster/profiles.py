"""Delayed public Presence profiles on a listener, independent of peer replication."""

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from bench import timing
from harness import Client, Nodes, PollClient, TOPIC, http_request, join, refs
from identities import identities
from inbox_bench import owner_ns
from publisher import activity, call, headers, heartbeat, inbox_stats, presence, stats


def delayed(binary, key):
    # A new device with the exact same key replaces the first device while
    # the directory request is still pending. One event slot forces a reset.
    with patch.dict(os.environ, BLOOD_PROFILE_DELAY_MS="800", BLOOD_PRESENCE_INBOX="1"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        path = "/presence-inbox/take/0"
        assert http_request(port, path, "POST", b"", headers(key))[0] == 404
        poll = PollClient(port, "sam")
        with Client(port, "sam") as client:
            first = join(client)
            assert first["sam"].keys() == {"metas"}
            stats(port, key, answered=1)
            heartbeat(poll)
            heartbeat(client)
            assert http_request(port, "/health")[:2] == (200, b"ok")
            # No completion can have reached the publisher while heartbeats
            # and an unrelated HTTP request were answered.
            stats(port, key, accepted=1, applied=1)
        activity(port, key, devices=0)
        current = join(poll)
        assert current["sam"].keys() == {"metas"} and refs(first).keys().isdisjoint(refs(current))
        activity(port, key, devices=1, local=3)
        inbox_stats(port, key, coalesced=1)
        packet = poll.receive()
        assert packet[:4] == [None, None, TOPIC, "presence_diff"], packet
        assert packet[4]["leaves"] == {}
        refreshed = packet[4]["joins"]
        assert refs(current) == refs(refreshed)
        assert refreshed["sam"]["label"] == "Reader sam"
        stats(port, key, stale=1, answered=2, pending=0, bytes=0, delivered=1)
        assert presence(port, key) == refreshed
        assert presence(port, key, "sam") == refreshed
        with Client(port, "sam") as viewer:
            cached = join(viewer)
            assert cached["sam"]["label"] == "Reader sam" and len(refs(cached)) == 2
            assert refs(current).keys() < refs(cached).keys()
        activity(port, key, devices=1, local=5)
        # Shutdown is explicit, so a pending slow lookup cannot hold the
        # owner, publish another result after stop or keep a worker waiting.
        report = nodes.stop(1)
        assert report["activity"]["stopped"] == 1
        assert report["publisher"]["pending"] == 0


def edited_device(binary, key, follow):
    # Wait for a worker to claim exactly one ticket before issuing an
    # edit. The default requires a second lookup. Opting in lets the first
    # result attach to the latest device without a stale completion.
    with patch.dict(os.environ, BLOOD_PROFILE_DELAY_MS="700",
                    BLOOD_PROFILE_FOLLOW_METADATA=str(int(follow))), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        client = PollClient(port, "reader")
        current = join(client)
        stats(port, key, answered=1)
        for n in range(3):
            call(client, "reading", f"edit{n}")
            frame = client.receive()
            assert frame[:4] == [None, None, TOPIC, "presence_diff"], frame
            assert refs(frame[4]["leaves"]) == refs(current)
            newer = frame[4]["joins"]
            assert "label" not in newer["reader"]
            entry = newer["reader"]["metas"][0]
            assert entry["reading"] and entry["phx_ref_prev"] in refs(current)
            current = newer
        activity(port, key, local=4, devices=1)
        stats(port, key, answered=1, delivered=0)
        frame = client.receive()
        assert frame[:4] == [None, None, TOPIC, "presence_diff"], frame
        updated = frame[4]["joins"]
        assert not frame[4]["leaves"] and refs(updated) == refs(current)
        assert updated["reader"]["label"] == "Reader reader"
        stats(port, key, delivered=1, stale=int(not follow))
        assert presence(port, key) == updated


def projection(binary, key, credentials):
    with Nodes(binary, 2, protection=credentials) as nodes:
        with patch.dict(os.environ, BLOOD_PROFILE_DELAY_MS="450"):
            local = nodes.start(1)
        remote = nodes.start(2)
        before = join(PollClient(remote, "guest"))
        activity(local, key, devices=1, peer=1)
        stats(local, key, answered=1, applied=2)
        display = presence(local, key)
        assert display["guest"]["label"] == "Reader guest" and refs(display) == refs(before)
        assert presence(remote, key) == before and before["guest"].keys() == {"metas"}
        nodes.stop(2, crash=True)
        activity(local, key, devices=0, owner_loss=1)
        assert presence(local, key) == {}
        # A replacement owner has a new incarnation. Before the next
        # lookup returns its copy must contain no stale profile or ref.
        remote = nodes.start(2)
        later = join(PollClient(remote, "guest"))
        activity(local, key, devices=1, peer=2)
        assert presence(local, key) == later and refs(later).keys().isdisjoint(refs(before))
        end = time.monotonic() + 5
        while True:
            refreshed = presence(local, key)
            if refreshed["guest"].get("label") == "Reader guest":
                assert refs(refreshed) == refs(later)
                break
            assert time.monotonic() < end, refreshed
            time.sleep(.025)
        assert presence(remote, key) == later


def extra_tabs(binary, key, credentials, follow):
    # The remote owner never fetches labels. A poll device keeps the
    # name active as three WebSocket tabs arrive and depart under it.
    delay = 900
    tabs = 3
    with Nodes(binary, 2, protection=credentials) as nodes:
        with patch.dict(os.environ, BLOOD_PROFILE_DELAY_MS=str(delay),
                        BLOOD_PROFILE_FOLLOW_KEYS=str(int(follow)), BLOOD_PRESENCE_INBOX="16"):
            local = nodes.start(1)
        remote = nodes.start(2)
        device = PollClient(remote, "sam")
        original = join(device)
        activity(local, key, devices=1, peer=1)
        stats(local, key, answered=1)
        start = time.monotonic()
        for i in range(tabs):
            with Client(remote, "sam") as tab:
                both = join(tab)
                assert refs(original).keys() < refs(both).keys() and len(refs(both)) == 2
                activity(local, key, devices=2, peer=2 + 2 * i)
            activity(local, key, devices=1, peer=3 + 2 * i)
        stats(local, key, answered=1, stale=0)
        # Starting the next coalesced request means the owner already
        # processed the first result. Check the effect before it retries.
        first = stats(local, key, answered=2, stale=int(not follow))
        view = presence(local, key)
        assert refs(view) == refs(original)
        first_label = "label" in view["sam"]
        assert first_label == follow, view
        while "label" not in view["sam"]:
            assert time.monotonic() - start < 5, view
            time.sleep(.015)
            view = presence(local, key)
        elapsed = time.monotonic() - start
        assert view["sam"]["label"] == "Reader sam" and refs(view) == refs(original)
        assert presence(remote, key) == original
        return dict(follow_public_keys=follow, delay_ms=delay, tabs=tabs,
                    stale_after_first=first["stale"], label_after_first=first_label,
                    observed_ms=round(elapsed * 1000, 2))


def stopping(binary, key):
    with patch.dict(os.environ, BLOOD_PROFILE_DELAY_MS="2500"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        join(PollClient(port, "reader"))
        stats(port, key, answered=1)
        start = time.monotonic()
        report = nodes.stop(1)
        assert time.monotonic() - start < 2
        assert report["activity"]["stopped"] == 1
        assert report["publisher"]["accepted"] == 1


def browser(binary, follow, keys=False):
    script = Path(__file__).resolve().parents[1] / "chat" / "profiles_client.mjs"
    with patch.dict(os.environ, BLOOD_PROFILE_DELAY_MS="700",
                    BLOOD_PROFILE_FOLLOW_METADATA=str(int(follow)),
                    BLOOD_PROFILE_FOLLOW_KEYS=str(int(keys))), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        subprocess.run(["node", script], env=dict(os.environ, BLOOD_PORT=str(port)), check=True, timeout=35)


def measure(binary, key, mode, samples):
    # Keep the same independent reader in every run. Only the configured
    # worker and cache vary. Reject the entire run if a delayed lookup
    # finishes before the last sample.
    ms = {"before": "0", "default": "0", "pending": "2500", "cached": "1"}[mode]
    settings = {"BLOOD_PROFILE_DELAY_MS": ms, "BLOOD_PRESENCE_INBOX": "0", "BLOOD_WATCH_MESSAGES": "0"}
    with patch.dict(os.environ, settings), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        with Client(port, "reader") as reader, Client(port, "independent") as ws:
            poll = PollClient(port, "third")
            initial = join(reader)
            if mode == "pending":
                stats(port, key, answered=1)
            if mode == "cached":
                event = reader.receive()
                assert event[3] == "presence_diff" and refs(initial) == refs(event[4]["joins"])
                assert event[4]["joins"]["reader"]["label"] == "Reader reader"
            times = {"websocket": [], "longpoll": [], "http": []}
            for i in range(8 + samples):
                if i == 8:
                    before = owner_ns(pid)
                start = time.perf_counter_ns()
                heartbeat(ws)
                next_ns = time.perf_counter_ns()
                heartbeat(poll)
                done = time.perf_counter_ns()
                assert http_request(port, "/health")[:2] == (200, b"ok")
                final = time.perf_counter_ns()
                if i >= 8:
                    times["websocket"].append(next_ns - start)
                    times["longpoll"].append(done - next_ns)
                    times["http"].append(final - done)
            after = owner_ns(pid)
            accepted = stats(port, key)["accepted"]
            if mode == "pending" and accepted > 1:
                raise RuntimeError("profile lookup finished during the run, choose fewer samples")
            assert accepted == {"before": 0, "default": 0, "pending": 1, "cached": 2}[mode]
    cpu = None if before is None or after is None else (after - before) / samples / 1000
    return {"mode": mode, "samples": samples, "main_thread_us_per_set": cpu,
            "timings": {transport: timing(values) for transport, values in times.items()}, "elapsed_ns": times}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--samples", type=int)
    parser.add_argument("--key-churn", action="store_true", help="compare one lookup during repeated tabs")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--baseline")
    args = parser.parse_args()
    if args.samples is not None and (args.samples < 1 or args.rounds < 1 or args.browser):
        parser.error("use positive samples and rounds separately from --browser")
    if args.baseline and not args.samples:
        parser.error("--baseline requires --samples")
    if args.key_churn and (args.samples or args.browser):
        parser.error("use --key-churn on its own")
    key = secrets.token_urlsafe(32)
    with patch.dict(os.environ, BLOOD_PUBLISH_KEY=key, BLOOD_PROFILE_DELAY_MS="0",
                    BLOOD_PROFILE_FOLLOW_METADATA="0", BLOOD_PROFILE_FOLLOW_KEYS="0"):
        if args.key_churn:
            with TemporaryDirectory() as base:
                credentials = identities(base, 2)
                print(json.dumps([extra_tabs(args.binary, key, credentials, follow) for follow in (False, True)]))
            return
        if args.samples:
            modes = ["default", "pending", "cached"]
            if args.baseline:
                modes.insert(0, "before")
            results = []
            for turn in range(args.rounds):
                for mode in modes:
                    program = args.baseline if mode == "before" else args.binary
                    results.append({"round": turn + 1, **measure(program, key, mode, args.samples)})
                modes.reverse()
            print(json.dumps(results))
            return
        delayed(args.binary, key)
        with TemporaryDirectory() as base:
            credentials = identities(base, 2)
            projection(args.binary, key, credentials)
            for follow in (False, True):
                extra_tabs(args.binary, key, credentials, follow)
        stopping(args.binary, key)
        for follow in (False, True):
            edited_device(args.binary, key, follow)
            if args.browser:
                browser(args.binary, follow)
        if args.browser:
            browser(args.binary, False, keys=True)
    print("Public profiles passed extra devices, status edits, stale work, overload resync, owner loss, projection isolation and shutdown.")


if __name__ == "__main__":
    main()

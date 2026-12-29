"""Real Phoenix v2 wire tests for bounded application work and late replies."""

from concurrent.futures import ThreadPoolExecutor
import json
import select
import socket
import secrets
import struct
import sys
import time

sys.dont_write_bytecode = True
from listener import Client, HOST, TOPIC, assert_reply, frame, http_request, join, listener, poll


def assert_lifecycle(process, **counts):
    expected = dict(websockets=0, polls=0, assigned=0, released=0, transport=0,
                    requested=0, expired=0, revoked=0, overload=0, shutdown=0)
    expected.update(counts)
    assert process.wait(timeout=4) == 0
    assert json.load(process.stdout) == expected


def stats(port):
    status, raw, _ = http_request(port, "/stats")
    assert status == 200
    return json.loads(raw)


def until(port, condition, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sample = stats(port)
        if condition(sample):
            return sample
        time.sleep(0.01)
    raise AssertionError(f"unexpected worker counts {sample}")


def event(ref, delay=0, kind="lookup", topic=TOPIC, label=None):
    return ["1", ref, topic, kind, {"label": label or ref, "delay": delay}]


def answer(client, ref, reader=None, error=None):
    data = client.receive()
    assert_reply(data, ref, "error" if error else "ok")
    if reader:
        assert data[4]["response"] == {"reader": reader, "label": ref}
    if error:
        assert data[4]["response"] == {"reason": error}


def running(port, count=1):
    until(port, lambda s: s["active"] == count)


def isolation(port):
    other, last = "room:other", "room:last"
    with Client(port, "reader") as a, Client(port, "visitor") as b, Client(port, "guest") as c:
        a.send(event("unjoined"))
        answer(a, "unjoined", error="unmatched topic")
        assert stats(port)["submitted"] == 0
        join(a)
        join(b, topic=other)
        join(c, topic=last)
        a.send(event("first", 1800))
        running(port)
        a.send(event("second"))
        a.send(event("excess"))
        answer(a, "excess", error="busy")
        a.send([None, "beat", "phoenix", "heartbeat", {}])
        answer(a, "beat")
        b.send(event("independent", topic=other))
        answer(b, "independent", "visitor")
        assert stats(port)["active"] == 1
        b.send(event("parallel", 1200, topic=other))
        running(port, 2)
        c.send(event("global", topic=last))
        answer(c, "global", error="busy")
        assert http_request(port, "/health")[:2] == (200, b"ok")
        answer(a, "first", "reader")
        answer(a, "second", "reader")
        answer(b, "parallel", "visitor")
        sample = until(port, lambda s: s["pending"] == 0)
        assert sample["peak"] == 3 and sample["completed"] == 4 and sample["rejected"] == 2
        c.send(event("recovered", topic=last))
        answer(c, "recovered", "guest")


def replacement(port):
    with Client(port, "witness") as witness:
        join(witness)
        with Client(port, "reader") as reader:
            join(reader)
            assert "reader" in witness.receive()[4]["joins"]
            reader.send(event("old", 4000, "announce"))
            running(port)
            reader.send(event("queued", 4000, "announce"))
            # Reuse both client references. Only the owner can distinguish
            # these two generations of an otherwise identical membership.
            reader.send(["1", "1", TOPIC, "phx_join", {}])
            assert reader.receive()[3] == "phx_close"
            answer(reader, "1")
            assert reader.receive()[3] == "presence_state"
            assert "reader" in witness.receive()[4]["leaves"]
            assert "reader" in witness.receive()[4]["joins"]
            sample = until(port, lambda s: s["pending"] == 0, timeout=2)
            assert sample["cancelled"] == 2
            reader.send(event("fresh", kind="announce"))
            answer(reader, "fresh")
            sentinel = reader.receive()
            assert sentinel[3] == "reviewed" and sentinel[4]["label"] == "fresh"
            assert witness.receive() == sentinel
            reader.send(event("lost", 4000, "announce"))
            running(port)
        assert "reader" in witness.receive()[4]["leaves"]
        sample = until(port, lambda s: s["pending"] == 0, timeout=2)
        assert sample["cancelled"] == 3
        with Client(port, "reader") as replacement:
            join(replacement)
            assert "reader" in witness.receive()[4]["joins"]
            replacement.send(event("back", kind="announce"))
            answer(replacement, "back")
            assert replacement.receive()[4]["label"] == witness.receive()[4]["label"] == "back"


def separate_memberships(port):
    other = "room:parallel"
    with Client(port, "reader") as reader:
        join(reader)
        join(reader, topic=other)
        before = stats(port)
        reader.send(event("stopped", 4000, "announce"))
        running(port)
        reader.send(event("independent", topic=other))
        answer(reader, "independent", "reader")
        assert stats(port)["active"] == 1
        reader.send(["1", "leave", TOPIC, "phx_leave", {}])
        answer(reader, "leave")
        assert reader.receive()[:4] == ["1", "1", TOPIC, "phx_close"]
        join(reader)
        after = until(port, lambda s: s["pending"] == 0, timeout=2)
        assert after["cancelled"] == before["cancelled"] + 1
        reader.send(event("after"))
        answer(reader, "after", "reader")


def recover(port):
    with Client(port, "reader") as reader:
        join(reader)
        expected = ["1", "1", TOPIC, "phx_error", {"reason": "channel_crash"}]
        before = stats(port)
        reader.send(event("fault", 600, "recover_after"))
        running(port)
        reader.send(event("waiting", 4000, "announce"))
        until(port, lambda s: s["pending"] == 2)
        answer(reader, "fault")
        assert reader.receive() == expected
        # Deliberately reuse the old wire ref. The internal generation
        # prevents either a queued or late callback from reaching it.
        join(reader)
        after = until(port, lambda s: s["pending"] == 0)
        assert after["cancelled"] == before["cancelled"] + 1, after
        reader.send(event("running", 4000, "announce"))
        running(port)
        reader.send(event("queued", 4000, "announce"))
        until(port, lambda s: s["pending"] == 2)
        reader.send(event("now", kind="recover"))
        answer(reader, "now")
        assert reader.receive() == expected
        join(reader)
        after = until(port, lambda s: s["pending"] == 0, timeout=2)
        assert after["cancelled"] == before["cancelled"] + 3, after
        reader.send(event("fresh"))
        answer(reader, "fresh", "reader")


def state_updates(port):
    with Client(port, "writer") as writer:
        join(writer)
        writer.send(event("first", 650, "store"))
        running(port)
        writer.send(event("second", kind="store"))
        for ref, old in [("first", {}), ("second", {"label": "first"})]:
            reply = writer.receive()
            assert_reply(reply, ref)
            assert reply[4]["response"] == old
        writer.send(event("stale", 650, "store"))
        running(port)
        writer.send(event("immediate", kind="overwrite"))
        reply = writer.receive()
        assert_reply(reply, "immediate")
        assert reply[4]["response"] == {"label": "second"}
        answer(writer, "stale", error="channel state changed or too large")
        writer.send(event("last", kind="store"))
        reply = writer.receive()
        assert_reply(reply, "last")
        assert reply[4]["response"] == {"label": "immediate"}


SLOW = "room:slow"


def join_request(label, delay=0):
    return ["1", "1", SLOW, "phx_join", {"label": label, "delay": delay}]


def joined_slow(client, reader, label):
    ack = client.receive()
    assert_reply(ack, "1")
    assert ack[4]["response"] == {"reader": reader, "label": label}
    snapshot = client.receive()
    assert snapshot[:4] == ["1", None, SLOW, "presence_state"]
    return set(snapshot[4])


def joining(port):
    return until(port, lambda s: s["joining"] == 1 and s["active"] == 1)


def independent_joins(port):
    with Client(port, "witness") as witness, Client(port, "reader") as reader, Client(port, "quick") as quick:
        join(witness, topic=SLOW)
        reader.send(join_request("initial", 1600))
        joining(port)
        quick.send(join_request("busy"))
        answer(quick, "1", error="busy")
        join(quick)
        quick.send(event("independent"))
        answer(quick, "independent", "quick")
        witness.send(["1", "early", SLOW, "message", {"body": "during authorization"}])
        answer(witness, "early")
        assert witness.receive()[3] == "message"
        reader.send(event("before", topic=SLOW))
        answer(reader, "before", error="unmatched topic")
        reader.send([None, "beat", "phoenix", "heartbeat", {}])
        answer(reader, "beat")
        assert stats(port)["joining"] == 1
        assert joined_slow(reader, "reader", "initial") == {"witness", "reader"}
        assert "reader" in witness.receive()[4]["joins"]
        reader.send(event("changed", kind="store", topic=SLOW))
        stored = reader.receive()
        assert_reply(stored, "changed")
        assert stored[4]["response"] == {"label": "initial"}
        reader.send(["1", "out", SLOW, "phx_leave", {}])
        answer(reader, "out")
        assert reader.receive()[3] == "phx_close"
        assert "reader" in witness.receive()[4]["leaves"]

        # The worker may finish after the client reuses both references.
        # The original job keeps the only join slot through cancellation.
        before = stats(port)
        reader.send(join_request("lost", 5000))
        joining(port)
        reader.send(["old", "stale", SLOW, "phx_leave", {}])
        reader.send(["1", "cancel", SLOW, "phx_leave", {}])
        answer(reader, "cancel")
        after = until(port, lambda s: s["pending"] == 0, timeout=2)
        assert after["cancelled"] == before["cancelled"] + 1
        reader.send(join_request("new"))
        assert joined_slow(reader, "reader", "new") == {"reader", "witness"}
        assert "reader" in witness.receive()[4]["joins"]
    with Client(port, "lost") as abandoned:
        abandoned.send(join_request("abandoned", 5000))
        joining(port)
    until(port, lambda s: s["pending"] == 0, timeout=2)
    with Client(port, "lost") as connected:
        connected.send(join_request("back"))
        assert joined_slow(connected, "lost", "back") == {"lost"}
    for name, reason in (("blocked", "denied"), ("restricted", "owner denied")):
        with Client(port, name) as denied:
            denied.send(join_request("denied"))
            answer(denied, "1", error=reason)
            denied.send(event("before", topic=SLOW))
            answer(denied, "before", error="unmatched topic")
            join(denied)


def poll_join(port):
    status, token, _ = poll(port, "name=poller")
    assert status == 410
    query = "token=" + token
    beat = [None, "beat", "phoenix", "heartbeat", {}]
    # A prepared long-poll batch starts authorization but cannot use the
    # pending channel as an application event target in the same turn.
    assert poll(port, query, join_request("pending", 5000), event("early", topic=SLOW), beat)[0] == 200
    joining(port)
    early, heartbeat = poll(port, query)[2]
    assert_reply(early, "early", "error")
    assert early[4]["response"]["reason"] == "unmatched topic"
    assert_reply(heartbeat, "beat")
    assert poll(port, query, ["1", "cancel", SLOW, "phx_leave", {}])[0] == 200
    assert_reply(poll(port, query)[2][0], "cancel")
    until(port, lambda s: s["pending"] == 0, timeout=2)
    assert poll(port, query, join_request("renewed"))[0] == 200
    ack, presence = poll(port, query)[2]
    assert_reply(ack, "1")
    assert ack[4]["response"] == {"reader": "poller", "label": "renewed"}
    assert presence[3] == "presence_state" and set(presence[4]) == {"poller"}


def limits(binary):
    with listener(binary, BLOOD_WORK_TIMEOUT_MS="350", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "reader") as reader:
            join(reader)
            reader.send(event("late", 5000, "announce"))
            answer(reader, "late", error="timeout")
            until(port, lambda s: s["pending"] == 0)
            reader.send(event("large", label="x" * 1500))
            answer(reader, "large", error="result too large")
            reader.send(event("ok"))
            answer(reader, "ok", "reader")
            sample = stats(port)
            assert sample["timed_out"] == 1 and sample["too_large"] == 1
            reader.send(join_request("late", 5000))
            answer(reader, "1", error="timeout")
            until(port, lambda s: s["pending"] == 0)
            reader.send(join_request("x" * 1500))
            answer(reader, "1", error="result too large")
            until(port, lambda s: s["pending"] == 0)
            reader.send(join_request("ok"))
            assert joined_slow(reader, "reader", "ok") == {"reader"}
            sample = until(port, lambda s: s["pending"] == 0)
            assert sample["timed_out"] == 2 and sample["too_large"] == 2


def read_timings(port, key):
    status, raw, headers = http_request(port, "/timings", headers={"Authorization": "Bearer " + key})
    assert status == 200 and headers["Cache-Control"] == "no-store"
    report = json.loads(raw)
    assert set(report) == {"connect", "join", "event"}
    for row in report.values():
        assert set(row) == {"callbacks", "callback_ns", "max_callback_ns",
                            "worker_samples", "worker_delay_ms", "max_worker_delay_ms"}
        assert all(type(value) is int and value >= 0 for value in row.values())
        assert row["callbacks"] == row["worker_samples"]
        assert row["callback_ns"] >= row["max_callback_ns"]
        assert row["worker_delay_ms"] >= row["max_worker_delay_ms"]
    return report


def timings(binary):
    key = secrets.token_urlsafe(32)
    for enabled, admin in (("0", key), ("1", "")):
        with listener(binary, BLOOD_WORK_TIMINGS=enabled, BLOOD_WORK_ADMIN=admin, BLOOD_SOCKET_TOKEN="") as (port, _):
            assert http_request(port, "/timings")[0] == 404
    with listener(binary, BLOOD_WORK_TIMINGS="1", BLOOD_WORK_CONNECTS="1", BLOOD_WORK_TIMEOUT_MS="7000",
                  BLOOD_WORK_ADMIN=key, BLOOD_SOCKET_TOKEN="") as (port, _):
        assert http_request(port, "/timings")[0] == 403
        assert http_request(port, "/timings", headers={"Authorization": "Bearer wrong"})[0] == 403
        assert not any(any(row.values()) for row in read_timings(port, key).values())
        # A preliminary lookup runs even when the owner refuses its decision.
        with Client(port, "restricted_connect", status=403):
            pass
        with Client(port, "SensitiveReader&connect_delay=35") as reader:
            reader.send(join_request("SensitiveJoin", 45))
            assert joined_slow(reader, "SensitiveReader", "SensitiveJoin") == {"SensitiveReader"}
            reader.send(event("direct", kind="direct", topic=SLOW))
            answer(reader, "direct", "SensitiveReader")
            reader.send([None, "beat", "phoenix", "heartbeat", {}])
            answer(reader, "beat")
            reader.send(event("SensitiveEvent", 30, topic=SLOW))
            answer(reader, "SensitiveEvent", "SensitiveReader")
            reader.send(["1", "left", SLOW, "phx_leave", {}])
            answer(reader, "left")
            assert reader.receive()[3] == "phx_close"
        first = read_timings(port, key)
        assert [first[group]["callbacks"] for group in ("connect", "join", "event")] == [2, 1, 1]
        assert all(row["max_callback_ns"] >= 1_000_000 for row in first.values())
        status, token, _ = poll(port, "name=SensitivePoll")
        assert status == 410
        query = "token=" + token
        assert poll(port, query, join_request("SensitivePoll"))[0] == 200
        until(port, lambda s: s["pending"] == 0)
        ack, state = poll(port, query)[2]
        assert_reply(ack, "1")
        assert state[3] == "presence_state"
        # One POST dispatches two same-membership jobs and one busy reply.
        # The second job waits for the first. Polling for replies adds no sample.
        assert poll(port, query, event("first", 300, topic=SLOW), event("queued", topic=SLOW),
                    event("excess", topic=SLOW))[0] == 200
        totals = until(port, lambda s: s["pending"] == 0)
        assert totals["rejected"] == 1 and "timings" not in totals
        busy, completed, queued = poll(port, query)[2]
        assert_reply(busy, "excess", "error")
        assert busy[4]["response"]["reason"] == "busy"
        assert_reply(completed, "first")
        assert_reply(queued, "queued")
        last = read_timings(port, key)
        assert [last[group]["callbacks"] for group in ("connect", "join", "event")] == [3, 2, 3]
        assert last["event"]["max_worker_delay_ms"] > 0
        for group, row in last.items():
            assert row["callback_ns"] >= first[group]["callback_ns"]


def revocation(binary):
    key = secrets.token_urlsafe(32)
    with listener(binary, BLOOD_WORK_ADMIN=key, BLOOD_SOCKET_TOKEN="") as (port, _):
        def revoke(name):
            status, _, _ = http_request(port, "/revoke/" + name, "POST",
                                        headers={"Authorization": "Bearer " + key})
            assert status == 204

        assert http_request(port, "/revoke/member", "POST")[0] == 403
        with Client(port, "witness") as witness:
            join(witness)
            with Client(port, "member") as member:
                join(member)
                assert "member" in witness.receive()[4]["joins"]
                member.send(event("revoked", 600, "announce"))
                running(port)
                revoke("member")
                assert struct.unpack(">H", member.receive(8))[0] == 1008
                assert "member" in witness.receive()[4]["leaves"]
            with Client(port, "member", status=403):
                pass
            status, token, _ = poll(port, "name=other")
            assert status == 410
            query = "token=" + token
            assert poll(port, query, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
            assert poll(port, query)[0] == 200
            assert "other" in witness.receive()[4]["joins"]
            assert poll(port, query, event("poll", 500, "announce"))[0] == 200
            running(port)
            revoke("other")
            until(port, lambda s: s["pending"] == 0)
            assert poll(port, query)[0] == 403
            assert "other" in witness.receive()[4]["leaves"]
            witness.send(event("last", kind="announce"))
            answer(witness, "last")
            assert witness.receive()[4]["label"] == "last"
        with Client(port, "pending") as member:
            member.send(join_request("revoked", 800))
            joining(port)
            revoke("pending")
            assert struct.unpack(">H", member.receive(8))[0] == 1008
        until(port, lambda s: s["pending"] == 0)
        with Client(port, "pending", status=403):
            pass
        status, token, _ = poll(port, "name=waiting")
        assert status == 410
        query = "token=" + token
        assert poll(port, query, join_request("late", 800))[0] == 200
        joining(port)
        revoke("waiting")
        until(port, lambda s: s["pending"] == 0)
        assert poll(port, query)[0] == 403


def peer_limit(binary):
    with listener(binary, BLOOD_WORK_PER_PEER="1", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "reader") as reader:
            join(reader)
            join(reader, topic="room:second")
            # The same public name on another session has its own budget.
            status, token, _ = poll(port, "name=reader")
            assert status == 410
            query = "token=" + token
            for topic in ("room:third", "room:fourth"):
                assert poll(port, query, ["1", "1", topic, "phx_join", {}])[0] == 200
                assert_reply(poll(port, query)[2][0], "1")
            reader.send(event("held", 1100))
            running(port)
            reader.send(event("other", topic="room:second"))
            answer(reader, "other", error="busy")
            reader.send(join_request("join"))
            answer(reader, "1", error="busy")
            assert poll(port, query, event("free", topic="room:third"))[0] == 200
            assert_reply(poll(port, query)[2][0], "free")
            assert stats(port)["active"] == 1
            answer(reader, "held", "reader")

            assert poll(port, query, event("first", 900, topic="room:third"),
                        event("busy", topic="room:fourth"), join_request("join"))[0] == 200
            running(port)
            denied = poll(port, query)[2]
            assert len(denied) == 2
            for reply, ref in zip(denied, ["busy", "1"]):
                assert_reply(reply, ref, "error")
                assert reply[4]["response"]["reason"] == "busy"
            reader.send(event("other", topic="room:second"))
            answer(reader, "other", "reader")
            sample = stats(port)
            assert sample["peer_rejected"] == sample["rejected"] == 4
            assert sample["active"] == 1
            until(port, lambda s: s["pending"] == 0)
            assert_reply(poll(port, query)[2][0], "first")
            assert poll(port, query, event("retry", topic="room:fourth"))[0] == 200
            assert_reply(poll(port, query)[2][0], "retry")


def topic_limit(binary):
    """Several authorized clients in one room leave a worker for a sibling topic."""
    with listener(binary, BLOOD_WORK_PER_TOPIC="1", BLOOD_WORK_PER_PEER="2",
                  BLOOD_WORK_TIMEOUT_MS="45000", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "leader") as leader, Client(port, "visitor") as visitor:
            other = "room:slow_2"
            join(visitor, topic=other)
            leader.send(join_request("first"))
            assert joined_slow(leader, "leader", "first") == {"leader"}
            status, token, _ = poll(port, "name=poller")
            assert status == 410
            query = "token=" + token
            assert poll(port, query, join_request("second"))[0] == 200
            ack, state = poll(port, query)[2]
            assert_reply(ack, "1")
            assert set(state[4]) == {"leader", "poller"}
            assert "poller" in leader.receive()[4]["joins"]

            # One WebSocket holds the room, even across the poller's
            # distinct HTTP requests and a third client's join attempt.
            leader.send(event("hold", 30000, topic=SLOW))
            running(port)
            assert poll(port, query, event("wait", topic=SLOW))[0] == 200
            refused = poll(port, query)[2][0]
            assert_reply(refused, "wait", "error")
            assert refused[4]["response"] == {"reason": "busy"}
            visitor.send(join_request("not yet"))
            answer(visitor, "1", error="busy")
            visitor.send(event("other", topic=other))
            answer(visitor, "other", "visitor")
            assert stats(port)["active"] == 1
            leader.send(["1", "leave", SLOW, "phx_leave", {}])
            answer(leader, "leave")
            assert leader.receive()[3] == "phx_close"
            assert "leader" in poll(port, query)[2][0][4]["leaves"]
            until(port, lambda s: s["pending"] == 0)

            # Retry after cancellation. This time the poll session holds
            # the slot and a sibling on the refused socket still runs.
            visitor.send(join_request("now"))
            assert joined_slow(visitor, "visitor", "now") == {"visitor", "poller"}
            assert "visitor" in poll(port, query)[2][0][4]["joins"]
            assert poll(port, query, event("hold", 30000, topic=SLOW))[0] == 200
            running(port)
            visitor.send(event("blocked", topic=SLOW))
            answer(visitor, "blocked", error="busy")
            visitor.send([None, "beat", "phoenix", "heartbeat", {}])
            answer(visitor, "beat")
            visitor.send(event("sibling", topic=other))
            answer(visitor, "sibling", "visitor")
            active = stats(port)
            assert active["topic_rejected"] == active["rejected"] == 3
            assert active["active"] == 1 and active["peer_rejected"] == 0
            assert poll(port, query, ["1", "cancel", SLOW, "phx_leave", {}])[0] == 200
            reply, closed = poll(port, query)[2]
            assert_reply(reply, "cancel")
            assert closed[3] == "phx_close"
            assert "poller" in visitor.receive()[4]["leaves"]
            done = until(port, lambda s: s["pending"] == 0)
            assert done["cancelled"] == 2
            visitor.send(event("reused", topic=SLOW))
            answer(visitor, "reused", "visitor")


def compact_inputs(binary):
    with listener(binary, BLOOD_WORK_INPUT_BYTES="220", BLOOD_WORK_PER_PEER="3",
                  BLOOD_WORK_LIMIT="4", BLOOD_WORK_PER_CHANNEL="3", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "reader") as reader:
            join(reader)
            reader.send(event("held", 800))
            running(port)
            reader.send(event("next", kind="store"))
            sample = until(port, lambda s: s["pending"] == 2)
            assert 0 < sample["input_bytes"] <= 220
            reader.send(event("too_many", label="x" * 100))
            answer(reader, "too_many", error="busy")
            assert stats(port)["input_rejected"] == 1
            answer(reader, "held", "reader")
            value = reader.receive()
            assert_reply(value, "next")
            assert value[4]["response"] == {}
            reader.send(event("last", kind="store"))
            value = reader.receive()
            assert_reply(value, "last")
            assert value[4]["response"] == {"label": "next"}
            assert stats(port)["input_bytes"] == 0
            reader.send(join_request("x" * 256))
            answer(reader, "1", error="busy")
            reader.send(join_request("profile"))
            assert joined_slow(reader, "reader", "profile") == {"reader"}
            assert stats(port)["input_rejected"] == 2
        status, token, _ = poll(port, "name=poller")
        assert status == 410
        query = "token=" + token
        assert poll(port, query, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
        assert_reply(poll(port, query)[2][0], "1")
        assert poll(port, query, event("huge", label="y" * 500), event("ok"))[0] == 200
        received = poll(port, query)[2]
        if len(received) == 1:
            received.extend(poll(port, query)[2])
        assert len(received) == 2
        assert_reply(received[0], "huge", "error")
        assert received[0][4]["response"] == {"reason": "busy"}
        assert_reply(received[1], "ok")
        final = until(port, lambda s: s["pending"] == 0)
        assert final["input_bytes"] == 0 and final["peak_input_bytes"] <= 220
        assert final["input_rejected"] == final["rejected"] == 3
    with listener(binary, BLOOD_WORK_CONNECTS="1", BLOOD_WORK_INPUT_BYTES="1024", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "reader&extra=" + "x" * 1200, status=503):
            pass
        assert poll(port, "name=reader&extra=" + "x" * 1200) == (500, "", [])
        assert stats(port)["input_rejected"] == 2
        with Client(port, "reader") as accepted:
            join(accepted)
        assert stats(port)["input_bytes"] == 0


def connecting(port):
    return until(port, lambda s: s["connecting"] == 1 and s["active"] >= 1)


def waiting_handshake(port, transport, name="pending", delay=12000):
    conn = socket.create_connection((HOST, port), timeout=5)
    upgrade = ("Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
               "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n" if transport == "websocket" else "")
    conn.sendall((f"GET /socket/{transport}?name={name}&vsn=2.0.0&connect_delay={delay} HTTP/1.1\r\n"
                  f"Host: {HOST}:{port}\r\nOrigin: http://{HOST}:{port}\r\n{upgrade}\r\n").encode())
    return conn


def admission(binary):
    key = secrets.token_urlsafe(32)
    with listener(binary, BLOOD_WORK_CONNECTS="1", BLOOD_WORK_TIMEOUT_MS="16000",
                  BLOOD_WORK_ADMIN=key, BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "reader") as reader:
            join(reader)
            for transport in ("websocket", "longpoll"):
                before = stats(port)
                with waiting_handshake(port, transport) as waiting:
                    connecting(port)
                    reader.send([None, "pulse", "phoenix", "heartbeat", {}])
                    answer(reader, "pulse")
                    reader.send(event("parallel"))
                    answer(reader, "parallel", "reader")
                    assert http_request(port, "/health")[:2] == (200, b"ok")
                    with Client(port, "busy", status=503):
                        pass
                    assert poll(port, "name=busy") == (500, "", [])
                    assert stats(port)["connecting"] == 1
                    assert not select.select([waiting], [], [], 0)[0], "early handshake response"
                after = until(port, lambda s: s["pending"] == 0, timeout=2)
                assert after["cancelled"] == before["cancelled"] + 1
                assert after["rejected"] == before["rejected"] + 2
            beat = [None, "pipelined", "phoenix", "heartbeat", {}]
            with Client(port, "pending&connect_delay=50", prefix=frame(beat)) as accepted:
                answer(accepted, "pipelined")
            status, token, messages = poll(port, "name=pending&connect_delay=50")
            assert status == 410 and len(token) == 32 and not messages
            assert poll(port, "token=" + token, beat)[0] == 200
            assert_reply(poll(port, "token=" + token)[2][0], "pipelined")
            # A proposed subject can fit the worker response but still
            # fail the authoritative display-name policy on the owner.
            with Client(port, "x" * 32):
                pass
            for name in ("blocked_connect", "restricted_connect", "x" * 33):
                with Client(port, name, status=403):
                    pass
                assert poll(port, "name=" + name) == (403, "", [])
            assert stats(port)["too_large"] == 0
            huge = "x" * 1600
            with Client(port, huge, status=503):
                pass
            assert poll(port, "name=" + huge) == (500, "", [])
            assert stats(port)["too_large"] == 2
            with ThreadPoolExecutor(max_workers=1) as workers:
                for transport in ("websocket", "longpoll"):
                    name = "revoked_" + transport
                    query = name + "&connect_delay=500"
                    if transport == "websocket":
                        request = workers.submit(Client, port, query, status=403)
                    else:
                        request = workers.submit(poll, port, "name=" + query)
                    connecting(port)
                    assert http_request(port, "/revoke/" + name, "POST",
                                        headers={"Authorization": "Bearer " + key})[0] == 204
                    if transport == "websocket":
                        request.result().close()
                    else:
                        assert request.result() == (403, "", [])
                    assert stats(port)["connecting"] == 0
    with listener(binary, BLOOD_WORK_CONNECTS="1", BLOOD_WORK_TIMEOUT_MS="150", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "late&connect_delay=3000", status=503):
            pass
        until(port, lambda s: s["pending"] == 0)
        assert poll(port, "name=late&connect_delay=3000") == (500, "", [])
        final = until(port, lambda s: s["pending"] == 0)
        assert final["timed_out"] == 2 and final["completed"] == 0
        with Client(port, "late") as retry:
            join(retry)
    with listener(binary, BLOOD_WORK_CONNECTS="2", BLOOD_WORK_TIMEOUT_MS="16000",
                  BLOOD_SOCKET_TOKEN="", capture_output=True, BLOOD_WORK_LIFECYCLE="1") as (port, process):
        with waiting_handshake(port, "websocket") as ws, waiting_handshake(port, "longpoll") as lp:
            running(port, 2)
            process.terminate()
            # Both lookup tickets are lost before final admission.
            assert_lifecycle(process)
            assert ws.recv(1) == lp.recv(1) == b""


def public_refusals(binary):
    endpoint = "/socket/websocket?vsn=2.0.0&name=reader"
    cases = [
        ("subscribers", 401, b"Subscription required"),
        ("preview", 429, b"Preview busy"),
        ("archived", 404, b"Unavailable edition"),
        ("private-unsupported-value", 403, b""),
    ]
    with listener(binary, BLOOD_WORK_ERRORS="0", BLOOD_SOCKET_TOKEN="") as (port, _):
        with Client(port, "reader", extra_headers=[("X-Demo-Edition", "preview")]) as reader:
            join(reader)
    for workers in ("0", "1"):
        with listener(binary, BLOOD_WORK_CONNECTS=workers, BLOOD_WORK_ERRORS="1",
                      BLOOD_SOCKET_TOKEN="") as (port, _):
            headers = {
                "Upgrade": "websocket", "Connection": "Upgrade",
                "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version": "13",
                "Sec-WebSocket-Protocol": "phoenix", "Origin": f"http://{HOST}:{port}",
                "Cookie": "session=do-not-echo",
            }
            for value, expected, body in cases:
                field = {"X-Demo-Edition": value}
                code, data, reply = http_request(port, endpoint, headers=headers | field)
                assert (code, data) == (expected, body), (code, data)
                assert reply.get("Retry-After") == ("30" if expected == 429 else None)
                assert reply.get("WWW-Authenticate") == ("Bearer" if expected == 401 else None)
                assert "Sec-WebSocket-Accept" not in reply and "Sec-WebSocket-Protocol" not in reply
                assert "do-not-echo" not in str(reply) and value not in str(reply)
                if body:
                    assert reply["Content-Type"].startswith("text/plain")
                    assert reply["Cache-Control"] == "no-store"
                    assert reply["X-Content-Type-Options"] == "nosniff"
                code, data, reply = http_request(port, endpoint.replace("websocket", "longpoll"), headers=field)
                assert code == 200 and json.loads(data) == {"status": 403, "token": "", "messages": []}
                assert "Retry-After" not in reply and "WWW-Authenticate" not in reply
            fallback = headers | {"X-Demo-Edition": "preview"}
            for change, status in [({"Origin": "http://other.invalid"}, 403),
                                   ({"Sec-WebSocket-Key": "bad"}, 400),
                                   ({"Sec-WebSocket-Version": "12"}, 426)]:
                code, data, reply = http_request(port, endpoint, headers=fallback | change)
                assert code == status and b"Preview" not in data and "Retry-After" not in reply
            assert stats(port)["pending"] == 0
            with Client(port, "reader", extra_headers=[("X-Demo-Edition", "standard")]) as accepted:
                join(accepted)


def socket_assigns(binary):
    def preferred(ref, delay=0):
        return ["1", ref, SLOW, "lookup", {"use_preference": True, "large_print": False, "delay": delay}]

    def encoded_size(value):
        return len(json.dumps(value, separators=(",", ":")).encode())

    with listener(binary, BLOOD_WORK_CONNECTS="1", BLOOD_WORK_INPUT_BYTES="8192",
                  BLOOD_WORK_TIMEOUT_MS="8000", BLOOD_SOCKET_TOKEN="") as (port, _):
        assert poll(port, "name=reader&edition=unknown") == (403, "", [])
        with Client(port, "reader&edition=large") as reader:
            reader.send(["1", "1", SLOW, "phx_join", {"use_preference": True}])
            assert joined_slow(reader, "reader", "Large print") == {"reader"}
            # Same identity, different transport, separate connection preferences.
            status, token, _ = poll(port, "name=reader&edition=compact")
            assert status == 410
            query = "token=" + token
            fast = "room:fast"
            assert poll(port, query, ["2", "2", fast, "phx_join", {"use_preference": True}])[0] == 200
            ack, state = poll(port, query)[2]
            assert_reply(ack, "2")
            assert ack[4]["response"] == {"reader": "reader", "label": "Compact"}
            assert state[3] == "presence_state" and "large_print" not in json.dumps(state)
            reader.send(["1", "now", SLOW, "direct", {"use_preference": True}])
            direct = reader.receive()
            assert_reply(direct, "now")
            assert direct[4]["response"] == {"reader": "reader", "label": "Large print"}

            # Each queued job pays for one snapshot even while the later
            # callback waits for the already-running one to finish.
            ordered = [preferred("a", 850), preferred("b")]
            for frame_data in ordered:
                reader.send(frame_data)
            current = until(port, lambda s: s["pending"] == 2)
            expected = sum(len("reader") + sum(len(item) for item in packet[:4]) +
                           encoded_size(packet[4]) + encoded_size({"large_print": True}) for packet in ordered)
            assert current["input_bytes"] == expected, (current, expected)
            for packet in ordered:
                reply = reader.receive()
                assert_reply(reply, packet[1])
                assert reply[4]["response"] == {"reader": "reader", "label": "Large print"}
            assert until(port, lambda s: s["pending"] == 0)["input_bytes"] == 0

        push = ["2", "3", fast, "lookup", {"use_preference": True, "large_print": True}]
        assert poll(port, query, push)[0] == 200
        reply = poll(port, query)[2][0]
        assert_reply(reply, "3")
        assert reply[4]["response"] == {"reader": "reader", "label": "Compact"}


def admission_expiry(binary):
    with listener(binary, BLOOD_WORK_IDLE_MS="1100", BLOOD_WORK_TIMEOUT_MS="7000",
                  BLOOD_SOCKET_TOKEN="", capture_output=True, BLOOD_WORK_LIFECYCLE="1") as (port, process):
        for code in [1000, 1001]:
            with Client(port, "reader") as reader:
                reader.send(join_request("abandoned", 5000))
                previous = joining(port)
                if code == 1000:
                    reader.send(struct.pack(">H", code), 8)
                assert struct.unpack(">H", reader.receive(8))[0] == code
            released = until(port, lambda s: s["pending"] == 0)
            assert released["cancelled"] == previous["cancelled"] + 1
            assert released["timed_out"] == 0

        status, token, _ = poll(port, "name=reader")
        assert status == 410
        query = "token=" + token
        assert poll(port, query, join_request("idle", 5000))[0] == 200
        previous = joining(port)
        released = until(port, lambda s: s["pending"] == 0)
        assert released["cancelled"] == previous["cancelled"] + 1
        assert released["timed_out"] == 0 and released["joining"] == 0
        assert poll(port, query) == (410, "", [])

        # Reuse the identity and both client references after all three
        # retirements. Neither a phantom device nor a held slot remains.
        with Client(port, "reader") as reader:
            reader.send(join_request("back"))
            assert joined_slow(reader, "reader", "back") == {"reader"}
            process.terminate()
            assert struct.unpack(">H", reader.receive(8))[0] == 1001
            assert_lifecycle(process, websockets=3, polls=1, transport=2, expired=1, shutdown=1)


def shutdown(binary):
    with listener(binary, BLOOD_WORK_TIMEOUT_MS="15000", BLOOD_SOCKET_TOKEN="", BLOOD_WORK_CONNECTS="1",
                  capture_output=True, BLOOD_WORK_LIFECYCLE="1") as (port, process):
        # Neither a rejected lookup nor an owner refusal opens a socket.
        with Client(port, "restricted_connect", status=403):
            pass
        assert poll(port, "name=blocked_connect") == (403, "", [])
        # The unjoined poll still needs cleanup, just like an active
        # WebSocket with a committed channel and an in-flight join.
        assert poll(port, "name=guest&edition=compact")[0] == 410
        with Client(port, "reader&edition=large") as reader:
            join(reader)
            reader.send(event("pending", 11000))
            running(port)
            reader.send(join_request("unfinished", 11000))
            running(port, 2)
            process.terminate()
            assert struct.unpack(">H", reader.receive(8))[0] == 1001
            assert_lifecycle(process, websockets=1, polls=1, assigned=2, released=2, shutdown=2)


if __name__ == "__main__":
    binary = sys.argv[1]
    with listener(binary, BLOOD_WORK_TIMEOUT_MS="7000", BLOOD_SOCKET_TOKEN="") as (port, _):
        isolation(port)
        replacement(port)
        separate_memberships(port)
        recover(port)
        state_updates(port)
        independent_joins(port)
        poll_join(port)
    limits(binary)
    timings(binary)
    revocation(binary)
    admission(binary)
    public_refusals(binary)
    peer_limit(binary)
    topic_limit(binary)
    compact_inputs(binary)
    socket_assigns(binary)
    admission_expiry(binary)
    shutdown(binary)
    print("Passed channel work isolation, admission, phase timing, ordering, lifetime checks, timeouts and shutdown.")

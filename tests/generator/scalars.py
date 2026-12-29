"""Exact decimal, Base64 bytes, local civil times and UTC microseconds."""

from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory

from fields import User, issues
from fresh import describe, eagle, listener, request


def create(root):
    eagle(root, "new", "ledger_app", "--split", "--typed")
    app = root / "ledger_app"
    eagle(app, "gen.resource", "Finance", "Bill", "bills", "amount:decimal:unique", "tax:decimal",
          "label_data:binary", "due_at:datetime", "cutoff:time", "charge_at:time_usec",
          "starts_at:naive_datetime_usec", "ends_at:utc_datetime_usec", "note_data:binary:redact")
    eagle(app, "gen.embedded", "Schedule", "day:date", "expected:time_usec")
    return app


def exercise(app, binary):
    fields = describe(app, "openapi", "--app", binary)["components"]["schemas"]["Bill"]["properties"]
    assert fields["amount"]["type"] == "string" and "38 digits" in fields["amount"]["description"]
    assert fields["ends_at"]["format"] == "date-time"
    assert fields["label_data"]["maxLength"] == 16384 and "note_data" not in fields
    amount = "9007199254740993.000000000001"
    payload = {"amount": "+00" + amount + "00", "tax": "-000.00",
               "label_data": b64encode(bytes(range(256))).decode(), "note_data": "AQI=",
               "due_at": "2024-02-29 21:00", "cutoff": "15:30", "charge_at": "12:00:59.09",
               "starts_at": "2500-06-01T10:11:12.345", "ends_at": "2024-03-01T00:30:00.001+02:00"}
    expected = {"amount": amount, "tax": "0", "label_data": payload["label_data"],
                "due_at": "2024-02-29T21:00:00", "cutoff": "15:30:00", "charge_at": "12:00:59.090000",
                "starts_at": "2500-06-01T10:11:12.345000", "ends_at": "2024-02-29T22:30:00.001000Z"}
    with listener(app, binary) as port:
        user = User(port)
        row, tag = user.call("POST", "bills", payload, status=201)
        assert row == {**expected, "id": row["id"], "version": 1}
        path = "bills/" + str(row["id"])
        assert user.call("GET", path) == (row, tag)
        failed, _ = user.call("POST", "bills", {**payload, "amount": amount}, status=422)
        assert ("amount", "unique") in issues(failed)
        for field, samples in {
            "tax": [".1", "42.", "1e5", "1..5", "+", "-１", "1" * 39],
            "label_data": ["AQI", "AQ?=", "AAB=", "A" * 16388],
            "due_at": ["2023-02-29T00:00:00", "2024-02-29T00:00:00Z"],
            "cutoff": ["24:00:00", "08:60:00", "08:30:60", "11:59:20.1"],
            "charge_at": ["07:10:20.1234567", "00:00:00."],
            "starts_at": ["2024-02-29T24:30:01.1"],
            "ends_at": ["2024-02-29T15:30:00", "2024-02-29T15:30:00.0000001Z"],
        }.items():
            for value in samples:
                rejected, _ = user.call("PATCH", path, {field: value}, status=422, tag=tag)
                assert any(key == field for key, _ in issues(rejected)), (field, len(value))
        updated, latest = user.call("PATCH", path, {"tax": "-0.00100"}, tag=tag)
        assert updated == {**row, "tax": "-0.001", "version": 2}
        status, _, page = request(port, "GET", "/bills/new")
        assert status == 200 and b"Decimal string" in page and b"Base64" in page
    with listener(app, binary) as port:
        assert User(port).call("GET", path) == (updated, latest)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp))
        eagle(app, "deps")
        eagle(app, "check", "--frozen")
        eagle(app, "build", "--frozen")
        exercise(app, app / "build" / "ledger_app")
        assert "failed=0" in eagle(app, "test", "--frozen")
        print("Verified decimal precision, strict bytes, leap days and local and UTC time handling")

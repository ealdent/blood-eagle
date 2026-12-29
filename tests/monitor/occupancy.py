"""Exercise server-side slot accounting separately from active handlers."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from unittest.mock import patch

import listener


def exercise():
    with patch.dict(os.environ, BLOOD_OCCUPANCY="on"):
        with listener.running(4) as port:
            listener.check_delay(port)
            with closing(HTTPConnection(listener.HOST, port, timeout=5)) as conn:
                conn.request("GET", "/metrics.json")
                state = json.loads(conn.getresponse().read())
                slots = state["occupancy"]
                # Two workers, plus one request behind them. Inline health
                # does not count. Only our own probe can still be in flight.
                assert slots["peak_in_flight"] == 3 and slots["in_flight"] in (0, 1), slots
                assert state["admission"]["refused"] == 0
                conn.request("GET", "/metrics")
                text = conn.getresponse().read().decode()
                assert "blood_eagle_worker_peak_in_flight 3\n" in text
                assert "blood_eagle_worker_in_flight " in text
                conn.request("GET", "/")
                doc = conn.getresponse().read().decode()
                assert "Worker requests in flight" in doc and "peak 3." in doc
        with listener.running(4, delay=150) as port:
            listener.check_expiry(port)
            with closing(HTTPConnection(listener.HOST, port, timeout=5)) as conn:
                conn.request("GET", "/metrics.json")
                state = json.loads(conn.getresponse().read())
                assert state["expiry"]["count"] == 1
                slots = state["occupancy"]
                assert slots["peak_in_flight"] == 3 and slots["in_flight"] in (0, 1), slots
    print("Verified waiting and active worker tickets, collection, expiry and inline health.")


if __name__ == "__main__":
    exercise()

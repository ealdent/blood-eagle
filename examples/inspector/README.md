# Inspect local socket activity

Start the [chat handler](../chat/rooms.blood) with read-only channel diagnostics on the same loopback port. Each HTTP worker renders a bounded copy. The socket owner continues handling WebSockets and long polls.

Use disposable credentials and data. This example uses HTTP on loopback. The inspector token is separate from the optional chat credential in `BLOOD_SOCKET_TOKEN`. Admin requests require a bearer token or HTTP Basic authentication. A basic-auth browser may retain credentials until you close its profile.

```sh
mkdir -p build
blood build inspector.main -o build/inspector
export BLOOD_INSPECT_TOKEN="$(openssl rand -hex 24)"
build/inspector
```

Visit [the dashboard](http://127.0.0.1:4140/_inspect) using the username `operator` and the token as its password. Use a private local browser profile. The dashboard works without JavaScript. Refresh for a new sample. `BLOOD_PORT` overrides port 4140. The default sample interval here is 100 ms, with room for 32 recent events and eight simultaneous long polls.

The [page](../../pkg/channels/diagnostics/view/page.blood) uses the same [dashboard frame](../../pkg/views/dashboard.blood)
as [Vitals](../monitor/), with the Beacon illustration, theme-aware symbols
and a stacked table layout on phones. The artwork stays inside the protected
document. No external images, scripts or fonts are fetched.

The example's WebSocket and long-poll paths match [chat](../chat/). Open the [snapshot](http://127.0.0.1:4140/_inspect.json) to correlate opaque socket and channel IDs. Inspect [Prometheus text](http://127.0.0.1:4140/metrics) for lifetime counts and aggregate gauges. For a CLI lookup in a shell with the same token, keep the credential out of the URL and the client command line.

```sh
printf 'Authorization: Bearer %s\n' "$BLOOD_INSPECT_TOKEN" |
  curl --silent --show-error --fail --header @- http://127.0.0.1:4140/_inspect.json
```

For comparison, `BLOOD_OBSERVE=0` omits the observer and all four administrative routes. The normal health check and chat remain available. No admin routes are installed by the [diagnostics package](../../pkg/channels/diagnostics/) itself.

## Inspect one socket

Use a local numeric socket ID from the inventory or recent events.
The protected `GET /_inspect/peers/{id}` asks the listener directly, so
an ID omitted from a truncated table still works. For example, to read
socket 7 with the token already in your environment, run this command
twice about 100 ms apart.

```sh
printf 'Authorization: Bearer %s\n' "$BLOOD_INSPECT_TOKEN" |
  curl --silent --show-error --include --header @- http://127.0.0.1:4140/_inspect/peers/7
```

HTTP 202 means the listener has a pending request. Retry the same path
after a sampling interval. HTTP 200 returns a connected socket. HTTP 404
with `result.status` equal to `Absent` means there was no such peer when
the owner sampled it. HTTP 400 rejects zero or malformed IDs. HTTP 429
means the eight lookup slots are occupied. Back off and bound retries.

Each answer has a monotonic `sampled_ms` timestamp. Check
`result.socket.memberships` for the committed total and
`result.pending_joins` for admissions still in progress. The
`result.joins` list pairs channel IDs with membership numbers, so
you can tell when a reader rejoined. Check `result.truncated` before
treating that list as complete. No raw topic or client fields are
included. The [meter](../../pkg/channels/diagnostics/#inspect-one-socket)
shares pending requests for a given ID. One operator can take the
answer before another. Request again if necessary.

To follow a membership back to its socket, substitute
`/_inspect/memberships/NUMBER` in the command. Use the membership field
from a returned join. The channel field can be shared across many
sockets. The same access check, retry behavior and shared limit apply.
The response shows only the matched join and marks the list truncated
if the socket has more. A departed membership returns 404 even if that
socket has already joined again.

## Reuse the display

On the dashboard select a socket number, then select one of its
membership numbers. Each report links to the owning socket and back
to the inventory. The page asks the browser to retry a pending lookup
once after a second. It works without JavaScript. If someone else
already took that sample, use **Refresh** to try again. This example
retains an unclaimed answer for five seconds. The JSON routes have
the same access checks and use the same eight slots.

The [HTTP handler](main.blood) checks the inspector credential, takes a
bounded snapshot and selects an export. The [socket dashboard](../../pkg/channels/diagnostics/view/)
renders the HTML from that same snapshot. A site can choose different
authorization, public paths or theme without changing the listener.

## Shutdown report

With observation enabled, set `BLOOD_WS_DRAIN_BATCH` to a positive group
size and use the [chat example's settings](../chat/) to adjust the delay
and budget. Stop the process with at least one WebSocket connected. After
the listener exits, the example writes one [aggregate report](../../pkg/channels/socket/#watching-a-drain)
to standard output. A second stop signal forces any remaining connections
closed and the report distinguishes those sockets. It contains only
counts, phase and timing. Ordinary operation and non-paced shutdown
produce no report on standard output.

## Verify and measure

```sh
python3 tests/chat/inspection.py build/inspector
npm --prefix tests/chat ci
CHROMIUM_PATH=/usr/bin/chromium python3 tests/chat/inspection_browser.py build/inspector
python3 tests/chat/inspection_bench.py build/inspector --samples 250 >build/inspection.json
```

The wire test joins two transports to a private room, causes failures and overload, checks redaction on each export, exercises bounded history and verifies completed and interrupted shutdown reports. Chromium checks desktop and phone widths with scripting disabled. The benchmark uses four runs of the same executable in off, on, on, off order. It records heartbeat and dispatch latency on both paths and samples authenticated exports with observation enabled. Linux also reports socket owner CPU time from the main thread's scheduler counters. Run on an otherwise idle host for comparisons.

To isolate allocation and dispatch costs, run the in-process comparison.

```sh
blood bench examples/inspector -k channel_ --samples 7 --min-ms 35 --json
```

The two dispatch cases run the same joined handler and consume its reply
and broadcast. The observed case also drains the hub's event batch. These
cases exclude the listener, meter lock, export and wire. The inventory case
copies 128 socket rows and 128 membership links. Compare it with
`channel_inspect_peer` and `channel_inspect_membership`, which look up
the final socket by its ID or by the number of its committed join.
Compare `channel_membership_observed` and
`channel_membership_detailed` to measure the cost of updating the
optional membership indexes on each join and leave.

In a seven-sample Blood 0.0.25 run on Linux, each single lookup used
one allocation and 32 bytes. The full inventory used two allocations
and 7,184 bytes. Reserving just one row in the reverse lookup brought
its result down from 72 bytes. A join and leave on an already warmed
socket used 37 allocations and 7,800 bytes in both modes. That case
reuses capacity. It excludes growth of the two indexes on first use.
Neither index is populated unless individual queries are enabled.

An initial per-turn drain allocated a new event vector every time. Returning
the consumed buffer to the owner removed that allocation. In the Blood
0.0.23 comparison both dispatch paths used seven allocations and 1,264
heap bytes per event. Reserving known row counts reduced the 128-socket
inventory from twelve allocations and 15,200 bytes to two allocations
and 7,184 bytes. These are allocator measurements for the in-process cases.
Network timings varied under concurrent builds.

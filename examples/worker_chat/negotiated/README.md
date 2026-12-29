# Channel workers on a shared TLS listener

This loopback example composes the [channel worker pool](../../../pkg/channels/workers/),
[secure wire](../../../pkg/channels/secure/) and
[HTTP/2 listener](../../../pkg/endpoint/http2/). Use disposable test data
and a short-lived localhost certificate. Blood's TLS implementation is
pre-alpha and unaudited.

```sh
mkdir -p build
blood build negotiated_chat.main --dev -o build/negotiated-chat
build/negotiated-chat localhost.pem localhost-key.pem
```

Connect to `https://localhost:4455/socket` with a Phoenix client. Set
`BLOOD_PORT` to change ports. Set `BLOOD_SOCKET_TOKEN` to require a matching
`authToken`. The demo uses self-selected public names. This shared credential
does not establish account identity.

The example accepts missing Origin for same-origin browser polls.
When present, an Origin must use HTTPS and match Host. To select an
explicit list and require Origin on every request, use the
[chat example's origin settings](../../chat/#browser-origin-settings).

The example also mounts `/readers/{reader}/socket`. Connect to
`/readers/ada/socket` to supply a display name through the path.
The lookup worker proposes the captured name. After the worker output
fits the result budget, the owner enforces the display-name policy and
rejects conflicting query names.
The browser check uses [these named paths](../../../pkg/channels/socket/#named-socket-paths)
for both transports. The HTTP/2 check also verifies that a poll token
cannot move to another path or reader.

Set `BLOOD_READER_ORIGIN=https://desk.example` to require a separate
exact Origin on reader paths, leaving the main `/socket` policy intact.
The negotiated test verifies this override on both a secure WebSocket
upgrade and HTTP/2 preflight, poll admission and resumption.

An HTTP/1.1 upgrade creates a secure WebSocket. Long polls can use
HTTP/1.1 or an HTTP/2 stream. Both transports share the [same worker
policy](../events.blood) and channel membership. Delaying a connection
with `params: {name: "reader", connect_delay: 500}` holds its reply until
the worker and owner both approve it. Other streams on that connection
can keep making progress. A pending HTTP/2 admission is cancelled on
stream reset or connection loss.

The pool allows two initial connection lookups and one pending slow
join across four workers. These limits leave an execution slot for a
channel event during a burst of slow admissions. The application also
bounds the total outstanding jobs at eight and allows two events per
channel. Use `GET /stats` for aggregate worker counts or `GET /health`
to check the ordinary HTTP path.

Set `BLOOD_H2_RESPONSE_BYTES` to adjust the HTTP/2 response limit
(default 1 MiB, minimum 512 bytes). The long-poll stream reserves
header space and sends complete ordered pages that fit the remaining
budget. Use `BLOOD_POLL_REPLY_BYTES` and `BLOOD_POLL_REPLY_PACKETS` to
[limit long-poll pages](../../../pkg/channels/socket/#bounding-a-long-poll-reply)
on both HTTP versions. Allow room for the largest single message,
including its envelope and any binary or text encoding.

The [chat listener's shutdown settings](../../chat/) apply to the
secure WebSocket side. `BLOOD_DRAIN_MS` defaults to the endpoint's 5000 ms
and controls both protocols. A pending HTTP/2 long poll expires as soon
as shutdown begins, even with later groups of WebSockets still open.

## Optional cross-owner polling

The listener stays local unless you explicitly set `BLOOD_POLL_PEERS`.
Use disposable data and the same application, public origin and socket
options on each listener. Each trusted peer can see resumed requests
including credentials, private command bodies and wire replies. Keep
request targets, headers and messages out of logs. The two listeners use
separate TLS identities for the public HTTP connection and private peer link.

A new GET always opens on its receiving listener. The owner alone runs
admission and channel workers and preserves the only copy of the session.
A trusted peer can forward later HTTP/1.1 or HTTP/2 GETs and POSTs to that
owner. Resetting one HTTP/2 stream cancels its request. An acknowledged
POST can still have effects if the reply is lost. Rejoin after an owner
restart. See [private routing and limits](../../../pkg/channels/cluster/#long-polling-across-listeners).

To run two listeners, first generate disposable peer identities from the
workspace root. Use the same short-lived localhost certificate and key
as in the single-listener example above.

```sh
python3 tests/cluster/identities.py build/negotiated-identities
```

Start each process separately. Put both behind one origin so each request
has the same public Host and Origin while the proxy chooses a listener.

```sh
BLOOD_NODE=1 BLOOD_PORT=4455 BLOOD_PEER_PORT=4251 BLOOD_PEERS=2=4252 BLOOD_POLL_PEERS=2 BLOOD_MESH_TLS=build/negotiated-identities/1 build/negotiated-chat localhost.pem localhost-key.pem
BLOOD_NODE=2 BLOOD_PORT=4456 BLOOD_PEER_PORT=4252 BLOOD_PEERS=1=4251 BLOOD_POLL_PEERS=1 BLOOD_MESH_TLS=build/negotiated-identities/2 build/negotiated-chat localhost.pem localhost-key.pem
```

Every direct peer must have an explicit private grant. This example keeps
ordinary broadcasts and Presence local by installing an empty topic list
for each peer. It rejects `BLOOD_MESH_ROUTES` in this mode. To share public
events across nodes, see [cluster chat](../../cluster_chat/).

## Verify

```sh
BLOOD_RT_LOCKDEP=strict node tests/cluster/negotiated.mjs build/negotiated-chat
BLOOD_RT_LOCKDEP=strict node tests/chat/negotiated.mjs build/negotiated-chat
npm --prefix tests/chat ci --ignore-scripts
CHROMIUM_PATH=/usr/bin/chromium BLOOD_RT_LOCKDEP=strict node tests/chat/negotiated.mjs build/negotiated-chat --browser
```

The cluster check creates temporary client-facing and peer identities. It
exercises two listeners with concurrent local and forwarded HTTP/2 polls,
a stream reset, an HTTP/1 wakeup, a slow join, isolated Presence and
owner shutdown. The two listeners use different optional
`BLOOD_V2_REQUIREMENT` ranges. Both accept `2.0.x`. Only the second
accepts `2.1.x`, so forwarding to the first rejects an otherwise valid
POST without consuming it. The test needs Python 3 and OpenSSL in
addition to Node.

The [control checks](../../../tests/chat/negotiated.mjs) also enable
`BLOOD_WS_CONTROLS=1` and [idle probes](../../../pkg/channels/socket/#websocket-controls-and-idle-probes).
They send a Ping through the worker adapter, keep an asynchronous join
alive with Pongs and leave a different probe unanswered while an HTTP/2
poll continues. In browser mode, the 1.4-second worker delays exceed the
250 ms idle interval and 900 ms reply budget combined. Chromium answers
the Ping automatically. The test verifies that the same WebSocket stays
connected across these delays.

The single-listener Node test creates a disposable certificate, verifies TLS and HTTP/2
negotiation, and checks admission overload, reset, transport loss,
reconnection, replies during slow work and staged WebSocket shutdown
alongside HTTP/2. A slow join on the last socket is still in flight when
the first close batch starts. The test checks that every socket receives
only the close frame. A separate run checks that all 12 heartbeat replies
fit ordered 512-byte pages, then verifies that an indivisible oversized
reply closes only its session. The optional Chromium test
pins that certificate's public key, loads the unmodified Phoenix client
and verifies that its long polls used HTTP/2 while WebSocket requests
share the port.

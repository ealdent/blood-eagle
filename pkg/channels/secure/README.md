# HTTPS and secure WebSocket on one port

**Use only disposable test identities and data.** Blood's
[TLS implementation](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/tls/README.md)
is pre-alpha and unaudited.

Provide the same `channels.SocketHandler` and `socket.Requests` layers as
the [cleartext socket server](../socket/). Call `secure.serve` with a
loopback port, a Blood `tls.TlsServer` and the normal socket settings. The
server consumes the identity and closes it on every exit. An application can
load temporary files through [https.load](../../endpoint/https/) or supply
its own identity source. See the [runnable example](../../../examples/secure_chat/).

```blood
let identity = https.load("localhost", certificate_path, key_path)?
secure.serve(4444, move identity, socket.Options { handshake_ms: 3000 })?
```

The listener accepts TLS 1.3 and HTTP/1.1. It permits the HTTP/1.1
application protocol or no negotiated protocol. An HTTP/1.1 upgrade on
this same connection enters WebSocket mode. Ordinary requests go to bounded
workers. Long polls, handshakes and WebSockets share the poller. There is no
HTTP/2, plaintext fallback, client certificate policy or automatic renewal
on this listener. The [HTTP/2 adapter](../../endpoint/http2/README.md)
can use the same encrypted wire on its own port with mandatory `h2` negotiation. Use `secure.Owner.negotiated`
with the combined listener to serve HTTP/2, HTTP/1.1 and WebSocket on one
port. The [negotiated chat example](../../../examples/worker_chat/negotiated/)
adds deferred admission and channel handlers to that configuration.

## Ownership and deadlines

The socket loop assigns dense timer slots. Each secure slot owns a linear
`tls.io.Handshake`, `tls.io.Stream` or closing `tls.io.Wire`. Only one owner
can drive a slot. A mutex protects the swap of a slot out and back, leaving
the network operations outside the critical section.

Handshake negotiation and reading the HTTP head each have a separate
`handshake_ms` budget. During negotiation the poller deregisters the
descriptor before advancing the handshake, since a failed advance closes
it immediately. Established streams remain registered until release.
A completed application write can still have pending encrypted bytes.
The loop drains these before reusing the HTTP connection or queuing the
TLS close alert. Outbound work is limited to 16 KiB of application data
per record. WebSocket and ordinary HTTP write deadlines cover the drain.
Timeouts or I/O errors abort the stream.

## Combining adapters

Create an `Owner.new(move identity)`, defer `owner.close()` and pass an
existing listener and signal watcher to `owner.serve_on`. Provide
`socket.Attachment.None` or an application attachment such as
[cluster.Attached](../cluster/) for trusted loopback links. TLS here
applies only to client connections. To protect the separate peer
transport, configure [authenticated links](../../pubsub/meshtls/).
Use [`cluster.AttachedChannels`](../cluster/#channel-recovery) with
the appropriate peer protection and channel handler to apply outgoing
close and rejoin decisions on replicated broadcasts.

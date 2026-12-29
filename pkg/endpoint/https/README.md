# HTTPS for local experiments

**Use only test data and test keys.** This package relies on [Blood's unaudited TLS implementation](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/tls/package.blood). It serves HTTP/1.1 over TLS 1.3. The [underlying listener](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/server.blood) does not support HTTP/2 or protocol upgrades on this path.

1. Provide the same exchange, worker handler, ticker, event hub and streaming pipe as [endpoint.run](../README.md). Open the signal watcher before creating any background tasks.
2. Call `https.load(name, certificate_path, key_path)` with PEM files for the DNS name. Supply a leaf-first chain and matching private key. The helper wipes its input key buffer and offers HTTP/1.1 by default. The optional fourth argument `.Http2` prepares an identity for the [separate HTTP/2 adapter](../http2/README.md). Choose `.Negotiate` to offer both protocols to that adapter. Use only the default for `https.run`. For multiple identities or a different source, construct a Blood `tls.TlsServer` directly.
3. Pass ownership to `https.run(move config, limits, signals, move identity)`. It closes the identity on startup errors, applies the server's handshake deadline and drains HTTP workers before returning. Release the watcher in the caller.

Import `https` with the same capabilities as `endpoint`. The TLS package requires the filesystem capability. When it is a direct dependency put that capability on the dependency edge. When it is transitive, inspect the graph and grant the path selected by Blood.

See [one application with three transports](../../../examples/transports/README.md).

## Keep a manager in the application

Use `https.run_managed(move server, move identity)` for a [profile-based endpoint](../MANAGEMENT.md) bound with `endpoint.bind`. Supply `endpoint.Manager`, `endpoint.Site`, `endpoint.Observer`, the usual networking and task services, and `std.sys.Random`. The manager runs in the caller. The listening task takes ownership of the server and identity. If loading an identity fails, close any server still owned by the caller.

The [rollout example](../../../examples/rollout/) switches route and body policies over an existing TLS connection. A request already queued keeps its matched route. An identity belongs to the whole listener lifetime. Switching profiles cannot replace it. Graceful shutdown closes the server and joins the workers before returning.

Use the default `.Http11` identity. [Blood's bound TLS server](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/server.blood#L953-L970) serves HTTP/1.1 with TLS 1.3. Negotiating HTTP/2 or upgrading a socket requires a [different adapter](../http2/). Test only with disposable keys and data.

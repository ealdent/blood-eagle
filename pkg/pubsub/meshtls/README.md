# Authenticated mesh peers

This optional adapter protects [mesh](../mesh/) links between Blood
processes on one machine or a private development network.

## Default loopback configuration

Each node has a private server key, a certificate signed by a
dedicated test authority and one distinct password per neighbor. The
ordinary HTTP and WebSocket listener has its own transport settings.

**Use disposable data and credentials only.** [Blood TLS 0.0.25](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/tls)
is pre-alpha and unaudited. The listener still binds IPv4 loopback. Every
admitted peer receives all exported publications by default. Set
[peer routes](../mesh/#restrict-a-link-to-selected-topics) to restrict
each link to specific topics.
Only use this on a machine where those processes and the identity files
are trusted.

## Private bind and dial addresses

To change the loopback default, set
[static peer addresses](../mesh/#static-peer-addresses) in the mesh
configuration. The TLS server name and per-neighbor password still
belong to the configured node ID. Changing an IP address must not
change which certificate identity the dialer expects. Restrict access
to trusted hosts. There is no fallback to unprotected links.

## Configure one owner

Supply a server DNS name, leaf-first certificate chain, matching
unencrypted private key and PEM trust anchors to `meshtls.from_pem`.
Use a distinct DNS name per node and require the corresponding DNS
subject alternative name on its certificate. Keep private keys and
passwords in access-controlled files outside the static asset root.
Wipe the key buffer once the owner is loaded.

For each neighbor, supply a `meshtls.Peer` with that node's ID,
certificate DNS name and a password of 32 unpadded base64url characters
as bytes. Generate this from 24 independent random bytes once per pair.
Only the two processes in that pair need the value. A malformed or
repeated password is rejected. Password entropy is the caller's
responsibility. Rotating a credential requires reloading both owners.

Set `mesh.Config.security` to `.Authenticated`. An authenticated topology
and a plain transport cannot be combined. The owner checks that the
configured local ID and peer set match its credentials when registering.
Provide one `meshtls.Encrypted(owner)` layer around the listener call,
borrowing `owner` as a function parameter. Defer `owner.close()` at the
caller's scope. The [chat example](../../../examples/cluster_chat/secure.blood)
uses `cluster.serve_using`. With a custom client wire, guard or workers,
choose [`cluster.AttachedChannels(active)`](../../channels/cluster/#channel-recovery)
and provide the channel handler when peer publications can close or
restart a local membership. For a pure receiver without that handler,
use `cluster.AttachedUsing(active)`. Both attachments need the same
peer protection layer.

For a custom poll loop, use `network.register_using(mut poll)?` and
`network.turn_using(mut poll, events, now_ms)`. Keep the same layer for
the entire lifetime. Call `network.finish_using()` before deregistering
and closing the mesh on an orderly stop. Close the protection owner
afterwards, even if registration or startup failed.

## Wire and limits

1. The lower-numbered node dials each pair. The peers negotiate
   [TLS 1.3](https://www.rfc-editor.org/rfc/rfc8446) with the required
   ALPN value `blood-eagle-mesh/1`. The client verifies the server's
   certificate path, time and configured name before sending a password.
2. Blood's TLS library currently supports server certificates only.
   The dialer sends a [SASL PLAIN](https://www.rfc-editor.org/rfc/rfc4616)
   initial response inside the encrypted stream. A two-byte big-endian
   length precedes an empty authorization identity, NUL, the canonical
   decimal node ID, NUL and the 32 ASCII password bytes. An initial
   response can span several records.
3. The receiver checks the configured lower ID and compares its pair
   password with `std.crypto.ct_eq`. It sends no mesh data before
   admission. The first [mesh hello](../mesh/README.md#frame-format)
   must carry the authenticated peer ID. The sender also checks the ID
   returned by the configured TLS server. A mismatch closes the link.
4. Ordinary ordered frames follow inside TLS, including heartbeat and
   presence traffic. Framing stays independent of TLS record boundaries.
   The protection layer produces or consumes at most one application
   record per link per turn, up to 16 KiB of plaintext. The mesh retains
   up to 64 KiB of incoming ciphertext and checks queued handshake
   output against 256 KiB. TLS states and internal buffers are additional.
   Authentication shares the existing handshake deadline. Cryptographic
   work runs on the owner thread and can delay other links.

The adapter uses reusable pair passwords. It does not support client
certificates, certificate revocation lists, multi-host discovery or
durable event replay. The profile has no cleartext fallback. A link
failure removes that owner's presence and triggers normal reconnect.
On an idle orderly stop the listener attempts one nonblocking
`close_notify` write. Failure, backpressure or pending data can lead to
an abrupt close. A transport close never acknowledges application delivery.

# SMTP submission

This optional [adapter](client.blood) sends one [prepared message](../)
on one connection. The caller selects the relay and owns the delivery
policy. The [example](../../../examples/notices/) uses a local relay with
an explicit port for every mode. No adapter retries automatically.

## Implicit TLS

Use [ImplicitTls](secure.blood) for a trusted relay that accepts TLS from
the first byte and does not need a password. Select the destination after
resolving the relay at startup. Pass the expected certificate name and
the sending host's EHLO name separately. For example, with an application
socket address, PEM trust anchors and a prepared message in scope:

```blood
let relay = smtp.Relay.new(address, "relay.example.test", "app.example.test", 4000)?
let roots = tls.TrustStore.from_pem(pem)?
let shared = std.sync.Shared.new<tls.TrustStore>(move roots)
defer std.sync.Shared.release<tls.TrustStore>(move shared)
provide { smtp.ImplicitTls(relay, shared) } {
    let outcome = mailer.Adapter.deliver(move ready)?
}
```

Declare the Blood `tls` dependency in the application to load those
anchors. Keep the shared store alive until the last delivery completes.
A nonzero port, valid TLS server name, valid EHLO name and timeout from
1 to 60,000 ms are required. One deadline covers connect, TLS handshake
and the SMTP conversation. The adapter checks the relay certificate
against the supplied roots and name using Blood's TLS client. Failed
verification yields `.Unavailable` before any mail is sent. It never
opens a second, plaintext connection. See [RFC 8314 §3.3](https://www.rfc-editor.org/rfc/rfc8314#section-3.3).

## Required STARTTLS

Some relays accept a cleartext SMTP greeting and then upgrade the same
connection. Use `smtp.StartTls(relay, shared)` for this mode. The initial
EHLO must advertise STARTTLS. The client requires a 220 reply to STARTTLS,
verifies the relay certificate and sends EHLO again inside TLS. It discards
the earlier extension list. Only the greeting, EHLO name and upgrade command
are visible before encryption. No mailbox or message goes over plaintext.
See [RFC 3207 §4](https://www.rfc-editor.org/rfc/rfc3207#section-4).

Use the mode configured by the relay operator. An absent upgrade offer
returns `.Unavailable`. A failed handshake, timeout or refusal ends that
connection. The original deadline covers the entire exchange.

## Authenticated submission

For a relay that requires the [PLAIN mechanism](https://www.rfc-editor.org/rfc/rfc4616)
supply an application-owned username and password bytes. Use a trusted
server and roots. The encoded initial response is as sensitive as the
password. Blood's [pre-alpha TLS warning](https://github.com/anomalyco/blood/blob/v0.0.25/.github/SECURITY.md)
applies here. Use disposable test data.

```blood
let login = smtp.plain(username, password)?
defer smtp.release(move login)
provide { smtp.Authenticated(relay, shared, .StartTls, login) } {
    let outcome = mailer.Adapter.deliver(move ready)?
}
```

Select `.Implicit` for TLS from the first byte. In either mode the client
requires AUTH PLAIN in the **verified** EHLO response. It sends a single
initial response, waits for 235, then sends the envelope. Missing support,
a challenge or a permanent refusal yields `.Rejected`. A temporary
refusal yields `.Unavailable`. The client never tries a different
mechanism or anonymous delivery. See [RFC 4954 §4](https://www.rfc-editor.org/rfc/rfc4954#section-4).

This implementation accepts 1–255 printable ASCII bytes per field, at most
370 combined. The entire command fits one 512-byte line. The caller retains
and clears the input buffers. The adapter guards the precomputed response
in a Blood secret and wipes the per-send buffer on return. Workers hold the
lock only while copying the response. Keep the shared login alive until all
deliveries finish, then release it. Do not log the inputs or send credentials
to `Loopback` or `submit`.

## Loopback and connected sockets

```blood
provide { smtp.Loopback(port, 2000) } {
    let outcome = mailer.Adapter.deliver(move ready)?
}
```

`Loopback` requires a nonzero port and a timeout of 1 through 60,000 ms.
It uses plaintext. Use a disposable local test relay that cannot forward
mail. There is no background delivery, logging, credential exchange or
automatic retry.

Applications can call `smtp.submit(move socket, prepared, deadline, hostname)`
directly with a connected `http.Socket`. The application chooses the
transport and must establish and verify TLS before handing over the socket
when the relay requires a secure connection. `hostname` is the client's
EHLO name, a DNS hostname of at most 240 bytes or `[127.0.0.1]`. Supply an
absolute monotonic deadline in `std.sys.Clock.now()` nanoseconds. Submission
owns and closes the socket on every exit. The same deadline bounds the
whole exchange, including the final QUIT. Run it outside a listener's
inline request path.

The client expects a greeting, EHLO, MAIL, one RCPT per envelope recipient,
DATA, the complete message, a final 250 reply, and QUIT. A refusal at
any recipient aborts before DATA. A 251 forwarding response to RCPT is
accepted. A 4xx response maps to `.Unavailable` and 5xx to `.Rejected`.
After starting the final dot line, a missing or malformed acknowledgement
maps to `.Unconfirmed`. Losing the QUIT reply after a 250 acceptance
preserves `.Accepted`.

The [reply reader](reply.blood) checks CRLF, status codes and consistent
multiline replies. A reply may contain at most 32 lines, 512 bytes per
line and 16 KiB in total. The message encoder restricts data to lines
that never start with a dot. The client checks that property before
writing. This implementation omits MX lookup, HELO
fallback, pipelining and internationalized envelope addresses.

See the [plaintext and TLS tests](../../../tests/mail/relay.py) and
[RFC 5321](https://www.rfc-editor.org/rfc/rfc5321).

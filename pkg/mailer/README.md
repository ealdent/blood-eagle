# Mailer

Construct a message once, then choose its delivery service where the
application starts. The [message package](message.blood) has no network,
filesystem, template or clock dependency. The caller owns the rendering,
recipient policy, delivery key and time. No mail leaves the process by default.

```blood
let receipt = mailer.Message {
    sender: mailer.Mailbox { address: "shop@example.test", name: "Store" },
    to: [mailer.Mailbox { address: "reader@example.test" }],
    subject: "Order received",
    body: .Text("We received order 42."),
}
let instant = std.time.parse_rfc3339("2026-10-03T12:30:00Z")?
let ready = receipt.prepare("order-42", instant)?
let result = mailer.Adapter.deliver(move ready)?
```

See the [executable example](../../examples/notices/) for error handling,
a second transport, safe HTML rendering, blind copies and a file attachment.

## Preparation

`Message.prepare` checks the inputs and returns a `Prepared` value with a
separate envelope and message. `sender()` and `recipients()` supply the
envelope. `wire()` supplies the CRLF-terminated ASCII message, with MIME
headers and encoded parts. The wire image omits the Bcc header and uses
an empty group in To when all recipients are blind copies. The envelope
**does** contain those recipients. Treat both representations as private.

* Choose a stable, unique key within the sender's domain. Keys accept
  one to 128 ASCII letters, digits, hyphens or underscores. The Message-ID
  uses this key and sender domain. Keep the creation time, contents and
  routing data fixed for a replay. A Message-ID alone cannot enforce
  exactly-once delivery to an external relay.
* Addresses use ASCII dot atoms and hostname labels. Domain comparison
  ignores case. Local parts retain their case. Recipients cannot repeat
  across To, Cc and Bcc. Quoted addresses, domain literals and SMTPUTF8
  addresses are outside this subset. Display names and subjects accept
  UTF-8 and prohibit ASCII control characters.
* `.Text`, `.Html` and `.Both` supply plain text, HTML or alternatives.
  Escape application data when producing HTML. The encoder normalizes
  text line endings to CRLF. Each attachment contains a filename, an
  optional simple media type and raw bytes. The encoder preserves binary
  bytes. Filenames cannot contain path separators.
* `Limits` defaults to 64 recipients, 16 attachments, 4 MiB of total
  body and attachment inputs, and 8 MiB of encoded output. Lower these
  limits at the application boundary. Encoding builds a whole message
  in memory. Allow space for the inputs, working buffers and output
  when deciding how many preparations may run together.

## Delivery and lifetime

Implement `mailer.Adapter` to accept one owned `Prepared` value and return
a delivery outcome. `.Accepted` means the service took responsibility.
`.Replayed` means it already has the same submission. A successful return
says nothing about whether an intended reader saw it.

| Failure | What the caller can do |
| --- | --- |
| `.Full` | Release retained work or defer admission. |
| `.Conflict` | Check the delivery key and intended message before retrying. |
| `.Unavailable` | Recheck configuration or retry with bounded backoff. |
| `.Rejected` | Inspect policy or inputs. A blind retry may repeat the refusal. |
| `.Unconfirmed` | Reconcile an ambiguous handoff before resending. |

The [memory adapter](inbox.blood) uses an application-owned shared mutex
and an `Inbox`. The defaults are 256 messages and 16 MiB of logical message
and envelope bytes, excluding container overhead. Full inboxes refuse new
messages. Equal submissions replay without charging capacity. Changing
even a blind recipient on a retained key returns `.Conflict`. Use `ids()`
and `take(id)` under the mutex. Removing a message ends deduplication for
that ID. Process exit loses the entire inbox.

The [optional SMTP adapter](smtp/) supports implicit TLS, mandatory STARTTLS,
optional authenticated submission over verified TLS, local plaintext testing
and application-provided connected sockets.
For work that must survive process
loss, persist the notification intent alongside the application change
with a [transactional outbox](../work/durable/sql/). The application owns
reconciliation and retry policy. The [orders worker](../../examples/orders/#optional-email-receipt)
marks the attempt before sending. A lost SMTP reply or worker death
then holds the job for an explicit decision. A stable Message-ID helps
correlate attempts but cannot prevent duplicates.

## References

* [Phoenix mailer template](https://github.com/phoenixframework/phoenix/tree/v1.8.19/installer/templates/phx_mailer)
* [Message format](https://www.rfc-editor.org/rfc/rfc5322), [encoded words](https://www.rfc-editor.org/rfc/rfc2047) and [extended parameters](https://www.rfc-editor.org/rfc/rfc2231)
* [Transfer encodings](https://www.rfc-editor.org/rfc/rfc2045) and [multipart types](https://www.rfc-editor.org/rfc/rfc2046)

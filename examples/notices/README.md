# Preview and submit an order receipt

The [application](main.blood) prepares one deterministic demonstration
message. It renders user data with Blood HTML escaping and supplies a
plain text alternative, a binary attachment and a blind copy. All
addresses use the reserved `example.test` domain.

Run from the repository root.

```sh
mkdir -p build
blood build notices.main --dev -o build/notices
build/notices preview > build/order.eml
python3 tests/mail/relay.py build/notices
blood bench examples/notices --frozen --samples 15 --min-ms 200 --json
```

The default and `preview` paths give the message to the [memory
adapter](../../pkg/mailer/inbox.blood), take it back by ID and write
only the message bytes. The [test](../../tests/mail/relay.py) uses an
independent MIME parser to inspect the preview and a temporary loopback
relay to compare every byte with the actual submission. It checks the
envelope separately, including the private recipient.

For a development relay under your control, run
`BLOOD_MAIL_PORT=1025 build/notices loopback`. This selects the
[SMTP layer](../../pkg/mailer/smtp/). The listener must already be
running locally and accept unauthenticated test messages without
forwarding them. `BLOOD_MAIL_TIMEOUT_MS` defaults to 2000. The example
returns 0 on acceptance, 2 on invalid settings, 3 for temporary
unavailability, 4 for refusal and 5 when the final acknowledgement is
uncertain. A missing acknowledgement can mean the relay already has a
copy. Avoid automatic resubmission in that case.

To check implicit TLS, configure a local test listener with its own
certificate and provide its expected server name and trusted CA file.
The example always connects to 127.0.0.1. The name selects and verifies
the server certificate.

```sh
BLOOD_MAIL_PORT=1465 BLOOD_MAIL_SERVER=relay.example.test \
  BLOOD_MAIL_CA=/path/to/test-ca.pem build/notices tls
```

The automated relay test creates temporary certificates using OpenSSL.
It checks both a valid TLS 1.3 exchange and refusal when either the name
or authority is wrong. It also tests a stalled handshake, a recipient
refusal and loss of the final reply. All modes use the loopback listener.
Use `starttls` with the same settings for an explicit TLS upgrade. `tls-auth`
and `starttls-auth` exercise [authenticated submission](../../pkg/mailer/smtp/#authenticated-submission)
with fixed dummy data. The test relay verifies the second EHLO, the PLAIN
exchange and the full message. It refuses upgrades, changes its advertised
mechanisms and withholds acknowledgements in separate failure cases.

The [benchmarks](bench.blood) time preparation from a prebuilt message
with a 512-byte or 64 KiB attachment. They exclude rendering the HTML,
network latency and inbox storage.

# Secure chat demonstration

This reuses the [chat application's routes and channel handler](../chat/)
over one TLS 1.3 loopback listener. Use temporary localhost certificates
and test data only. Blood TLS is pre-alpha and unaudited.

```sh
blood build secure_chat.main -o build/secure_chat
python3 tests/chat/secure.py build/secure_chat
python3 tests/chat/secure_bench.py build/secure_chat > build/tls.json
BLOOD_PORT=4444 build/secure_chat CERT_PEM KEY_PEM
```

The example accepts missing Origin for same-origin browser polls.
When present, an Origin must use HTTPS and match Host. To select an
explicit list and require Origin on every request, use the
[chat example's origin settings](../chat/#browser-origin-settings).

The Python test creates a temporary localhost certificate with OpenSSL,
verifies the peer using that certificate, and checks HTTP/1.1 negotiation,
persistent multi-record bodies, WSS, long polling, stalled handshake
cleanup, slow HTTP isolation and the TLS close alert. It also verifies
that a pending HTTPS poll retires and secure WebSockets receive paced
close frames followed by clean TLS shutdown. Set `BLOOD_DRAIN_MS`,
`BLOOD_WS_DRAIN_BATCH` and `BLOOD_WS_DRAIN_INTERVAL_MS` as in the
[cleartext chat](../chat/) to exercise this manually. The same example's
`BLOOD_POLL_REPLY_BYTES` and `BLOOD_POLL_REPLY_PACKETS` limit each GET.
The browser check uses one packet per GET to split replies and broadcasts
across multiple authenticated requests.

To run the Phoenix client in Chromium, install the pinned test-only client
and browser driver. This check also needs `certutil` from the NSS tools to
trust the disposable peer certificate in a temporary browser profile.

```sh
npm --prefix tests/chat ci --ignore-scripts
CHROMIUM_PATH=/usr/bin/chromium python3 tests/chat/secure_browser.py build/secure_chat
```

The example accepts `BLOOD_PORT`, `BLOOD_DELAY_MS` and
`BLOOD_SOCKET_TOKEN`. Supply the same optional token through the client's
`authToken` option. The browser test chooses a fresh value per run.

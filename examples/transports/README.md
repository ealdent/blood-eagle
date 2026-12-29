# One site over three listeners

The [example](main.blood) serves `GET /echo/{word}` on the worker pool and `GET /health` on the listener thread. Change the transport without changing either handler. Use local test data only. The [HTTPS package](../../pkg/endpoint/https/README.md) and the underlying Blood crypto are experimental and unaudited.

```sh
mkdir -p build
blood pkg fetch
blood build transports.main --dev -o build/transports
python3 tests/transports/listener.py build/transports
```

The Python test uses OpenSSL to create a temporary local leaf certificate. A verifying client checks the host name, TLS 1.3 and HTTP/1.1 negotiation. Both OpenSSL and Python are test tools. All server code and its dependencies are Blood.

For manual use, choose one command. TCP listeners default to loopback port 4443. Use `BLOOD_PORT` to change it.

```sh
build/transports http
build/transports errors
build/transports unix build/app.sock
build/transports https path/to/localhost-cert.pem path/to/localhost-key.pem
```

Keep the Unix socket directory private and remove the socket file after stopping the server. A DNS name of localhost is required for the certificate example. The server accepts the certificate chain and key paths as arguments. Do not commit keys.

## Stage an upload in a private directory

```sh
mkdir -m 700 build/uploads
build/transports uploads build/uploads
```

From another terminal, run `curl -F file=@README.md http://127.0.0.1:4443/upload`. The [worker](uploads.blood) checks the actual file size on disk and removes all temporary files before returning the size. It accepts one part named file up to 32 KiB, with 64 KiB allowed for the complete body. This local demonstration has no persistence or authentication. See [temporary file ownership](../../pkg/uploads/).

## Negotiate error pages

In `errors` mode the [error view](../../pkg/endpoint/errorview/) wraps the same site. Try a missing path, the wrong method on an existing path, and a recoverable application error. The last two retain Allow and Retry-After respectively. The example only adds the unavailable route in this mode.

```sh
curl -i http://127.0.0.1:4443/missing
curl -i -X POST -H 'Accept: application/json' http://127.0.0.1:4443/echo/book
curl -I http://127.0.0.1:4443/unavailable
```

## Redirect or require future HTTPS

Use separate listeners for plaintext and TLS. The [controller policy](../../pkg/controller/https.blood) uses the configured public origin for redirects. Supply the same public port as the secure listener.

```sh
BLOOD_PORT=4080 build/transports redirect https://localhost:4443
BLOOD_PORT=4443 build/transports https path/to/localhost-cert.pem path/to/localhost-key.pem --hsts
```

Run each command in its own terminal. The second opts into HTTP Strict Transport Security (HSTS) for 60 seconds on the entire host. Leave out `--hsts` for ordinary local development. The automated test uses an isolated Python client to check both settings and a redirect with untrusted forwarded headers.

## Allow an independent browser application

`build/transports cors http://127.0.0.1:5173` shares the echo route with that origin. The application explicitly serves OPTIONS for the echo path, permits a custom X-Reading-List request header and exposes X-Request-ID. The health route stays private to the original site.

The [Chromium check](../../tests/transports/browser.mjs) launches two client origins and one API. It checks both allowed and denied reads. After `npm ci --prefix examples/client`, run `CHROMIUM_PATH=/usr/bin/chromium python3 tests/transports/browser.py build/transports`.

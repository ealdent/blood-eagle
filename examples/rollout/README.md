# Switching routes on a running server

This example puts a book list and a slow report on one port. It can stop accepting edits without restarting the application or changing the database. Writes simulate success and use disposable data. No record is stored.

```sh
blood build rollout.main -o build/rollout
BLOOD_PORT=4190 build/rollout &
pid=$!
curl -i http://127.0.0.1:4190/ready
curl -i -d book http://127.0.0.1:4190/books
kill -HUP "$pid"
# Wait for the JSON line with profile "maintenance" and applied equal to requested.
curl -i -d book http://127.0.0.1:4190/books
kill -TERM "$pid"
wait "$pid"
```

Set `BLOOD_PORT=0` to have the operating system choose a port. The first JSON line includes the actual port. [Main](main.blood) opens a signal watcher before forking and runs a small management loop on the calling task. [The site](routes.blood) receives a readiness probe and the display settings.

| Signal | Result |
| --- | --- |
| `USR1` | Fail the readiness check with 503. Other requests still run. |
| `USR2` | Pass readiness with 200 again if the server is still running. |
| `HUP` | Toggle between online and maintenance, or reload the configured file. Already matched requests retain their original route. |
| `INT`, `TERM` | Stop admitting requests, drain the socket and join workers. |

In maintenance `POST /books` changes from a worker route to an inline 503 with a smaller body limit. The report route disappears. Reads remain available. Readiness and route selection are independent so the application can take a server out of rotation while it prepares for a change.

Run `python3 tests/rollout/listener.py build/rollout` to check a persistent connection, a queued edit, admission overflow, repeated switches and a final shutdown during a running request. The [endpoint guide](../../pkg/endpoint/MANAGEMENT.md) describes the ownership and concurrency rules.

## Run on a Unix socket

Use an unused path in an application-owned directory. With `BLOOD_ROLLOUT_SOCKET` set, the listener binds there and reports zero for the TCP port. No TCP port is opened. The listener leaves the filesystem entry in place when it exits. Remove only the entry you created after the process has finished.

```sh
folder=$(mktemp -d)
BLOOD_ROLLOUT_SOCKET="$folder/books.sock" build/rollout &
pid=$!
# Wait for the first JSON line.
curl --unix-socket "$folder/books.sock" http://localhost/ready
kill -HUP "$pid"
# Wait for the maintenance status.
curl --unix-socket "$folder/books.sock" -i -d book http://localhost/books
kill -TERM "$pid"
wait "$pid"
unlink "$folder/books.sock"
rmdir "$folder"
```

The [same test](../../tests/rollout/listener.py) runs on both transports. It also checks that starting with an occupied path leaves the original file intact.

## Switch routes over HTTPS

For local tests, set both `BLOOD_TLS_CERT` and `BLOOD_TLS_KEY` to a matching certificate and key for `localhost`. Leave `BLOOD_ROLLOUT_SOCKET` unset. A missing half, mismatched key or simultaneous Unix selection fails startup. The experiment uses [Blood's unaudited TLS implementation](../../pkg/endpoint/https/) with TLS 1.3 and HTTP/1.1. Use only test keys and disposable data.

```sh
BLOOD_PORT=4190 BLOOD_TLS_CERT=cert.pem BLOOD_TLS_KEY=key.pem build/rollout &
pid=$!
# Wait for the first JSON line.
curl --cacert cert.pem --http1.1 https://localhost:4190/ready
kill -HUP "$pid"
# Wait for the maintenance status.
curl --cacert cert.pem --http1.1 -i -d book https://localhost:4190/books
kill -TERM "$pid"
wait "$pid"
```

The [listener test](../../tests/rollout/listener.py) creates a temporary certificate and verifies the peer and protocol. It keeps a connection open through eight route changes and checks that earlier work retains its original handler. To rotate an identity, restart with a new pair.

## Reload a file on the running port

```sh
printf 'title=Books\nreport=First report\nprofile=online\n' > build/display
BLOOD_ROLLOUT_FILE=build/display BLOOD_ROLLOUT_DELAY_MS=500 build/rollout &
pid=$!
curl -i http://127.0.0.1:4190/about
printf 'title=Second shelf\nprofile=maintenance\n' > build/display.next
mv build/display.next build/display
kill -HUP "$pid"
# Wait for the maintenance status before checking the new policy.
curl -i http://127.0.0.1:4190/about
kill -TERM "$pid"
wait "$pid"
```

When `BLOOD_ROLLOUT_FILE` is set, startup and HUP read that file.
Use a regular UTF-8 file of 1 to 4,096 bytes. The example opens its
final path without following symlinks. Write one `name=value` per line
and replace the file atomically. Empty lines are ignored. Duplicate,
unknown and invalid fields fail validation. A startup failure exits
with status 2. A failed reload keeps the previous data and policy
and prints a generic error without the file's contents.

| Field | Valid values | Default |
| --- | --- | --- |
| `title` | Public text, 1 to 120 bytes | `books` |
| `report` | Public text, 1 to 120 bytes | `report` |
| `delay_ms` | 1 to 2,000, overridden by `BLOOD_ROLLOUT_DELAY_MS` at startup and each reload | 900 |
| `profile` | `online` or `maintenance` | `online` |

The manager validates [a whole plan](settings.blood) before changing
anything. New matches follow the route profile once the listener
applies it. The display uses [a typed snapshot](../../pkg/settings/)
taken on handler entry. Its generation is independent of the route
generation. Requests during a switch can see different stages of those
two changes. The status line after the HUP confirms that the owner has
finished and the listener has applied the selected profile.

A running report retains its old value across a change. `/books` and
`/report` expose its generation as `X-Settings-Generation`. `/about`
serves public JSON only. Multiple readers share a computed body until a
new display generation invalidates it. A page that races invalidation
can still render a fresh snapshot.

Run `python3 tests/rollout/settings.py build/rollout` for a persistent
HTTP connection test, and `blood bench examples/rollout -k settings_`
for direct encoding, warm lookups and invalidation costs. The
[measurements](../../bench/results/7cb032f/) show where an owned copy
of cached JSON saves work and what happens on a miss.

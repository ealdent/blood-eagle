# Sending files from a Pulse editor

Each generated binary field already limits a selection to 12 KiB. Sending
it in one chunk reduced a two-file save from 17 outgoing channel messages
to nine over WebSocket and long polling. It also removes intermediate
progress updates for these small files. Applications that want more
frequent progress updates can lower the chunk limit or supply their own
[transfer handler](../../pkg/pulse/phoenix/FORM_FILES.md).

## Browser measurements

Each value is the median of eight saves after warmup. Each input contains
exactly 12,288 bytes. Selection bytes cover all controls before the click.
Save bytes include application payloads in both directions. Outgoing counts
refer to HTTP requests on the first two paths and channel messages on the
other two.

| Client | Files | Chunk, KiB | Selection bytes | Save bytes | Outgoing on save | Save, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HTML | 1 | — | 0 | 14,916 | 2 | 146.5 |
| HTTP with JavaScript | 1 | — | 0 | 14,048 | 1 | 63.8 |
| WebSocket | 1 | 4 | 1,653 | 18,738 | 9 | 78.9 |
| WebSocket | 1 | 12 | 1,653 | 16,319 | 5 | 73.1 |
| Long polling | 1 | 4 | 1,651 | 22,851 | 9 | 203.2 |
| Long polling | 1 | 12 | 1,651 | 20,418 | 5 | 134.3 |
| HTML | 2 | — | 0 | 27,213 | 2 | 160.7 |
| HTTP with JavaScript | 2 | — | 0 | 26,347 | 1 | 53.9 |
| WebSocket | 2 | 4 | 3,583 | 36,161 | 17 | 97.5 |
| WebSocket | 2 | 12 | 3,583 | 32,016 | 9 | 81.6 |
| Long polling | 2 | 4 | 3,581 | 43,895 | 17 | 222.1 |
| Long polling | 2 | 12 | 3,581 | 40,224 | 9 | 165.1 |

HTML posts multipart data and follows a redirect to the new record.
The HTTP client sends multipart data and updates the list in place.
These controls come from the 12 KiB runs. Neither uses chunking.
With the stock LiveSocket client, each selection sends metadata and
gets an acknowledgment showing the selected entry. Save obtains a grant,
joins the file channel, transfers the bytes and reports progress. A final
event writes all fields together. Long polling includes base64 for binary
channel packets.

The [browser driver](file_submit.mjs) counts HTTP body lengths,
including multipart boundaries, or channel payloads. It excludes initial
loads, handshakes, framing, HTTP headers, polling envelopes, idle checks
and unrelated refreshes. Save time ends when Chromium shows the saved
title. Selection time is separate in the [raw observations](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/file-submit-25.json).
Individual timings overlap on this shared host. The reduced message
count is the stronger result.

## Repeat the comparison

```sh
npm --prefix examples/client ci --ignore-scripts
blood build eagle.main --dev --frozen -o build/eagle
python3 bench/generator/file_submit.py build/eagle --compare --rounds 4
```

Set `CHROMIUM_PATH` for a browser outside `/usr/bin/chromium`. The
[harness](file_submit.py) builds the same generated project twice, changing
only the chunk setting in the temporary registry. Each block creates a
new SQLite database, warms all eight combinations, rotates the four clients
and alternates file counts. It checks the title, every stored byte and
version 1 for all saves, including warmups. The block order is 12, 4, 4,
12 KiB. Omit `--compare` for the generated default.

The recorded runs used the file editor changes integrated as
`9c63d377` on `83eef55e`, framework revision `83eef55e`, Blood 0.0.25 and Chromium
156.0.8078.79 on Linux loopback. The harness, browser and server shared
one CPU. The server used two runtime threads and four HTTP workers.

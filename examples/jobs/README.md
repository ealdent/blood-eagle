# Recoverable book exports

This local example combines [typed settings](../../pkg/settings/README.md), a [bounded HTTP listener](../../pkg/endpoint/README.md), a [durable queue](../../pkg/work/durable/README.md) and [supervised consumers](../../pkg/work/supervision/README.md).

Use test data on a trusted machine. The API has no user accounts. A local client can submit, read or cancel any export. The directory contains readable files and a journal.

```sh
mkdir -p build
blood build jobs.main --dev -o build/jobs
./build/jobs config
./build/jobs
```

In a second terminal, submit a book, read its status, then download the JSON after completion.

```sh
curl -i http://127.0.0.1:4130/exports/42 -H 'Content-Type: application/json' \
  --data '{"title":"In transit","copies":3}'
curl -i http://127.0.0.1:4130/exports/42
curl -i http://127.0.0.1:4130/exports/42/file
```

The positive number in the path is the caller's idempotency key. The response includes an internal job ID, state and attempt count. A successful POST returns 202, including on exact replay. A conflicting submission returns 409. DELETE requests cancel pending or running work. An export is downloadable only when the queue records completion.

The [controller](app.blood) validates the JSON and commits the request. Two [application workers](worker.blood) claim records, simulate a bounded wait and atomically replace a file named by the internal ID. A repeated attempt writes the same bytes. An interrupted handler may have written a file before acknowledging completion. A cancelled file is hidden by the API but may still exist. The sample retains up to 4,096 records and has no cleanup timer.

`BLOOD_PORT` defaults to 4130, `BLOOD_JOB_DIR` to `build/exports` and `BLOOD_JOB_WORKERS` to 2. `BLOOD_EXPORT_MS` defaults to 120 and must be shorter than `BLOOD_LEASE_MS`, which defaults to 30000. Leave enough time for file writes and scheduling. A failed journal takes the group offline and returns 503. Restart the process after resolving the storage error.

Run `python3 tests/work/durable.py build/jobs` to verify replay, cancellation and actual process loss with temporary storage.

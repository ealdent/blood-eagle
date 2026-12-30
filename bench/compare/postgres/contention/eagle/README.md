# Trace the PostgreSQL request path

Run `bash bench/compare/postgres/contention/eagle/build.sh` from the repository
root after [fetching the Blood dependencies](../../README.md#run-locally).
The script applies the [PostgreSQL changes](../../eagle/postgres.patch), then
the [timing probes](profile.patch), in a private copy. It writes
`build/pg-eagle-profile` and leaves the comparison binary intact.

Use the same `PGURL`, `PGPOOL`, `BLOOD_PORT` and `BLOOD_THREADS` settings as
the comparison binary. Redirect standard error to a file. Each completed
repository call produces a headerless CSV record in the following order.

| Field | Measurement |
| --- | --- |
| Operation | `read` or `bump` |
| Repository µs | HTTP worker starts the repository call to receipt of the result |
| Queue µs | Start of that call to the database owner entering its callback, including enqueue and scheduling |
| SQL µs | Owner callback around a single query, including pool checkout, driver work, database waits, commit, result decoding and pool release |
| Worker µs | Socket listener about to enqueue the HTTP request to the worker starting the repository call, including dispatch and ID parsing |

Subtract queue and SQL time from repository time **per record** to estimate
reply handoff and worker resumption. Every interval is independently rounded
down to whole microseconds. Add worker time and repository time to cover the
observed path. Request parsing and routing before worker submission and JSON
serialization and delivery after repository return are outside it.

The trace includes warm-up. Use the load driver's barrier to separate the
two phases. Each record is written after the final timestamp. Logging still
uses a worker and affects later requests, so compare application performance
using the uninstrumented builds.

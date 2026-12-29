# Database sessions

Use `sessiondb` to keep the same [server-side session contract](../README.md#store-state-on-the-server) across restarts or listeners. The application supplies [Blood's SQL service](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/sql) and its own keys. This adapter is independent of application schema migrations.

## Wiring

Open SQLite or PostgreSQL first and run [install](storage.blood) once before accepting requests. Installation is idempotent. Use the same limits, cookie configuration and key ring on instances sharing a database. Each process runs one owner. Keep the SQL service alive until the mailbox drains.

```blood
sessiondb.install()?
let server = sessiondb.Server.new(session.Limits {}, 32)?
defer server.release()
let client = server.client()
defer client.release()
scope {
    let owner = fork { server.run() }
    defer { server.close(); std.tasks.Task.join_ok<()>(move owner) }
    provide { sessiondb.Shared(client) } {
        // Install application layers here. Serve requests in this scope.
    }
}
```

The [preferences example](../../../examples/sessions/) uses identical handlers with the database owner and the in-memory table. Applications that use in-memory or client-held state can omit this package.

## What a request costs

- The [mailbox](owner.blood) admits up to 32 waiting calls by default. A read may withdraw after 2.5 seconds before pickup. An admitted change waits for its final result. Configure finite timeouts on the database itself. A full or closed mailbox reports `StoreError.Unavailable`.
- A read fetches one unexpired row by ID. Session code verifies and decrypts its value after the database call. A clean read does not write.
- A mutation locks the singleton row in `eagle_session_usage` for the transaction. A save releases at most 16 expired entries using the expiry index, checks revision and capacity and updates `eagle_sessions` with the next record and optional replacement ID. A discard removes the current ID. Usage and retained bytes commit in the same transaction. Keep both tables private to this adapter.
- The usage lock serializes mutations across processes to enforce a shared quota. Other connections can read. Use a dedicated pool to isolate session work from application queries. Session and business writes are separate transactions. Never retry business work solely because a session commit failed.
- Treat the database, application secrets and session identifiers as private. Use disposable data while Blood's security primitives are experimental. Storage failure around commit can have an ambiguous outcome. Reload state before deciding whether to retry.

The [SQLite tests](owner_tests.blood) cover queue shutdown, collisions, rotation and capacity. The [listener suite](../../../tests/sessions/listener.py) uses two independent processes against one database and follows a browser through restart and discard on both backends.

# Account storage on disk

Use this adapter for a single application process with a bounded set of accounts. It holds an exclusive lock on a dedicated [Blood KV](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/kv) directory. Use a private directory and local test data. Records contain email addresses and password verifiers in clear storage. The database does not encrypt files. Keep it out of public asset roots, logs and source control.

The package is named `accountstore`. Grant it filesystem access and the random capability required by the [account service](../README.md). A server also needs its usual task and network services. Supply the same journal to open and serve a directory.

```blood
let store = accountstore.Store.open(path)?
defer accountstore.Store.release(move store)
provide { accountstore.Journal(store) } {
    let directory = std.sync.Shared.new_mutex(auth.Durable.open(auth.Config {})?)
    defer std.sync.Shared.release_mutex(move directory)
    provide { auth.Persistent(directory) } {
        // Serve requests and join all workers in this scope.
    }
}
```

The [journal](store.blood) opens a consistent set of records and rejects invalid keys, invalid text or values over 1 MiB. Configure capacities large enough for existing rows. A missing directory starts empty. The process acquires its lock before reading state. A second server must wait for the first to close. The convenience cleanup above ignores close errors. Use `accountstore.Store.close(move store)?` to observe them, and consume the handle on early exits too.

Each change uses one stable atomic write batch. A normal session lookup does no disk I/O. A write holds the directory mutex until the disk acknowledges the batch. This design trades concurrent access during a slow commit for consistency across workers. Password hashing runs outside that critical section. A failed write makes the instance unavailable. Stop it, resolve the storage failure and reopen before handling traffic.

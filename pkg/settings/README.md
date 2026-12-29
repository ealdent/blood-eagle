# Typed settings and atomic replacement

The application owns its configuration schema, overrides and lifetime. This package supplies [input validation](inputs.blood) and [live replacement](runtime.blood) without access to the environment, a file or a global registry. It adapts the precedence, permanent overrides and generation-specific cache in [Phoenix.Config](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/config.ex).

## Resolve and inspect

```blood
let inputs = settings.Inputs.new()
inputs.set("port", .File, .Some("4100"))?
inputs.set("port", .Environment, std.sys.Env.var("BLOOD_PORT"))?
inputs.set("key", .Environment, std.sys.Env.var("BLOOD_SESSION_KEY"))?
let port = inputs.number("port", 4000, 1, 65535)?.to_u16()
let key = inputs.secret("key", 32)?
let report = std.json.encode(inputs.finish()?)
```

Only the caller in this snippet needs an environment service. Precedence is permanent override, environment, file, then built-in default. A missing override leaves lower values intact. Do not submit arbitrary environment entries. Call `set` once per source and key. Read each key once after collecting overrides. A duplicate, invalid or missing required value fails with the public key and a reason. `finish` rejects unknown overrides and returns fields in declaration order. Cross-field validation and converting secret encodings remain application responsibilities.

Use `text` for public strings, `choice` for an allowlist, `number` for a bounded unsigned integer and `flag` for on/off or true/false. A secret requires an explicit value. Its inspection field has a null value and a redaction flag. `Secret.reveal` explicitly borrows the bytes. This wrapper prevents accidental JSON rendering through the public report. It does not erase ordinary string copies or hide values if the caller marks them public.

## Publish changes to workers

```blood
let runtime = settings.Runtime.new(4100u16)
defer runtime.release()
let prior = runtime.snapshot()
let generation = runtime.replace(prior.generation, 4200u16)?
runtime.put(generation, "url", "http://localhost:4200")?
assert runtime.cached(generation, "url")? == .Some("http://localhost:4200")
```

Publish a small typed value after validating the whole update. Each snapshot owns a copy and a generation number. A competing writer can publish only against the current generation. Replacement invalidates every cached value atomically. Use `clear` to invalidate the cache and advance the generation without replacing settings. `generation` checks just the current number. Expensive computations happen outside the mutex. A stale computation cannot write into a newer cache. The default limit is 32 keys and a full cache still allows overwriting a known key. Use application-controlled keys and bound the strings you cache.

### Compute an optional shared value

```blood
let url = runtime.derive("url", { snap =>
    .Cache("http://localhost:${snap.value}")
})?
```

A hit returns the value without copying the settings. A miss copies
one typed snapshot, releases the mutex and calls the supplied function.
Return `.Cache(value)` only for a value that every reader of that key
may share. Use `.Once(value)` to skip insertion on this miss. A cached
hit bypasses the function entirely, so keep per-user values outside
this cache.

Two concurrent misses can both compute. The first stored value wins.
If the generation changes during either kind of computation,
`derive` reports `UpdateError.Stale`. The application decides whether
to retry. At capacity a new key still returns its computed value
without inserting or evicting a key. Explicit `put` reports
`UpdateError.Capacity` instead.

See [the running endpoint](../../examples/rollout/) for file replacement,
environment overrides, public JSON responses and in-flight snapshots.

This is application state. Changing a number in a snapshot does not rebind a listening socket, migrate a database or reload a TLS identity. Keep those resources under the control of their owners. Run `blood test pkg/settings` for [redaction](inputs_tests.blood) and [concurrent update](runtime_tests.blood) examples.

The package name is `settings` to leave Blood's [config](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/config) available for file parsing and schema derivation. Applications can publish a validated struct from either source through `Runtime`.

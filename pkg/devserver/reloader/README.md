# Rebuild a running Blood application

This development package runs a Blood program in a separate process. It needs no web framework or browser code. The application must implement a `serve` command and handle SIGTERM. From a trusted project root run [Eagle](../../../tools/eagle/README.md) with `eagle server --watch`. A custom command can use the same [runner](watch.blood).

```blood
provide { std.sys.Host } {
    reloader.run("bookroom", reloader.Config { poll_ms: 250 })?
}
```

The name is the application's Blood namespace. The runner invokes `blood build bookroom.main --dev` with alternating output paths in a private directory under `build`. Resolve dependencies before starting it. The program inherits the current working directory, environment and terminal streams.

1. [Scan](sources.blood) tracks regular `.blood` files, `package.lock` and `eagle.json` by identity, size, modification and change time. It skips dot files, hidden folders, symlinks, `build` and `node_modules`. A project may have up to 50,000 entries over 64 levels. Polling can miss edits that preserve all metadata between scans.
2. An edit starts a settling interval. Stable changes trigger a single build, while the old application keeps serving. A failed build leaves the server running. Edits observed during compilation cause the result to be discarded and the current sources rebuilt. Compiler diagnostics go to the developer terminal.
3. On success, send SIGTERM to the old process, wait up to the drain interval, then abort any unresponsive child. Start the replacement on the same configured port. Expect a brief interruption and loss of process-local state. Existing WebSockets must reconnect. Durable state belongs in a separate store.
4. A new process exiting within the startup interval triggers a single restart of the previous binary. By default this checks process lifetime only. An optional application check can also detect a hung initialization. A crash after startup leaves the watcher waiting for another edit.
5. SIGINT and SIGTERM stop the watcher, abort a build in progress, stop the serving child and remove this run's scratch directory. A forced kill of the parent can leave files behind.

The command supports POSIX hosts. It trusts the project, compiler on PATH and running application. It cannot roll back database migrations, filesystem writes, dispatched jobs or edits to configuration. Restart it after changing the project name or environment. `eagle dev` is the separate [static file and browser reload](../README.md) command.

Run `blood test pkg/devserver/reloader`. For a full build, failure and rollback sequence, run `python3 tests/generator/watch.py build/eagle`. That [test](../../../tests/generator/watch.py) creates a temporary project and resolves the generator's pinned Git packages.

## Report a running generation

`reloader.run` stays quiet on the network. To observe successful starts,
open the interrupt and termination signal watcher first, supply
`reloader.Changes`, then call
`reloader.run_on_signals(name, signals, config, watchers, check)`.
The caller owns the signal watcher. `Changes.serving(restored)` runs
once per accepted process, including a successful restart of the old
executable (`restored` is true). Failed builds and superseded outputs
leave the process alone. `Changes.check()` may report an I/O failure
between polling iterations, triggering ordinary child cleanup. Keep
callbacks short.

Implement `Changes.progress(event)` to observe attempts before they
produce a running application. Each `Progress` has an attempt number,
a `phase` and a `serving` flag. The flag describes the last confirmed
child process. It makes no guarantee about the health of a dependency.
Superseded output, a compilation failure and a failed startup with no
successful rollback each have distinct phases. `Exited` reports a
subsequent process exit. Returning `true` from `Changes.diagnostics()`
also enables a best-effort numeric line and column on `BuildFailed`.

With diagnostics enabled the runner requests Blood's compact output,
drains standard error in batches between signal and child checks, and
forwards the bytes to the terminal. The [scanner](report.blood) examines
lines of up to 4,096 bytes. It keeps the first recognizable source
position. A missing or unfamiliar position leaves `location` empty.
No terminal text, filesystem path or source line is published.
With the default setting the compiler inherits the terminal directly.

The [CLI's optional browser feed](../../../tools/eagle/#refresh-a-browser-after-the-app-starts)
is one such observer. The reloader itself has no HTTP dependency or
network capability.

## Application readiness

An application that opens its listener before loading data can have a live
process and still fail to serve its routes. Supply a foreground command
that tests the condition your project depends on. The command is optional.
An application using the example below supplies its own `bin/ready`.

```blood
let check = reloader.Readiness {
    program: "./bin/ready", args: ["/health"], timeout_ms: 5000,
}
reloader.run("bookroom", reloader.Config {}, [], .Some(check))?
```

The [checker](readiness.blood) starts after `start_ms` and before the
watcher reports success. It has a separate process group, inherits the
environment, receives literal arguments and uses null standard streams.
Set `cwd` to select a different working directory. The program, directory
and arguments have the same size limits as the watchers. `timeout_ms`
defaults to 5,000 and accepts 1 through 120,000. This covers one attempt.
Handle any retries inside the command.

Only exit zero with the server still running accepts the candidate.
A timeout, missing program, nonzero exit or early server exit fails the
attempt. The watcher stops the candidate, starts the previous binary if
available and checks it too. After a failed rollback the watcher waits
for a new edit. A stop signal during the check terminates the checker
and server without starting a rollback. Independent development watchers
keep running during the check.

Use a read-only check. The server can receive requests during this
window. A successful check cannot guarantee continued service. There
is no background polling after startup. The [process tests](../../../tests/generator/ready_process.py)
cover startup failures, timeouts and cleanup. The [application test](../../../tests/generator/watch.py)
rejects a running server whose health body is wrong and verifies the
restored server using the same check.

## Application watchers

For development commands such as an asset bundler's watch mode, pass a
third argument to `run`. The default list is empty. Each watcher is a
foreground process owned by the development session. The
[Phoenix watcher](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint/watcher.ex)
also retires clean exits and delays retries. This runner caps restarts
per command and keeps the application running independently of failures.

```blood
let web = reloader.Watcher {
    program: "my-asset-tool", args: ["--watch", "source directory"],
    cwd: "web", restart_ms: 1500, max_restarts: 2,
}
reloader.run("bookroom", reloader.Config {}, [web])?
```

The [runner](watchers.blood) validates every command before it starts
any. Each command begins once, before the first compilation. The program
runs directly with separate arguments, no shell expansion, inherited
environment and output streams, and null input. An empty working directory
uses the project directory. Choose trusted programs and working directories.
Keep secrets out of arguments, environment shared with untrusted tools,
and tool logs. Eagle logs the watcher number, status and process ID.

- Exit zero retires the command. A nonzero or signalled exit retries after
  `restart_ms` up to `max_restarts` over this session. A failure to launch
  or monitor the command retires it. A missing executable cannot block a
  Blood build.
- Checks run during compilation and while awaiting source changes. A
  running command survives failed builds, stale output, successful swaps
  and application startup failures. Restart time can include file scanning
  or a server replacement. The server does not wait for the web tool to
  report readiness.
- There can be up to 16 commands. Program and working directory are each
  limited to 4,096 bytes. Up to 128 arguments may use 65,536 bytes in total.
  NUL bytes are rejected. The retry interval is 20–60,000 ms, default
  2,000. The restart limit is 0–100, default 3.
- SIGINT or SIGTERM during a build aborts the compiler. The runner then
  signals all watcher leaders and drains the server. Each watcher uses the
  time remaining in the same grace interval. At the deadline the runner
  aborts remaining process groups. Use foreground programs whose children
  stay in the group. A tool that creates a separate session can outlive
  this cleanup.

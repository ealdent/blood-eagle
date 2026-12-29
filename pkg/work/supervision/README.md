# Supervision

Run a fixed group of cooperative application tasks. Each child has a stable numeric ID, a restart rule and a generation that begins at one. The application supplies a shareable `supervision.Child` service. A child can own a resource locally for its entire run and can start a nested task scope. Every invocation must clean up before returning.

```blood
priv layer Import: supervision.Child needs { std.tasks.Tasks } {
    fn run(_spec: supervision.Spec, attempt: u64, stop: std.tasks.CancelToken) -> supervision.Exit {
        if stop.is_cancelled() { return .Normal }
        if attempt == 1 { return .Failed }
        .Normal
    }
}

test "repeat a failed import once" {
    provide { std.sys.Host, std.tasks.PoolTasks, Import } {
        let s = supervision.Supervisor.new([
            supervision.Spec { id: 41, restart: .Transient },
        ], supervision.Options { max_restarts: 1 })?
        defer s.release()
        let report = s.run()
        assert report.reason == .Finished
        assert report.starts == 2 && report.restarts == 1
    }
}
```

Add the `supervision` package with `caps: [.Scheduler, .Clock]`. The same task provider should be in effect at construction and execution. One task remains allocated for each declared child until the supervisor returns. Construction reserves room for the coordinator within the task provider's carrier limit. Applications with other pools or nested supervisors must budget the total across the process.

## Choosing a restart boundary

| Restart rule | Normal return | Failed return |
| --- | --- | --- |
| Permanent (default) | restart | restart |
| Transient | retire | restart |
| Temporary | retire | retire |

`OneForOne` restarts just that child. `RestForOne` stops and replaces its active successors in declaration order too. `OneForAll` includes every active peer. A temporary child stopped by a peer retires. An already retired child stays retired. A group's restart waits for all affected invocations to return and for the configured delay to pass. Starts are dispatched in declaration order. Applications own readiness checks and dependency handshakes.

The default budget allows three restart waves per rolling five seconds with a 25 ms delay. The fourth ends the group with `RestartLimit`. An exit received from a child already being stopped counts as cleanup. A wave that is interrupted during its backoff counts toward `Report.restarts`. Count dispatched generations via `Report.starts`. A reported failure is a return of `Failed`, even for temporary work.

## Shutdown and failure

Fork `s.run()` in the owning scope to run alongside a listener. Call `s.stop()` from that scope to interrupt waits and signal each active generation’s cancellation token. The call is idempotent. Join the task before releasing the supervisor. It runs once. A second invocation returns `AlreadyRun`. The [tests](runtime_tests.blood) include externally requested shutdown, shared restart boundaries, exhausted budgets and deterministic backoff.

The token is cooperative. Check it between bounded operations, or use its `wait` or `wait_timeout` method for idle periods. Ordinary blocking operations must have their own deadline or wake mechanism. A child that ignores cancellation can hold up cleanup indefinitely. A process trap, abort or host crash takes down the entire group. Supervise the native process externally for that failure mode. Persist the operation separately for work that must survive restart.

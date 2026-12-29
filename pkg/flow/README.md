# Flow

Run an ordered pipeline against one mutable value. Flow has no package
dependencies, runtime services or capability grants. The caller supplies
the number of steps and the meaning of each index.

```blood
priv struct Task {
    audited: bool,
    allowed: bool,
    status: u16 = 0,
    order: str = "",
}

test "a skipped step gets no cleanup" {
    let task = Task { audited: false, allowed: false }
    flow.run_when<Task>(
        3, mut task,
        { i, state => i != 1 || state.audited },
        { i, mut state =>
            state.order.push("+$i")
            if i == 2 && !state.allowed { state.status = 403; return false }
            true
        },
        { mut state => state.status = 200 },
        { i, mut state => state.order.push("-$i") },
    )
    assert task.status == 403 && task.order == "+0+2-2-0"
}
```

## Which callbacks run

1. `run_when` checks the guard just before each step. The guard sees
   changes made by earlier steps. A false result skips this step and
   continues to the next one. To enter every step, use `run` and omit
   the guard argument.
2. The enter callback can stop the chain by returning false. Set the
   result first. Put a required authorization check here. Skipping an
   authorization check permits the action to proceed.
3. The action runs once if no step stopped the chain, even when no step
   ran. A zero-length pipeline works the same way.
4. Each entered step leaves in reverse order, including one that stopped
   the chain. A guard runs only on the way in. Later state changes do not
   affect which steps leave.

Map recoverable failures into the value before returning from a callback.
A process trap cannot run cleanup. Store per-call state in the value and
keep the step table unchanged for the duration of the call.

The [implementation](flow.blood) records skipped positions in one machine
word for the first 64 steps. A skip at a higher position extends that
record by 64 bits per additional group. Repeated names are separate
positions. See the [ordering and boundary tests](flow_tests.blood).

## Use Flow in an HTTP app

[Endpoint](../endpoint/#pass-typed-state-from-middleware-to-an-action)
passes the selected route, request and exchange to guards. The
[test adapter](../testkit/endpoint/) can stop at an earlier step without
running the action. For a different transport, keep the same Flow calls
and supply your own state type and callbacks.

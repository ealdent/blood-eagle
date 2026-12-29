# Serve your first route

This example uses Blood Eagle as a dependency in a separate application. It accepts `GET /hello/Ada` and returns the text `Hello, Ada!` with an application header and a request ID. Use [Blood 0.0.25](https://github.com/anomalyco/blood/blob/v0.0.25/README.md#get-started), Clang 16 or newer and a directory outside the Blood Eagle checkout.

Start with an empty directory and run `git init`. Git needs read access to the framework repository. For a private checkout, configure a [Git credential helper](https://github.com/anomalyco/blood/blob/v0.0.25/docs/guide/packages.md) first. Keep credentials out of the package URL. The [Eagle generator](../tools/eagle/README.md) can create a fuller application instead.

## Choose the packages

Save this as `package.blood`. The example pins the [tested framework revision](https://github.com/ealdent/blood-eagle/commit/92d41bd679e2fd7aaddfe794479723a542302ad7). The application uses the HTTP request and response types directly. Blood brings in the pipeline through the endpoint package.

```blood
Package {
    name: "hello"
    entry: "hello.main"
    toolchain: "0.0.25"
    deps: [
        Dep {
            name: "endpoint"
            source: .Git {
                url: "https://github.com/ealdent/blood-eagle.git"
                rev: "92d41bd679e2fd7aaddfe794479723a542302ad7"
                path: "pkg/endpoint"
            }
            caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler]
        }
        Dep {
            name: "routes"
            source: .Git {
                url: "https://github.com/ealdent/blood-eagle.git"
                rev: "92d41bd679e2fd7aaddfe794479723a542302ad7"
                path: "pkg/routes"
            }
            caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler]
        }
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
```

These [capabilities and grants](https://github.com/anomalyco/blood/blob/v0.0.25/docs/guide/packages.md) match the pinned HTTP package. If you use a Blood workspace, put the toolchain and grants in `workspace.blood`. Keep both Git revisions together on upgrades, regenerate `package.lock` with `blood pkg lock`, inspect the diff, then rerun the tests.

## Connect a handler

Save this as `main.blood`.

```blood
namespace hello

priv fn table() -> Vec<routes.Route> {
    [routes.Route {
        id: 1, method: .Get, pattern: "/hello/{name}",
        handler: "greet", middleware: ["greeting"],
    }]
}

priv layer Hello: endpoint.Site {
    fn enter(_step: str, _req: http.Request, mut _tx: endpoint.Exchange) -> bool {
        true
    }

    fn handle(_route: routes.Route, req: http.Request, mut tx: endpoint.Exchange) {
        let name = req.param(0) ?? "world"
        tx.response = http.Response.text(200, "Hello, $name!\n")
    }

    fn leave(step: str, mut tx: endpoint.Exchange) {
        tx.response = tx.response.with_header("X-Wrapper", step)
    }
}

pub fn main() -> u8 fails {
    std.sys.IoError, http.RouteConflict, http.WorkerLimitExceeded, endpoint.InvalidLimits,
} {
    provide { std.sys.Host, std.tasks.PoolTasks, Hello, endpoint.Silent } {
        let port = std.num.parse_u64(std.sys.Env.var("BLOOD_PORT") ?? "4100") ?? 0
        if port == 0 || port > 65535 { return 2 }
        endpoint.serve_bounded(port.to_u16(), table(), endpoint.defaults())?
        0
    }
}
```

At startup, `table` supplies one declaration to the adapter. Blood compiles that table and matches the method and path. A match selects the route by ID and transfers the buffered request to a worker. The adapter calls `enter` for each declared middleware step, then `handle` for the route, then `leave` in reverse order. Here the handler reads the first captured segment, creates a text response and lets the wrapper add its header.

Return `false` from `enter` after setting the response to answer early. Every step entered so far still runs its `leave`. An unmatched request skips the site entirely. The adapter finishes both paths by notifying the observer and adding `X-Request-Id`. Replace `endpoint.Silent` with an implementation of `endpoint.Observer` to record outcomes. IDs are local to one application instance. The observer and site can run concurrently. Store per-request state on the exchange and synchronize shared mutable state.

The [bounded server](../pkg/endpoint/README.md) allows up to eight workers by default, subject to the scheduler limit, and 32 in-flight requests. Excess worker requests receive 503 with Retry-After before the site runs. The caller can replace `endpoint.defaults()` with `endpoint.Limits { workers: 2, max_in_flight: 8 }`. Give downstream calls their own deadlines so a worker can always finish during shutdown.

## Verify the contract

Save this as `main_tests.blood`. The in-memory adapter exercises the same declarations, middleware and handler without starting a listener. The [guide test](../tests/docs/guide.py) also builds the example and sends real HTTP requests.

```blood
namespace hello

test "greet only matching GET requests" {
    provide { Hello, endpoint.Silent, endpoint.Adapter(table()) } {
        let response = http.call(.Get, "/hello/Ada")
        assert response.status == 200
        assert std.bytes.to_str(response.body.as_bytes())? == "Hello, Ada!\n"
        assert response.header("X-Wrapper") == .Some("greeting")
        assert response.header("X-Request-Id") == .Some("1")
        let missing = http.call(.Get, "/missing")
        assert missing.status == 404
        assert missing.header("X-Wrapper") == .None
        let post = http.call(.Post, "/hello/Ada")
        assert post.status == 405
        assert post.header("X-Wrapper") == .None
    }
}
```

```sh
blood pkg lock
blood check
blood test
blood build hello.main -o ./hello
./hello
```

In another terminal try `curl -i http://127.0.0.1:4100/hello/Ada`. Check the wrapper header, then try `/missing` to see a 404 without it. Ctrl-C stops the listener.

## Where to customize

- To process a different request type, start with the [standalone router](routing.md) and [generic pipeline](../pkg/flow/flow.blood). The default HTTP adapter knows Blood's HTTP types.
- To replace a storage layer, keep the service contract and change the layer selected by `provide`. The [catalog's failure tests](../examples/catalog/app_tests.blood) exercise a failing store using the same handlers.
- For browser pages, follow the [catalog views](../examples/catalog/views.blood). They use contextual HTML escaping and normal links and forms. JavaScript belongs to the example and can be omitted.

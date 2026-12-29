# Design principles

These are our starting judgments. As we build, the reasons behind them will help us decide what to keep and what to rethink.

## Make the parts useful on their own

We're building one monorepo of independently useful packages. Someone should be able to use our router with their own database and rendering choices.

The framework and its implementation dependencies are pure Blood. That choice lets us explore how far the language can take a web framework. Applications can bring their own frontend code and tools.

We want people to be able to extend, wrap or replace any layer, including how requests are represented and processed. A useful contract describes the behavior a caller can rely on, including what happens when things go wrong. We'd like the built-in implementations to exercise the same interfaces available to everyone else. Trying a second implementation can reveal which assumptions accidentally leaked across a boundary.

## Give components names that hint at their work

A little wordplay suits Blood Eagle. Draw on blood and circulation or Norse mythology when the connection feels natural. Pulse is the reactive UI, Vitals collects request measurements, and Flow is the middleware pipeline. Reserve Bifrost for a future transport component. The separate names keep UI state and monitoring distinct in imports, generated applications and diagnostics. Keep the humor subtle and leave out the gore. Descriptive API names help people and agents use a library even if they miss the joke.

## Make the system easy for agents to understand

A good measure of the design is how little context an agent needs to make a change with confidence. An agent looking at a route should be able to discover what runs, which services it uses and where a failure came from. Machine-readable inspection and useful diagnostics can answer those questions directly.

We favor explicit application logic and wiring. Generation earns its place when it removes mechanical repetition and leaves the result easy to inspect, trace to its source and replace. We prefer typed configuration in Blood, with explicit environment overrides, startup validation and a way to inspect effective settings without exposing secrets.

## Let applications choose how the browser works

Server-rendered HTML, LiveView-style interactions and JavaScript-heavy applications all deserve first-class support. A project can mix them page by page. Agents should be able to discover and follow the project's preferences.

Keeping business operations independent of presentation makes gradual migration easier. An existing client can keep calling a familiar API while the backend changes underneath it. A server-rendered page can use the same operation directly.

## Give work a clear lifetime

Some work belongs to a request. Some belongs to the running application. Some needs to survive a restart. We want concurrency, supervision and background jobs to be part of the design from the beginning, with room to change how they run as Blood evolves.

The questions for callers are practical. Who owns the work? What happens when the caller leaves, a worker fails or the application shuts down? Being able to reproduce those situations in tests would make the answers much easier to trust.

## Learn from behavior and performance

We care about meaningful test coverage of major behaviors. Shared tests can show whether two implementations honor the same contract. The choice of testing style and when to write the tests depends on what we're trying to learn.

We want benchmarks across every layer and a range of realistic workloads. Pair measurements of individual operations with whole requests under load. A small cost repeated many times can dominate a request, while a slower operation might barely affect the user. Build times, test feedback and the work an agent spends on a change matter too.

Machine-readable results that we can compare over time help explain tradeoffs. A regression is a reason to investigate. A feature can be worth its cost.

## Let stability grow with adoption

During this early 0.x experiment we expect to break things and rewrite large parts. As we approach a public announcement, we'll put more weight on stable APIs and affordable upgrades. That includes the time and tokens an agent spends figuring out what changed. Community experience can shape longer-term commitments. We haven't set a timetable for 1.0.

## Questions for the prototype

- Can someone migrate one endpoint while keeping their existing frontend working?
- Can a developer replace a layer without editing its neighbors?
- Can an agent explain a request, change it and verify the result using only local context?
- Can we change how background work runs while preserving what callers rely on?
- Can we tell where a performance change came from and whether it matters to the application?

These questions can be explored in any order. The most useful result of an experiment may be discovering that we asked the wrong question.

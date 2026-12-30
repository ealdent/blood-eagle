# Working on Blood Eagle

Blood Eagle is a Blood-native, Phoenix-inspired framework in early experimentation. The [design notes](docs/design.md) explain the intent behind the current direction.

Use the part of the design relevant to the task. The prototype questions are invitations to experiment. They carry no implied implementation sequence, release criteria or extra deliverables for an individual change.

When working on a layer, consider what someone using or replacing it needs to know. Follow the application's choices about rendering and JavaScript. The pure-Blood decision covers the framework and its implementation dependencies.

Choose verification that fits the change. Tests help preserve important behavior across rewrites. Benchmarks help explain costs. For example, if WebSocket support increases latency, show where the cost falls and what the feature buys us. The measurement alone doesn't decide whether to ship it.

When evidence changes a design decision, keep a short account of what we learned and why the direction changed. A future agent should be able to distinguish a deliberate constraint from an idea we happened to try.

## Benchmark data

Write temporary runs under `build/`. Commit raw benchmark JSON, JSONL and run logs only to [blood-eagle-benchmarks](https://github.com/ealdent/blood-eagle-benchmarks) under the matching `bench/` paths. Use a separate clone. Never add raw files to this repository, even on another branch or in an intermediate commit.

Keep reports, HTML, derived tables, charts and code here. Follow [the data guide](bench/raw.md) to publish raw files first, then update `bench/raw-revision` and link samples to that exact archive commit. For local analysis run `python3 bench/raw.py fetch` or add `--report-only` for the Phoenix comparison.

# Working on Blood Eagle

Blood Eagle is a Blood-native, Phoenix-inspired framework in early experimentation. The [design notes](docs/design.md) explain the intent behind the current direction.

Use the part of the design relevant to the task. The prototype questions are invitations to experiment. They carry no implied implementation sequence, release criteria or extra deliverables for an individual change.

When working on a layer, consider what someone using or replacing it needs to know. Follow the application's choices about rendering and JavaScript. The pure-Blood decision covers the framework and its implementation dependencies.

Choose verification that fits the change. Tests help preserve important behavior across rewrites. Benchmarks help explain costs. For example, if WebSocket support increases latency, show where the cost falls and what the feature buys us. The measurement alone doesn't decide whether to ship it.

When evidence changes a design decision, keep a short account of what we learned and why the direction changed. A future agent should be able to distinguish a deliberate constraint from an idea we happened to try.

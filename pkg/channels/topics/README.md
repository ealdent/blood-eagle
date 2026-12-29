# topics

Turn Phoenix-style topic declarations into typed application choices.
This package has no network, channel or scheduler dependency.

```blood
@derive(Copy, Eq)
priv enum Room { Books, Team, General }

let routes = topics.Router.new<Room>([
    topics.Route { pattern: "room:books", target: .Books },
    topics.Route { pattern: "room:team:*", target: .Team },
    topics.Route { pattern: "room:*", target: .General },
])?
let selected = topics.Router.resolve<Room>(routes, "room:team:42")
```

The result selects `.Team` with suffix `.Some("42")`. A literal returns
`.None` for its suffix. A terminal star may match an empty suffix. The
matcher preserves case and any nested colons. It performs no URL decoding.
A bare `*` is a fallback for every remaining valid topic. Empty names
and topics over 255 UTF-8 bytes never match.

Build once before listening and share the immutable router. Exact names
use an indexed lookup. Wildcard prefixes are compared in declaration order.
The first declaration wins. A duplicate, misplaced star or declaration
hidden by an earlier wildcard returns an error with its zero-based index.
Put specific rules ahead of broader ones. At most 1024 declarations are
accepted in one table.

The typed target may be an enum or a small cloneable policy record.
The application remains responsible for authentication, suffix validation
and authorization. In a [channel join](../../../examples/cluster_chat/rooms.blood),
resolve the topic before deciding whether to accept. Carry any private
per-membership fields forward using `Join.state`.

The pattern syntax follows [Phoenix.Socket channel declarations](https://hexdocs.pm/phoenix/Phoenix.Socket.html#channel/3).
Blood Eagle additionally rejects unreachable rules during construction.

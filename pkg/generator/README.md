# Project generator

The `generator` package plans file changes without reading the filesystem,
accessing the network or executing the generated application. Depend on
the package with an empty capability list.

```blood
let p = generator.Project { name: "bookshelf", layout: "workspace", welcome: .Some(true) }
let plan = generator.project(p)?
for edit in plan.edits {
    // Show edit.path, edit.text and, for replacements, edit.previous.
}
```

The CLI sets `welcome: .Some(true)` for new web apps. This selects a
[themed HTML home page](../views/README.md#the-blood-eagle-artwork),
negotiated HTTP errors and a text greeting for clients without an HTML
preference. The field records the required dependencies for later
generation. Leave it absent when planning a text-only starter or
reading a ledger created before this option. Library packages never
use it. `WebApplication.welcome` defaults to true when a library
workspace gains a web package.

The generated `public_pages` function renders static HTML during server
startup. The `Web` layer owns those pages. Requests still choose the format
and status individually and receive their own response body. A rendering
error stops startup before the server accepts traffic. Keep data that
varies by request out of this shared state. Applications replacing the pages
can retain the `public_pages` and `Web` constructor signatures used by the
generated server wiring and resource tests.

`Project.layout` accepts `standalone`, `workspace` and `member`. `revision`
pins the framework for the first two layouts. `Project.file(name)` maps an
application path to its location relative to `eagle.json`. Pass the contents
of this manifest to `generator.read` to validate a saved project.

Choose `linked_reads: .Some(true)` and `database_wait_ms: .Some(3500)`
together at project creation for disconnect-aware reads. The web site
keeps an optional client identity across the generated callback.
Resource handlers obtain a scoped cancellation handle after checking
access. A split data package accepts only an optional borrowed
`std.tasks.CancelSource`, so a library or command-line client needs no
HTTP dependency. The package's repository keeps the sender first and
the verified account last. A local option initialized to `.None` uses
just the deadline. Pass that local by reference and consume it on exit
as shown in the generated tests. Adding the first database-backed
JSON or HTML resource (including a Pulse page) activates tracking.
New sockets select [the HTTP/1.1 adapter](../endpoint/channelhttp/)
whether or not tracking is active. The connection owner matches each
route and runs inline callbacks, including health checks. Only worker
routes enter the HTTP pool. WebSockets and long polls keep their own
lifetimes. The `routed` option in the socket declaration preserves this
choice across later edits. Ledgers without it retain the earlier
worker-only adapter unless linked reads, a route or delay limit, HTTPS
or socket monitoring select a routed listener.

Set `Project.route_workers` or `WebApplication.route_workers` to `.Some(2)`
to allow each worker route up to two of the shared HTTP workers. This
adds [keyed](../endpoint/keyed/) to the web package. The user-owned
`RouteKeys` in `app.blood` groups by route ID. Customize it before or
after adding features. The managed registry owns the worker pool and
[admission settings](../../tools/eagle/README.md#limiting-workers-per-route),
including disconnect tracking with linked reads. With `.None` there is
no classifier and the generated configuration omits the route limits.

Set `Project.max_worker_delay_ms` or `WebApplication.max_worker_delay_ms`
to `.Some(250)` to check a request's age at HTTP worker dispatch. A
request at least 250 ms old gets 503 before the handler runs. A worker
checks the age at dispatch. A [keyed lane](../endpoint/keyed/) can also
skip an expired waiter when a slot opens. Running handlers keep their
own deadlines.
The [endpoint](../endpoint/README.md) uses the transport timestamp,
which may include time spent reading input. The generated web executable
accepts `BLOOD_MAX_WORKER_DELAY_MS` in the range 0 through 60000. Zero
disables the check. With `.None` the generator omits the setting
entirely. The data package stays independent of HTTP.

Startup template 3 adds [HTTP budgets](../../tools/eagle/README.md#check-what-one-busy-route-can-occupy)
to `config --explain`. The generated registry derives the remaining
worker and admission capacity from the same validated settings used for
startup. Older project templates keep their existing report and listener
wiring. A new Vitals activity dashboard with a worker delay limit opts
into reporting expiry even on a previous template.

`generator.batch(project, additions, true)` creates a new project and
adds its requested features to a single plan. Omit `fresh` to extend a
saved project. Each `Addition` holds a `feature` and optional `Reuse`
requirements. The result contains `plan` and the application-owned template
`slots`. Rendering each feature as it is added preserves earlier modules
byte for byte. Rendering shared wiring only at the initial and final
states avoids rebuilding every registry after every step.

An `Edit` with `previous: .None` requires a new file. With `.Some(before)`,
only replace a regular file whose content is exactly `before`. The caller
owns conflict detection, applying the whole plan and handling failures.
See [the CLI adapter](../../tools/eagle/files.blood) for a filesystem
example and [Eagle](../../tools/eagle) for the user-facing commands.

`blood test pkg/generator` exercises the pure interface. The
[external smoke test](../../tests/generator/fresh.py) verifies that the
pinned dependency graph builds outside this source workspace.

## Moving a project to Blood 0.0.25

First check `generator.needs_ui_upgrade(project)`. If true, follow the [Pulse migration API](../../docs/pulse-upgrade.md#editors-that-call-the-generator-directly) even for an existing Blood 0.0.25 project. It includes a targeted source edit and preserves the application's existing routes.

For projects without legacy UI features, `generator.upgrade(project)` plans the transition from Blood 0.0.24.
The second argument selects a framework revision and the third selects
the original compiler. For either 0.0.23 or 0.0.24, read the declaration
at `generator.upgrade_file(project)?`, then pass its contents to
`generator.previous_toolchain(text)?` to select the original template.
The pin alone does not authorize overwriting files.

1. Compare every file in `checks` with its required previous text.
   This covers declarations that will stay unchanged, too.
2. Write `staging` into an empty private directory. Run Blood 0.0.25's
   `blood pkg lock` there, then read the resulting lock.
3. Recheck the inputs. Apply `changes` together with the new lock,
   preserving the original lock. The optional `guide` edit is safe only
   when the existing README matches its previous text exactly.

The compiler-only migration leaves application code and ledger feature declarations
unchanged. See the [CLI adapter](../../tools/eagle/upgrade.blood) for
conflict handling.

## Looking up source paths

`generator.outline(project)` returns a `ProjectSummary` for a validated
ledger. Pass an optional exact model name to select all its declarations
while keeping their original positions. The report lists expected files
in each package, services, presentation roots, actions, scope, preloads
and browser preferences. It does not open files or build templates.
Use `generator.read_outline(text, model)` for a serialized ledger.
The `eagle guide` command renders that data as Markdown or JSON.

## Browser file controls

Set `feature.uploads = generator.upload_fields("photo,proof")?` before
extending a project with HTML, a combined resource or a new Pulse editor.
The selected
fields must be binary fields. The generated editor and multipart
decoder live in the web application. The data package and JSON
presentation retain their existing Base64 contract. File inputs
require the normal create or update form. [Pulse editors](../../tools/eagle/README.md#file-inputs-in-a-pulse-editor)
inherit the HTML file controls. The HTTP editor shares the HTML decoder.
With `--phoenix` the page accepts selection metadata and grants one binary
upload channel per selected input on save. A single form owner checks
the peer, record, editor and completion of all selected files.
Set `feature.image_previews = generator.upload_fields("photo")?` on a
connected Pulse editor with forms to preview selected images locally.
Only HTML file controls may be listed. This setting has no effect on
which bytes the application accepts. Draft checks skip files and redacted values.
Generated handlers publish the on-wire fields in `routes.Operation.multipart`.
Applications pinned before `routes.FormPart` need an upgrade before opting in.

Set `feature.page_size = .Some(8)` on a context or the command that
creates it to cap every list at eight records. The [shared page
size](../../tools/eagle/README.md#choosing-the-list-size) is stored on
the context. Omit the option to use an existing context's value or
the default of 50 for new contexts. The basic list operation includes
one lookahead. The preloaded operation hides it behind a next cursor.

Use `feature.summary_field = "title"` to add a typed
[compact row](summary.blood) to a new context. Generated browser lists
use this selection while JSON clients and single-record lookups keep
their original contracts. The [example and parameter
rules](../../tools/eagle/README.md#reading-fewer-fields-for-browser-lists)
describe the additional domain operations for custom service layers.

## Extending an application

```blood
let app = generator.read(manifest)?
let resource = generator.feature("context", ["Library", "Book", "books", "title", "year:integer"])?
let plan = generator.extend(app, resource)?
```

A feature may add dependencies, startup wiring, source and tests. A new
context creates its schema if needed. Existing generated modules stay
under the application's control. The manifest records declarations in
insertion order, keeping earlier migration versions stable. Use
`generator.pin(app)` for an explicit framework revision update.
Neither operation resolves the compiler lock or writes files.

The `runtime` field selects the application startup template. Version 2
marks value-only SQLite configuration as copyable and reports generic
startup failures at the catch site without printing storage or transport
details. A missing field and version 1 retain their original startup
templates. Keep the field unchanged. The update plan compares both
`main.blood` and `registry.blood` with the expected prior source when
it needs to edit them.

New controller actions return either a complete response or a public
status to [the controller fallback](../controller/replies.blood). An
action can still return validation details or an explicit database
outcome header. The fallback turns any remaining failure into a generic
500 in the requested format. Adding a presentation leaves existing
controllers alone.

`feature("json", args)` and `feature("html", args)` plan a single
presentation. `feature("resource", args)` plans both. The arguments start
with a context name, model name and table followed by the editable fields.
A second presentation reuses the prior schema and context. A newly
installed presentation reserves a block of 16 route IDs starting at
`100 + 16 * position`, where `position` is its zero-based manifest index.
An existing declaration keeps its ID when a new feature is appended.

[Upgrading a project that already has stateful pages](../../docs/pulse-upgrade.md) keeps its existing URLs. For new projects `feature("pulse", args)` adds HTML and a Pulse list. Pass `["javascript"]`
in the feature's `options` field to request the optional application-owned
client. HTTP lists use a concurrent `pulse.Registry`. The manifest marks
that choice so projects created with an earlier `pulse.Store` keep their
existing storage and source when adding unrelated features.

Pass `["javascript", "push"]` for [write notifications](../../tools/eagle/README.md#refreshing-a-pulse-list-after-a-write),
or `["javascript", "forms", "push"]` to include the editor. Append
`"scope"` for a new private schema. The plan includes a routed socket,
a local publisher and a `WriteEvents` service in the package that owns
the database. The ordinary owner entry point, `Owner.run` in a split
project, keeps its original services and ignores notifications. Use
`Owner.run_observed` to supply a `WriteEvents` layer. The generated web
layer supplies a bounded publisher, and the browser uses
its ordinary HTTP read path to refresh the page. Use `outline` to find
the feature's `push_topic`. Other pages keep their existing transport.

Use `["javascript", "phoenix"]` for a
[LiveSocket page](../../tools/eagle/README.md#using-the-phoenix-livesocket-client).
Use `["javascript", "forms", "phoenix"]` to edit on the connected page.
Insert `"validate_on_change"` and then `"pages"` before `"phoenix"` to
enable either or both. The generated page resolves the editor address on
GET, history changes and reconnects. Only topics with panel URLs include
`live_patch` in their list of worker events.
Append `"push"` before any `"scope"` to have the same socket signal
writes. `outline` returns the `page_topic` pattern and any `push_topic`.
This plan installs `phxview.Pages`, a routed socket, channel workers and
public files. The application supplies the browser modules using its
generated npm lock. Other lists can keep their HTTP clients. The choice
is per resource and the socket's account scope must match the page.

Use `feature("auth", ["Accounts", "User", "users"])` to plan a browser
account flow, and `feature("presence", ["Room"])` to install a socket,
channel and presence callbacks. `feature("assets", [])` creates a public
file mount and source assets. `feature("release", [])` adds an editable
deployment check. Its optional `["docker"]` feature setting also plans
a minimal Linux image, an explicit IPv4 listener setting and a deployment
guide. Applying that setting to an existing release retains the existing
deployment policy. The CLI handles compiler invocation and release
packaging outside the pure generator. Building and running containers
remain separate operator commands.

The account generator accepts `["persistent"]` as its feature options.
It adds `accountstore` and the Blood KV filesystem grant, then binds the
journal to the server's lifetime. Read [the account storage notes](../auth/kv)
before choosing a directory. Use a stable session key to preserve browser
logins across restarts.

`python3 tests/generator/member.py build/eagle` installs a local member into
a temporary workspace, assembles its native release and verifies that the
workspace lock and served assets travel with the executable.

### Requiring existing declarations

Use `generator.extend_with(project, feature, generator.Reuse {
require_context: true })` to require an existing matching context and
schema for a web feature. `require_schema: true` allows adding a new
context that depends on a previously declared schema.
`merge_context: .Some(false)` refuses to add a model under an existing
context name. These checks apply to the requested plan only.
`generator.extend` keeps the automatic behavior.

## Account ownership

For an application with an account service, add `"scope"` to a schema,
context or presentation request's options to create a private table.
For example, `generator.feature("resource", ["Library", "Book", "books",
"title"])` followed by `feature.options = ["scope"]` plans two protected
presentations. For Pulse pages with the optional client, use
`["javascript", "scope"]`. The manifest records ownership on the schema
and derives all future presentations from it.

Apply the same flag to the first socket, channel or presence request
to create an authenticated socket. See the [Eagle account and
socket guide](../../tools/eagle/README.md#private-resources-and-channels)
for how delivery checks work and what happens if the journal is busy.

## Field declarations and compatibility

`Field.kind` stores the canonical declaration. A plain `string` normalizes
to `str`, and `string:unique` to `str:unique`. UUID, calendar and timestamp
fields normalize to canonical strings. Enums accept only declared values.
A `references:TABLE` field uses the project's integer or UUIDv7 key type.
Declare parent schemas first. Managed child migrations install supporting
indexes on managed tables without editing earlier migrations.

New contexts record `"constraints"` in their options. They map conflicts
to a field-level issue or a referenced parent error. Earlier version-one
manifests retain their original field and context representation, including
the exact prior registry used for update conflict checks. Future generators
read those records without rewriting application-owned context modules.
See the [CLI examples](../../tools/eagle/README.md#typed-fields-unique-values-and-references)
for browser and API behavior.

## SQL table names and external storage

Set `Feature.storage` when declaring a stored model.

```blood
let author = generator.feature("schema", ["Author", "authors", "name"])?
author.storage = .Some(generator.Storage {
    table: "catalog_people", primary_key: "person_pk", external: true,
})
let plan = generator.extend(project, author)?
```

The schema keeps this policy in `eagle.json`. Omitting it preserves the prior
manifest and generated code. SQL uses the physical table and key column.
The generated `sql.Row` decoder maps that key to `id` for the public record.
URLs, filenames and trace sources continue to use the original plural. References resolve
both names to the same earlier declaration and enforce the same account
scope.

Call `generator.tables(project)` for a typed inventory and
`generator.table_sql(project, "Author")` for an example definition.
These functions read the ledger. Neither function inspects live storage.
An external schema reserves its declaration slot without registering
a migration. Its sample SQL belongs only in isolated test fixtures.
Production startup reads typed SQLite column, index and foreign key
metadata before any managed migrations. See the
[storage contract](../../tools/eagle/README.md#using-existing-sqlite-tables)
for the constraints, the explicit library verification call and checks
that remain the database owner's responsibility.

## PostgreSQL applications

Set `Project.database` to `"postgres"` for a new project. An empty value
preserves prior SQLite ledgers and generated files. The generator emits
migration SQL for both provider dialects. Generated tests still run on
private SQLite connections. The PostgreSQL variant chooses the SQL with
`sql.Db.dialect()`, including for a split or reusable data package. Use
`table_sql` for the project's selected dialect.

Only the web application depends on the PostgreSQL adapter and parses
`BLOOD_DATABASE_URL`. Library callers provide `sql.Db` and own the pool.
Connection credentials never enter the project ledger, generated SQL,
provider diagnostics or public configuration. Review the
[driver settings and integration test](../../tools/eagle/README.md#choosing-postgresql)
before running an application.

For an application with a dedicated PostgreSQL schema, set
`Project.database_prefix`, or `WebApplication.database_prefix` when adding
a web package to a data workspace. Use an existing lower-case PostgreSQL
schema such as `shelf_data`. The generated server applies the search path
at connection startup, verifies the selected name before migrations and
reports it in `config`. Its `table_sql` examples qualify object references.
A library accepting `sql.Db` cannot select a connection's schema. Its
caller supplies the desired connection settings.

For a SQLite or PostgreSQL web application, set `Project.database_workers` to
`.Some(n)` with `1 <= n <= 16`. The generated server uses a shared pool
and up to `n` scoped workers borrowing that provider. SQLite requests
`n - 1` read-only connections alongside a single writer. Each command stays
on one worker through any transaction. Migrations run before requests.
The default keeps one database owner.

Set `Project.database_wait_ms` to `.Some(n)` from 1 to 60000 to
generate `repo.call_for` for each repository command. This deadline
applies after admission and costs a shared claim per command. Wait
failures become `Failure.Withdrawn` before claim or
`Failure.Unconfirmed` after claim. A claimed write can still commit.
The option also works on SQLite and in generated libraries.

## Application templates

Pass a successful `extend` result with the original project and request to
`template_slots`. Each eligible new component reports its exact filename,
destination path and package namespace. `customize` validates all supplied
templates and stages the replacements before mutating the plan. No disk
access or evaluation occurs in these functions. The CLI reads files only
when explicitly given a template directory. See the
[template example](../../tools/eagle/README.md#supplying-project-templates).

## Typed arrays

`array:str`, `array:i64`, `array:bool` and `array:f64` map to native vectors
in drafts, records and HTTP requests. The generated SQL row decoder uses
a private `sql.Row` projection with text columns. Both validation and row
decoding call the same per-field parser. It limits the raw input to
128 KiB, arrays to 64 items and strings to 1–255 Unicode scalar values.
SQL parameters use `std.json.encode` so submitted whitespace never enters
a unique index. Generated API descriptions include the item type and
state the item cap. See [array fields](../../tools/eagle/README.md#array-fields).

## Redacted fields

The canonical field kind uses a `redact:` prefix, for example
`redact:str:unique`. Older ledger entries can still use `redact` as
an enum choice or table name. Validation, SQL and account ownership use
the underlying type and constraints. The generator creates a separate
JSON response record containing only visible values. A stored row,
draft or field projection with a redacted field has no derived JSON
codec and uses a custom `std.Show` callback on that field.

This is an output policy. The application and SQLite still have access
to the original value. See [redacted fields](../../tools/eagle/README.md#keeping-fields-out-of-generated-responses)
for request semantics and remaining disclosure risks.

## JSON documentation

Set `Project.format` to `2` for a new project to request a complete JSON
object schema for each generated API resource. The user's JSON file owns
both its representation and the descriptors. The registry collects those
components only for the application's `openapi` command. Compound names
such as `BookInput.Patch` describe the wire format of a partial request.
Use [the CLI examples](../../tools/eagle/README.md#typed-openapi-documents)
for the complete workflow.

The default format stays at `1`. Reading or repinning either format
preserves it. Existing applications can add new resources without replacing
their startup code or changing the public contract of an earlier endpoint.

### Optional response metadata

After the first JSON presentation in a format-two application,
`extend(p, feature("replies", [])?)` installs the response exporter.
The plan expects the unmodified generated `main.blood` entry point.
It creates an application-owned descriptions module and adds the
per-resource policies to the managed registry. The exporter checks
the generated ID block, handler and presentation to distinguish a
JSON endpoint from an HTML route with the same name. All metadata is
constructed on demand by the application’s `openapi` command.
See [response contracts](../../tools/eagle/README.md#adding-response-contracts)
for headers, errors and known limits.

## Slow channel callbacks

Set `["worker"]` on a socket, channel or presence feature to install
`channelwork` and generate the user-owned `socket_worker.blood` handler.
For a new private socket, use `["scope", "worker"]` after installing
authentication. The first request installs one pool for that socket.
A request naming an existing declaration records the worker option on
that feature without moving any later route IDs. Subsequent generators
reuse the policy and keep custom callbacks intact. New installations add
a `"limits"` marker to the ledger to expose the policy through channel
inspection. An earlier worker ledger continues to list event names only.

Selection uses the event name across all topics. The generated worker
moves `message` handling off the socket owner, rechecks any scoped grant
and invokes the same authorization-aware topic dispatcher as direct
callbacks. See [bounded channel work](../../tools/eagle/README.md#bounded-channel-work)
for limits and cancellation behavior.

`Project.runtime` identifies the client-owned startup API. New projects
use version 1 to expose the effective HTTP response deadline in
`eagle config`. An older manifest without this field remains at version
0. Subsequent operations preserve its serialized form, registry contract
and user-owned startup code.

## Account verification

The auth feature emits the account actions, native HTML forms, verification
handlers and tests as application-owned source. Two IDs at the end of the
account route block serve `GET` and `POST` on `/PREFIX/reauthenticate`.
For example, an auth feature with `web_prefix: "/staff"` and
`plural: "users"` puts both handlers at `/staff/users/reauthenticate`.
This also works on the `accounts` feature passed to `new_web`.
The optional account-scope endpoint retains the last slot. Projects with
an existing auth feature keep their files and prior IDs when adding a
new feature.

See [recent verification](../../tools/eagle/README.md#confirming-recent-account-access)
for credential lifetime, the outbox and account ownership.

To give future resources and sockets an account scope, set the auth
feature's options to `["default_scope"]` or `["persistent", "default_scope"]`.
`default_scope(project)` reports the policy. For an explicit public
addition, call `extend_with` with `Reuse { no_scope: true }`, or pass the
same `Reuse` value on a batch addition. The option is local to the
request. A later public presentation on that model requires a fresh
opt-out while this policy is active. See
[default ownership](../../tools/eagle/README.md#making-account-ownership-the-default).

## Generated route types

A newly installed JSON or HTML resource carries `"links"` in its manifest
options. Each presentation owns a route enum and helpers for paths and
absolute URLs. The generated tests pass every action through the
application router. New forms, redirects and JSON location headers use
the same helpers. In startup version 2, [`eagle routes --examples`](../../tools/eagle/README.md#previewing-generated-resource-links)
uses those constructors and the compiled table to show real application
paths with an example member ID and cursor. It does no database work.

`generator.extend(app, generator.feature("links", ["Book"])?)` adds any
missing HTML and JSON link modules and tests by reading the original
feature positions. The manifest order stays intact, and user-owned
controllers, route sources and migrations receive no edits. This also
works with a version 1 manifest. See
[link examples](../../tools/eagle/README.md#linking-to-generated-resources).

The enum exports `endpoint`, `to_path` and `to_url` because the controller
and the helper are separate files. During the Blood 0.0.23 prototype,
private enum methods were unavailable to callers in the controller.
A call to `path` also resolved to the unrelated `http.Route` trait.
The shared rendering code stays private to the helper source.

## Inspecting generated source

The CLI can check route IDs, host declarations, reverse links, named
source stages and test hints with
[`eagle routes --check`](../../tools/eagle/README.md#checking-the-route-inventory).
Generated Pulse actions trace request dispatch, event handling, persistence
and rendering. A scoped action also points to its account check. The
optional browser script has its own delivery trace and test.

For an editable Pulse presentation, set the requested Pulse feature's
`options` to `["javascript", "forms"]`. Append `"scope"` for a private
schema. The ledger adds `"concurrent"` first. The extra `books_pulse_forms.blood`
template slot renders an editor using the HTML fields and calls the
generated context. The list refresh and editor reuse each other's sealed
regions. Stale stream revisions are checked before invoking the context,
and the database still checks the row version. See
[editing on the Pulse page](../../tools/eagle/README.md#editing-on-the-pulse-page)
for replay limits, recovery and the native fallback.

For [validation during editing](../../tools/eagle/README.md#checking-one-field-as-it-changes),
append `"validate_on_change"` to the requested options. This requires
`"javascript"` and `"forms"`. The guide, handler and client use the same
list of public fields. The `validate` event accepts one field and value
after the usual browser checks, runs the schema locally and returns that
field's messages as JSON. With `"phoenix"`, the active page receives a
hook event and answers through `Pages.query`, the read-only socket path.
Both clients skip storage and leave the editor and stream revisions alone.
Keep all checks that depend on the record, other fields or storage in
the write path.

New Pulse presentations include [typed resource links](../../tools/eagle/README.md#linking-to-generated-resources).
The `links` option in the saved declaration records the generated pair
of source and test files. Leave that option out of the request. Use
`feature("links", ["Book"])` to add missing helpers to an existing model.
The application can keep its original handlers.

For [bookmarkable pages](../../tools/eagle/README.md#bookmarking-a-pulse-page),
set `options` to `["javascript", "forms", "pages"]`. Insert
`"validate_on_change"` before `"pages"` for field checks. Append `"push"`
for notifications and `"scope"` for an account-owned presentation.
The ledger records the account scope on the schema. The generated actions
share one panel renderer across direct requests, event replies and
refreshes. The public server paths are listed in `page_routes` in the
resource guide.

When moving code, update the route's source declarations alongside the
handler. The checker looks for declared names in the current checkout.
It cannot infer which code a custom handler calls.

## HTTP-free data packages

`Project.layout` accepts `"library"` for a standalone data package,
`"library_workspace"` for a workspace with one library at `pkg/NAME`,
and `"library_member"` for a package in the framework checkout. A
library accepts schema, embedded and context requests. HTTP commands
and release scaffolding require an application.

The library exports records, validated drafts, services and an opaque
database owner. The application supplies the connection. If a schema
uses `"scope"`, its repository takes a verified account scope.
[The independent consumer](../../tests/generator/library.py) uses the
public API of a generated package.

## Split workspaces

`Project.layout = "split"` creates two packages with one feature ledger.
The data package sees only schemas, embedded records and contexts.
Feature discovery, validation and ID assignment still use the complete
ledger. Adding a template after an API or a context after a schema keeps
earlier migration IDs stable.

Generated request handlers call public data-package services and validators.
Their tests use the public owner, repository and draft APIs too. In the web
package the test setup for foreign keys inserts fixture parents before the
owner starts. Tests in the data package exercise the underlying services
independently of the HTTP app.

## Validation cost

The generator accepts up to 4,096 entries. A combined resource expands
to a schema, context, JSON and HTML declaration. A Pulse presentation
adds another entry. During validation, a reference resolves only to a
table declared earlier. An action similarly requires its earlier context.
Indexes are discarded at the end of the pass. The ordered feature list
in `eagle.json` remains the source of route and migration IDs.

See [bench/generator](../../bench/generator/) for repeatable measurements
of validation, manifest reads and planning edits for existing projects.

## Resource paths

`Project.api_prefix` sets the JSON default for new resources. Use
`Feature.api_prefix` to override it for a JSON or combined resource
request. `Feature.web_prefix` adds a web path to auth, JSON, HTML or Pulse
requests. Use `web_namespace("Studio.ReadingRoom")?` to convert a web
namespace to its literal path. The API base comes first. A single slash
removes the prefix. Omitted values preserve the existing defaults.

The generator stores these choices in `eagle.json`. Empty fields are
omitted to preserve the exact byte representation of existing manifests.
The Pulse generator inherits the HTML path when adding behavior to an
existing resource. A conflicting path fails planning before files are
written.

The CLI's [resource example](../../tools/eagle/README.md#choosing-resource-paths)
and [integration test](../../tests/generator/mounts.py) show the route
inventory, generated helpers and application behavior.

## Resource identifiers

Set `Project.id_type` to `"uuidv7"` when creating a new project to
generate UUIDv7 primary keys. The default empty string selects integer
keys and stays out of the manifest. A split workspace passes the same
strategy to its data project. Relationships use the parent's key type.
A scoped foreign key also requires a matching owner subject.

The [key templates](keys.blood) supply a checked string parser, a
SQLite column constraint and matching cursor codecs. The SQLite owner
holds a single `std.uuid.Sequence` for its lifetime and takes the clock
and random services. It generates the key when executing an insert.
Context commands carry `std.Uuid` values. SQL parameters and JSON
responses use a canonical string. A malformed member or cursor fails
at the HTTP boundary before reaching storage.

See the [CLI example](../../tools/eagle/README.md#using-uuidv7-resource-ids)
and [integration test](../../tests/generator/binary.py).

### Application-owned SQL migrations

`generator.migration(project, label, sql, sqlite)` returns a source plan
without side effects. A project needs at least one declared schema.
The fourth argument is an optional SQLite variant for PostgreSQL apps.
`generator.migrations(project)` returns the ordered ledger entries and
their generated source paths. Custom labels enter the ledger, while SQL
lives only in the new source module. In split projects the web registry
continues delegating to the data package. Prior migration source remains
unchanged. See the [CLI migration guide](../../tools/eagle/README.md#add-a-migration-to-an-existing-schema)
for execution, checksums, and compatibility constraints.


### Compiled migration status

Use `extend(project, feature("migration_status", [])?)?` after the first
persisted schema. The generated registry creates a single, ordered
migration list for reporting and application. A generated data library
exports `migration_status()` returning `Vec<EagleMigrationState>` with
`version`, `name` and `status` under the caller's `sql.Db`. A split web
package delegates to it. Read-only queries compare the stored metadata
to the compiled script checksums. A package without this feature keeps
its prior registry and execution path.

See [comparing migrations](../../tools/eagle/README.md#comparing-the-compiled-migrations-to-the-database)
for command options, exit codes, limits and file-opening behavior.

### Automatic timestamps

Set `Storage.timestamp_type` to `"utc_datetime"` on a new schema to add
read-only `inserted_at` and `updated_at` columns. The generated domain
owner obtains both values from `std.sys.Clock` and exposes canonical
RFC 3339 text. The CLI uses `--timestamps`. See the
[timestamp guide](../../tools/eagle/README.md#automatic-timestamps).


### JSON objects

The `map` type retains the exact numbers and nested values of
`std.json.Value`. Input and stored objects use the same validation
helper. Generated OpenAPI components use `routes.JsonType.AnyObject`.
See the [field contract](../../tools/eagle/README.md#json-object-fields)
for data limits, replacement semantics, and redaction.

### Local HTTPS

`feature("https", [])` opts a web project into a single
[negotiated listener](../../tools/eagle/#run-the-generated-application-over-https).
The plan creates `secure_transport.blood` and its tests. The registry
loads one identity before starting the database or account journal,
lends the wire to the request and channel services, and closes it after
they drain. Existing applications keep their plain listener unless the
feature is installed. In a project without channels the HTTP/2 adapter
still uses the socket transport, so the manifest grants that dependency
through `secure`. A channel project already has a direct dependency.

### Logging

`feature("vitals", [])` adds a [private dashboard and two exports](../../tools/eagle/README.md#private-vitals-dashboard)
after `auth`. The plan creates `request_vitals.blood` and its tests.
All three routes run on HTTP workers. They check the current account
against the application's `vitals_allowed` policy before copying a sample.
The server retains one bounded meter until shutdown. Leaving the
operator address unset hides the reports and keeps measurement active.
Adding this observer does not add an account scope endpoint to an
application that did not have one.

Use `Feature { kind: "vitals", options: ["failures"] }` to count
[reported causes separately from final status codes](../../tools/eagle/README.md#count-reported-failures).
It can extend an existing dashboard. Supply the request flags in order
(`sockets`, `admission`, `reserve_worker`, `failures`), omitting any you
do not need. Include `admission` with `reserve_worker`. The saved manifest
expands that request into the meter options and a separate socket feature
when selected.

To include socket activity, pass `Feature { kind: "vitals", options: ["sockets"] }`
after account and socket setup. The plan adds the request feature if
absent, then appends `socket_vitals`. This keeps each existing route ID
and leaves the operator policy in the request module untouched. The
socket attachment collects a bounded sample. The three extra GET routes
share the operator check, copy one sample each and render on workers.
Installing only the request feature avoids the attachment and its meter.

`feature("logger", [])` installs a bounded request observer for both HTTP
listener variants. `access_log.blood` is application-owned. Its policy
receives endpoint metadata and chooses a level for each completed request.
The generated registry starts the writer after opening the signal watcher
and drains admitted records before releasing the buffer. No logger package,
writer or per-request queue is required without this feature.

### Optional fields

A canonical field type such as `optional:i64:unique` or
`redact:optional:map` represents an `Option<T>`. Use
`feature("schema", ["Book", "books", "title", "edition:optional:integer"])`
to parse declarations. The ordinary validator still checks each supplied
value. An absent or blank field becomes `.None`. The HTTP adapter retains
omitted PATCH values and translates explicit nulls to empty attributes.
The SQL adapter binds absent values to SQL `NULL`, including optional
objects and arrays. A mapped table must allow nulls for those columns.
The default remains required. Existing enum choices and referenced tables
named `optional` retain their original meaning.

## Refreshing PostgreSQL storage contracts

A mapped table with a scoped optional reference must allow a non-null
owner and a null parent ID in the same row. PostgreSQL's `MATCH SIMPLE`
permits this. `MATCH FULL` disallows it. New declarations store
`reference_match: "simple"` in their schema storage policy. The generated
registry checks the PostgreSQL catalogs before serving requests or
running migrations. Single-column references still allow either match mode.

For a legacy project, `generator.upgrade_storage(project)` returns a
plan updating the prior registry and ledger only. It requires a matching
declaration to upgrade. Verify every previous file before applying this
plan. The operation leaves SQL, package locks, and application modules
alone. Rebuild to activate the stricter preflight.

## Generating parent lookups

Set the `preload` field on a context request to a list of the schema's
reference fields. Validation rejects duplicate names, non-reference fields
and a generated `WithParents` type that would collide with an application
model. A parent schema must precede its child. References to a table alias
resolve to the same model and physical key as its declaration.

The [context generator](associations.blood) adds one typed command to the
domain service. The database owner reads up to 51 rows to identify a next
page, then queries each populated reference field using at most 50 bound
IDs. Every query uses that table's ownership predicate. The returned maps
contain one entry per distinct parent per field. A populated reference
whose matching parent cannot be read fails the whole operation.

On a context with a `summary_field`, set `summary_parents` to
`parent_labels("author_id:name")?` to narrow one preloaded parent to
its key and a visible scalar. The [row generator](parent_rows.blood)
uses the physical primary key and exact field type, including nullability.
It changes only the corresponding map in `summaries_with_parents`.
The ordinary lookup still returns full records. The context owns
each selection and the guide reports it as `summary_column`.

Set the `labels` field on a browser presentation with
`parent_labels("author_id:name,editor_id:name")?`. The generator
[checks both fields](parent_labels.blood) against the schema and
preload declarations before rendering a projection. Each HTML or Pulse
row reads the selected value from the corresponding page map.
Fields marked for redaction cannot be selected. See
[showing related names](../../tools/eagle/README.md#showing-related-names-on-a-list).

[Consumer tests](../../tests/generator/associations.py) load a 50-row page,
a final row without an editor and another account's empty page. They enforce
six statements for each of the full and compact walks and one additional
summary read through Blood's SQL query budget. The generated
data package has no HTTP dependency. See the [CLI guide](../../tools/eagle/README.md#loading-parent-records)
for an example.

## Checking generator-managed files

`generator.wiring(project)` returns the expected paths and byte-for-byte
text for the ledger and every package, workspace and registry declaration
the generator manages. Its `ManagedFile` entries describe expectations.
They have no installation operation. Editors can compare the expectations
with current files while leaving local changes alone. The
[CLI checker](../../tools/eagle/README.md#checking-generated-wiring)
reports statuses without including either side's source.

## Adding a web application to existing data

For a generated `library_workspace` use
`new_web(data, WebApplication { name: "catalog", typed: true })`.
The returned plan adds the web package, updates workspace membership and
preserves feature positions. The existing data package remains unchanged
and `Project.data_name()` identifies it after promotion. Supply an `auth`
feature in `WebApplication.accounts` for a library with scoped records.
Compare the input's `wiring` with the checkout before installation. See the
[CLI instructions](../../tools/eagle/README.md#adding-a-web-application-to-an-existing-data-workspace).

### Selecting resource actions

Call `request.actions = generator.resource_actions("index,show")?`
on a `json`, `html` or `resource` request before `generator.extend`.
A combined resource reserves that selection on both new presentations.
For different lists generate each presentation separately. The second
parameter chooses exclusion, so `generator.resource_actions("delete", true)`
leaves every other action. `generator.json_actions` accepts the same
arguments for JSON callers. The project ledger stores actions in declaration
order. An absent list preserves all operations. Unknown and repeated names
or an empty result are errors.

HTML creation and updates include their forms. Deletion needs a detail
or index page on which to show the form. Pulse lists need the HTML index
and inherit available links from the installed pages. The shared context
retains every data operation.

## Notification delivery

A notifier's `Feature.options` lists its events. Set `Feature.delivery`
to `"mailer"` to add an application-specific message builder, a layer over
the [mailer interface](../mailer/) and a local MIME preview. This is
independent of event names. A generated `auth` feature can select the same
delivery when it creates its notifier. If an appropriate notifier already
exists, account startup follows its choice. The default remains a private
JSON outbox and requires no mailer dependency.

See the [CLI walkthrough](../../tools/eagle/README.md#generating-account-access-and-delivery)
and [emitted adapter code](mailer.blood).

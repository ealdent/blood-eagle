<h1 align="center">
  <img src="docs/eagle.svg" width="96" alt=""><br>
  Blood Eagle
</h1>

<p align="center">
  Server-rendered pages, JSON APIs and real-time updates in one native Blood application.
</p>

<p align="center">
  <a href="#getting-started">Get started</a> ·
  <a href="docs/guide.md">Examples and packages</a> ·
  <a href="https://ealdent.github.io/blood-eagle/">Phoenix benchmarks</a> ·
  <a href="bench/README.md">All benchmarks</a> ·
  <a href="https://github.com/ealdent/blood-eagle/actions/workflows/check.yml">Build status</a>
</p>

Blood Eagle is a web framework inspired by [Phoenix](https://www.phoenixframework.org/)
and written entirely in [Blood](https://github.com/anomalyco/blood). Use its
[packages](docs/guide.md#use-a-package) independently or generate an application
you can edit.

- **Share one data model.** Generate HTML forms and a JSON API backed by the same
  validation rules and database operations. Use SQLite or PostgreSQL.
- **Choose how each page works.** Start with ordinary forms, update just
  the parts that change with [Pulse](pkg/pulse/README.md), or keep your existing
  [JavaScript client](examples/client/README.md).
- **Keep clients in sync.** Broadcast updates over WebSockets or long polling
  with [Channels](pkg/channels/README.md). Show who’s online with [Presence](pkg/presence/README.md).
- **Isolate slow requests.** Run blocking handlers on a [bounded worker pool](pkg/endpoint/README.md)
  and serve health checks inline, even when every worker is busy.
- **Trace a request.** Run `eagle inspect` on a route to find its handler, middleware and source files.
  Use [Vitals](pkg/vitals/README.md) to see which routes spend time waiting for a worker.

> [!WARNING]
> **Pre-alpha. Use locally with test data.** [Runtime traps can stop the process](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/README.md#traps-and-recoverable-failures).
> [Blood’s cryptography and TLS are unaudited](https://github.com/anomalyco/blood/blob/v0.0.25/.github/SECURITY.md).

## Getting started

Install [Blood 0.0.25](https://github.com/anomalyco/blood/blob/v0.0.25/README.md#get-started)
and Clang 16 or newer. Clone this repository and build [Eagle](tools/eagle/README.md),
the command-line tool. Git needs read access to this repository.

```sh
git clone https://github.com/ealdent/blood-eagle.git
cd blood-eagle
blood pkg fetch
mkdir -p build
blood build eagle.main --dev -o build/eagle
EAGLE="$PWD/build/eagle"
```

In the same terminal, create a `bookshelf` app alongside the framework checkout.
`gen.resource` generates a schema, a migration, HTML pages, a JSON API and
tests for a book with a single field, `title`.

```sh
cd ..
"$EAGLE" new bookshelf
cd bookshelf
git init
"$EAGLE" gen.resource Library Book books title
"$EAGLE" deps
"$EAGLE" server
```

[Add a book](http://127.0.0.1:4000/books/new), then open the
[HTML list](http://127.0.0.1:4000/books) and the
[JSON API](http://127.0.0.1:4000/api/books). The title you entered appears in
both because they read from the same SQLite database. Stop the server with
Ctrl+C and run `"$EAGLE" test` to try the generated tests.

### Run the catalog

To try the included example without generating an app, run these commands
from the repository root after `blood pkg fetch`.

```sh
mkdir -p build
blood build catalog.main -o build/catalog
./build/catalog serve
```

Open [book 42](http://127.0.0.1:4000/books/42) and change the edition.
[Follow the request](docs/coverage.md#follow-one-request) from the router to the response.

## Blood Eagle vs. Phoenix

[Open the interactive benchmarks](https://ealdent.github.io/blood-eagle/) · [Reproduce the comparison](bench/report/README.md)

Raw measurements live in [blood-eagle-benchmarks](https://github.com/ealdent/blood-eagle-benchmarks). [Fetch the samples](bench/raw.md) only if you want to analyze or rebuild the report.

[![JSON lookups per second at 1, 4, 16 and 64 clients on a shared Linux host](bench/report/preview.svg)](https://ealdent.github.io/blood-eagle/)

Hover, tab to, or tap a dotted label for its definition.

## Documentation

- [Use the 28 December 2026 pre-alpha checkpoint](docs/checkpoints/2026-12-28.md)
- [Serve your first route by hand](docs/using-blood-eagle.md)
- [Generate resources, accounts and reactive pages](tools/eagle/README.md)
- [Explore the examples and package guides](docs/guide.md)
- [Compare Blood Eagle with Phoenix](docs/coverage.md#coverage-by-layer)

## Contributing

Read the [design principles](docs/design.md) and [run the local checks](docs/guide.md#verify-locally).
When [reporting a bug](https://github.com/ealdent/blood-eagle/issues), include
your Blood version, the smallest example that reproduces it and what you expected.

Maintainers can [publish a release by pushing a version tag](docs/releasing.md).

## License

Blood Eagle is available under the [MIT License](LICENSE).
You can choose your own license for the application code you write.
When distributing copies or substantial portions of Blood Eagle, including
code from generator templates, keep the copyright and permission notices.

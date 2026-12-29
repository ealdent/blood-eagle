# Upgrade to Pulse and Vitals

[Pulse](../pkg/pulse/) renders reactive pages. [Vitals](../pkg/vitals/) collects request measurements. Bifrost is reserved for a future transport.

| Existing use | Current dependency and code |
| --- | --- |
| Reactive pages using `live.Session` or `live.Registry` | `pulse` at `pkg/pulse`, with `pulse.Session` and `pulse.Registry` |
| Monitoring with `pulse.Meter` or `pulse.Observe` | `vitals` at `pkg/vitals`, with `vitals.Meter` and `vitals.Observe` |
| View icons `.Live` and `.Pulse` | `.Pulse` for reactive pages and `.Vitals` for monitoring |
| A fresh copy of the [optional client](../examples/pulse/CLIENT.md) | `pulse-client.js` exports `PulseRoot`, `pulseForm` and `pulseCommand` |

For hand-written apps, update the declarations, paths and namespace qualifiers together, then regenerate the lock with `blood pkg lock`. Keep the existing permissions for each dependency. Check both packages if you used both. The name `pulse` alone cannot tell you which implementation an old lock selects. The upgrade command handles the generated UI declarations and sources. Review custom monitoring imports by hand.

The browser attributes `data-live-*`, Phoenix LiveView messages and stock `/live/websocket` and `/live/longpoll` endpoints stay compatible. Existing application-owned scripts can keep using their current exports.

The [Folio reading list](../examples/pulse/#follow-an-interaction)
uses its own channel topic. Its bundled client and server now use
`pulse:shelf`. If you copied the example, change `live:shelf` at both
ends together and reload open tabs. This topic belongs to the example.
The generator does not rewrite application topics.

## Generated projects

This guide covers `eagle.json` projects that already contain `gen.live`
features. Install Blood 0.0.25 and build [the current Eagle CLI](../tools/eagle/README.md)
first. The upgrade handles applications on 0.0.23, 0.0.24 and 0.0.25,
including generated single-package projects, standalone workspaces and split
web and data workspaces. A `--member` project inherits dependencies and the
lock from its enclosing workspace. See [workspace members](#workspace-members)
before changing one.

## Existing applications

An existing `gen.live Library Book books title --javascript` application
serves `/live/books` and sends events to `/live/books/events`. The upgraded
application keeps both URLs, the script URL and any `--web` prefix. In
Blood source `live.Registry` becomes `pulse.Registry`. The file is still
`books_live.blood`. Route IDs and DOM IDs stay the same. The application’s
JavaScript stays byte-for-byte intact.

Save a recoverable copy of your application, including untracked files.
From the directory containing `eagle.json`, run the following commands.

```sh
eagle version
eagle upgrade --dry-run
eagle upgrade
git status --short
git diff
eagle check --frozen
eagle test --frozen
```

Preview reads the project and lists changed files without fetching packages
or writing to disk. Applying the upgrade can fetch dependencies. Use the same
`--rev COMMIT` for both commands to select a different 40-character lowercase
Git commit that contains the Pulse UI package. `eagle pin` refuses unmigrated
Live projects because changing package declarations alone would leave the
source referring to the old package.

`eagle guide Book --json` reports the feature as `pulse` and shows its
existing paths even before migration. Reading the guide leaves the ledger
unchanged. Use `eagle inspect GET /live/books` after rebuilding to confirm
the route and its service names.

Eagle checks the generated manifest, package declarations and workspace,
then scans the expected Blood sources. It resolves a new lock using only the
proposed declarations in a private temporary directory. It verifies that the
new `pkg/pulse` is the UI package, then checks the inputs again before writing.

| Original compiler | Backup of an existing lock |
| --- | --- |
| Blood 0.0.23 | `package.lock.0.0.23` |
| Blood 0.0.24 | `package.lock.0.0.24` |
| Blood 0.0.25 | `package.lock.pre-pulse` |

Review the lock diff before discarding the backup. An existing backup blocks
the upgrade. The backup covers the lock only. Use your saved copy or version
control to restore the declarations and sources together if you need to revert.

## What changes

* The package dependency changes from `live` at `pkg/live` to `pulse` at
  `pkg/pulse`. The compiler pin becomes 0.0.25. The package resolver writes
  a new `package.lock`.
* Each `"kind": "live"` entry in `eagle.json` becomes `"kind": "pulse"`.
  Eagle adds `"legacy_ui": true` so subsequent generation uses the existing
  application naming scheme. Feature order and options stay intact. Keep
  the marker for the lifetime of the project.
* Eagle updates qualified references in `registry.blood` and each feature's
  `*_live.blood`, `*_live_tests.blood` and optional `*_live_forms.blood`.
  It also updates the explicit `"live.Registry"` and `"live.Store"` service
  labels in route pipelines. It scans interpolation expressions while preserving
  ordinary text, comments, formatting and unrelated identifiers.
* Eagle updates the compiler instructions in an unchanged generated README.
  A customized guide is left alone.

Inspect handwritten files for additional references. In application-owned
Blood code, use `pulse.` for the reactive UI package. The former monitoring
package named `pulse` is now `vitals` at `pkg/vitals`. Review these uses by
purpose before changing them. A global text replacement could rename
application identifiers or send existing clients to a different address.

## If the preview stops

The current generator reserves the package names `vitals`, `bifrost` and
`contentcoding` in addition to the previously reserved `pulse`. If your
application already uses one of those names, resolve that conflict separately.
Eagle does not rename application packages.

A changed package declaration or ledger must be reconciled with its
generated version. Save the customization, restore the generated declaration,
then reapply the intended changes after upgrading and refresh dependencies
with `eagle deps`. Restore any missing generated Blood files. A custom `live.`
API or an ambiguous bare `live` identifier blocks rewriting. Update that call
or rename the local binding by hand and preview again.

The upgrade keeps the application code from the original generator. Older
templates and an edited `registry.blood` can differ from the current generator's
expected wiring. If later generation reports a conflict, compare the old and
current wiring and merge the changes deliberately. Never discard custom
handlers to satisfy a template check.

## Workspace members

For an existing `gen.live` member, run the scoped command from the
member directory containing `eagle.json`.

```sh
eagle upgrade --member --dry-run
eagle upgrade --member
git diff
eagle doctor --modules
```

The command changes the member's local dependency from `live` to `pulse`,
records the UI convention in `eagle.json`, and updates the same generated
Blood references as an independent application. It keeps the recorded
framework revision because a local dependency has no Git pin. The marker
and revision do not identify which packages the workspace will supply.

`--member` rejects `--rev`. It never runs the compiler, reads or rewrites a
lock, or edits the enclosing workspace. The command can succeed while that
workspace still contains the old packages. `eagle doctor --modules` checks
the member's generated wiring and file inventory only.

The workspace owner needs to supply the new `pkg/pulse` UI package and
Blood 0.0.25. If the workspace includes monitoring, use `pkg/vitals` for
that package. Resolve and review dependencies at the workspace root before
building and testing the member there.

## New applications

Use `eagle gen.pulse` for new code. `eagle gen.live` remains a command alias.
In a fresh application either spelling generates `books_pulse.blood` and
`/pulse/books`. In a migrated application both spellings follow the saved
`/live` convention, including for additional features.

## Editors that call the generator directly

`generator.read` normalizes the old feature names in memory.
`generator.needs_ui_upgrade` distinguishes that state from new and
already migrated applications. For a member,
`generator.ui_member_upgrade(project)` returns only the local declaration
and ledger edits. Pair them with the source checks below and skip all lock
steps. For an independent application, read the declaration
named by `generator.upgrade_file` and call
`generator.previous_toolchain(declaration, true)`. Pass that version and
the intended framework revision to `generator.ui_upgrade`.

The returned plan covers declarations. For every path in
`generator.ui_files(project)`, pass the original source to
`generator.rename_ui(project, path, source)`. Keep every before-image
through the final preflight, even for unchanged sources. For independent
projects, stage only the declarations, check the resolved package and
revision, then verify the inputs again before applying the combined edits.
The CLI implementation in
[upgrade.blood](../tools/eagle/upgrade.blood) shows how to pair these steps.

## Verify the migration

From the framework checkout, run `python3 tests/generator/rename_ui.py build/eagle`.
The test constructs legacy-shaped projects with the current CLI, checks the
older layouts, then builds and serves a split application with UUID keys
and a JavaScript editor. It exercises the old URL, stale browser revisions
and a form submission through HTTP.

To verify original sources, point `EAGLE_23`, `EAGLE_24` and
`EAGLE_PRE_PULSE` at archived CLI executables for 0.0.23, 0.0.24 and
pre-rename 0.0.25 respectively. Each supplied CLI creates its own fixture,
which the current compiler builds and serves. Set `EAGLE_PULSE_REV` to
test a different framework commit.

Run `python3 tests/generator/rename_member.py build/eagle` to check
member isolation and a real disposable workspace build. It verifies that
the member command leaves even stale workspace files alone, then copies
the result into a separate workspace whose owner supplies the packages,
resolves the lock and builds the application. The same archived CLIs are
supported.

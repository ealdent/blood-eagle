# Blood Eagle vs. Phoenix

[Interactive report](https://ealdent.github.io/blood-eagle/) · [Measurements](../results/phoenix-2d9710d/) · [Apps and runner](../compare/)

For offline viewing, open [index.html](index.html) on GitHub and choose **Download raw file**. All charts, 60 tables and six CSV downloads work offline. The two [ZIP downloads](https://github.com/ealdent/blood-eagle/releases/tag/benchmark-downloads) and [raw samples](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d) require a connection. Use **Data & source** in the report to get the matching versions.

Hover, tab to, or tap a dotted label for its definition. Press Escape or tap elsewhere to dismiss it.

[![JSON lookups per second at four client counts](preview.svg)](https://ealdent.github.io/blood-eagle/)

## Rebuild from recorded samples

Use Git and Python 3.10+ in a Linux checkout with symlinks. From the repository root, run `python3 -B bench/raw.py fetch --report-only` to restore the [pinned samples](../raw.md). The remaining commands work offline and never start either app.

```sh
python3 -B bench/report/verify_data.py
python3 -B bench/report/assemble.py --check
```

The first command checks recorded source hashes, pairing, operation counts, database checks and generated summaries. It uses the [archived workspace manifest](../compare/baseline/workspace.blood.txt) and skips binary hashes. The second regenerates both artifacts in memory and compares them byte for byte. Omit `--check` to write [index.html](index.html) and [preview.svg](preview.svg).

Add `--zip-dir build/benchmark-downloads` to write or check local copies of the source and notes ZIPs. The builder uses tracked paths and fixed ZIP metadata. The SHA-256 checksum of each ZIP determines its filename and report link. Different zlib versions can produce different compressed bytes and links.

[assemble.py](assemble.py) reads the saved samples and the [analyzers](../compare/), builds the chart data, and inlines [artwork](artwork.py), [styles](style.css) and [chart code](charts.js) in [template.html](template.html). [preview.py](preview.py) generates the README graphic from the same six-run medians.

For an optional browser check, run `python3 -B bench/report/check_browser.py` with Python Playwright and Chromium installed. With networking disabled, it exercises the chart controls, tooltips, table browser, themes and mobile navigation, downloads every CSV and checks the external links against the local inputs.

## Automatic publishing

Commit report sources or the [data revision](../raw-revision) to `main`. [Publish benchmark report](../../.github/workflows/benchmark-pages.yml) also watches the comparison suite, artwork, workspace manifest, lockfile and license. It fetches the pinned samples from [blood-eagle-benchmarks](https://github.com/ealdent/blood-eagle-benchmarks), validates them, regenerates the tables, CSVs and scheduling plot, then builds the HTML, README preview and ZIPs. It never runs the benchmarks.

The workflow uploads new ZIPs to the `benchmark-downloads` prerelease and verifies both public downloads byte for byte. It keeps older assets so saved reports still work. Only then does the bot commit changed reports to `main` and publish the same HTML to `gh-pages` in one push. ZIPs stay out of Git. A failed validation leaves the live site unchanged. [Run the workflow manually](https://github.com/ealdent/blood-eagle/actions/workflows/benchmark-pages.yml) on `main` to retry.

Edit the inputs directly. The next build replaces edits to generated files. To preview the full rebuild locally, run `python3 -B bench/report/verify_data.py --refresh` followed by `python3 -B bench/report/assemble.py`.

## Repeat the measurements

The recorded revision `2d9710d` predates the public Git history. [Restore the measured framework](../compare/README.md#measured-framework) in a separate worktree to repeat the original comparison. Use this checkout to measure the current framework. The suite includes the apps, locked dependencies, SQL, load clients, CPU settings and profiling patches. Install the toolchains listed in the guides. Run one experiment at a time.

1. [HTTP, WebSockets, SQLite, 64-worker repeat and memory traces](../compare/README.md)
2. [Shared PostgreSQL, mixed requests, longer repeat and protocol traffic](../compare/postgres/README.md)
3. [Contention profiles, blocked-row check and regression sweeps](../compare/postgres/contention/README.md)

Keep fresh samples in `build/`. The published report uses [the recorded runs](../results/phoenix-2d9710d/). The shared machine, CPU scheduling and storage affect fresh timings.

# Blood Eagle vs. Phoenix

[Interactive report](index.html) · [Measurements](../results/phoenix-2d9710d/) · [Apps and runner](../compare/)

Download `index.html` and open it locally. The file includes all charts, 60 tables, raw samples and a source archive. On GitHub use **Download raw file**.

Hover, tab to, or tap a dotted label for its definition. Press Escape or tap elsewhere to dismiss it.

[![JSON lookups per second at four client counts](preview.svg)](index.html)

## Rebuild from recorded samples

Use Git and Python 3.10+ in a Linux checkout with symlinks. Run these commands at the repository root. The rebuild works offline and never starts either app.

```sh
python3 -B bench/report/verify_data.py
python3 -B bench/report/assemble.py --check
```

The first command checks recorded source hashes, pairing, operation counts, database checks and generated summaries. It uses the [archived workspace manifest](../compare/baseline/workspace.blood.txt) and skips binary hashes. The second regenerates both artifacts in memory and compares them byte for byte. Omit `--check` to write [index.html](index.html) and [preview.svg](preview.svg). The embedded ZIPs use fixed file metadata and Git's tracked paths. Different zlib versions can produce different compressed bytes.

[assemble.py](assemble.py) reads the saved samples and the [analyzers](../compare/), builds the chart data, and inlines [artwork](artwork.py), [styles](style.css) and [chart code](charts.js) in [template.html](template.html). [preview.py](preview.py) generates the README graphic from the same six-run medians.

For an optional browser check, run `python3 -B bench/report/check_browser.py` with Python Playwright and Chromium installed. The check covers the chart controls, tooltips, table browser, embedded files, themes and mobile navigation.

## Repeat the measurements

The recorded revision `2d9710d` predates the public Git history. [Restore the measured framework](../compare/README.md#measured-framework) in a separate worktree to repeat the original comparison. Use this checkout to measure the current framework. The suite includes the apps, locked dependencies, SQL, load clients, CPU settings and profiling patches. Install the toolchains listed in the guides. Run one experiment at a time.

1. [HTTP, WebSockets, SQLite, 64-worker repeat and memory traces](../compare/README.md)
2. [Shared PostgreSQL, mixed requests, longer repeat and protocol traffic](../compare/postgres/README.md)
3. [Contention profiles, blocked-row check and regression sweeps](../compare/postgres/contention/README.md)

Keep fresh samples in `build/`. The published report uses [the recorded runs](../results/phoenix-2d9710d/). The shared machine, CPU scheduling and storage affect fresh timings.

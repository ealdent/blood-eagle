# Benchmark run data

The independent [benchmarks branch](https://github.com/ealdent/blood-eagle/tree/benchmarks/bench) holds the raw JSON, JSONL and text logs. Paths match the original locations under `bench/`. Reports, charts, summaries, checksums, source code and the [interactive HTML](https://ealdent.github.io/blood-eagle/) stay on `main`.

A normal clone fetches other branches too. To skip the raw data and its history, clone just the framework.

```sh
git clone --single-branch --branch main https://github.com/ealdent/blood-eagle.git
```

## Analyze saved runs

Run `python3 bench/raw.py fetch` at the repository root. Use `python3 bench/raw.py fetch --report-only` to restore only the Phoenix comparison files. Git may download the whole pinned data snapshot. The script reads the exact commit in [raw-revision](raw-revision) from local Git objects or fetches it from `origin`. It restores ignored files in place and refuses to overwrite different local data. Move any conflicting files aside before retrying.

For the comparison, follow the [offline verification steps](report/README.md#rebuild-from-recorded-samples) after fetching. Viewing the HTML and reading the reports require no data checkout.

## Publish new measurements

1. Write new runs under `build/`. Give a separate directory to each new experiment. Keep the input manifests and all original samples.
2. From a clean `main` checkout, create a sibling data worktree. If an older clone still has `origin/benchmarks/phoenix`, run `git fetch --prune origin` first.

   ```sh
   git fetch origin refs/heads/benchmarks:refs/remotes/origin/benchmarks
   git worktree add -b benchmarks ../blood-eagle-data origin/benchmarks
   ```

3. Copy just the run files into the data worktree under the matching `bench/` paths. Commit in that worktree and run `git -C ../blood-eagle-data push origin HEAD:refs/heads/benchmarks` from the main checkout. Never merge this branch with `main`.
4. In the main checkout, pin the published snapshot and commit that file alongside any report or analyzer changes.

   ```sh
   git -C ../blood-eagle-data rev-parse HEAD > bench/raw-revision
   git add bench/raw-revision
   ```

Use `https://github.com/ealdent/blood-eagle/blob/benchmarks/bench/…` for raw file links in Markdown. The [report workflow](../.github/workflows/benchmark-pages.yml) rebuilds when the pin changes on `main`. The [data check](../.github/workflows/benchmark-data.yml) rejects raw paths anywhere in the proposed history, including files removed in a later commit.

# Benchmark run data

[Blood Eagle Benchmarks](https://github.com/ealdent/blood-eagle-benchmarks) stores raw JSON, JSONL and text logs under the same `bench/` paths used by the analysis scripts. A normal framework clone includes the reports, charts, checksums, source code and [interactive HTML](report/index.html). You can view them without downloading the runs.

## Analyze saved runs

Run these commands from the framework repository root. Choose one fetch command.

```sh
python3 bench/raw.py fetch --report-only  # Phoenix comparison
python3 bench/raw.py fetch                # All measurements
```

The script reads [raw-revision](raw-revision), fetches that exact commit from `ealdent/blood-eagle-benchmarks` and restores ignored files under `bench/`. Both commands cache the snapshot in `build/benchmark-data.git`. You can delete this cache without affecting either repository. The script stops before overwriting different local data. Move conflicting files aside before retrying.

Follow the [offline verification steps](report/README.md#rebuild-from-recorded-samples) to rebuild the comparison.

## Publish new measurements

1. Record each experiment in its own directory under `build/`. Save the input manifests and original measurements.
2. Clone the archive alongside the framework once, then pull before each update.

   ```sh
   git clone https://github.com/ealdent/blood-eagle-benchmarks.git ../blood-eagle-benchmarks
   git -C ../blood-eagle-benchmarks pull --ff-only
   ```

3. Copy the raw files into matching `bench/` paths in the archive. Preserve earlier runs. Review the files for sensitive data, commit them there and push to its `main` branch.
4. From the framework checkout, pin the published archive commit.

   ```sh
   git -C ../blood-eagle-benchmarks rev-parse HEAD > bench/raw-revision
   git add bench/raw-revision
   ```

5. Link new samples using `https://github.com/ealdent/blood-eagle-benchmarks/blob/<commit>/bench/…`. Commit the pin with your report or analyzer changes here. Pushing the pin to `main` triggers the [report rebuild](../.github/workflows/benchmark-pages.yml). Publishing data alone leaves the live report unchanged.

The [data check](../.github/workflows/benchmark-data.yml) rejects raw benchmark paths anywhere in the proposed framework history, including files deleted in a later commit.

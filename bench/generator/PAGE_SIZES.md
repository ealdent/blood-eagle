# Generated list sizes

Fetching five rows at a time reduced the size of the first JSON response
for records with a 12 KiB file from 821,964 to 82,212 bytes. Following the
whole set of 51 records took eleven requests at five rows per page and
two at fifty. Keep the default when callers usually visit the whole set.

The browser pages render titles. Both HTML and Pulse showed the same
response size whether each file had 12 or 12,288 bytes. The context
still loaded every field. A [second experiment](#read-only-the-columns-shown-in-the-browser)
measures narrower queries with the page size held constant.

## Observations

Each row compares two resources in one generated process. Times in
milliseconds are medians on a shared host. “All” adds the request times
for one complete walk before taking the median. Bytes are response bodies
only. The driver verified every page, including the last partial page.

| View | File bytes | First 5 | First 50 | All at 5 | All at 50 | First page bytes at 5 | First page bytes at 50 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| JSON | 12 | 0.47 | 0.59 | 7.52 | 1.62 | 372 | 3564 |
| HTML | 12 | 1.08 | 1.36 | 9.26 | 1.91 | 1762 | 3739 |
| Pulse | 12 | 0.87 | 1.28 | 9.84 | 2.06 | 2032 | 7200 |
| JSON | 12288 | 0.85 | 3.36 | 7.76 | 3.87 | 82212 | 821964 |
| HTML | 12288 | 0.92 | 2.07 | 9.90 | 2.96 | 1762 | 3739 |
| Pulse | 12288 | 0.94 | 2.15 | 10.37 | 3.21 | 2032 | 7200 |

The [raw report](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/page-sizes.json) includes 24 first-page samples
and six complete walks per case. The two resources alternate order after two
warmups. A persistent HTTP/1.1 client timed each request through reading
the response body. Checks and JSON parsing ran outside those intervals.
The two resources have matching columns and different names of equal
length. Each payload size used a fresh SQLite database.

## Repeat

Use Blood 0.0.25 with the generator from `0e535c64` or a later compatible
revision. The [driver](page_sizes.py) uses a development build, two runtime
threads, four HTTP workers and one database owner. The recorded run pinned
the process and client to one logical CPU with strict runtime lock checks.

```sh
blood build eagle.main --frozen --dev -o build/eagle
python3 bench/generator/page_sizes.py build/eagle --rev a176ad8ae6cf4a8472e01d29b987fbd02ce0d881 --output build/page-sizes.json
```

## Read only the columns shown in the browser

Two 50-row lists showed the same titles. One context read all columns.
The other used [`--summary title`](../../tools/eagle/README.md#reading-fewer-fields-for-browser-lists)
to return just the ID, title and version on HTML and Pulse list queries.
With 12 KiB files, the narrower query won all six comparisons on each
browser path, both on page one and over a complete walk. With 12-byte
files, first-page times moved in both directions. The two JSON endpoints
kept returning full records including file contents.

| View | File bytes | First full (ms) | First summary (ms) | Walk full (ms) | Walk summary (ms) | First page bytes on either path |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HTML | 12 | 4.237 | 4.263 | 7.864 | 8.072 | 3,739 |
| Pulse | 12 | 5.087 | 5.026 | 8.287 | 7.285 | 7,200 |
| JSON control | 12 | 2.621 | 2.446 | 4.415 | 4.266 | 3,564 |
| HTML | 12,288 | 6.837 | 4.317 | 11.307 | 7.275 | 3,739 |
| Pulse | 12,288 | 8.184 | 5.167 | 12.148 | 7.923 | 7,200 |
| JSON control | 12,288 | 11.974 | 11.905 | 12.982 | 13.418 | 821,964 |

Each cell is the median of [six run medians](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/summary-lists.json).
Each run used fresh listeners, databases and the same alternating order,
warmups and sample counts as the page-size experiment. Both models took
two requests to visit 51 records. The driver checked every title, the
pagination links and matching response sizes. It checked the photo bytes
on insert and on a separate JSON list read. That last check was outside
the timed samples.

For 12 KiB files, the median reduction in first-page time **within each
run** was 35.6% for HTML (15.0% to 50.4%) and 32.6% for Pulse (11.4% to
42.9%). Calculate the percentage per pair before taking the median.
The JSON control moved in both directions even though its reads were
unchanged. Other compiles shared the host during these runs. Compare
the paired results within this table. The earlier page-size timings
came from a different load on the host.

To repeat the projection comparison, build Eagle from a revision that
supports `--summary`. Use the same pinned framework and runtime settings
as the first experiment.

```sh
BLOOD_RT_LOCKDEP=strict taskset -c 3 python3 bench/generator/page_sizes.py build/eagle \
  --rev a176ad8ae6cf4a8472e01d29b987fbd02ce0d881 --summary --runs 6 --output build/summary-lists.json
```

Choose an available logical CPU in place of 3. The timed lists used
SQLite. [The association example](../../tests/generator/associations.py)
also checks projected pages, ownership filters and parent loading on
PostgreSQL. These timings do not establish a speedup on PostgreSQL.

## Load only the parent label

Each title has a different author. A list shows the title and the author's
name. Selecting `--preload author_id:name` reads the author ID and name.
Selecting `--preload author_id` also loads the photo. Both contexts use
`--summary title` and a 50-row page size. Both issue one query for the
visible parents. See [the generator guide](../../tools/eagle/README.md#select-fewer-columns-from-a-parent)
for the typed parent map.

For a 12 KiB photo, the first page finished sooner in **all six pairs**
for both HTML and Pulse. The median reduction within a pair was 19.2%
for HTML (9.5% to 36.2%) and 19.6% for Pulse (14.8% to 29.0%). Small
photos showed no consistent benefit. The child JSON list never preloads
the author and shows substantial variation even with identical reads.
The evidence supports avoiding the extra data when a page needs only
one parent column. Actual savings will depend on the record and the
database.

| View | Photo bytes | First full (ms) | First label (ms) | Walk full (ms) | Walk label (ms) | First page bytes |
|---|---:|---:|---:|---:|---:|---:|
| JSON control | 12 | 2.928 | 2.750 | 5.018 | 5.783 | 2,955 |
| HTML | 12 | 8.970 | 8.925 | 13.104 | 12.876 | 7,982 |
| Pulse | 12 | 10.794 | 10.727 | 16.059 | 16.293 | 11,993 |
| JSON control | 12,288 | 3.079 | 2.678 | 4.357 | 5.218 | 2,955 |
| HTML | 12,288 | 10.122 | 8.057 | 18.310 | 16.492 | 7,982 |
| Pulse | 12,288 | 14.089 | 11.816 | 22.963 | 15.352 | 11,993 |

These are medians of [six run medians](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/parent-labels.json).
Each run starts with a new listener and SQLite database for each width.
The [driver](page_sizes.py) skips two warmups, alternates which model
goes first and measures 24 first pages and six complete walks per model.
Every walk visits 51 rows in two requests. The driver checks each title,
parent name, pagination link and matching response sizes throughout. The child
JSON response includes the author ID. A separate request verifies that
the full author records still contain their photos. In the raw data
`Wide` reads the full parent and `Thin` reads the name and ID.

An [earlier set of six](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/parent-labels-shared.json) ran alongside
a browser exercise on the same CPU. With 12 KiB photos the paired
first-page reduction was 27.7% for Pulse. HTML ranged from 7.8% slower
to 25.2% faster. The table uses the repeat after the browser exited.
Compilers still ran on other CPUs and shared the host quota in both
sets. These are SQLite timings. The [association checks](../../tests/generator/associations.py)
also cover PostgreSQL behavior.

Build Eagle with the generator at `5a359400` on Blood 0.0.25. The
example used a local Git remote at the same dependency revision as
the command below. Both clients and server used CPU 2 on Linux x86-64.
The generated server used a development build, four HTTP workers and
two runtime threads.

```sh
BLOOD_RT_LOCKDEP=strict taskset -c 2 python3 bench/generator/page_sizes.py build/eagle \
  --rev fe9c67f745ab73abf709eb47752d97631ed91bd3 --summary-parents --runs 6 \
  --output build/parent-labels.json
```

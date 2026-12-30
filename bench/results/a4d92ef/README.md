# First local benchmark

These samples describe a4d92ef on a shared Linux x86-64 host with a four-core CPU quota, Blood 0.0.23, Clang 19 and Python 3.12. The [benchmark instructions](../../README.md) give the commands. We used the defaults. Sample sizes are small and the load driver ran on the same host as the server.

## HTTP

[32 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a4d92ef/requests.json) covered 4,800 measured requests after warmup. No unexpected responses occurred. Each cell shows the two rounds' median latencies in milliseconds. The driver reversed the order of the two server variants in round two.

| Scenario | Server | One client | Eight clients |
| --- | --- | ---: | ---: |
| Mixed JSON | Plain Blood | 0.224 / 0.192 | 1.411 / 1.654 |
| Mixed JSON | Blood Eagle | 0.130 / 0.144 | 1.509 / 2.081 |
| 10 ms lookup | Plain Blood | 10.724 / 10.534 | 74.236 / 74.021 |
| 10 ms lookup | Blood Eagle | 10.629 / 10.515 | 74.016 / 75.576 |
| Background jobs | Plain Blood | 0.185 / 0.117 | 2.496 / 2.039 |
| Background jobs | Blood Eagle | 0.173 / 0.249 | 1.308 / 2.691 |
| HTML page | Blood Eagle | 0.255 / 0.245 | 2.941 / 3.671 |
| Edition fragment | Blood Eagle | 0.149 / 0.154 | 2.453 / 2.142 |

Slow lookup throughput stayed near 90–94 requests per second across both client counts. The 95th percentile with eight clients reached about 148–150 ms in both modes. This agrees with the [listener test](../../../tests/listener.py) and synchronous [Blood application dispatch](https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/server/app_service.blood). Client and worker contention varied substantially between rounds. These measurements do not establish a general speed advantage for either server.

## Individual operations

[Six benchmarks](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a4d92ef/layers.json) each produced 15 samples with nonzero checksums. Matching a precompiled route took a median 44 ns including capture extraction. Compiling a four-route table cost about 2.26 microseconds and 42 allocations. These operations use different tables. Compile once at startup and reuse the matcher. Blood's [in-memory test helper](https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/app/app.blood#L456-L464) compiles per call, so use the network driver to measure whole requests.

The remaining benchmarks exercise two simple middleware steps, encoding and decoding a book as JSON and escaping a small HTML snippet. The HTML microbenchmark covers only the snippet. The HTTP edition measurement includes the complete edition fragment and transport.

## Feedback loop

[One fresh checkout](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a4d92ef/feedback.json) built the catalog in 46.25 seconds excluding package fetch. All 11 catalog tests passed in 12.10 seconds. After one equivalent parser edit they passed in 1.73 seconds, with ten executed and one cached. Other builds and browser work overlapped part of the run. Compare like-for-like environments before attributing a change to the compiler or application.

"""Account for all CPU time of one child at a time, including startup and shutdown."""
import hashlib
import itertools
import json
import resource
import subprocess
import sys
import time
from pathlib import Path


def cpu_ns():
    sample = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round(1e9 * (sample.ru_utime + sample.ru_stime))


root = Path(sys.argv[1]).resolve()
programs = {variant: root / variant / "cycles" for variant in ("baseline", "expanded", "compact")}
hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in programs.items()}
for binary in programs.values():
    subprocess.run([binary], check=True)
results = []
for number, order in enumerate(list(itertools.permutations(programs)) * 2, 1):
    for variant in order:
        before = cpu_ns()
        start = time.perf_counter_ns()
        subprocess.run([programs[variant]], check=True)
        wall = time.perf_counter_ns() - start
        results.append(dict(round=number, variant=variant, wall_ns=wall, cpu_ns=cpu_ns() - before))
print(json.dumps(dict(sha256=hashes, cycles_per_run=2_000_000, runs=results), indent=2))

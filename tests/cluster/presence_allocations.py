"""Check population, ordering and payload-size costs in Blood layer benchmark JSON.

Use the default for snapshots, --replica for incoming peer changes,
--projection for one key across four owners, --subjects for a local
4,096-device room, or --profiles for opt-in public fields. Only
allocation counters are checked.
"""

import argparse
import json
import math
from pathlib import Path


# Leave space for different buffer growth and amortized fixture cost.
# The 512-key case must stay well below one allocation per key.
LIMITS = {
    "single": (8, 512),
    "devices": (10, 5120),
    "distinct": (24, 16384),
    "grouped": (16, 7168),
    "mixed": (36, 10240),
    "many": (30, 122880),
    "alternating": (24, 46080),
    "large": (26, 98304),
    "outlier": (25, 28672),
}


# Each cycle includes two incoming buffers, decoding, applying a complete
# peer join and removing those same devices. Leave headroom for allocators.
REPLICA_LIMITS = {
    "single": (36, 11264),
    "devices": (810, 270336),
    "distinct": (960, 331776),
    "large": (1120, 622592),
}


# Lookup should scale with the four matching metas, independently of the
# 4,092 unrelated records scanned in the owners' compact key filters.
PROJECTION_LIMITS = {
    "one_key": (26, 2048),
    "one_key_json": (10, 640),
}


# Each fill includes every returned diff. Read, update and rejoin rotate
# through the same full room and exclude its initial setup.
SUBJECT_LIMITS = {
    "fill": (72000, 16000000),
    "fill_wide": (80000, 18000000),
    "read": (8, 1024),
    "read_wide": (8, 1024),
    "update": (25, 5120),
    "update_wide": (27, 5632),
    "rejoin": (25, 4992),
    "rejoin_wide": (27, 5504),
}


# Each cycle includes a full join, observed changes and leave. The 64-key
# refresh includes a synthetic directory lookup. Only the owned transport
# fixture makes independent copies of the shared output for each client.
PROFILE_LIMITS = {
    "cached_edit_default_256": (56, 9856),
    "cached_edit_follow_256": (56, 9856),
    "edit_default": (55, 9344),
    "edit_follow": (55, 9344),
    "cycle_default": (40, 8192),
    "cycle_observe": (46, 8704),
    "cycle_idle": (47, 8704),
    "cycle_refresh": (70, 10752),
    "snapshot_default_64": (21, 16384),
    "snapshot_cached_64": (23, 25600),
    "refresh_64": (370, 73728),
    "refresh_owned_64": (425, 344064),
    "unchanged_64": (340, 34816),
}


def check(report, *, replica=False, projection=False, subjects=False, profiles=False):
    if report.get("ok") is not True:
        raise ValueError("benchmark run failed")
    if replica:
        prefix, limits = "layers.bench_presence_replica_", REPLICA_LIMITS
    elif projection:
        prefix, limits = "layers.bench_presence_large_", PROJECTION_LIMITS
    elif profiles:
        prefix, limits = "publisher_chat.bench_profile_", PROFILE_LIMITS
    elif subjects:
        prefix, limits = "cluster_chat.bench_subject_", SUBJECT_LIMITS
    else:
        prefix, limits = "layers.bench_presence_writer_", LIMITS
    missing = set(limits)
    measured = {}
    for row in report["benchmarks"]:
        if not row["name"].startswith(prefix):
            continue
        name = row["name"].removeprefix(prefix)
        if name not in missing:
            raise ValueError(f"duplicate or unbudgeted fixture {name}")
        missing.remove(name)
        stats = row["stats"]
        if not row["checksum"] or stats["total_iters"] < 1:
            raise ValueError(f"{name} did not complete a fixture")
        used = (stats["allocs_per_iter"], stats["heap_bytes_per_iter"])
        measured[name] = used
        if not all(math.isfinite(v) and 0 <= v <= limit for v, limit in zip(used, limits[name])):
            raise ValueError(f"{name} used {used} allocations and bytes, budget {limits[name]}")
        print(f"{name} used {used[0]:g} allocations and {used[1]:.12g} bytes")
    if missing:
        raise ValueError(f"missing fixtures {sorted(missing)}")
    if profiles:
        # The edit is identical. Preserving an outstanding lookup must
        # borrow the latest device rather than copying its metadata.
        for prefix, suffix in (("edit_", ""), ("cached_edit_", "_256")):
            default = measured[prefix + "default" + suffix]
            follow = measured[prefix + "follow" + suffix]
            if follow[0] > default[0] + 0.1 or follow[1] > default[1] + 64:
                raise ValueError(f"{prefix}follow{suffix} allocated extra device state")
        # Adding fields to 64 cached groups must not allocate a new map
        # per key. Repeated identical results must skip the wire diff.
        if measured["snapshot_cached_64"][0] > measured["snapshot_default_64"][0] + 4:
            raise ValueError("cached snapshot rebuilt profile maps")
        if measured["refresh_64"][1] >= measured["refresh_owned_64"][1]:
            raise ValueError("a borrowed refresh should avoid per-reader copies")
        if measured["unchanged_64"][1] >= measured["refresh_64"][1]:
            raise ValueError("unchanged profiles should skip message allocation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--replica", action="store_true", help="check incoming peer changes")
    group.add_argument("--projection", action="store_true", help="check one key across four owners")
    group.add_argument("--subjects", action="store_true", help="check full-room reads and writes")
    group.add_argument("--profiles", action="store_true", help="check prepared Presence fields")
    args = parser.parse_args()
    try:
        check(json.loads(args.report.read_text()), replica=args.replica,
              projection=args.projection, subjects=args.subjects, profiles=args.profiles)
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise SystemExit(f"Presence allocation check failed: {error}") from error

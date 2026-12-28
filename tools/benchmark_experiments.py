"""Compare a typed stream with the same seed, simulation and projection loop."""

import argparse
import json
from pathlib import Path
from statistics import median

from benchmark import environment, sample
from native import Native
from verify import MODELS
from verify_experiments import seed

BINARY = ".work/measure-experiment"
VARIANTS = ("manual", "stream")
COUNT = 16
STEPS = 8


def controls(sizes):
    # Recompute the ID-weighted checksum from the standalone trace, using
    # Python seed derivation. No measured code supplies its own reference.
    native = Native()
    expected = {}
    total = 0
    for i in range(max(sizes)):
        trace = native.run(MODELS.index("wealth"), seed(42, i), COUNT, STEPS)
        agents = json.loads(trace.splitlines()[-1])["agents"]
        total += (i + 1) * sum(a["id"] * (a["cell"] + 16 * a["coins"]) for a in agents)
        if i + 1 in sizes:
            expected[i + 1] = total
    return expected


def measure(reps, trials, expected):
    samples = {name: [] for name in VARIANTS}
    for trial in range(trials + 1):
        for name in VARIANTS if trial % 2 == 0 else reversed(VARIANTS):
            current = sample((name, COUNT, STEPS, reps), expected, BINARY)
            if trial:
                samples[name].append(current)
    stats = {}
    for name, values in samples.items():
        m = {key: median(v[key] for v in values) for key in values[0]}
        m["replications_per_second"] = reps * 1e9 / m["update_ns"]
        m["ns_per_replication"] = m["update_ns"] / reps
        stats[name] = {"samples": values, "median": m}
    reference = stats["manual"]["median"]
    candidate = stats["stream"]["median"]
    return {
        "replications": reps,
        "checksum": expected,
        "measurements": stats,
        "stream_to_manual_ns": candidate["update_ns"] / reference["update_ns"],
        "extra_calls": candidate["update_calls"] - reference["update_calls"],
        "extra_bytes": candidate["update_bytes"] - reference["update_bytes"],
    }


def main():
    cli = argparse.ArgumentParser(prog="./lab bench-experiment", description=__doc__)
    cli.add_argument("--trials", type=int, default=9)
    cli.add_argument(
        "--replications", type=int, nargs="+", default=[1, 100, 1000, 10000]
    )
    cli.add_argument(
        "--output", type=Path, default=Path(".work/experiment-benchmark.json")
    )
    args = cli.parse_args()
    if not 1 <= args.trials <= 101:
        cli.error("trials must be in 1..101")
    sizes = sorted(set(args.replications))
    if sizes[0] < 1 or sizes[-1] > 100000:
        cli.error("replications must be in 1..100000")
    checks = controls(sizes)
    report = environment(args.trials, BINARY)
    report.update(
        build="blood build batchbench.main --release",
        model="wealth",
        root_seed="42",
        seed_algorithm="simweft-seed-v1",
        count=COUNT,
        steps=STEPS,
        warmup_replications_per_process=1,
        timeout_seconds=90,
    )
    print(
        "runs    manual ms   stream ms   ratio   stream runs/s   peak KiB   extra calls   extra bytes"
    )
    for reps in sizes:
        row = measure(reps, args.trials, checks[reps])
        report["workloads"].append(row)
        manual, stream = (row["measurements"][k]["median"] for k in VARIANTS)
        print(
            f"{reps:5d} {manual['update_ns'] / 1e6:12.4f} {stream['update_ns'] / 1e6:11.4f}"
            f" {row['stream_to_manual_ns']:7.3f} {stream['replications_per_second']:15.0f}"
            f" {stream['peak_kib']:10.0f} {row['extra_calls']:13.0f} {row['extra_bytes']:13.0f}"
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Raw samples saved to {args.output}")


if __name__ == "__main__":
    main()

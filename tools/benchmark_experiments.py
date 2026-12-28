"""Compare typed experiments or parameter sweeps with equivalent independent loops."""

import argparse
import json
from pathlib import Path
from statistics import median

from benchmark import environment, sample
from native import Native
from verify import MODELS
from verify_experiments import seed

BINARY = ".work/measure-experiment"
STEPS = 8


def controls(sizes, populations):
    # Recompute the ID-weighted checksum from the standalone trace, using
    # Python seed derivation. No measured code supplies its own reference.
    native = Native()
    expected = {}
    total = 0
    for i in range(max(sizes)):
        for count in populations:
            trace = native.run(MODELS.index("wealth"), seed(42, i), count, STEPS)
            agents = json.loads(trace.splitlines()[-1])["agents"]
            weight = count if len(populations) > 1 else 1
            total += (
                weight
                * (i + 1)
                * sum(a["id"] * (a["cell"] + 16 * a["coins"]) for a in agents)
            )
        if i + 1 in sizes:
            expected[i + 1] = total
    return expected


def measure(reps, trials, expected, populations, variants):
    runs = reps * len(populations)
    samples = {name: [] for name in variants}
    for trial in range(trials + 1):
        for name in variants if trial % 2 == 0 else reversed(variants):
            current = sample((name, populations[0], STEPS, reps), expected, BINARY)
            if trial:
                samples[name].append(current)
    stats = {}
    for name, values in samples.items():
        m = {key: median(v[key] for v in values) for key in values[0]}
        m["replications_per_second"] = runs * 1e9 / m["update_ns"]
        m["ns_per_replication"] = m["update_ns"] / runs
        stats[name] = {"samples": values, "median": m}
    reference = stats[variants[0]]["median"]
    candidate = stats[variants[1]]["median"]
    return {
        "replications": reps,
        "simulations": runs,
        "checksum": expected,
        "measurements": stats,
        f"{variants[1]}_to_{variants[0]}_ns": candidate["update_ns"]
        / reference["update_ns"],
        "extra_calls": candidate["update_calls"] - reference["update_calls"],
        "extra_bytes": candidate["update_bytes"] - reference["update_bytes"],
    }


def main():
    cli = argparse.ArgumentParser(prog="./lab bench-experiment", description=__doc__)
    cli.add_argument(
        "--sweep",
        action="store_true",
        help="Compare a grid of ten populations with ten independent experiment loops",
    )
    cli.add_argument("--trials", type=int, default=9)
    cli.add_argument(
        "--replications",
        type=int,
        nargs="+",
        default=[1, 100, 1000, 10000],
        help="Replications per configuration",
    )
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    if not 1 <= args.trials <= 101:
        cli.error("trials must be in 1..101")
    sizes = sorted(set(args.replications))
    populations = list(range(8, 18)) if args.sweep else [16]
    variants = ("separate", "sweep") if args.sweep else ("manual", "stream")
    limit = 100000 // len(populations)
    if sizes[0] < 1 or sizes[-1] > limit:
        cli.error(f"replications must be in 1..{limit}")
    checks = controls(sizes, populations)
    report = environment(args.trials, BINARY)
    report.update(
        build="blood build batchbench.main --release",
        model="wealth",
        root_seed="42",
        seed_algorithm="simweft-seed-v1",
        count=populations if args.sweep else populations[0],
        steps=STEPS,
        warmup_replications_per_process=len(populations),
        timeout_seconds=90,
    )
    baseline, candidate = variants
    print(
        f"  runs {baseline:>9} ms {candidate:>8} ms   ratio {candidate:>8} runs/s   peak KiB   extra calls   extra bytes"
    )
    for reps in sizes:
        row = measure(reps, args.trials, checks[reps], populations, variants)
        report["workloads"].append(row)
        ref, current = (row["measurements"][k]["median"] for k in variants)
        ratio = row[f"{candidate}_to_{baseline}_ns"]
        print(
            f"{row['simulations']:6d} {ref['update_ns'] / 1e6:12.4f} {current['update_ns'] / 1e6:11.4f}"
            f" {ratio:7.3f} {current['replications_per_second']:15.0f}"
            f" {current['peak_kib']:10.0f} {row['extra_calls']:13.0f} {row['extra_bytes']:13.0f}",
            flush=True,
        )
    kind = "sweep" if args.sweep else "experiment"
    output = args.output or Path(f".work/{kind}-benchmark.json")
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Raw samples saved to {output}")


if __name__ == "__main__":
    main()

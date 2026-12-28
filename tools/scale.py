"""Bounded, native scalability experiments with independent scalar controls."""

import argparse
import json
import os
import subprocess
from itertools import chain
from pathlib import Path
from statistics import median

from benchmark import binary_digest, environment, sample
from diagnostics import force_grid, variant

SIZES = (1_000, 10_000, 100_000, 1_000_000)
DENSITIES = (1, 10, 100, 500, 1000)  # per thousand
BINARY = Path(".work/measure")


def cases(size, suite, densities=DENSITIES):
    if suite in ("all", "iteration"):
        yield ("scan", size, 64, 0, 0, 0)
    if suite in ("all", "churn"):
        for retired in (10, 50, 90, 99):
            yield ("scan", size, 64, retired, 0, 0)
        yield ("turnover", size, 100, size // 10, 0, 0)
    if suite in ("all", "membership"):
        for kind in ("flat", "overlap", "nested"):
            yield (kind, size, 2, min(128, size // 4), 0, 0)
    if suite in ("all", "grid"):
        for cells in (4 * size, size, (size + 7) // 8):
            # A single occupant limit is infeasible on the crowded grid.
            for limit in (0, 1, 8) if cells >= size else (0, 8):
                for per_mille in densities:
                    movers = max(2, size * per_mille // 1000)
                    yield ("grid", size, 8, movers, cells, limit)


def reference(case):
    kind, size, steps, factor, cells, _ = case
    if kind == "scan":
        return steps * sum(
            4 * i for i in range(1, size + 1) if (i * 37) % 100 >= factor
        )
    if kind == "turnover":
        # The survivors are exactly the most recent size consecutive IDs.
        return 2 * size * (2 * steps * factor + size + 1)
    if kind == "grid":
        # Rotate the original location list, independently of the move batches.
        shift = steps % factor
        places = range(size)
        return sum(
            (i + 1) * (cell % cells + 1)
            for i, cell in enumerate(
                chain(places[shift:factor], places[:shift], places[factor:])
            )
        )
    # The root has ID 1, then the groups, then the individual members.
    # Count each group's primary and guest members by residue class.
    ids = size * (2 * factor + 3 + size) // 2
    total = ids * (2 if kind == "overlap" else 1)
    for group in range(factor):
        count = len(range(group, size, factor))
        total += 3 * (group + 2) * count
        if kind == "overlap":
            total += 3 * ((group + 1) % factor + 2) * count
        if kind == "nested":
            total += group + 2 + 3
    return total * steps


def estimate_mib(case):
    kind, size, _, _, cells, _ = case
    # Conservative working-set estimates before attempting each larger case.
    # prlimit applies the hard address-space limit to the sample process.
    if kind == "grid":
        budget = 192 * size + 64 * cells
    elif kind == "scan":
        budget = 48 * size
    elif kind == "turnover":
        # Include headroom for reallocating the directory as IDs grow.
        budget = 288 * size
    else:
        budget = (512 if kind == "overlap" else 320) * size
    return 32 + (budget + 2**20 - 1) // 2**20


def measure(case, programs, trials, limit):
    kind, size, rounds, factor, cells, capacity = case
    row = {
        "kind": kind,
        "population": size,
        "rounds": rounds,
        "estimates_mib": estimate_mib(case),
    }
    if kind == "scan":
        live = (size // 100) * (100 - factor) + sum(
            (i * 37) % 100 >= factor for i in range(1, size % 100 + 1)
        )
        row.update(
            live=live,
            issued=size,
            retired_percent=factor,
            directory_payload_bytes=8 * (size + 1),
        )
    elif kind == "turnover":
        issued = size + rounds * factor
        row.update(
            live=size,
            issued=issued,
            replacements_per_round=factor,
            directory_payload_bytes=8 * (issued + 1),
        )
    elif kind == "grid":
        row.update(movers=factor, cells=cells, capacity=capacity or None)
    else:
        row.update(groups=factor, upward_phase="update", downward_phase="lookup")
    if estimate_mib(case) > limit:
        return dict(row, skipped="estimated working set exceeds memory budget")
    expected = reference(case)
    row["checksum"] = expected
    samples = {name: [] for name in programs}
    names = list(programs)
    for trial in range(trials + 1):
        start = trial % len(names)
        for name in names[start:] + names[:start]:
            try:
                result = sample(
                    ("scale", *case), expected, programs[name], limit_mib=limit
                )
            except subprocess.TimeoutExpired:
                return dict(row, skipped=f"{name} exceeded the 90 second limit")
            except MemoryError as exc:
                return dict(row, skipped=f"{name} exceeded the memory budget: {exc}")
            if trial:
                samples[name].append(result)
    row["measurements"] = {}
    for name, runs in samples.items():
        med = {key: median(v[key] for v in runs) for key in runs[0]}
        med["steps_per_second"] = round(rounds * 1e9 / med["update_ns"], 2)
        row["measurements"][name] = {"median": med, "samples": runs}
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--suite",
        choices=["all", "iteration", "grid", "membership", "churn"],
        default="all",
    )
    p.add_argument("--sizes", type=int, nargs="+", default=SIZES)
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--memory-mib", type=int, default=768)
    p.add_argument(
        "--calibrate",
        action="store_true",
        help="compare forced incremental and rebuild strategies for grid workloads",
    )
    baseline = p.add_mutually_exclusive_group()
    baseline.add_argument(
        "--baseline",
        type=Path,
        help="optional release binary with the same scale workloads",
    )
    baseline.add_argument(
        "--baseline-library",
        type=Path,
        help="build the same workloads against a saved simweft package directory",
    )
    p.add_argument("--output", type=Path, default=Path(".work/scale.json"))
    args = p.parse_args()
    if not all(100 <= n <= 1_000_000 for n in args.sizes):
        p.error("sizes must be in 100..1000000")
    if not 1 <= args.trials <= 101 or args.memory_mib < 32:
        p.error("require 1..101 trials and a memory limit of at least 32 MiB")
    if args.baseline and (
        not args.baseline.is_file() or not os.access(args.baseline, os.X_OK)
    ):
        p.error(f"baseline executable not found at {args.baseline}")
    if (
        args.baseline_library
        and not (args.baseline_library / "package.blood").is_file()
    ):
        p.error("baseline library must contain package.blood")
    programs = {"current": BINARY}
    densities = DENSITIES
    if args.calibrate:
        if args.suite not in ("all", "grid"):
            p.error("--calibrate is only available for grids")
        args.suite = "grid"
        densities = (1, 10, 20, 50, 100, 150, 200, 250, 300, 400, 500, 750, 1000)
        for label in ("incremental", "rebuild"):
            programs[label] = Path(f".work/measure-{label}")
            variant(
                programs[label],
                lambda root, label=label: force_grid(root, label == "incremental"),
            )
    if args.baseline:
        programs["baseline"] = args.baseline
    elif args.baseline_library:
        programs["baseline"] = Path(".work/measure-baseline")
        variant(programs["baseline"], library=args.baseline_library)
    report = environment(args.trials)
    report.update(memory_mib=args.memory_mib, timeout_seconds=90, suite=args.suite)
    report["binaries"] = {name: binary_digest(path) for name, path in programs.items()}
    print(
        "workload        n    factor   cells  cap       update ms / lookup ms per variant"
    )
    for n in sorted(set(args.sizes)):
        for case in cases(n, args.suite, densities):
            result = measure(case, programs, args.trials, args.memory_mib)
            report["workloads"].append(result)
            summary = result.get("skipped", "")
            for name, data in result.get("measurements", {}).items():
                m = data["median"]
                summary += (
                    f" {name} {m['update_ns'] / 1e6:8.3f} / {m['lookup_ns'] / 1e6:8.3f}"
                )
            kind, _, _, factor, cells, cap = case
            print(f"{kind:9} {n:7} {factor:9} {cells:7} {cap:4}  {summary}", flush=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()

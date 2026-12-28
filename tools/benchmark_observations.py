"""Measure final-only, periodic and every-step observations on a fixed-size world."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from benchmark import binary_digest, environment, sample
from experiment import encode
from verify_experiments import seed

CLI = Path(".work/bin/simweft")
INTERVALS = (0, 100, 1)


def control(steps, every):
    # Two contestants alternate starting with West, including after the rule
    # change at t=15. Never retain the history, even for the reference hash.
    base = {
        "schema_version": 1,
        "model": "claims",
        "model_version": "1",
        "name": "claims",
        "root_seed": "42",
        "parameters": {"count": 2},
        "steps": steps,
        "replications": 1,
        "replication_id": 0,
        "seed_algorithm": "simweft-seed-v1",
        "seed": str(seed(42, 0)),
    }

    def score(k):
        return {"winner_id": 4 - k % 2, "west_wins": (k + 1) // 2, "east_wins": k // 2}

    def projection(k):
        row = score(k)
        return row["winner_id"] + row["west_wins"] + 2 * row["east_wins"]

    checksum = projection(steps)
    digest = hashlib.sha256()
    if every:
        for k in range(every, steps + 1, every):
            checksum += k * projection(k) + 10 * k
            row = dict(base, step=k, time=10 * k, result=score(k))
            digest.update((encode(row) + "\n").encode())
    final = dict(base, completed_steps=steps, status="ok", result=score(steps))
    return checksum, digest.hexdigest(), (encode(final) + "\n").encode()


def run_cli(folder, steps, every, digest, final):
    series = folder / "samples.jsonl"
    command = [
        "timeout",
        "--kill-after=2s",
        "90s",
        "/usr/bin/time",
        "-f",
        "%M",
        str(CLI),
        "experiment",
        "run",
        "--model",
        "claims",
        "--count",
        "2",
        "--steps",
        str(steps),
        "--replications",
        "1",
    ]
    if every:
        command.extend(["--every", str(every), "--samples", str(series)])
    start = perf_counter_ns()
    run = subprocess.run(command, capture_output=True, check=True)
    elapsed = perf_counter_ns() - start
    if run.stdout != final:
        raise AssertionError(f"incorrect final record for {steps=} {every=}")
    size = 0
    if every:
        with series.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise AssertionError(f"incorrect sample stream for {steps=} {every=}")
        size = series.stat().st_size
    return {
        "cli_ns": elapsed,
        "cli_peak_kib": int(run.stderr),
        "sample_bytes": size,
        "final_bytes": len(final),
    }


def measure(folder, steps, trials):
    refs = {n: control(steps, n) for n in INTERVALS}
    samples = {n: [] for n in INTERVALS}
    for i in range(trials + 1):
        # Rotate the first schedule and discard one warm-up per variant.
        pivot = i % len(INTERVALS)
        for n in INTERVALS[pivot:] + INTERVALS[:pivot]:
            checksum, digest, final = refs[n]
            typed = sample(("observations", steps, n), checksum)
            cli = run_cli(folder, steps, n, digest, final)
            if i:
                samples[n].append({**typed, **cli})
    for n, runs in samples.items():
        stats = {key: median(r[key] for r in runs) for key in runs[0]}
        for label, key in [("typed", "update_ns"), ("cli", "cli_ns")]:
            stats[f"{label}_steps_per_second"] = steps * 1e9 / stats[key]
        print(
            f"{steps:7} {n or 'final':>6} {stats['update_ns'] / 1e6:10.3f}"
            f" {stats['cli_ns'] / 1e6:10.3f} {stats['update_calls']:8.0f}"
            f" {stats['update_bytes']:9.0f} {stats['peak_kib']:9.0f}"
            f" {stats['cli_peak_kib']:8.0f} {stats['sample_bytes']:13.0f}",
            flush=True,
        )
        yield {
            "steps": steps,
            "every": n or None,
            "observations": steps // n if n else 0,
            "checksum": refs[n][0],
            "sample_sha256": refs[n][1] if n else None,
            "median": stats,
            "samples": runs,
        }


def main():
    p = argparse.ArgumentParser(prog="./lab bench-observations", description=__doc__)
    p.add_argument("--trials", type=int, default=9)
    p.add_argument(
        "--output", type=Path, default=Path(".work/observation-benchmark.json")
    )
    args = p.parse_args()
    if not 1 <= args.trials <= 101:
        p.error("trials must be in 1..101")
    report = environment(args.trials)
    report.update(
        cli_sha256=binary_digest(CLI),
        model="claims",
        count=2,
        root_seed="42",
        replication_id=0,
        typed_warmup_steps=100,
        backend="native",
        timeout_seconds=90,
    )
    print(
        "  steps  every   typed ms     CLI ms    calls     bytes typed KiB  CLI KiB  sample bytes"
    )
    with TemporaryDirectory(dir=".work") as temp:
        for steps in (1000, 10000, 100000):
            report["workloads"].extend(measure(Path(temp), steps, args.trials))
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Raw samples saved to {args.output}")


if __name__ == "__main__":
    main()

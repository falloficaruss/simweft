"""Time the standalone CLI against the M2.1 Python launcher on identical outputs."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory, TemporaryFile
from time import perf_counter_ns

from benchmark import binary_digest, environment

M21 = "97657d702bb742907fd1acbee1468fced9ca3f22"
CLI = Path(".work/bin/simweft")
PROGRAMS = {
    "m21": [sys.executable, "-B", "tools/experiment.py"],
    "standalone": [str(CLI.resolve()), "experiment"],
}


def baseline(root, backend):
    # Pin the complete launcher and its corresponding runner in a disposable tree.
    try:
        archive = subprocess.check_output(["git", "archive", M21])
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise SystemExit(
            f"bench-cli needs Git and a checkout containing the M2.1 commit {M21}"
        ) from exc
    subprocess.run(["tar", "-xf", "-"], input=archive, cwd=root, check=True)
    (root / ".work").mkdir()
    flags = ["blood", "build", "runner", "--release", "--emit", "cdylib"]
    if backend == "wasm":
        flags += ["--target", "wasm32-unknown-unknown"]
    runner = ".work/runner.wasm" if backend == "wasm" else ".work/runner.so"
    subprocess.run([*flags, "-o", runner], cwd=root, check=True)
    return binary_digest(root / runner)


def sample(root, name, args, reps):
    command = ["timeout", "--kill-after=2s", "120s", "/usr/bin/time", "-f", "%M"]
    command += [*PROGRAMS[name], *args]
    with TemporaryFile(dir=".work") as out:
        start = perf_counter_ns()
        result = subprocess.run(
            command, cwd=root, stdout=out, stderr=subprocess.PIPE, check=False
        )
        elapsed = perf_counter_ns() - start
        if result.returncode:
            raise RuntimeError(f"{name} exited {result.returncode}: {result.stderr!r}")
        out.seek(0)
        digest = hashlib.sha256()
        lines = 0
        while block := out.read(65536):
            digest.update(block)
            lines += block.count(b"\n")
        if not lines or (reps and lines != reps):
            raise AssertionError(f"unexpected line count {lines} for {name}")
    return digest.hexdigest(), {"elapsed_ns": elapsed, "peak_kib": int(result.stderr)}


def measure(root, backend, reps, trials):
    args = ["models"]
    if reps:
        args = [
            "run",
            "--model",
            "wealth",
            "--count",
            "16",
            "--steps",
            "8",
            "--seed",
            "42",
            "--replications",
            str(reps),
        ]
    args += ["--backend", backend]
    samples = {name: [] for name in PROGRAMS}
    expected = None
    for trial in range(trials + 1):
        for name in PROGRAMS if trial % 2 == 0 else reversed(PROGRAMS):
            digest, values = sample(root if name == "m21" else ".", name, args, reps)
            if expected is None:
                expected = digest
            if digest != expected:
                raise AssertionError(f"output mismatch for {name} {args}")
            if trial:
                samples[name].append(values)
    row = {"args": args, "stdout_sha256": expected, "measurements": {}}
    for name, runs in samples.items():
        stats = {k: median(r[k] for r in runs) for k in runs[0]}
        rate = "-"
        if reps:
            stats["replications_per_second"] = reps * 1e9 / stats["elapsed_ns"]
            rate = f"{stats['replications_per_second']:.0f}"
        row["measurements"][name] = {"median": stats, "samples": runs}
        print(
            f"{reps or 'catalog':>7} {name:>11} {stats['elapsed_ns'] / 1e6:11.3f}"
            f" {rate:>12} {stats['peak_kib']:10.0f}",
            flush=True,
        )
    return row


def main():
    cli = argparse.ArgumentParser(prog="./lab bench-cli", description=__doc__)
    cli.add_argument("--backend", choices=("native", "wasm"), default="native")
    cli.add_argument("--trials", type=int, default=9)
    cli.add_argument("--replications", type=int, nargs="+", default=[1000, 10000])
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    if not 1 <= args.trials <= 101:
        cli.error("trials must be in 1..101")
    if not all(1 <= n <= 100000 for n in args.replications):
        cli.error("replications must be in 1..100000")
    report = environment(args.trials, CLI)
    with TemporaryDirectory(dir=".work") as tmp:
        root = Path(tmp)
        report.update(
            build="blood build simweft_cli.main --release",
            backend=args.backend,
            baseline_commit=M21,
            baseline_runner_sha256=baseline(root, args.backend),
            timeout_seconds=120,
        )
        if args.backend == "wasm":
            report["runner_sha256"] = binary_digest(".work/libexec/simweft/runner.wasm")
        print("   runs    launcher   median ms       runs/s   peak KiB")
        for reps in [0, *sorted(set(args.replications))]:
            report["workloads"].append(measure(root, args.backend, reps, args.trials))
    output = args.output or Path(f".work/cli-benchmark-{args.backend}.json")
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Raw samples saved to {output}")


if __name__ == "__main__":
    main()
